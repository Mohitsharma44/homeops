# Claude Code Instructions - Homeops Repository

## What This Repo Is
GitOps repository for homelab infrastructure. Manages **Kubernetes** (Flux + ArgoCD), **Docker** containers (Komodo GitOps), and **Proxmox** nodes (Ansible) from a single repo with unified secret management (SOPS + age).

Docker/Komodo-specific instructions are in `docker/CLAUDE.md` (loaded automatically when working in `docker/`).

## Documentation

[Outline](https://docs.proxy.sharmamohit.com) is the human source of truth. Agents read and write guides through the `outline` MCP as `claude-agent`. Repo docs hold code-coupled notes such as manifest paths, pins and invariants.

## Architecture
```
Kubernetes: Git Push → Flux Reconciles → Infrastructure Ready → ArgoCD Deploys Apps
Docker:     Git Push → Komodo ResourceSync → pre_deploy (SOPS decrypt) → docker compose up
Proxmox:    ansible-playbook proxmox/site.yml → lae.proxmox role + custom tasks
```

Kubernetes deployment chain (`kubernetes/clusters/minipcs/`):
- `infrastructure.yaml` → `infra-controllers` and `infra-configs` Kustomizations
- `apps.yaml` → `apps` Kustomization (depends on `infra-configs`)

## Directory Map

```
kubernetes/
├── clusters/minipcs/      # K8s cluster entry point (Flux)
├── infrastructure/
│   ├── controllers/       # HelmReleases: cert-manager, metallb, envoy-gateway, rook-ceph
│   └── configs/           # Post-install configs (ceph-cluster, monitoring secrets)
└── apps/
    ├── base/argocd/       # ArgoCD itself (deployed via Flux)
    ├── argocd-apps/apps/  # ArgoCD Application manifests go HERE
    └── minipcs/           # Flux overlay (deploys argocd + root-app)
docker/                    # Docker infrastructure (Komodo GitOps) — see docker/CLAUDE.md
proxmox/                   # Proxmox node config (Ansible + lae.proxmox role)
├── site.yml               # Main playbook
├── inventory/hosts.yml    # pve03 standalone node (r720xd retired 2026-08-10)
├── group_vars/all/
│   ├── vars.yml           # Non-secret config
│   └── secrets.sops.yml   # SOPS-encrypted credentials
└── templates/             # Alloy, Sanoid, smartctl-exporter configs
```

## Key Files to Read First
1. `kubernetes/clusters/minipcs/flux-instance.yaml` - FluxInstance CRD
2. `kubernetes/clusters/minipcs/infrastructure.yaml` - Flux Kustomization structure
3. `kubernetes/infrastructure/controllers/kustomization.yaml` - What controllers are deployed
4. `.sops.yaml` - SOPS encryption configuration

## Secrets (SOPS + age)

K8s, Docker, and Proxmox all use the same SOPS + age key pair.

- Config: `.sops.yaml` at repo root
- Public key: `age1y6dnshya496nf3072zudw3vd33723v02g3tfvpt563zng0xd9ghqwzj5xk`
- Private key: `~/.sops/key.txt` (local), `/etc/sops/age/keys.txt` (Docker hosts), `sops-age` secret (K8s)
- K8s: `*secret.yaml` — Flux decrypts in-cluster
- Docker: `.sops.env`/`.sops.json` next to compose files — Periphery decrypts at deploy time
- Proxmox: `*.sops.yml` in `proxmox/group_vars/` — `community.sops` Ansible plugin decrypts at playbook runtime
- Never commit unencrypted secrets (pre-commit hooks block this)

```bash
sops -e -i path/to/secret         # encrypt
sops -d path/to/secret            # decrypt (view only)
```

## Network
```
IP Range: 192.168.11.0/24
MetalLB Pool: 192.168.11.88-98
Gateway IP: 192.168.11.91 (Envoy Gateway, eg-home; .90 retired with ingress-nginx)
DNS: 192.168.11.1, 9.9.9.9
Domain: sharmamohit.com (wildcard cert)
```

## K8s File Patterns

Each infrastructure component typically has: `ns.yaml`, `repo.yaml` (HelmRepository), `hr.yaml` (HelmRelease), `kustomization.yaml`.

### Adding a New K8s App (ArgoCD)
Create `kubernetes/apps/argocd-apps/apps/<name>.yaml` — ArgoCD auto-syncs via root-app.

### Adding a New Infrastructure Controller
Create `kubernetes/infrastructure/controllers/<name>/` with ns.yaml, repo.yaml, hr.yaml, kustomization.yaml. Add to `kubernetes/infrastructure/controllers/kustomization.yaml`.

## Gotchas

1. **Flux Kustomization vs kustomization.yaml**: Capital-K `Kustomization` is a Flux CRD. Lowercase is standard kustomize.
2. **App-of-Apps**: ArgoCD Application manifests in `kubernetes/apps/argocd-apps/apps/` — root-app watches this directory.
3. **Pre-commit auto-encryption**: Files matching `*secret.yaml` get auto-encrypted on commit.
4. **Rook-Ceph**: `useAllNodes: true` and `useAllDevices: true`.
5. **cert-manager**: Route53 DNS01 validation needs encrypted secret in `kubernetes/infrastructure/controllers/certmanager/secret.yaml`.
6. **Flux Operator**: Manages Flux controllers via `FluxInstance` CRD, and is itself a Flux HelmRelease (`kubernetes/clusters/minipcs/flux-operator.yaml`). Use exact pins only: a range like `2.x` jumps minors on an operator upgrade, and minor downgrades are rejected. Bump the operator `ref.tag` first, then the FluxInstance `version` one minor per commit. Never delete the operator HelmRelease unless it is suspended. See `docs/flux.md`, including open gap GAP-P5-1.
7. **GitHub App auth**: Source-controller uses a GitHub App (secret `flux-system`), not a PAT.
8. **kube-prometheus-stack CRDs**: CRDs are managed by a separate ArgoCD Application (`prometheus-operator-crds`, sync-wave -1). The main `kube-prometheus-stack` Application sets `crds.enabled: false`. **Upgrade workflow**: bump the CRD app FIRST to a version matching the operator in the target kps chart, then bump kps. Version invariant: CRD chart minor follows operator minor (28.0.x ↔ v0.90.x, 29.0.x ↔ v0.91.x). Skipping this order causes ArgoCD `ComparisonError` on Alertmanager/Prometheus CRs because the live CRD schema lacks fields the new chart renders. After bumping the CRD app's `targetRevision`, trigger `argocd.argoproj.io/refresh=hard` on it — soft refresh uses the cached chart and won't actually apply new CRDs. See `docs/monitoring.md` "CRD lifecycle".
9. **ArgoCD (v3.6.2, chart 10.18.2)**: exact chart pins for ArgoCD and every child app (no ranges). Resource tracking is pinned to `label` in the HR values. Before any ArgoCD upgrade: freeze auto-sync, go one minor (or one chart major) per hop, and check bundled-Helm render parity (Helm 4 drops null chart defaults). There is no working local-admin break-glass, so recover via git/Flux/kubectl. See `docs/argocd.md`.

## Commands

```bash
# Flux
flux get all
flux get kustomizations
flux get helmreleases -A
flux reconcile kustomization flux-system --with-source
flux logs --level=error

# SOPS
sops -e -i path/to/secret.yaml  # encrypt
sops -d path/to/secret.yaml     # decrypt (view only)
```

## Agent skills

### Issue tracker

Issues live as markdown files under `.scratch/` in this repo — deliberately not GitHub
Issues, because this repo is public and tickets discuss host addresses, storage layout
and backup gaps. `.scratch/` is gitignored. See `docs/agents/issue-tracker.md`.

### Triage labels

The five canonical roles, each label string equal to its name. See `docs/agents/triage-labels.md`.

### Domain docs

Single-context: `CONTEXT.md` + `docs/adr/` at the repo root. See `docs/agents/domain.md`.
