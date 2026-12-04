# Immich — human runbook

The human guide now lives in Outline: [Immich: set up sign-in](https://docs.proxy.sharmamohit.com/doc/immich-set-up-sign-in-RAjR3GJ3DR) · [Immich: import Google Takeout](https://docs.proxy.sharmamohit.com/doc/immich-import-google-takeout-W9gbsptsjZ) · [Photos (Immich)](https://docs.proxy.sharmamohit.com/doc/photos-immich-zRgkDKADIF).

These are the steps only the owner can perform, with exact values. See [immich.md](immich.md)
for the architecture.

## 1. UGOS: share and NFS export (done 2026-11-26)

- Share `immich` on **/volume1**, the RAID6. Resolve it from `/proc/mdstat`.
- NFS export flags identical to `nvr`:
  `192.168.11.0/24(rw,async,insecure,no_wdelay,insecure_locks,root_squash,anonuid=1000,anongid=10,sec=sys)`.
  Creating the share and enabling its export are separate UGOS steps.
- Verify: `showmount -e 192.168.11.244` lists `/volume1/immich`.

### Recycle bin

The share root carries a UGOS `#recycle` directory. Files deleted on the share, possibly
including deletes over NFS, can land there and **keep consuming space** until UGOS empties it.

The Immich library is at `/volume1/immich/immich-immich-library/`, a subdirectory, never the
share root, so Immich never writes into `#recycle`.

When freeing space (an emptied Immich trash, a removed test directory):

- Check `du -sh '/volume1/immich/#recycle'` on the NAS.
- Empty the recycle bin from the UGOS UI if it holds what you deleted.
- Consider setting a retention period for this share's recycle bin in UGOS.

## 2. Secret values (before the first deploy)

Edit with `sops <file>` only. Never edit an encrypted file with a text editor, because SOPS
MACs the whole file. Each value currently reads `SET_ME_…`.

| File | Key | Value | When |
|---|---|---|---|
| `kubernetes/infrastructure/configs/immich-app-secret.yaml` | `postgres-password` | `LC_ALL=C tr -dc 'A-Za-z0-9' </dev/urandom \| head -c 40` (A–Z, a–z, 0–9 only) | **Before Postgres first starts.** initdb uses it once; changing it later breaks the connection. |
| same | `bootstrap-admin-password` | `LC_ALL=C tr -dc 'A-Za-z0-9' </dev/urandom \| head -c 32` | Before the first-run screen (step 6) |
| `kubernetes/infrastructure/configs/immich-config-secret.yaml` | `oauth.clientId` (inside `immich-config.yaml`) | from PocketID (step 4) | Before the first OAuth login. Until then OAuth fails and password login works. |
| same | `oauth.clientSecret` | from PocketID (step 4) | same |

Every later edit to `immich-config-secret.yaml` takes **two pushes**:

1. Push the Secret edit, and confirm Flux applied it.
2. Then push the `homeops.sharmamohit.com/config-revision` bump in
   `kubernetes/apps/argocd-apps/apps/immich.yaml`, which restarts the server on the new config.

See immich.md "Config file". The header comment (item 3) inside the encrypted file still says
"in the same commit": correct it while you are in `sops` setting the values above.

## 3. UniFi: static DNS record

- `photos.proxy.sharmamohit.com` → `A 192.168.11.91`, as a **static DNS record**, not a client
  record. This is the same as `drive.proxy`.
- The IoT → homelab firewall rule `Iot-to-k8sIngress` already allows .91.
- Verify: `dig +short photos.proxy.sharmamohit.com @192.168.11.1` prints exactly
  `192.168.11.91`.
- Check public resolution with DoH, never `dig @9.9.9.9` (the gateway intercepts it).

## 4. PocketID: client, groups, claims

- **Client `Immich`**, with three callback URLs:
  ```
  https://photos.proxy.sharmamohit.com/auth/login
  https://photos.proxy.sharmamohit.com/user-settings
  app.immich:///oauth-callback
  ```
  If PocketID refuses the custom scheme on save, use the fallback:
  - set `oauth.mobileOverrideEnabled: true` and
    `oauth.mobileRedirectUri: https://photos.proxy.sharmamohit.com/api/oauth/mobile-redirect`
    in the config Secret;
  - register that URL instead of the custom scheme.
- **Two role groups, mutually exclusive.** Every Immich account is in exactly one of them:

  | Group | Members | Custom claim |
  |---|---|---|
  | `immich_admins` | the owner only | `immich_role` = `admin` |
  | `immich_members` | everyone else | `immich_role` = `user` |

- **Allowed groups** on the client: `immich_admins` **and** `immich_members`. Nobody else can log
  in.
- **Why both groups carry the claim:** Immich v3.4.2 changes an account's admin flag at login
  only when `immich_role` is present. An account demoted into a group without the claim would
  stay an admin.
- **Demote** by moving the account from `immich_admins` to `immich_members`, never just out of
  `immich_admins`. It takes effect at that account's next login.
- **Test identity for role drills:** a separate PocketID user, e.g. `immich-drill`, with its own
  email, normally in `immich_members` only. Never drill on the owner: the owner stays in
  `immich_admins` throughout.
- **Never put one account in both groups.** PocketID then decides which claim value Immich
  receives, and the outcome is not defined.
- **No quota or storage-label claims.** Both are set by hand in Immich (step 6). Immich syncs a
  quota claim at every login, so adding one later overwrites what was set by hand.
- Claims are sent only with the `profile` scope, which Immich requests.
- **Membership:** `PUT /users/{id}/user-groups` **replaces** a user's groups. Send the full list.
- **Verify** for one account of each kind with
  `GET /api/oidc/clients/{id}/preview/{userId}?scopes=openid email profile`. Expect exactly one
  `immich_role`: `admin` for the owner, `user` for a member.

## 5. Pangolin dashboard: the `photos` resource (public go-live only)

> **PREREQUISITE, before the first create or save of this resource:** confirm admin setup is
> still closed, the same day, immediately before opening the form. Over the LAN route,
> `curl -sS -X POST -H 'content-type: application/json' -d '{}' https://photos.proxy.sharmamohit.com/api/auth/admin-sign-up`
> must print `{"message":"Admin setup is not available",...}` with status 400. Anything else:
> do not create or save the resource. Do §6 first.

| Field | Value |
|---|---|
| Domain | `photos.proxy.sharmamohit.com` |
| Auth / SSO | **off**. The mobile app carries a bearer token, and share links must work. |
| Rules | none |
| Target | site `homelab-k8s` (blueprint id `old-fashioned-aztec-mouse`, the newt in ns `pangolin`), method `https`, host `envoy-home.envoy-gateway-system.svc.cluster.local`, port `443` |
| **TLS server name** | `photos.proxy.sharmamohit.com` |
| Healthcheck | host `envoy-home.envoy-gateway-system.svc.cluster.local`, port 443, https, path `/api/server/ping`, header `Host: photos.proxy.sharmamohit.com`, expect 200, interval 30 s, unhealthy 10 s, timeout 5 s |

- Re-read the saved resource with `pangctl export-blueprints`. A first save of a healthcheck
  host has failed to persist before.
- The newt `Go-http-client` probes must show up in the Envoy access log for `photos.proxy`.
- Do this only after the VPS read timeout is raised (the edge change). Otherwise every large
  public upload loops.

## 6. Immich bootstrap (operator only, over port-forward, before any route exists)

Until an admin exists, Immich's `POST /api/auth/admin-sign-up` accepts **unauthenticated**
requests: whoever calls it first owns the server. So at this point there is **no Immich
HTTPRoute** (the gateway commit lands after step 2), and the Service is ClusterIP. The only way
in is `kubectl port-forward` from the operator's Mac.

1. **Bootstrap, by the owner.**
   - `kubectl get httproute -A` lists nothing in namespace `immich`, and nothing pointing at it.
   - Start `kubectl -n immich port-forward svc/immich-server 2283:2283`.
   - Open `http://127.0.0.1:2283` on the same Mac. Create the admin with your PocketID email and
     the `bootstrap-admin-password`.
   - With that admin's API key, run
     `curl -sS -H "x-api-key: $IMMICH_KEY" http://127.0.0.1:2283/api/admin/users | jq -r '.[] | "\(.email) \(.isAdmin)"'`.
     It prints exactly one line: `<your email> true`. Keep the key in the variable, never on
     the command line or in pasted output. Anyone else listed: stop, and reset the database
     (immich.md).
2. **Close setup.** The operator pushes the commit that sets `IMMICH_ALLOW_SETUP: "false"`.
   With the port-forward re-opened, check all three:
   - `kubectl -n immich get pods -l app.kubernetes.io/name=server` shows one new, Ready pod;
   - that pod's spec has `IMMICH_ALLOW_SETUP` = `false`;
   - `curl -sS -X POST -H 'content-type: application/json' -d '{}' http://127.0.0.1:2283/api/auth/admin-sign-up`
     returns 400 `Admin setup is not available`.

   Only then does the operator push the gateway commit (the route). Repeat the `curl` check
   over the route before the role drill (step 6), and before §5.
3. **Before anyone uploads anything**, set your own storage label and quota in
   Admin → Users → edit. The first admin starts with label `admin`. Use a short lowercase name,
   and size the quota for the Takeout import, e.g. 3000 GiB.
4. Pre-create every family user, **and the test identity `immich-drill`**, in Admin → Users,
   with:
   - their **PocketID email** (auto-register is off, so login matches by email);
   - a **quota**, e.g. 500 GiB (1 GiB for `immich-drill`);
   - a unique lowercase **storage label**, e.g. their first name, set by editing the user after
     creating it.

   OAuth sets neither the quota nor the label for pre-created accounts. Check every account with
   `GET /api/admin/users`: `storageLabel` and `quotaSizeInBytes` are set as intended. Record the
   labels in immich.md.
5. Prove OAuth on the web **and** in the mobile app on a real phone, as the owner and as one
   member.
6. **Role drill, on `immich-drill` only.** You stay in `immich_admins` and stay admin.

   Repeat the setup-closed `curl` check over the route first. Then do every check below
   **in `immich-drill`'s own session**: a private browser window logged in as `immich-drill`, opening the API URLs
   directly (the session cookie authenticates them).

   1. Log in as `immich-drill` (in `immich_members`). `/api/users/me` shows `"isAdmin": false`.
   2. **Promote:** move `immich-drill` to `immich_admins`, log out and in again.
      `/api/users/me` shows `"isAdmin": true`, and `/api/admin/users` returns 200.
   3. **Demote:** move it back to `immich_members`, log out and in again. `/api/users/me` shows
      `"isAdmin": false`, and `/api/admin/users` returns **403**.
   4. In your own session, `GET /api/admin/users` still shows you as the admin, and exactly one
      admin exists.
   5. **Clean up:** remove `immich-drill` from both groups (it can no longer log in), and delete
      it in Admin → Users.
7. Run the escape-hatch drill (immich.md) both ways for real. Then leave
   `passwordLogin.enabled: false`.

## 7. Storage-template gate (before any import)

Upload **one** photo on the web as the admin, and one as a pre-created member. On the NAS:

```
ssh mohitsharma44@192.168.11.244 "find /volume1/immich/immich-immich-library/library -type f -printf '%u %g %P\n'"
```

Each upload must show as `1000 10 <that account's label>/<yyyy>/<yyyy-mm-dd>/<original filename>`.
An empty answer, or an error, is a stop: it does not mean "nothing there yet".

- **If a file is under `upload/upload/<uuid>`, stop.** The template is off. Fix it before
  importing.
- **If a file sits under a UUID instead of the label, stop.** That account has no storage label.
  Set it (step 6.3) before it uploads anything else.
- **Rollback:** delete the two test assets in Immich and empty its trash.

## 8. Google Takeout and import

- Archives **expire after 7 days**. Request them when the staging space and the attention are
  both available.
- Import with **immich-go v0.32.0 or newer**. Older immich-go is incompatible with the Immich
  v3 API. Do not use the built-in CLI: it ignores Takeout's sidecar JSON, so dates and albums
  would be lost.
- Import over the **LAN** hostname, in batches, with Smart Search, Face Detection and OCR
  paused in Admin → Jobs. Unpause them after the import.
- **Canary first:** one album containing HEIC, RAW, a 4K video, Live Photos and geotagged
  shots. Originals must return with correct timestamps, GPS and album membership.
  **This is the Takeout restore drill, and nobody else's phone points at Immich until it
  passes.**