# Rook-Ceph Storage

Human guide: [Storage: Rook-Ceph + NFS CSI](https://docs.proxy.sharmamohit.com/doc/storage-rook-ceph-nfs-csi-wsCSyQOvYz) · [k8s: upgrade Rook and Ceph](https://docs.proxy.sharmamohit.com/doc/k8s-upgrade-rook-and-ceph-P4TfwXbCpU)

## Overview

Distributed storage via Rook-Ceph, providing block, filesystem, and object storage to the cluster. Deployed by Flux in the `rook-ceph` namespace.

## Deployment Structure

Rook-Ceph is split into four parts to avoid Helm lifecycle issues with immutable StorageClass fields:

| Part | Managed By | Location |
|------|-----------|----------|
| Rook operator (v1.21.2) | Flux HelmRelease | `kubernetes/infrastructure/controllers/rook-ceph/` |
| CSI drivers (chart 1.1.0) | Flux HelmRelease (`ceph-csi-drivers`) | `kubernetes/infrastructure/controllers/rook-ceph/csi-drivers-hr.yaml` |
| CephCluster (chart v1.21.2) | Flux HelmRelease (`rook-ceph-cluster`) | `kubernetes/infrastructure/configs/ceph-cluster.yaml` |
| Storage resources | Flux Kustomization (standalone YAML) | `kubernetes/infrastructure/configs/ceph/` |

**Why standalone manifests?** StorageClass parameters (like `region`) are immutable in Kubernetes. When the Helm chart renders a StorageClass with different parameters during an upgrade, `helm upgrade` fails. By managing CephBlockPool, CephFilesystem, CephObjectStore, and their StorageClasses as standalone manifests outside Helm, Flux applies them independently and avoids this problem.

## Storage Resources

```
kubernetes/infrastructure/configs/ceph/
├── ceph-blockpool.yaml        # CephBlockPool + ceph-block StorageClass (default)
├── ceph-filesystem.yaml       # CephFilesystem + SubVolumeGroup + ceph-filesystem StorageClass
├── ceph-objectstore.yaml      # CephObjectStore (erasure-coded) + ceph-bucket StorageClass
├── ceph-objectstore-user.yaml # CephObjectStoreUser for S3 API access
└── kustomization.yaml
```

### StorageClasses

| StorageClass | Type | Provisioner | Replication | Default |
|-------------|------|-------------|-------------|---------|
| `ceph-block` | RBD (block) | `rook-ceph.rbd.csi.ceph.com` | 3x replicated | Yes |
| `ceph-filesystem` | CephFS (shared) | `rook-ceph.cephfs.csi.ceph.com` | 3x replicated | No |
| `ceph-bucket` | RGW (S3 object) | `rook-ceph.ceph.rook.io/bucket` | Erasure coded (2+1) | No |

All StorageClasses have `allowVolumeExpansion: true` and `reclaimPolicy: Delete`.

### Object Store

The CephObjectStore uses erasure coding (2 data + 1 coding chunk) for the data pool and 3x replication for metadata — more storage-efficient than full replication for bulk object data.

- **RGW gateway**: 1 instance, port 80
- **S3 user**: `s3user` with full bucket access + read-only metadata/usage
- **Region**: `ca-west-1`

## Cluster Configuration

- **Nodes**: All nodes (`useAllNodes: true`, `useAllDevices: true`)
- **Toolbox**: Enabled (deploy/rook-ceph-tools)
- **Monitoring**: Enabled (ServiceMonitors + PrometheusRules)
- **Dashboard**: `rook-ceph.sharmamohit.com` (HTTPS passthrough)

## Common Operations

```bash
# Access toolbox
kubectl -n rook-ceph exec -it deploy/rook-ceph-tools -- bash

# Cluster health
ceph status
ceph osd status
ceph df

# Pool details
ceph osd pool ls detail
rados df

# Check RGW users
radosgw-admin user list
radosgw-admin user info --uid=s3user
```

## Consumers

| Consumer | StorageClass | Size |
|----------|-------------|------|
| Prometheus | ceph-block | 20Gi |
| Alertmanager | ceph-block | 1Gi |
| Grafana | ceph-block | 2Gi |
| Thanos Store Gateway | ceph-block | 10Gi |
| Thanos Compactor | ceph-block | 10Gi |
| Loki WAL | ceph-block | 10Gi |
| Tempo WAL | ceph-block | 10Gi |

## Current version and CephX security state (2026-11-23)

CVE-2025-30156 daemon-key remediation completed on Rook v1.19.12 / Ceph
19.2.6 during P4. P6 subsequently upgraded Ceph to **19.2.7**. P8 upgraded Rook and the cluster
chart to **v1.20.10**, adopted **ceph-csi-drivers 1.0.4** alongside the bundled
CSI operator **1.0.4**, and brought the CSI plugins to **v3.17.1**. Ceph remains
19.2.7 with daemon key generation 2. P9 subsequently upgraded Rook and the
cluster chart to **v1.21.2**, CSI operator/drivers to **1.1.0** and plugins to
**v3.18.1**, retaining that Ceph image and security state. `cephImage` is explicitly pinned to
`quay.io/ceph/ceph:v19.2.7`; all 18 running daemon/toolbox pods (32 containers)
use digest `sha256:3fc0a79f1c671f0e75be24ba77a4ab32227e5ea080e16dfc0840a1dc6c30bf7e`.
The linux/amd64 platform manifest is
`sha256:b7363bbc7e9e905dcc91a0c542a81916e95a96724018b8d85a374d21714bb1f9`.
`ceph versions` confirms all 11 mon/mgr/osd/mds/rgw daemons at 19.2.7.

The P6 patch roll kept at most one OSD down and monitor quorum at two or more.
The three nonclean-PG intervals recovered to 201 active+clean in 22.03, 24.04
and 20.03 seconds. The independent filesystem reconciler briefly raised
`MDS_ALL_DOWN` during its roll (about eight seconds), then restored active and
standby-replay MDS automatically. Child reconcilers can roll alongside the core
upgrade, so the daemon ordering is not globally serial. Final CephCluster,
CephFilesystem and CephObjectStore phases are Ready, Ceph is HEALTH_OK, and all
nine existing claims remain Bound. Ceph image downgrades are unsupported.

The CephCluster uses `security.cephx.daemon.keyRotationPolicy: KeyGeneration`
and `keyGeneration: 2`. Admin, monitor, manager, OSD, crash collector and exporter
status all report generation 2, as do the filesystem MDS and object-store RGW
child resources. Core daemon auth keys are AES256K. Ceph reports `HEALTH_OK`,
all 201 PGs are active+clean, all 3 OSDs are up/in and all 3 monitors are in quorum.
The toolbox needed one restart after the admin key changed; its old keyring had
not refreshed within the allowed three-minute window.

CSI rotation remains disabled. The four existing CSI identities retain their
original AES keys, compatible with kernel `6.18.63-talos`; AES256K CSI keys require
kernel >=7.0. RBD mirror peer keys were also left unchanged. The cluster's existing
preferred/service-ticket ciphers remain AES256K and its allowed cipher set remains
`[aes, aes256k]`; this operation did not change the allowed cipher policy.

**CSI live pin repaired in P8:** Git, the render and installed release contained
`security.cephx.csi.keyType: aes`, while the live field was absent. The actual
1.20.10 upgrade added the new `keyRotationPolicy: Disabled` but still omitted
live `keyType`. Helm's client-side two-way old→new merge explains this persistence:
an unchanged rendered field is absent from the update patch. The current CRD
accepts both fields, and current Rook managed-field writes were status-only.
The **original historical deletion remains UNRESOLVED and unattributed**.

After the successful chart action, an authorized narrow JSON Patch tested the
CephCluster UID and resourceVersion, then aligned the live fields to Git:
`keyType: aes` and `keyRotationPolicy: Disabled`. Read-back, successful current-
generation reconciliation, unchanged four AES key fingerprints and CSI generation,
and observations spanning at least five minutes confirmed persistence. A future
Helm upgrade will not necessarily restore drifted unchanged fields; the P8 gate
therefore checks the live pin explicitly. Do not enable rotation to diagnose drift.

The following three health warnings are intentionally muted with
`healthCheck.muteHealthWarning.<code>.policy: mute`: `AUTH_INSECURE_CLIENT_KEY_TYPE`,
`AUTH_INSECURE_KEYS_ALLOWED` and `AUTH_INSECURE_KEYS_CREATABLE`. Each has a kernel
>=7.0 revisit comment in the HelmRelease. These are sticky mutes; removing a config
entry does not unmute it. After all clients can migrate, set `policy: unmute`
explicitly. Neither `AUTH_INSECURE_SERVICE_KEY_TYPE` nor
`AUTH_INSECURE_ROTATING_SERVICE_KEY_TYPE` remains raised; the rotating service
cipher was already AES256K before this operation.

`auth_allow_insecure_global_id_reclaim` was already `false` and remains unchanged.
`auth_expose_insecure_global_id_reclaim` remains `true`; all three monitors reported
zero `reclaim_insecure` sessions. No global-ID config write was needed.

Verification provisioned a fresh 1Gi claim on **both** `ceph-block` and
`ceph-filesystem`: write/read and a second read passed on `talos01`, then persistent
reads passed after remounting both claims on `talos02`. The `c2-p4-test` namespace,
its two pods, two claims and their normally reclaimed PVs were removed. Existing
workloads remained healthy. CephFS testing is mandatory for future changes because
the nine pre-existing claims were all RBD and did not cover kernel CephFS mounts.

During the single-OSD rolling restarts, transient undersized/degraded/peering and
`stale+active+clean` states recovered to all PGs clean within the five-minute gate.
Do not mistake a transient `stale` flag for an inactive/incomplete PG or automatically
re-rotate keys for a CSI mount error. Overriding `daemon.keyType: aes` also downgrades
`auth_preferred_cipher` and `auth_service_cipher`, raising
`AUTH_INSECURE_SERVICE_TICKETS` below the pre-rotation security baseline; that is a
temporary daemon-auth recovery only, requiring a later return to AES256K.

Reference: [Rook v1.19.12 CephX key rotation](https://github.com/rook/rook/blob/v1.19.12/Documentation/Storage-Configuration/Advanced/cephx-key-rotation.md).

## Rook 1.20 CSI chart handoff (P8)

The Flux dependency order is `rook-ceph` → `ceph-csi-drivers` →
`rook-ceph-cluster`. Exact-version readiness expressions require the dependency's
current generation and installed chart version. The driver source is
`https://ceph.github.io/ceph-csi-operator`; its chart pin matches Rook's bundled
CSI operator. The separate driver chart supplies per-driver SAs/RBAC and adopts
the existing Driver/OperatorConfig objects. A plain operator chart bump can delete
legacy accounts and cause FailedCreate even while existing mounts keep working.

P8 first recorded `helm.sh/resource-policy: keep` on all 36 legacy CSI SAs/RBAC,
then upgraded with the temporary `ceph-csi-` fallback prefix, installed the driver
chart, and removed that prefix after plugins used the new normalized accounts.
All 23 driver-chart resources have recorded/live keep annotations. These retained
objects and the driver HelmRelease must remain present; uninstall or deleting a
Driver can garbage-collect its plugin workloads. The six original CSI CR UIDs,
both CSIDriver UIDs/specs and nine original PVC/PV identities survived. Both
controller Deployments are 2/2 and both node DaemonSets cover all three nodes.

The planned CSI Recreate transition had a sampled readiness pause of about 18.7s.
CephFS attacher leadership was first observed 186.6s after Pod Ready; the Lease's
acquireTime was 180.220s after Ready, exceeding the procedure's 180s threshold.
The orchestrator accepted this recorded deviation: all leases recovered, existing
consumers stayed healthy, and no CephFS PV existed during the roll. Future waits
must allow for the 137s leader lease and retry timing; readiness alone does not
prove immediate attach/provision availability. No FailedCreate occurred.

Fresh 1Gi RBD and CephFS claims passed writes, independent reads and persistent
remount reads on talos01→talos02→talos03→talos01 (18 exact success markers).
Only the test namespace/claims/pods were deleted; backing PVs reclaimed normally.
All nine original claims and their consumers remained healthy.

Keep `csi.createCsiOperatorResources: true` explicit and validate its rendered
ConfigMap value plus the current operator's true-setting log. In chart 1.21.2,
omitting the value renders null and can delete the existing CephConnection and
ClientProfile. `deleteUnusedCrushRules: false` preserves this phase's CRUSH scope.
P9 preserves msgr1 compatibility with `requireMsgr2: false` while these kernel
mounts remain in use; protocol enablement is deferred.

## Rook 1.21 compatibility and verification (P9)

The separately authorized 1.21.2 hop retained all original CSI/CSIDriver and nine
PVC/PV identities. Both CSIDrivers now have `podInfoOnMount: true`, a mutable
update with their UIDs preserved; attachRequired, fsGroupPolicy and seLinuxMount
remain unchanged. The Rook CSI image-set ConfigMap intentionally has empty image
strings; CSI operator 1.1.0 defaults produce the verified plugin 3.18.1 images.
Flux records the new operator history as `1.21.2` without a `v`; the driver
readyExpr matches that exact observed format while retaining generation, Ready
and suspension checks.

`network.connections.requireMsgr2: false` remains explicit in Git and live.
Both the old and new installed chart manifests already rendered false, so Helm's
two-way merge left the previously absent live field unchanged. An authorized
single-field JSON Patch, guarded by UID/resourceVersion and preceded by a server
dry-run, restored the false pin. Read-back, successful current-generation reconcile
and observations at least five minutes apart confirm persistence. All osd/mgr/mds
`ms_bind_msgr1` settings remain true, no daemon has a disabling argument, and all
three monitors retain v2 endpoints. Insecure global-ID reclaim stays false.
This preserves existing msgr1 kernel maps; no new-map msgr2 negotiation is claimed.
The canary reported kernel filesystem type `ceph` with no explicit `ms_mode` mount
field, and the scalar RBD default-map-options read was empty. Neither observation
is treated as negotiated-protocol proof.

P9's sampled CSI readiness pause was 28.2s; the slowest of eight sidecar leases
acquired leadership 162.8s after Ready, within 180s. No FailedCreate events or
HEALTH_ERR samples were observed; sampled quorum stayed at 3 and no more than one OSD was down. Sampled nonclean-PG
intervals recovered in 42.7s and 23.2s. All 201 PGs are active+clean at the final gate.
Fresh 1Gi RBD and CephFS claims passed all 18 cross-node write/read/remount markers
and independent reads on 01→02→03→01, then normal cleanup/reclaim completed.
The four original AES keys/fingerprints and CSI generation remain unchanged;
daemon/child generation remains 2 and Ceph remains 19.2.7.

**P10+ entry gate:** compare every explicitly Git-pinned CephCluster field against
a fresh live object, including mapped image/monitoring fields. Save each path,
expected/actual typed value, Git revision/file digest and CephCluster UID/resourceVersion.
An absent false/zero/empty pin is a mismatch; desired Git values, release Ready and
a successful Helm upgrade do not prove live equality. The current 12 pinned leaves
all match; 14 missing/unsafe-value negative tests reject. Re-inventory new pins for
later phases and obtain a reviewed disposition for any mismatch before mutation.
