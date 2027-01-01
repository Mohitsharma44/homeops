"""Run inside the isolated Bifrost network namespace via test-proxy.sh."""
import base64
import gzip
import hashlib
import http.client
import json
import os
import re
import threading
import time
import unittest
from http.server import BaseHTTPRequestHandler, HTTPServer
from urllib.parse import quote


def request(path, method="GET", headers=None, data=None, *, port=8080):
    conn = http.client.HTTPConnection("127.0.0.1", port, timeout=5)
    try:
        fields = dict(headers or {})
        if data is not None and not isinstance(data, bytes):
            fields["Content-Type"] = "application/json"
            data = json.dumps(data)
        conn.request(method, path, data, fields)
        response = conn.getresponse()
        return response.status, response.headers, response.read()
    finally:
        conn.close()


def wait_for(path):
    for _ in range(45):
        try:
            if request(path)[0] == 200:
                return
        except OSError:
            pass
        time.sleep(1)
    raise RuntimeError(f"{path} did not become healthy through nginx")


CODEX = "/chatgpt_passthrough/backend-api/codex"
MESSAGES = "/anthropic/v1/messages"
PLAN = {"Authorization": "Bearer eyJoffline.payload.signature", "x-bf-vk": "sk-bf-invalid"}
# Bifrost v2.10.0 expects Claude Code's User-Agent on native requests with bare model names.
CLAUDE = {**PLAN, "Authorization": "Bearer sk-ant-oat-offline",
          "User-Agent": "claude-cli/2.1.358 (external, cli)"}
CLAUDE_FIELDS = {
    "anthropic-version": "2023-06-01",
    "anthropic-beta": "oauth-fixture,feature-fixture",
    "x-app": "cli",
    "x-claude-code-session-id": "session",
    "x-claude-code-agent-id": "Fixture-Child.2",
    "x-claude-code-parent-agent-id": "Fixture-Parent.1",
    "x-claude-code-request-class": "interactive",
    "x-stainless-lang": "js",
    "x-stainless-package-version": "1.2.3",
    "x-stainless-os": "Linux",
    "x-stainless-arch": "arm64",
    "x-stainless-runtime": "node",
    "x-stainless-runtime-version": "v22.14.0",
    "x-stainless-retry-count": "2",
    "x-stainless-timeout": "600",
}
CODEX_FIELDS = {
    "chatgpt-account-id": "workspace",
    "originator": "codex_cli_rs",
    "version": "0.180.0",
    "session-id": "codex-session",
    "thread-id": "thread",
    "openai-beta": "feature-fixture",
    "x-codex-exclude": "tools,usage.attribution",
    "x-codex-exclude-stream-fields": "delta.sequence_number,reasoning.added.encrypted_content",
    "x-openai-internal-codex-residency": "us",
    "x-codex-turn-state": "prior-turn",
    "x-codex-turn-metadata": '{"turn":"fixture"}',
    "x-codex-beta-features": "fixture",
    "x-codex-routing-hint": "fixture-route",
    "x-codex-parent-thread-id": "01900000-0000-7000-8000-000000000001",
    "x-codex-window-id": "01900000-0000-7000-8000-000000000002",
    "x-codex-installation-id": "01900000-0000-7000-8000-000000000003",
    "x-openai-subagent": "review",
    "x-openai-memgen-request": "1",
    "x-openai-internal-codex-responses-lite": "false",
    "x-responsesapi-include-timing-metrics": "true",
}
UPGRADE = {
    "Connection": "Upgrade", "Upgrade": "websocket", "Sec-WebSocket-Version": "13",
    "Sec-WebSocket-Key": base64.b64encode(os.urandom(16)).decode(),
    "Origin": "http://localhost:8080",
}


class ReceiptHandler(BaseHTTPRequestHandler):
    def log_message(self, *args):
        pass

    def do_POST(self):
        body = self.rfile.read(int(self.headers.get("Content-Length", 0)))
        self.server.receipts.append((self.command, self.path, self.headers, body))
        self.send_response(200)
        if self.headers.get("Accept") == "text/event-stream":
            self.send_header("Content-Type", "text/event-stream")
            self.send_header("x-codex-turn-state", "next-turn")
            self.end_headers()
            self.wfile.write(b"data: one\n\n")
            self.wfile.flush()
            # The client releases this only after reading the first event.
            if self.server.release_event.wait(3):
                self.wfile.write(b"data: two\n\n")
        else:
            self.end_headers()

    do_GET = do_POST


