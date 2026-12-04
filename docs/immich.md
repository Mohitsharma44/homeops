# Immich

Human guide: [Immich (photos)](https://docs.proxy.sharmamohit.com/doc/immich-photos-ndsyWGWP0p) · [Restore: Immich database](https://docs.proxy.sharmamohit.com/doc/restore-immich-database-lEavjkm5PA)

The household photo library at `https://photos.proxy.sharmamohit.com`, replacing Google
Photos as the primary. Immich v3.4.2 runs in the minipcs cluster. The library lives on the
storage host (UGREEN NAS, `192.168.11.244`) over NFSv3, identity comes from PocketID, and the
public path rides the Pangolin tunnel.

Human-only steps (UGOS, PocketID, Pangolin, VPS, phones, Takeout) are in
[immich-human-runbook.md](immich-human-runbook.md).

## Where things are

| What | Where |
|---|---|
| NFS driver | `kubernetes/infrastructure/controllers/csi-driver-nfs/` (Flux `infra-csi-nfs`, chart 4.13.6) |
| StorageClasses `nfs-csi` and `ceph-block-retain`, library PVC, Postgres PVC | `kubernetes/infrastructure/immich-storage/` (Flux `infra-immich-storage`) |
| Namespace (never pruned), config Secret, credentials Secret | `kubernetes/infrastructure/configs/immich-{ns,config-secret,app-secret}.yaml` (Flux `infra-configs`) |
| Listener, certificate, route | `kubernetes/infrastructure/gateway/` (`https-photos`, `eg-photos-tls`, `photos-route.yaml`; Flux `infra-gateway`) |
| Postgres | `kubernetes/apps/immich-postgres/` (ArgoCD `immich-postgres`, sync-wave −1) |
| Immich | `kubernetes/apps/argocd-apps/apps/immich.yaml` (ArgoCD `immich`, OCI chart 0.13.4) |

### The library on the NAS

```
/volume1/immich/                         the UGOS share (mode drwxrwxrwx+, UGOS ACL; holds #recycle)
└── immich-immich-library/               the PVC (subDir = <namespace>-<pvc name>)
    ├── library/<label>/<yyyy>/<yyyy-mm-dd>/<original filename>    originals (storage template)
    ├── upload/  thumbs/  encoded-video/  profile/
    └── backups/                         Immich's nightly Postgres dumps (14 kept)
```

- The library never sits at the share root. UGOS keeps a `#recycle` directory there, and the
  per-PVC `subDir` keeps the two apart.
- **Renaming the PVC or the `immich` namespace moves the data path.**
- `<label>` is the account's **storage label**, set by hand on every account before its first
  upload (runbook step 6). OAuth does not set it for pre-created accounts: Immich syncs the label
  claim only when it is not the default `preferred_username`. The first admin starts as `admin`.
- `/volume1` is the RAID6. Never identify the arrays by md number or disk letter: both change
  across reboots. Read `/proc/mdstat`. The degrading member is serial **ZAD9HN25**.

### Request paths

```
PUBLIC  phone/browser → Route53 *.proxy → VPS aegis-traefik :443 (TCP passthrough on SNI)
        → pangolin-traefik (TLS terminates, Pangolin's own Let's Encrypt cert)
        → WireGuard → newt (ns pangolin)
        → envoy-home.envoy-gateway-system.svc:443, SNI photos.proxy.sharmamohit.com
        → listener https-photos (eg-photos-tls) → HTTPRoute immich → immich-server:2283

LAN     browser → UniFi static DNS → 192.168.11.91 (eg-home) → same listener and route

BOOTSTRAP (owner only, before the route exists)
        operator's Mac → kubectl port-forward svc/immich-server 2283 → immich-server:2283
```

The HTTPRoute is the only way in from outside the cluster: the Service is ClusterIP, and there
is no Ingress. It is deployed only after admin setup is verified closed (S4.2), so that before
the owner exists, the Kubernetes API is the access control.

There are two certificates with independent failure domains. The Pangolin target **must** set
TLS server name `photos.proxy.sharmamohit.com`: without it the SNI matches no listener. Its
healthcheck has **its own host**, and is set to `/api/server/ping` with
`Host: photos.proxy.sharmamohit.com`.

## Traps (each fails quietly)

1. **`onDelete` defaults to `delete`.** Deleting a volume would delete its directory on the
   NAS. There are three guards: StorageClass `reclaimPolicy: Retain`, `parameters.onDelete:
   retain`, and the driver's `--default-ondelete-policy=retain`. Both PVCs also carry Flux
   `prune: disabled`.
2. **Deleting the namespace deletes both PVCs**, whatever their annotations say. The namespace
   is therefore never pruned by Flux, and both PVs are `Retain` (Postgres on `ceph-block-retain`,
   not the default `ceph-block`, whose policy is Delete). Never revert the namespace/secrets/PVC
   commit once Immich holds data; see "Retained volumes" below.
3. **The storage template is off by default upstream.** The config file turns it on. Prove it
   with `ls` on the NAS after the first upload, before any import.
4. **The public path's request cap** is the Pangolin Traefik `readTimeout`, on the VPS and
   not in this repo. Its default is 60 s; the edge change raises it to 1 h. Check
   `/api/entrypoints` after any Pangolin upgrade. Immich has no resumable upload, so an over-long upload is retried forever.
   Bulk imports go over the LAN hostname.
5. **NFSv3, never v4.** The NAS answers v4 although its config disables it, and a firmware
   update has already changed what it advertises.
6. **`strategy: Recreate` on immich-server and on ML.** The chart hardcodes `RollingUpdate`.
   The library is mounted `nolock` and needs a single writer, and the ML cache is RWO.
7. **Never `fsGroup` on the library.** It means a recursive chown of terabytes over NFS on
   every start. The server runs as `1000:10`, the export's root-squash target.
8. **The Postgres image must be `ghcr.io/immich-app/postgres`** (VectorChord). A stock
   postgres will not start Immich.
9. **UGOS zeroes file modes on the share.** About 4% of new files (uploads, ffmpeg output, the
   nightly DB dump), and sometimes every file in a directory at once, end up at mode `0000`.
   Immich's `fs.access()` then fails with EACCES, and the app shows a 404 or a grey tile.
   Synthetic writes (2.7k files, five patterns) never reproduce it, so the cause is inside
   UGOS. The `perm-healer` sidecar (immich.yaml TRAP 5) runs `chmod 777` on such files
   every 60 s and logs each one as `perm-healer: fixed`. **Never heal to 644.** UGOS answers
   by zeroing whole directories in turn (755, then 13,450 fixes a minute); `777` is the mode
   UGOS itself presents, and the cascade stopped at once. Jobs that ran inside the window
   (metadata, thumbnails) need a re-run: the nightly `missingThumbnails`, and
   `POST /api/assets/jobs {name: refresh-metadata}` for assets missing a duration or dimensions.
10. **Envoy must close idle upstream sockets before Node does.** Node drops an idle keep-alive
   socket after about 5 s, and Envoy kept its sockets for 1 h. A request that reused a closing
   socket died mid-upload as `503 UC upstream_reset_before_response_started{connection_termination}`
   (0.6% of uploads). `connectionIdleTimeout: 2s` on the `immich-streaming` policy fixes it.
   One residual reset in about 2,850 uploads has a different cause, still unexplained.
11. **immich-go's "upgrade" deletes originals.** A Google edit (`X-edited.jpg`) is uploaded
   under the original's name and capture time. immich-go treats it as a better copy of the
   original, uploads it and **deletes the original**: 105 originals in the Takeout import. It
   does the same to Google's `X(1).jpg` twins. Its own report counts these as "processed",
   so check completeness by checksum against the Takeout, never by its counts.

## Config file

The whole system configuration is the SOPS Secret `immich-config` (`IMMICH_CONFIG_FILE`).
Verified at v3.4.2:

- It **replaces** the database config. System settings are read-only in the admin UI; user
  administration still works.
- **Nothing reloads the file.** Every edit is delivered in **two pushes**, so the server never
  restarts before the new Secret is in the cluster:
  1. Push the Secret edit alone. Confirm Flux applied it. `flux get kustomization infra-configs`
     shows the pushed commit as its applied revision, and
     `kubectl -n immich get secret immich-config -o jsonpath='{.metadata.resourceVersion}'`
     changed from before. That is metadata only; never print the Secret.
  2. Then push the `homeops.sharmamohit.com/config-revision` bump in `immich.yaml`. That
     restarts immich-server. `kubectl -n immich rollout status deploy/immich-server` reports
     success, and the server log shows no config error.
- An invalid value crash-loops the server at boot. An unknown key only logs
  `Unknown keys found`, so read the server log after every change.
- `immich-admin enable-password-login` **does nothing** under a config file, although it
  prints success.

### Lockout escape hatch (PocketID down)

1. `sops kubernetes/infrastructure/configs/immich-config-secret.yaml`, and set
   `passwordLogin.enabled: true`. Push that alone, and confirm Flux applied it (above).
2. Bump `config-revision` in `kubernetes/apps/argocd-apps/apps/immich.yaml` and push.
3. `kubectl -n immich rollout status deploy/immich-server` reports success, and the login page
   shows the password form again.

Reverse it afterwards the same way. The admin password is `bootstrap-admin-password` in
`immich-app-secret.yaml`.

## Users, roles, quotas, labels

- **Who may log in:** PocketID allows only the groups `immich_admins` and `immich_members`.
  Every Immich account is in **exactly one** of them.
- **Role:** `immich_admins` emits `immich_role=admin`, `immich_members` emits `immich_role=user`.
  Immich v3.4.2 changes the admin flag at login **only when the claim is present**, so a member
  group without the claim would leave a demoted admin an admin. Demote by moving the account
  from `immich_admins` to `immich_members`; it takes effect at that account's next login.
  If an account were in both, PocketID decides which claim value Immich receives. The outcome
  is not defined, so keep the groups exclusive and check with PocketID's claim preview.
- **Admin setup is closed** (`IMMICH_ALLOW_SETUP: "false"` on immich-server) once the owner's
  admin exists. While setup is open, `POST /api/auth/admin-sign-up` is **unauthenticated** and
  succeeds whenever no admin exists.
  - The owner bootstraps over `kubectl port-forward` while **no HTTPRoute exists**.
  - The route lands only after the closure is confirmed on the **running** pod, not just the
    Deployment template:
    - `kubectl -n immich get pods -l app.kubernetes.io/name=server` shows one pod, new and
      Ready;
    - that pod's spec has `IMMICH_ALLOW_SETUP` = `false`
      (`kubectl -n immich get pod <pod> -o jsonpath='{.spec.containers[0].env[?(@.name=="IMMICH_ALLOW_SETUP")].value}'`);
    - an empty `POST /api/auth/admin-sign-up` returns 400 `Admin setup is not available`.
  - With setup closed, the owner stays admin through every role drill, and drills use a
    separate test identity.
  - Setup is reopened only for a database reset, and only with the route removed first.
- **Quota and storage label:** set by hand on each account (Admin → Users) at creation, and
  checked with `GET /api/admin/users`. No PocketID quota or label claim is emitted. Do not
  rely on `oauth.defaultStorageQuota` (500 GiB): it applies only to auto-registered accounts,
  and auto-register is off. If an `immich_quota` claim is ever added, it overwrites the
  hand-set quota at every login.

## Retained volumes

Both PVs are `Retain`. A deleted claim (including one deleted with the namespace) leaves its PV
`Released` with the data intact. **Deleting a PV object does not delete its data either**: the
RBD image or the NAS directory stays behind.

Recorded at S3a (2026-11-29). Recovery depends on them:

| Claim | Claim UID | PV | `spec.csi.volumeHandle` | RBD image / pool |
|---|---|---|---|---|
| `immich/immich-library` | `a43959f2-4b58-4e29-be1b-ba4a3360f934` | `pvc-a43959f2-4b58-4e29-be1b-ba4a3360f934` | `192.168.11.244#volume1/immich#immich-immich-library#pvc-a43959f2-4b58-4e29-be1b-ba4a3360f934#retain` | — (NFS) |
| `immich/immich-postgres` | `06e3f461-b453-4e0a-a408-4a454f6f5a94` | `pvc-06e3f461-b453-4e0a-a408-4a454f6f5a94` | `0001-0009-rook-ceph-0000000000000001-a5c23569-b55d-46d3-bc7a-35c96bbdd8c4` | `csi-vol-a5c23569-b55d-46d3-bc7a-35c96bbdd8c4` / `ceph-blockpool` |

The Postgres claim is pinned to its PV (`spec.volumeName`, the S3a pin commit). A re-created
claim therefore waits for the old volume, instead of getting an empty one that Postgres would
initialise.

**Before any irreversible step** below (patching or deleting a PV, deleting a claim, `rbd rm`, a
NAS delete), confirm the exact PV name, handle and RBD image **by hand** against this table.

- **Freeze first, for everything below.** Commit the removal of `automated` from `immich.yaml`
  and `immich-postgres.yaml`, then:
  1. `flux suspend kustomization infra-immich-storage`;
  2. scale both Deployments to 0;
  3. confirm `kubectl -n immich get pods` shows none, and both Applications show no automated
     sync.
- **Recovery** (a claim, or the namespace, was deleted):
  1. Freeze.
  2. Confirm the PV is `Released` with the recorded handle and image.
  3. Point its `claimRef` at the re-created claim's namespace and name only (dropping the old
     UID).
  4. Resume storage, and wait until the claim is `Bound` to that PV. The PV's `claimRef.uid` is
     now the new claim's UID.
  5. Unfreeze. Postgres logs `Skipping initialization`, and Immich shows the albums.
