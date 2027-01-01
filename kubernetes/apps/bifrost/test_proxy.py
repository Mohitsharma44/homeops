"""Run inside the isolated Bifrost network namespace via test-proxy.sh."""
import base64
import hashlib
import http.client
import json
import os
import re
import time
import unittest
from urllib.parse import quote


def request(path, method="GET", headers=None, data=None):
    conn = http.client.HTTPConnection("127.0.0.1", 8080, timeout=5)
    try:
        fields = dict(headers or {})
        if data is not None:
            fields["Content-Type"] = "application/json"
        conn.request(method, path, None if data is None else json.dumps(data), fields)
        response = conn.getresponse()
        return response.status, response.headers, response.read()
    finally:
        conn.close()


def setUpModule():
    for _ in range(45):
        try:
            if request("/health")[0] == 200:
                return
        except OSError:
            pass
        time.sleep(1)
    raise RuntimeError("Bifrost did not become healthy through nginx")


CODEX = "/chatgpt_passthrough/backend-api/codex"
PLAN = {"Authorization": "Bearer eyJoffline.payload.signature", "x-bf-vk": "sk-bf-invalid"}
# Bifrost v2.10.0 expects Claude Code's User-Agent on native requests with bare model names.
CLAUDE = {**PLAN, "Authorization": "Bearer sk-ant-oat-offline",
          "User-Agent": "claude-cli/2.1.168 (external, cli)"}
UPGRADE = {
    "Connection": "Upgrade", "Upgrade": "websocket", "Sec-WebSocket-Version": "13",
    "Sec-WebSocket-Key": base64.b64encode(os.urandom(16)).decode(),
    "Origin": "http://localhost:8080",
}


class ProxyTest(unittest.TestCase):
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
                path = "/anthropic/v1/messages" + suffix + "?probe=offline-native-log-probe"
                status, _, body = request(path, "POST", CLAUDE, data)
                self.assertEqual(status, 401, body)

    def test_restrictions(self):
        compact = CODEX + "/responses/compact"
        for path, method, headers in (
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
    unittest.main(verbosity=2)
