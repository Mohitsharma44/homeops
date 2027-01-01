# Native subscription clients

Native Claude Code and Codex subscription clients use the LAN policy or the scoped [spare HTTPS policy](#spare-https-policy). Each client owns its vendor sign-in and refreshes its session. On every native API request it sends its current vendor bearer token and the `plans` virtual key to the trusted gateway over HTTPS. The gateway sees both credentials. Keep them out of source control, shell history and logs.

A temporary client sign-in cannot be handed off to Bifrost. A gateway-only consumer such as OpenClaw cannot use `plans` alone. The manifest declares `key_ids: []` for both `plans` grants. Omit the top-level `version` or set it to the JSON integer `2` so these grants allow zero stored keys. Bifrost's version 1 compatibility mode expands each empty grant to allow all provider keys. Native clients supply their own bearer token. The provider records declare disabled, valueless key entries to satisfy the schema. The separate OpenRouter virtual key is declared inactive.

## Rollout

1. **Before merge**, disconnect all inference clients using the existing `plans` key. Argo auto-syncs `main`. As soon as the new pod serves traffic, that same key captures content, including replayed history, without a client change. Hold the merge until the owner accepts the readers and scrape transport described below, storage encryption, backup coverage and copy lifetimes. Verify a config-only restore and record the current budget window and spend.
2. **After sync, keep clients disconnected.** Expect a brief single-pod restart. Check mounts, writer access, probes and removal of the test provider Deployment and Service. Compare runtime and stored settings for both SQLite connections, seven-day retention, global suppression, disabled per-request overrides and provider raw switches. Check both governance views for the sole active `plans` exception and inactive OpenRouter key. Confirm budget continuity and inspect effective plugins, exporters and webhooks for unexpected destinations.
3. Check dashboard sign-in, authenticated scrapes and all three log lists (anonymous and virtual-key requests must fail). Verify inference denies missing credentials. Check storage headroom and the stop threshold below. Reconnect native clients from an approved network only after these checks pass.
4. Verify plan eligibility, extra-usage settings, disabled paid fallback and client privacy controls before a real request. Compare a single non-sensitive turn against the plan's usage view. Stop on a billing prompt, unknown billing, limit, failed sign-in or outage.

## Client settings

Use a separate profile per client. Supply the virtual key only to the process that needs it. Never copy the native login into Bifrost.

- [Claude Code](https://github.com/maximhq/bifrost/blob/285b7e10fb13180c93c8d07d4aeba777c302dcbb/docs/cli-agents/claude-code.mdx#use-a-claude-subscription-through-bifrost) uses its own login, `ANTHROPIC_BASE_URL` ending in `/anthropic`, and `ANTHROPIC_CUSTOM_HEADERS` containing `x-bf-vk` with the plans key. Keep API key, auth-token and API helper overrides unset. Confirm the [applicable usage rules](https://code.claude.com/docs/en/legal-and-compliance) before using a third-party client.
- [Codex](https://github.com/maximhq/bifrost/blob/285b7e10fb13180c93c8d07d4aeba777c302dcbb/docs/cli-agents/codex-cli.mdx#sign-in-with-chatgpt-through-bifrost) uses ChatGPT sign-in with a custom provider. Set its base URL to the gateway origin plus `/chatgpt_passthrough/backend-api/codex`. Set `requires_openai_auth = true`, `wire_api = "responses"`, `supports_websockets = false` and `env_http_headers = { "x-bf-vk" = "BIFROST_VIRTUAL_KEY" }`. This proxy allows only HTTP for inference.

OpenRouter needs its own provider-side limit, restricted key, privacy checks, a separate active virtual key and an explicit route in a later change. The existing monthly gateway budget alone cannot guarantee a hard spending ceiling.

## Native ingress

| Method | Path | Optional query |
| --- | --- | --- |
| POST | `/anthropic/v1/messages`, `/anthropic/v1/messages/count_tokens` | `beta=true` |
| GET | `/chatgpt_passthrough/backend-api/codex/models` | `client_version=0.160.0` or another three-part numeric version with 1–4 digits per part |
| POST | `/chatgpt_passthrough/backend-api/codex/responses`, `/chatgpt_passthrough/backend-api/codex/responses/compact` | None |

nginx matches the complete, case-sensitive request target. Extra, repeated or encoded arguments receive 403. Native requests must be synchronous. A nonempty `x-bf-async` (including `false`), `x-bf-async-id`, `x-bf-async-job-result-ttl` or `x-bf-async-webhook` receives 403 before Bifrost. Direct `/v1/async/` routes also receive 403.

The native allowlist forwards the vendor bearer, `x-bf-vk`, the request body, content negotiation and encoding, and User-Agent. The Claude location adds version, beta, CLI and Stainless fields, including agent and parent agent IDs for attribution. The Codex location adds account, version, originator, dashed session and thread IDs, turn and feature headers, both response field exclusion headers, and the managed residency header. Bifrost relays the residency value to the provider. A nonempty `X-OpenAI-Fedramp` returns 403 on Codex routes because the upstream is fixed to commercial ChatGPT. The exact names are in `native-headers.conf` and the two native locations in `nginx.conf`. Unlisted headers are dropped, including storage overrides, `x-bf-lh-*`, `x-bf-dim-*`, cookies and forwarding aliases. A nonempty `x-api-key` or `Upgrade` rejects the native request. Qualify new client headers and version formats before expanding the lists. Dashboard APIs and the ticketed WebSocket retain their existing headers and query handling.

### Spare HTTPS policy

The section policy on `bifrost-models/native-spare` repeats the unconditional `192.168.10.0/24` LAN grant. Its two spare grants require source `192.168.30.68/32` and the `bifrost.sharmamohit.com` TLS server name on the matching HTTPS host. The anonymous grant admits all five query-free, credential-free receipts to nginx's missing-credentials 403. The signed grant additionally requires Envoy's effective HTTP authority (`request.host`) to equal `bifrost.sharmamohit.com` or `bifrost.sharmamohit.com:443` and admits only the requests below. [Route and policy](../../infrastructure/gateway/bifrost-route.yaml) · [Envoy request attributes](https://www.envoyproxy.io/docs/envoy/v1.39.6/intro/arch_overview/advanced/attributes)

| Signed operation | Complete query |
| --- | --- |
| POST `/anthropic/v1/messages` or `/anthropic/v1/messages/count_tokens` | Absent or exactly `beta=true` |
| GET `/chatgpt_passthrough/backend-api/codex/models` | Required `client_version=x.y.z`, with 1–4 ASCII digits per component |
| POST `/chatgpt_passthrough/backend-api/codex/responses` | Absent |

Envoy requires both a nonempty `sk-bf-` key suffix in `x-bf-vk` and the route's subscription bearer shape in `Authorization`. Only Codex accepts an optional, nonempty `ChatGPT-Account-ID`. Cookies, proxy authorization, API-key aliases, key overrides and effective upgrades remain excluded. Envoy evaluates the target and headers after HTTP processing, which can strip a lone HTTP/1.1 `Upgrade` field. Signed compact, partial credentials, wrong verbs and other queries receive edge denials. The dashboard and admin routes retain their LAN policy.

**Before merging the signed grant**, confirm that effective and stored settings both require inference authentication and disable direct keys. Only `plans` may be active, limited to Anthropic/OpenAI with zero stored-key grants. Verify the absence of usable stored provider credentials and fallback routing, and confirm OpenRouter is inactive. nginx checks header shape and the received target. Bifrost checks virtual-key access. The provider validates the bearer. A JWT-shaped value with a different issuer can enter stored-key selection. The /32 identifies a host, so owner supervision, synthetic input, credential isolation, direct-egress restrictions and plan-only billing require separate checks.

**Before sending any rollout probe or signed request**, verify the route and section policy report acceptance at their intended generations. For every Envoy replica serving this HTTPS route, verify its active xDS route configuration version contains the four-pair signed allow on `bifrost-models/native-spare`. Confirm each replica acknowledged the corresponding update and has no outstanding NACK or rejected configuration for it. Hold traffic if any replica is stale or its active policy cannot be verified. Both revisions produce the same anonymous denials.

Once all serving replicas pass, repeat the five anonymous nginx denials, the spare dashboard/admin/wrong-verb edge denials and the LAN control. Hold signed use for owner approval. For Codex, approve catalog discovery first and require a separate owner decision after that result before sending Responses. Both paths are admitted once the new policy is active. Stop on ambiguous attribution or billing. To roll back spare signed access, remove only the signed allow rule, reconcile and verify signed requests receive edge denials while the anonymous receipts and LAN control still pass.

## Dashboard logging

Bifrost's authenticated dashboard uses the built-in logger and SQLite for
`/api/logs`, `/api/mcp-logs` and `/api/relay-logs`. MCP and relay lists can be
empty. New requests populate the store. It cannot backfill earlier traffic.

### Dashboard content and access

Only the native `plans` virtual key opts into content capture. The pinned offline fixture showed these SQLite records with provider raw storage off and both raw columns empty.

| Native request | Content observed |
| --- | --- |
| Claude messages and token counts | Typed input history included instructions, prompts and tool results. Messages also retained tool definitions and typed output. Counting tokens recorded input again. |
| Codex responses | The passthrough request body and accumulated SSE response body included input and output, down to text deltas and the completion event. Typed fields also held history and output. |
| Codex compaction and model discovery | Compaction retained the request and response bodies. Discovery retained the model-list response. |

A row can expose an entire submitted turn, including earlier turns or tool output replayed by the client. Local-only activity never reaches the gateway. Referenced history, opaque compaction, partial streams and dropped writes can leave gaps in a session transcript. With content disabled, successful fixture rows omitted the tested content, but a provider error message persisted in both `error_details` and `content_summary`. Identifiers, usage and tool names can also remain. Client IP capture, selected header logging and object-store content retention are disabled. The ingress allowlist filters header names. Admitted values (including the Codex account header sent upstream), bodies and errors can carry sensitive text.

The LAN gateway and in-cluster Service expose the dashboard. Admins can read lists, detail and the live feed, and delete logs. Both Prometheus scrapes send the same reusable dashboard Basic login over HTTP. They fetch metrics, and the budget exporter forwards the login to the loopback budgets API. Anyone who recovers it from the scrape transport, Secret or Prometheus configuration can read conversations. Also account for principals who can exec into the writer or mount the claim, privileged node and storage operators, and readers of backups or exports.

### Retention and backups

The sole Bifrost writer mounts `bifrost-data` at `/app/data` for config and
spending, and a separate 5 GiB RWO claim, `bifrost-logs`, at `/app/logs` for
`logs.db` and its WAL/SHM. The live WAL held content in the fixture. The application encryption key does
not encrypt conversation columns, and the storage class does not establish
media encryption. GitOps declares no scheduled backup of either claim. Select
only `bifrost-data` for a SQLite online backup or quiesced consistent copy.
Check storage, host and external snapshots and exports for separate readers
and expiry. Verify restore integrity and spend continuity.

`client.log_retention_days=7` makes rows older than seven days eligible for
deletion. The fixture’s startup sweep removed an aged row and kept all five
fresh rows. Bifrost sweeps at startup, then about 24 hours plus 15–30 minutes
after each pass. Rows can survive past eight days and longer during downtime
or backlog. Deleting a row leaves other copies in repeated turns, SQLite free
pages, WAL or snapshots. Size the claim for at least nine days of measured growth plus WAL
headroom, and set a free-space stop threshold. Monitor oldest row age,
`/api/logs/dropped` and peak SSE memory against the 1 GiB container limit. A full log volume can interrupt logging or startup even
though config has its own space.

### Process output

Bifrost runs at `LOG_LEVEL=error`. The pinned release includes query strings in HTTP completion records and upstream error text in some Claude retry warnings. ERROR suppresses successful completions, ordinary 4xx denials and those warnings. Operators lose per-request timing, denial details and retry warnings from the console. Health probes, metrics and ERROR diagnostics remain available.

A Bifrost 5xx completion still includes the request target, which can contain a dashboard ticket or legacy session token. A failed MCP OAuth token exchange can also log the upstream token endpoint’s response body at ERROR, even when the callback returns a redirect. This exchange is separate from ordinary Claude and Codex requests. Alloy forwards pod output, including nginx errors, to Loki with separate 720-hour retention. Check traces and stored plugins for other destinations. A requirement for path-only logging on every status remains outstanding.

## Pre-review regression test

Run the offline manifest checks with Python 3, kubectl and yq v4. In rendered `config.json`, only `plans` may be active, with one grant each for Anthropic and OpenAI. Only `plans` sets `disable_content_logging` to JSON `false`. Other virtual keys can omit the field to inherit global suppression.

The provider inventory includes exactly Anthropic, OpenAI and the reserved OpenRouter provider. Each must declare disabled, valueless placeholder keys, zero retries, empty passthrough routes and no nonempty `network_config.base_url` or `extra_headers`. Each must explicitly set `network_config.allow_private_network` to JSON `false`. Omit `proxy_config` at the root and on every provider because inference can inherit the global proxy. Omit `custom_provider_config` on all three fixed providers.

The checks require absent or empty `governance.routing_rules`, `model_routers` and `plugins`. Omit `object_storage`, `object_storage_peers` and `object_storage_routes` from `logs_store`. The checks reject alternate letter case for these policy fields and reject duplicate fields even when their spelling differs only in case. Effective authentication, stored-key selection after SQLite upgrades, runtime routing and billing require separate verification.

```sh
python3 kubernetes/apps/bifrost/test_log_config.py
python3 kubernetes/apps/bifrost/test_spare_route.py
```

Before each review, run the following from the repository root on a host with a POSIX shell, OpenSSL, Docker and the three `linux/amd64` image digests from `deployment.yaml` cached locally. Docker must be able to bind-mount the checkout and run amd64 containers.

```sh
sh kubernetes/apps/bifrost/test-proxy.sh
```

The test first sends synthetic traffic through nginx to a loopback receipt server. It checks the upstream headers, query, body bytes and incremental SSE, and verifies that async and rejected query cases produce zero receipts. It then starts Bifrost on the same upstream port with disposable credentials and a fresh database. It checks nginx 403s, Bifrost 401s on admitted native routes including compaction, dashboard assets and a ticketed WebSocket 101. Vendor sign-in, successful inference, compaction results, subscription billing and SQLite upgrades are outside this test.

The test checks both containers' stdout and stderr for dashboard upgrade queries and a synthetic query marker. It sends the marked Claude request through nginx for a 403 and directly to loopback Bifrost with an invalid virtual key for a 401. A deliberately unsupported WebSocket handshake must still emit its Bifrost ERROR diagnostic. To compare the logging change, use the same tests in a disposable copy with the deployment's `LOG_LEVEL` line omitted. With the pinned image default, the request checks should pass and the log assertion should fail. With the reviewed manifest, both should pass. The provider retry branch is covered by source review only.

## Rollback

Disconnect clients. Set `plans.disable_content_logging` to true and sync while
the store and cleaner remain enabled. Verify the effective key policy and
suppression on a synthetic successful request. Provider errors can still
contain content. Allow existing rows to expire or delete them through the
authenticated APIs, including retries and repeated history. Verify removal.

Then restore the pre-logging config with both `client.enable_logging` and
`logs_store.enabled` false. This stops cleanup and makes the log API unavailable.
The fixture retained existing rows after rollback. Preserve `bifrost-data`,
check probes, config integrity and the budget window and total. After the
writer stops, handle the retained log claim, underlying image, WAL, snapshots
and exports under the approved disposal policy.