- **Rolling back the apps:** one commit deletes both Application files. Restore by checking both
  files out from a revision **where setup is closed**. Never reapply the original Applications
  commit (0004) alone: it has setup open.
- **Database reset** (fresh Postgres; the library stays on the NAS but must be re-imported):
  1. Remove the route and disable the Pangolin resource.
  2. Freeze.
  3. Commit the removal of the pin.
  4. Delete the claim.
  5. Resume storage with the workloads still at 0, and confirm a **new** PV and image.
  6. Commit the new pin.
  7. Open setup with no route (a commit dropping `IMMICH_ALLOW_SETUP`), and unfreeze.
  8. Bootstrap the owner over port-forward.
  9. Close setup, and confirm it on the running pod.
  10. Restore the route.

  The old PV and image are cleaned up as in the teardown.
- **Teardown:**
  1. Commit the removal of the Applications, the route, the PVC manifests and the namespace and
     Secret entries.
  2. Wait until Argo CD and Flux show that commit applied and no Immich pod is left.
  3. Record the identities.
  4. Delete the claims, the namespace, and then the PV records.
  5. Separately and deliberately: `rbd rm` the confirmed image from the Rook toolbox, and
     remove `/volume1/immich/immich-immich-library` on the NAS. The UGOS recycle bin is the
     user's to manage.

