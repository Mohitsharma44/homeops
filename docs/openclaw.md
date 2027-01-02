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
2. After Flux applies, read the public client CA from the newest
   CertificateRequest (no Secret read needed):

   ```bash
   kubectl -n openclaw get certificaterequest
   kubectl -n openclaw get certificaterequest openclaw-edge-client-<N> \
     -o jsonpath='{.status.ca}' | base64 -d
   ```

3. Install that certificate on the spare and start the proxy.
4. Add the UniFi local record.
5. Check HTTPS and WSS from each allowed network, and a 403 from another one.

## Certificates

| Certificate | Lifetime | Renewal |
|---|---|---|
| Edge client leaf | 90 days | cert-manager renews 30 days early; Envoy Gateway picks up the Secret |
| Client CA | 5 years, same key | cert-manager renews 1 year early; **copy the new public CA to the spare and reload the proxy before the old one expires** |
| Server leaf | set on the spare | **Renew on the spare by 2028-01-02**; a new leaf under the same CA needs nothing here |
| Server CA | until 2032-01-01 | Replace before then, as below |

To change the server CA, publish old and new together in the ConfigMap, switch
the spare, then remove the old one. This change adds no expiry alert for the
certificates on the spare.

There is no revocation list. If the client key leaks, delete the
`openclaw-client-ca` Secret so that cert-manager creates a new CA key, run
`cmctl renew -n openclaw openclaw-edge-client`, and replace the CA on the spare.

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
