# Native subscription clients

This stage supports native Claude Code and Codex subscription clients under the existing LAN policy. Each client owns its vendor sign-in and refreshes its session. On every native API request it sends its current vendor bearer token and the `plans` virtual key to the trusted gateway over HTTPS. The gateway sees both credentials. Keep them out of source control, shell history and logs.

A temporary client sign-in cannot be handed off to Bifrost. A gateway-only consumer such as OpenClaw cannot use `plans` alone. On the pinned Bifrost release, `key_ids: []` prevents `plans` from selecting any stored provider credential, including after a SQLite upgrade. Native clients can still supply their own bearer token. The provider records contain disabled, valueless key entries to satisfy the schema. The separate OpenRouter virtual key is inactive.

## Rollout

1. Disconnect existing inference clients. After sync, expect a brief outage while the single pod restarts. Confirm the new configuration is mounted and the test provider Deployment and Service are gone.
2. Check the pod probes, browser sign-in, authenticated metrics and dashboard. Confirm the three provider settings have no custom upstream URL, no active stored key, no request logging and no content logging. Confirm the OpenRouter virtual key is inactive. The SQLite volume persists across deployments.
3. Check each permitted client from an approved network. A request without credentials must fail. Authentication comes from the native CLI and the virtual key. The proxy checks the request shape, and Bifrost enforces the virtual key. A successful login alone says nothing about billing.
4. Verify plan eligibility, extra-usage settings and client privacy controls before a real request. Compare a single non-sensitive turn against the plan's usage view. Stop on a billing prompt, unknown billing, limit, failed sign-in or outage. There is no automatic paid fallback.

## Client settings

Use a separate profile per client. Supply the virtual key only to the process that needs it. Never copy the native login into Bifrost.

- [Claude Code](https://github.com/maximhq/bifrost/blob/285b7e10fb13180c93c8d07d4aeba777c302dcbb/docs/cli-agents/claude-code.mdx#use-a-claude-subscription-through-bifrost) uses its own login, `ANTHROPIC_BASE_URL` ending in `/anthropic`, and `ANTHROPIC_CUSTOM_HEADERS` containing `x-bf-vk` with the plans key. Keep API key, auth-token and API helper overrides unset. Confirm the [applicable usage rules](https://code.claude.com/docs/en/legal-and-compliance) before using a third-party client.
- [Codex](https://github.com/maximhq/bifrost/blob/285b7e10fb13180c93c8d07d4aeba777c302dcbb/docs/cli-agents/codex-cli.mdx#sign-in-with-chatgpt-through-bifrost) uses ChatGPT sign-in with a custom provider. Set its base URL to the gateway origin plus `/chatgpt_passthrough/backend-api/codex`. Set `requires_openai_auth = true`, `wire_api = "responses"`, `supports_websockets = false` and `env_http_headers = { "x-bf-vk" = "BIFROST_VIRTUAL_KEY" }`. This proxy allows only HTTP for inference.

OpenRouter needs its own provider-side limit, restricted key, privacy checks, a separate active virtual key and an explicit route in a later change. The existing monthly gateway budget alone cannot guarantee a hard spending ceiling.

## Console logging

Bifrost runs at `LOG_LEVEL=error`. The pinned release includes query strings in HTTP completion records and upstream error text in some Claude retry warnings. ERROR suppresses successful completions, ordinary 4xx denials and those warnings. Operators lose per-request timing, denial details and retry warnings from the console. Health probes, metrics and ERROR diagnostics remain available.

A Bifrost 5xx completion still includes the request target, which can contain a dashboard ticket or legacy session token. A failed MCP OAuth token exchange can also log the upstream token endpoint’s response body at ERROR, even when the callback returns a redirect. This exchange is separate from ordinary Claude and Codex requests. The setting also leaves nginx error logs, traces, stored plugins and external logging systems outside its scope. A requirement for path-only logging on every status remains outstanding.

## Pre-review regression test

Before each review, run the following from the repository root on a host with a POSIX shell, OpenSSL, Docker and the three `linux/amd64` image digests from `deployment.yaml` cached locally. Docker must be able to bind-mount the checkout and run amd64 containers.

```sh
sh kubernetes/apps/bifrost/test-proxy.sh
```

The test starts Bifrost and nginx together with disposable credentials, a fresh database and loopback-only networking. It checks nginx 403s for blocked requests and Bifrost 401s for allowed native requests carrying an invalid virtual key, including Codex HTTP compaction. It also checks dashboard assets and a ticketed WebSocket 101. A pass verifies local routing and gateway authentication. Vendor sign-in, successful inference, compaction results, subscription billing and SQLite upgrades are outside this test.

The test also checks Bifrost stdout and stderr for the dashboard query on successful and rejected upgrades and a synthetic query marker on denied Claude requests. A deliberately unsupported WebSocket handshake must still emit its ERROR diagnostic. To compare the logging change, use the same tests in a disposable copy with the deployment's `LOG_LEVEL` line omitted. With the pinned image default, the request checks should pass and the log assertion should fail. With the reviewed manifest, both should pass. The provider retry branch is covered by source review only.

## Rollback

Disconnect clients and remove their gateway overrides **before** reverting the change. The previous configuration puts test providers back in the request path. Check reconciliation and probes. Keep the volume and verify the budget totals before any further cutover.
