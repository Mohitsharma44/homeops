# Native subscription clients

The gateway uses the existing LAN policy and the `plans` virtual key. Each client signs in through its own vendor and sends its own access token to this trusted gateway over HTTPS. The gateway sees both credentials. Keep them out of source control, shell history and logs. A separate OpenRouter virtual key is inactive. The provider records have disabled, valueless keys because the pinned schema requires a key entry per provider.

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

## Rollback

Disconnect clients and remove their gateway overrides **before** reverting the change. The previous configuration puts test providers back in the request path. Check reconciliation and probes. Keep the volume and verify the budget totals before any further cutover.