class NativeWireTest(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        wait_for("/proxy-health")
        cls.upstream = HTTPServer(("127.0.0.1", 8081), ReceiptHandler)
        cls.upstream.receipts = []
        cls.upstream.release_event = threading.Event()
        worker = threading.Thread(target=cls.upstream.serve_forever, daemon=True)
        worker.start()
        cls.addClassCleanup(cls.upstream.server_close)
        cls.addClassCleanup(worker.join)
        cls.addClassCleanup(cls.upstream.shutdown)

    def test_forwarding(self):
        claude = {**CLAUDE, **CLAUDE_FIELDS}
        codex = {**PLAN, "User-Agent": "codex_cli_rs/0.180.0", **CODEX_FIELDS}
        forbidden = dict.fromkeys((
            "X-Bf-Lh-Example", "x-bf-lh-example", "X-Bf-DiM-Example", "x-bf-eh-authorization",
            "x-bf-store-raw-request-response", "x-bf-disable-content-logging",
            "x-bf-send-back-raw-request", "x-bf-send-back-raw-response", "x-bf-direct-key",
            "x-bf-passthrough-extra-params", "x-bf-key-id", "x-model-provider", "x-forwarded-for",
            "forwarded", "x-real-ip", "proxy-authorization", "api-key", "x-goog-api-key", "xi-api-key",
            "cookie", "traceparent", "baggage", "x-unlisted",
        ), "must-be-absent")
        for path, client in (
            (MESSAGES, claude), (MESSAGES + "?beta=true", claude),
            (MESSAGES + "/count_tokens", claude), (MESSAGES + "/count_tokens?beta=true", claude),
            (CODEX + "/models", codex), (CODEX + "/models?client_version=0.180.0", codex),
            (CODEX + "/responses", codex), (CODEX + "/responses/compact", codex),
        ):
            with self.subTest(path=path):
                discover = path.startswith(CODEX + "/models")
                method = "GET" if discover else "POST"
                body = None if discover else gzip.compress(b'{"model":"fixture"}')
                allowed = {**client, "Accept": "application/json", "Accept-Encoding": "gzip"}
                if body:
                    allowed.update({"Content-Type": "application/json", "Content-Encoding": "gzip"})
                other = codex if client is claude else claude
                foreign = {name: value for name, value in other.items() if name not in client}
                foreign["X-OpenAI-Fedramp"] = "true" if client is claude else ""
                self.upstream.receipts.clear()
                status, _, _ = request(path, method, {**allowed, **forbidden, **foreign}, body)
                self.assertEqual(status, 200)
                receipt, = self.upstream.receipts
                verb, target, headers, payload = receipt
                self.assertEqual((verb, target, payload), (method, path, body or b""))
                self.assertEqual(headers["Host"], "127.0.0.1:8081")
                self.assertEqual(headers["Connection"], "close")
                for name, value in allowed.items():
                    self.assertEqual(headers.get_all(name), [value], name)
                for name in (*forbidden, *foreign):
                    self.assertNotIn(name, headers)

    def test_denials_stop_before_upstream(self):
        self.upstream.receipts.clear()
        denied = [
            (MESSAGES + "?async=true", "POST", CLAUDE),
            (MESSAGES + "?beta=true&beta=true", "POST", CLAUDE),
            (MESSAGES + "?beta=%74rue", "POST", CLAUDE),
            (MESSAGES + "?client_version=0.160.0", "POST", CLAUDE),
            ("/anthropic/v1/%6dessages", "POST", CLAUDE),
            (CODEX + "/models?client_version=0.160.0&extra=1", "GET", PLAN),
            (CODEX + "/models?client_version=0.160.0-rc1", "GET", PLAN),
            (CODEX + "/models?CLIENT_VERSION=0.160.0", "GET", PLAN),
            (CODEX + "/responses?beta=true", "POST", PLAN),
            ("/v1/async/responses", "POST", PLAN),
            ("/v1/async/responses/fixture", "GET", PLAN),
            ("/v1/async/responses/fixture", "GET", {**PLAN, "Accept": "text/html"}),
        ]
        for path, method, client in (
            (MESSAGES, "POST", CLAUDE), (MESSAGES + "/count_tokens", "POST", CLAUDE),
            (CODEX + "/models", "GET", PLAN), (CODEX + "/responses", "POST", PLAN),
            (CODEX + "/responses/compact", "POST", PLAN),
        ):
            if path.startswith(CODEX):
                for value in ("true", "0"):
                    denied.append((path, method, {**client, "X-OpenAI-Fedramp": value}))
            for name, value in (("X-Bf-Async", "true"), ("X-Bf-Async", "false"),
                                ("x-bf-async-id", "fixture"), ("x-bf-async-job-result-ttl", "60"),
                                ("x-bf-async-webhook", "offline")):
                denied.append((path, method, {**client, name: value}))
        for path, method, headers in denied:
            with self.subTest(path=path, controls=list(headers)):
                self.assertEqual(request(path, method, headers)[0], 403)
                self.assertEqual(len(self.upstream.receipts), 0)

    def test_incremental_sse(self):
        conn = http.client.HTTPConnection("127.0.0.1", 8080, timeout=5)
        self.addCleanup(conn.close)
        conn.request("POST", CODEX + "/responses", b"{}", {**PLAN, "Accept": "text/event-stream"})
        reply = conn.getresponse()
        self.assertEqual(reply.status, 200)
        self.assertEqual(reply.headers["x-codex-turn-state"], "next-turn")
        self.assertEqual(reply.read(len(b"data: one\n\n")), b"data: one\n\n")
        self.upstream.release_event.set()
        self.assertEqual(reply.read(), b"data: two\n\n")


class ProxyTest(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        wait_for("/health")

    def test_assets(self):
        # A 200 from the SPA fallback is not a valid image or font.
        for path, mime in (
            ("/bifrost-logo.webp", "image/webp"),
            ("/bifrost-logo-dark.webp", "image/webp"),
            ("/bifrost-icon.webp", "image/webp"),
            ("/bifrost-icon-dark.webp", "image/webp"),
            ("/maxim-logo.webp", "image/webp"),
            ("/maxim-logo-dark.webp", "image/webp"),
            ("/images/codex.png", "image/png"),
            ("/images/harness/claudecode.svg", "image/svg+xml"),
            ("/static/fonts/Geist-Variable.woff2", "font/woff2"),
            ("/static/fonts/Geist-Italic-Variable.woff2", "font/woff2"),
            ("/static/fonts/GeistMono-Variable.woff2", "font/woff2"),
            ("/static/fonts/GeistMono-Italic-Variable.woff2", "font/woff2"),
        ):
            with self.subTest(path=path):
                status, headers, body = request(path, headers={"Accept": "*/*"})
                self.assertEqual(status, 200)
                if mime == "font/woff2":
                    # v2.10.0 serves WOFF2 as octet-stream. Check the file signature.
                    self.assertIn(headers.get_content_type(), (mime, "application/octet-stream"))
                    self.assertEqual(body[:4], b"wOF2")
                else:
                    self.assertEqual(headers.get_content_type(), mime)
                    self.assertTrue(body)

    def test_dashboard(self):
        for path in ("/", "/workspace/home"):
            status, headers, shell = request(path, headers={"Accept": "text/html"})
            self.assertEqual(status, 200)
            self.assertEqual(headers.get_content_type(), "text/html")
        assets = re.findall(r'(?:src|href)="(/assets/[^"]+\.(?:js|css))"', shell.decode())
        self.assertTrue(assets)
        for path in assets:
            status, headers, body = request(path)
            self.assertEqual(status, 200)
            self.assertNotEqual(headers.get_content_type(), "text/html")
            self.assertTrue(body)
        # An HTML request for an unlisted API path gets the shell, never that API.
        status, _, body = request("/v1/models", headers={"Accept": "text/html"})
        self.assertEqual((status, body), (200, shell))
        for path in ("/metrics", "/api/providers"):
            self.assertEqual(request(path)[0], 401)

    def test_dashboard_log_apis(self):
        login = os.environ["BIFROST_ADMIN_USERNAME"] + ":" + os.environ["BIFROST_ADMIN_PASSWORD"]
        basic = {"Authorization": "Basic " + base64.b64encode(login.encode()).decode()}
        inference = {"x-bf-vk": os.environ["BIFROST_KEY_PLANS"]}
        for path in ("/api/logs", "/api/mcp-logs", "/api/relay-logs"):
            with self.subTest(path=path):
                self.assertEqual(request(path)[0], 401)
                self.assertEqual(request(path, headers=inference)[0], 401)
                status, headers, body = request(path, headers=basic)
                self.assertEqual(status, 200)
                self.assertEqual(headers.get_content_type(), "application/json")
                self.assertIn("logs", json.loads(body).keys())

    def test_live_dashboard(self):
        status, headers, _ = request("/api/session/login", "POST", data={
            "username": os.environ["BIFROST_ADMIN_USERNAME"],
            "password": os.environ["BIFROST_ADMIN_PASSWORD"],
        })
        self.assertEqual(status, 200)
        cookie = headers["Set-Cookie"].split(";", 1)[0]
        status, _, body = request("/api/session/ws-ticket", "POST", {"Cookie": cookie})
        self.assertEqual(status, 200)
        ticket = quote(json.loads(body)["ticket"], safe="")
        status, headers, _ = request("/ws?ticket=" + ticket, headers=UPGRADE)
        self.assertEqual(status, 101)
        self.assertEqual(headers["Upgrade"].lower(), "websocket")
        accept = hashlib.sha1((UPGRADE["Sec-WebSocket-Key"]
                               + "258EAFA5-E914-47DA-95CA-C5AB0DC85B11").encode()).digest()
        self.assertEqual(headers["Sec-WebSocket-Accept"], base64.b64encode(accept).decode())
        # Only after a real 101: the same upgrade fails without a valid ticket.
        self.assertEqual(request("/ws", headers=UPGRADE)[0], 401)
        self.assertEqual(request("/ws?ticket=invalid", headers=UPGRADE)[0], 401)
        self.assertEqual(request("/ws?token=invalid", headers=UPGRADE)[0], 401)
        self.assertEqual(request("/api/session/ws-ticket", "POST")[0], 401)
        # An authenticated, unsupported handshake emits a separate ERROR diagnostic.
        bad_version = {**UPGRADE, "Cookie": cookie, "Sec-WebSocket-Version": "12"}
        self.assertIn(request("/ws", headers=bad_version)[0], (400, 426))

    def test_codex(self):
        # Invalid virtual key must reach Bifrost's auth check, not nginx's 403.
        for suffix, method in (("/models", "GET"), ("/responses", "POST"),
                               ("/responses/compact", "POST")):
            with self.subTest(suffix=suffix):
                data = {"model": "gpt-5", "input": []} if method == "POST" else None
                self.assertEqual(request(CODEX + suffix, method, PLAN, data)[0], 401)

    def test_claude(self):
        for suffix in ("", "/count_tokens"):
            with self.subTest(suffix=suffix):
                data = {"model": "claude-haiku-4-5", "max_tokens": 1,
                        "messages": [{"role": "user", "content": "offline"}]}
                path = MESSAGES + suffix + "?beta=true"
                status, _, body = request(path, "POST", CLAUDE, data)
                self.assertEqual(status, 401, body)
                # Keep the original Bifrost process-log check independently of nginx.
                probe = MESSAGES + suffix + "?probe=offline-native-log-probe"
                self.assertEqual(request(probe, "POST", CLAUDE, data)[0], 403)
                self.assertEqual(request(probe, "POST", CLAUDE, data, port=8081)[0], 401)

    def test_restrictions(self):
        compact = CODEX + "/responses/compact"
        for path, method, headers in (
            (MESSAGES, "POST", {}),
            (MESSAGES + "/count_tokens", "POST", {}),
            (CODEX + "/models", "GET", {}),
            (CODEX + "/responses", "POST", {}),
            (compact, "POST", {}),
            (compact, "POST", {"Authorization": PLAN["Authorization"]}),
            (compact, "POST", {"x-bf-vk": PLAN["x-bf-vk"]}),
            (compact, "POST", {**PLAN, "x-api-key": "unexpected"}),
            (compact, "POST", CLAUDE),
            (compact, "POST", {**PLAN, **UPGRADE}),
            (compact, "GET", PLAN),
            (compact + "/other", "POST", PLAN),
            (CODEX + "/models", "POST", PLAN),
            ("/anthropic/v1/messages", "GET", CLAUDE),
            (CODEX + "/responses", "GET", {**PLAN, **UPGRADE}),
            (CODEX + "/images/generations", "POST", PLAN),
            ("/anthropic/v1/messages", "POST", PLAN),
            ("/v1/chat/completions", "POST", PLAN),
            ("/v1/chat/completions", "POST", {**PLAN, "Accept": "text/html"}),
            ("/ws/other", "GET", UPGRADE),
            ("/ws", "GET", {}),
            ("/ws", "POST", UPGRADE),
            ("/ws", "GET", {**UPGRADE, "Upgrade": "h2c"}),
            ("/assets/index.js", "POST", {}),
            ("/bifrost-logo.webp", "POST", {}),
            ("/images/codex.png", "POST", {}),
            ("/static/fonts/Geist-Variable.woff2", "POST", {}),
            ("/unlisted.webp", "GET", {}),
        ):
            with self.subTest(path=path, method=method):
                status, _, body = request(path, method, headers)
                self.assertEqual(status, 403)
                # nginx's own error page: a 403 from Bifrost means the rule leaked.
                self.assertIn(b"<center>nginx</center>", body)


if __name__ == "__main__":
    unittest.main(defaultTest="ProxyTest", verbosity=2)