## What a loss costs

- **Postgres lost:** albums, faces, people and share links are gone. The photos survive on the
  NAS under readable names. Immich dumps the database nightly at 02:00 into `backups/` in the
  library, keeping 14. That is a database dump, **not** a photo backup.
- **`/volume1` lost:** Google Photos is the disaster-recovery copy for everything that came
  from a phone camera roll. Assets from any other source (DSLR, scans, web uploads) have no
  mirror. There is deliberately no detection if Google backup lapses on a device.

## Load and contention

- `/volume1` also holds Garage (Loki, Tempo, Thanos, the drive) and the NVR. Expect
  observability write latency to climb during an import; do not read it as a Garage fault.
- Nightly at 03:00 Immich runs integrity checks. One of them re-hashes originals over NFS,
  capped at 1 h. Keep them on: they are the only bit-rot detector for a RAID6 with a
  degrading member.
- The ML pod is capped at 6 CPU because Ceph OSDs share those cores. If OSD latency climbs,
  lower `job.*` concurrency in the config Secret first. `duplicateDetection` and
  `facialRecognition` have no concurrency dial; disabling them is the only lever.
- Deletes: Immich's trash keeps deleted assets 30 days. The UGOS `#recycle` on the share may
  also keep files deleted over NFS. See the runbook before assuming space was freed.

