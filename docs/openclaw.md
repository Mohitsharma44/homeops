# Private OpenClaw access

`https://openclaw.sharmamohit.com` (and WSS) reaches the OpenClaw pilot on the
spare host. Manifest: `kubernetes/infrastructure/gateway/openclaw.yaml`.

```
client -> eg-home 192.168.11.91 (wildcard TLS)
       -> mTLS 192.168.30.68:19480 (proxy on the spare, SNI/Host openclaw.sharmamohit.com)
       -> 127.0.0.1:19479 (pilot, token mode)
```

The proxy and the server keys are managed on the spare, not in this repo.

## Access and authentication

- Allowed sources: LAN `192.168.10.0/24`, Homelab `192.168.11.0/24`, Teleport
  VPN `192.168.2.0/24`. Everything else is denied, including the WireGuard VPN
  `192.168.200.0/24`.
- HTTPS only. The host is deliberately absent from the port 80 redirect route,
  so plain HTTP gets a 404.
- DNS is a UniFi local record pointing at `192.168.11.91`. There is no public
  record and no Pangolin resource.
- OpenClaw's own token auth is the user authentication and is unchanged. The
  source ranges and the client certificate only limit who can reach it.

## What the spare proxy must do

- Require a client certificate signed by the client CA, and refuse to start if
  that CA file is absent.
- Serve HTTP/1.1.
- Set `X-Forwarded-For` to its own TCP peer (Envoy) and the forwarded protocol
  to `https`. Drop all other incoming forwarding and auth or identity proxy
  headers.
- Pass `Host`, `Origin` and the WebSocket upgrade through unchanged.

## Bring-up

1. The spare's public server CA is in
   `kubernetes/infrastructure/gateway/openclaw-server-ca.yaml` (ConfigMap
   `openclaw-server-ca`, key `ca.crt`). Only the public certificate leaves the
   spare.
2. After Flux applies, export the public client CA with
   [the check below](#export-and-check-the-client-ca).
3. Install `ca.crt` on the spare and start the proxy.
4. Add the UniFi local record.
5. Check HTTPS and WSS from each allowed network, and a 403 from another one.

## Export and check the client CA

This reads only CertificateRequests and Certificates, never a Secret. It uses
the request for each Certificate's current revision, because an older request
can still say Ready.
Before renewing or replacing keys, check that `cmctl` is installed
(`command -v cmctl`).

```bash
rev() { kubectl -n openclaw get certificate "$1" -o jsonpath='{.status.revision}'; }
req() { kubectl -n openclaw get certificaterequest "$1-$(rev "$1")" -o jsonpath="{.status.$2}" | base64 -d; }
fp() { openssl x509 -in "$1" -noout -fingerprint -sha256; }

d=$(mktemp -d)
kubectl -n openclaw wait --for=condition=Ready certificate/openclaw-client-ca certificate/openclaw-edge-client
req openclaw-client-ca certificate >"$d/ca.crt"
req openclaw-edge-client ca >"$d/leaf-ca.crt"
req openclaw-edge-client certificate >"$d/leaf.crt"
[ "$(fp "$d/ca.crt")" = "$(fp "$d/leaf-ca.crt")" ] &&
  openssl verify -CAfile "$d/ca.crt" "$d/leaf.crt" && echo "install $d/ca.crt"
```

Install `ca.crt` only if the last command prints `install`. It shows that the
current leaf was signed under the current CA. Never install `leaf-ca.crt`.

## Renew the client CA

The key stays the same, so old and new leaves verify under both the old and the
new CA until the old one expires. Define the functions above, then issue a leaf
so that it records the renewed CA:

```bash
n=$(( $(rev openclaw-edge-client) + 1 ))
cmctl renew -n openclaw openclaw-edge-client
kubectl -n openclaw wait --for=jsonpath='{.status.revision}'="$n" certificate/openclaw-edge-client
```

Run the check, replace the CA on the spare and restart the proxy.

## Stolen client key or CA key

There is no revocation list. Until the spare stops trusting the old CA, a stolen
certificate still works.

1. **Stop the proxy on the spare and keep it from restarting.** This ends open
   sessions. Leave it stopped until step 4.
2. Define the functions above. Save the old public CA, then delete the CA Secret
   so that cert-manager creates a new key:

   ```bash
   old=$(mktemp) && req openclaw-client-ca certificate >"$old"
   n=$(( $(rev openclaw-client-ca) + 1 ))
   kubectl -n openclaw delete secret openclaw-client-ca
   kubectl -n openclaw wait --for=jsonpath='{.status.revision}'="$n" certificate/openclaw-client-ca
   ```

3. Issue a new leaf with the commands under
   [Renew the client CA](#renew-the-client-ca), run the check, and confirm that
   the CA key really changed:

   ```bash
   a=$(openssl x509 -in "$old" -noout -pubkey) && b=$(openssl x509 -in "$d/ca.crt" -noout -pubkey) &&
     [ "$a" != "$b" ] && echo "new CA key"
   ```

4. Only after both `install` and `new CA key`: **replace** the CA file on the
   spare (do not append to it), then start the proxy. If either is missing, keep
   the proxy stopped.

## Certificates

| Certificate | Lifetime | Renewal |
|---|---|---|
| Edge client leaf | 90 days | cert-manager renews 30 days early; Envoy Gateway picks up the Secret |
| Client CA | 5 years, same key | cert-manager renews 1 year early; **[copy the new public CA to the spare](#renew-the-client-ca) before the old one expires** |
| Server leaf | set on the spare | **Renew on the spare by 2028-01-02**; a new leaf under the same CA needs nothing here |
| Server CA | until 2032-01-01 | Replace before then, as below |

To change the server CA, publish old and new together in the ConfigMap, switch
the spare, then remove the old one. This change adds no expiry alert for the
certificates on the spare.

## Timeouts and limits

- No request timeout. A stream or WebSocket with no traffic for 1 hour is closed.
- The allow list is checked when a request or WebSocket upgrade arrives. Changing
  it does not close connections that are already open.
- A source range admits every device in it, including anything there that
  proxies or NATs for others. In-cluster traffic may arrive from a Homelab node
  address.
- OpenClaw sees the Envoy address for every client, so any per-address limit or
  log there is shared. Client addresses are only visible at eg-home.
- The spare is a single host.

## Shutdown

- **Immediately:** stop the proxy on the spare. This also ends open connections.
- **Permanently:** remove `openclaw.yaml` and `openclaw-server-ca.yaml` from the gateway
  `kustomization.yaml`, drop `openclaw` from the listener's namespaces, and
  delete the UniFi record. Flux prunes the namespace, including the client CA
  key, so bringing it back means installing a new client CA on the spare.
