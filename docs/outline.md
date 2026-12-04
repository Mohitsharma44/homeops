# Outline

Human guide: [How our docs hub (Outline) is set up](https://docs.proxy.sharmamohit.com/doc/how-our-docs-hub-outline-is-set-up-fDV03FXH3y) · [Restore: Outline from docs-export](https://docs.proxy.sharmamohit.com/doc/restore-outline-from-docs-export-3O9xgL6Q3G)

The household and homelab knowledge base at `https://docs.proxy.sharmamohit.com`. Outline
v1.13.0 runs in the minipcs cluster. Identity comes from PocketID (OIDC only, no SMTP, no local
passwords), and the public path uses the Pangolin tunnel.

## Collection access

These are workspace collection shares managed in Outline. Set **All members** to **No access** on every collection. The workspace owner manages all four, and the Editor account `claude-agent` has an explicit **Can edit** grant on each.

| Collection | `family` group |
|---|---|
| Infrastructure | Can view |
| Household | Can edit |
| Hobbies | Can view |
| Personal | No access (owner and agent only) |

The [family isolation test](outline-human-runbook.md#7-family-isolation-test) uses a regular Editor in `family` and checks both positive grants and denials.

The [original bootstrap procedure](https://github.com/Mohitsharma44/homeops/blob/ea2b3936acca02bae18e8b4c79ca27cdcc5d1a34/docs/outline-human-runbook.md) records PocketID client setup (§1), first sign-in (§3), backup provisioning (§8) and Pangolin health-check settings (§9).

## Where things are

| What | Where |
|---|---|
| Namespace (never pruned), credentials Secret | `kubernetes/infrastructure/configs/outline-{ns,secret}.yaml` (Flux `infra-configs`) |
| Postgres PVC (10Gi), attachments PVC (10Gi) | `kubernetes/infrastructure/outline-storage/` (Flux `infra-outline-storage`) |
| StorageClass `ceph-block-retain` | `kubernetes/infrastructure/immich-storage/` (Flux `infra-immich-storage`) |
| Postgres 17, Valkey | `kubernetes/apps/outline-db/` (ArgoCD `outline-db`, sync-wave −1) |
| Outline | `kubernetes/apps/outline/` (ArgoCD `outline`) |
| Listener, certificate, route | `kubernetes/infrastructure/gateway/` (`https-docs`, `eg-docs-tls`, `docs-route.yaml`; Flux `infra-gateway`) |

`outline-secret` has eight keys: `secret-key`, `utils-secret`, `postgres-password`,
`database-url`, `redis-password`, `redis-url`, `oidc-client-id`, `oidc-client-secret`.

### Request paths

```
LAN     browser → UniFi static DNS → eg-home → listener https-docs (eg-docs-tls)
        → HTTPRoute outline → outline:3000
```

```
Public  browser → VPS (*.proxy wildcard DNS) → Pangolin resource `docs` (SSO on: PocketID sign-in)
        → newt (site homelab-k8s) → envoy-home:443, SNI docs.proxy.sharmamohit.com → same route
```

The Pangolin resource exists since 2026-12-03. Anonymous requests get a 302 to Pangolin's sign-in
(browser GETs) or a 401 (API POSTs, WebSocket upgrades), and never reach Envoy. From outside, Claude's
MCP connection is blocked by that sign-in: use the LAN or the VPN. The healthcheck needs its own TLS
Server Name (`docs.proxy.sharmamohit.com`) for the HTTPS `/_health` probe. The HTTPRoute is the only way in from outside the cluster.

The editor uses two WebSocket paths, `/realtime` and `/collaboration`. The
`outline-streaming` policy keeps quiet ones open for 1 h.

## Traps

1. **The first account to sign in becomes the workspace admin.** An empty database re-arms this:
   a Postgres claim that was re-created without `spec.volumeName` gets a new, empty volume.
   Never expose Outline publicly while its database might be empty.
2. **A starting Outline needs PocketID.** It fetches the OIDC discovery document at start
   (`OIDC_ISSUER_URL`). While PocketID is down, a running Outline keeps working, but a restarted
   one never answers: the pod is Running and not Ready, and the log repeats
   `Failed to discover OIDC configuration`. Tested locally: no answer for 90 s, then healthy 3 s
   after the issuer came back, without a container restart. In the cluster an outage longer than the
   10 min startup probe restarts the container, so recovery can also wait for the restart back-off
   (up to 5 min). Accepted: explicit `OIDC_*_URI` values would avoid it but turn PKCE off.
3. **Migrations run at start, so a rollback is not always a rollback.** The startup probe allows
   10 minutes. See Upgrades.
4. **`strategy: Recreate` on every Deployment here.** The volumes are RWO, and without
   `REDIS_COLLABORATION_URL` the collaboration service must be a single instance.
5. **Valkey requires a password.** Flannel enforces no NetworkPolicy, so any pod could otherwise
   reach the job queues. The password is in `redis-password` and again inside `redis-url`.
   `valkey-cli ping` exits 0 on `NOAUTH`, so the probes look for `PONG`.
6. **The Postgres password is set by initdb, once.** Changing it in the Secret later breaks the
   connection instead of changing the password.
7. **`secret-key` decrypts database columns.** A database backup without the same `secret-key` is
   not fully usable.
8. **Envoy must close idle upstream sockets before Node does.** Node 26's keep-alive timeout is
   5 s and Outline does not change it. `connectionIdleTimeout: 2s` on `outline-streaming` is the
   fix for the 503 UC seen with Immich (`docs/immich.md`, trap 10).
9. **Attachments are limited to 100 MB** (`FILE_STORAGE_UPLOAD_MAX_SIZE`) on a 10Gi volume. Keep at least one full export free on it: Outline builds each export there.

## Retained volumes

Both PVs are `Retain`, and both PVCs carry Flux `prune: disabled`. A deleted claim (including one
deleted with the namespace) leaves its PV `Released` with the data intact.

`spec.volumeName` is pinned in both PVC manifests (bound 2026-12-01):

| PVC | PV | volumeHandle | RBD image (pool) |
|---|---|---|---|
| `outline-data` | `pvc-198356bf-9486-4108-b3bd-33c1483c64d2` | `0001-0009-rook-ceph-0000000000000001-29a6745d-2f18-485a-ad61-08b37cef0964` | `csi-vol-29a6745d-2f18-485a-ad61-08b37cef0964` (`ceph-blockpool`) |
| `outline-postgres` | `pvc-1a3eb8ff-d02c-4e8f-b5b1-b9f45471ae45` | `0001-0009-rook-ceph-0000000000000001-def9bc9e-c270-44f3-8998-e83c5839c020` | `csi-vol-def9bc9e-c270-44f3-8998-e83c5839c020` (`ceph-blockpool`) |

To rebind a `Released` PV, freeze the two Applications (remove `automated`), suspend
`infra-outline-storage`, and scale the Deployments to 0. Then follow the recovery steps in
`docs/immich.md` "Retained volumes". Start Outline only once Postgres logs
`Skipping initialization`.

## Upgrades

- Every image is pinned by tag **and** digest.
- **Outline:** read every release in the crossed range, take a database backup, then bump the tag
  and digest in `kubernetes/apps/outline/deployment.yaml`. Check that PocketID is up first (trap 2).
- **Postgres:** minors are an image bump. A major version is a dump and restore.
- **Valkey:** holds no durable data. Restarting it drops queued jobs, so do not do it during an
  export or an import.

## Export and backup

| Job (UTC) | Writes to `s3://docs-export/` | Fails when |
|---|---|---|
| `outline-backup` 03:00 | `db/YYYY-MM-DD.sql.gz`, `files/YYYY-MM-DD.tar.gz` | pg_dump or tar errors, dump under 1 KB |
| `outline-export` 03:30 | `export/YYYY-MM-DD.zip` | API error, export error or 30 min timeout, size mismatch, unreadable zip, no page under a required collection |

- An init container makes and checks the files. The upload container starts only if it succeeded, so a failed check uploads nothing. The database and the files are two uploads: if the second one fails, that date has only the first. Restore from the newest date that has both. Objects older than 30 days are pruned only after a successful upload.
- Alerts `OutlineExportStale` and `OutlineBackupStale` fire at 36 h. A job that never succeeded is aged from its creation.
- The export uses an API key named `outline-export` on the **owner's** account, limited to four export endpoints. Suspending or demoting the owner stops it.
- Scripts are in `kubernetes/apps/outline/export-script-configmap.yaml`.

- The database is dumped first, the files second. An attachment deleted between the two is referenced by the dump but missing from the archive; nothing else is.
- Nothing compares a backup with yesterday's. An Outline that lost its pages would still back up "successfully", and the last good copy is pruned after 30 days.
- Deleting a CronJob also silences its alert (`KeepLast`).

### What the Markdown export contains (v1.13.0 source)

- **Included:** every shared or private collection, even ones the key's owner is not a member of, with attachments. Layout is `<Collection>/<Doc>.md` and `<Collection>/<Doc>/<Child>.md`.
- The workspace collection named **Personal** is a private shared collection and falls within the export scope. Outline excludes per-user personal collections, archived collections and drafts. The December 2 drill predates Personal and Hobbies.
- `REQUIRED_COLLECTIONS` in `export-cronjob.yaml` (`Infrastructure,Household`) must each have at least one non-empty page. Renaming one in Outline fails the export until the value is changed.

### Traps

- Outline's signed download URL uses the public hostname. The script keeps only its path and downloads from the Service.
- `FORCE_HTTPS=true` redirects plain HTTP, so in-cluster calls must send `X-Forwarded-Proto: https`.
- Outline keeps each finished export on `outline-data` for 15 days. The job deletes it after downloading, which needs the `fileOperations.delete` scope. Without that scope it only logs a warning, and 15 exports sit on the 10Gi volume.
- `collections.export_all` allows 5 calls an hour. A job with two retries uses 3.
- The backup pod must run on Outline's node (RWO volume), so it stays Pending if Outline is down. `activeDeadlineSeconds` on the Job ends it after an hour. It must not move to the pod spec: there it never counts for a Pending pod, and `concurrencyPolicy: Forbid` would then block every later run.

## Laptop copy

`~/bin/outline-export-pull.sh` plus `~/Library/LaunchAgents/com.homeops.outline-export-pull.plist`, daily at 08:00 and at login. Newest 14 exports in `~/outline-export/` (not `~/Documents`, which iCloud syncs), `current` points to the newest. Each folder also keeps `_export.zip`. A date already pulled is not pulled again: delete its folder first. Install with `install -m 700`. Log in `~/Library/Logs/outline-export-pull.log`.

## Restore

**Drill passed 2026-12-02** from that day's `db/` and `files/` objects, in a scratch namespace with one
pod (Postgres, Valkey and Outline on `127.0.0.1`, emptyDir volumes, no PVC). Restore plus start took
under 20 s on a near-empty workspace. Checked: every page and both collections listed, search, all
attachments downloaded at the size the database says, an encrypted column decrypts with `secret-key`.
Not covered: a PocketID sign-in (the drill ran without the OIDC settings) and live editing.

What a restore needs: `db/` and `files/` **of the same date**, and `secret-key` from `outline-secret`
(in git, readable with the age key).

1. Start Postgres with an empty database `outline`. Outline must **not** run yet: it would migrate the
   empty database, and the first sign-in would become admin (trap 1).
2. `gunzip -c <date>.sql.gz | psql -v ON_ERROR_STOP=1 -U outline -d outline`
3. Unpack the files into Outline's data volume as uid 1001. `tar` ends with exit code 2 because it may
   not change the mode of `.` itself; the two lines about `.` are harmless, any other error is not.
4. Start Outline and wait for `/_health`. Compare the page count with what you expect before anyone
   signs in.

For a drill, set `DATABASE_URL` and `REDIS_URL` yourself and copy only `secret-key` and
`utils-secret`: the URLs in `outline-secret` point at the live services.