## Upgrades

Pin the server and ML images (tag **and** digest) and Postgres, and the chart to an exact
version. Argo CD's Helm OCI source cannot pin a chart digest. Before any change that syncs the
`immich` app, run `crane digest ghcr.io/immich-app/immich-charts/immich:<version>`. It must print
the digest recorded in `immich.yaml`; anything else, including an error, means stop. Database migrations run on start, so a
rollback is not always a rollback. Read **every** release in the crossed range. Metric names
use dots since v3.0.

## Verification evidence

Dated results as each gate passed (2026-11-29):

- **NFS drills** (run `202611282310`, all PASS):
  - drill 1: mount vers=3, hard, nolock, nconnect=8; owner 1000:10; the handle ends `#retain`; a deleted claim left the PV `Released` and the file intact;
  - drills 2 and 3: DeleteVolume ran and logged "is set to retain, not deleting/archiving subdirectory" for the exact handle, with no destructive line, and the sentinel survived. In drill 3 the class omitted `onDelete` and the controller default applied at creation.
  - The scratch classes, namespace and NAS directories were removed.
- **Identities and pin:** the table above. The pin commit applied, and the claim UID, PV and handle matched.
- **Setup closure:** one new server pod with `IMMICH_ALLOW_SETUP=false`, the only endpoint; `POST /api/auth/admin-sign-up` returns 400 "Admin setup is not available", over port-forward and through the gateway.
- **Postgres clean restart:** the next start logs "database system was shut down at …" (no recovery), and setup is still 400. Kubernetes also records a `FailedPreStopHook` event on every stop. This is expected: `pg_ctl -w stop` makes PID 1 exit while the hook is still running, so the kubelet reports the hook as failed. The clean-shutdown line is the evidence that matters.
- **LAN route:** `eg-photos-tls` Ready (Let's Encrypt); the route Accepted/ResolvedRefs; ping via .91; the other listeners unchanged. UniFi static `photos.proxy.sharmamohit.com` A .91.
- **OAuth:** the owner signs in on the web over the LAN.
- **Accounts:** the owner is the only admin. Each member account was pre-created with a unique storage label and a quota (`autoRegister` is off).
- **Role drill** on a separate test identity, checked in its own session: as a member, `isAdmin` false and the admin API returns 403; moved to `immich_admins`, true; moved back, false and 403 again. The owner stayed the only admin throughout, and the test identity was deleted afterwards. A role change needs a **fresh** PocketID login: a reused session does not re-read the claim.
- **Storage template:** one upload each from the owner and a member landed as `1000 10 <label>/<yyyy>/<yyyy-mm-dd>/<original name>`, with nothing under `upload/upload/`.
- **Takeout canary** (one album, 15 HEIC, immich-go 0.32.0 over the LAN): 15/15 uploaded with 0 errors; the album was restored; all 15 dates and GPS positions match Google's JSON; all 15 originals are byte-identical (sha256) to the Takeout files. Videos and Live Photos were not covered, so check them in the first full-import batch.

- **Full Takeout import** (2026-11-29/30; 6 parts, 32,341 media files, 267 GB). Every one of
  the 20,930 unique files (by SHA-1, Trash excluded) is in Immich, verified checksum by
  checksum. immich-go ran four times (two stopped by trap 10, one paused for trap 9). The 125
  files it dropped (trap 11) and 2 same-name PNG twins were uploaded straight through the API
  with their sidecar time and GPS. 19 same-path files that differ between the two export sets
  were checked by checksum, and every one was present. Albums were rebuilt by checksum
  against the Takeout folders: all 42 match, including the 6 empty-title "conversation"
  albums that immich-go skips (named after their folder) and the two same-title pairs that
  immich-go merges ("Spotlight on Mocha (2)", "Untitled (2)"). 371 edit/original pairs are
  stacked with the edit on top; 121 one-asset stacks were removed. Videos and Live Photos play
  (178 stills with a linked motion clip). 214 assets whose metadata job hit trap 9 were
  re-extracted, and all of them now have a duration or dimensions. Logs, hashes and manifests are in
  `~/backups/c2/immich-import/`.

Still to record:

- the three NFS drills: reclaim policy; explicit `onDelete: retain` through DeleteVolume; a class
  that omits `onDelete`, which gets the controller default (`retain`) **at creation**;
- the recorded identities and the pin check;
- the setup-closure check;
- the Postgres clean restart;
- each account's quota and label;
- the first-upload `ls` for the admin and for an ordinary account;
the certificates, DNS, the >60 s public upload, mobile OAuth, the escape-hatch drill, and the
Takeout restore drill.
