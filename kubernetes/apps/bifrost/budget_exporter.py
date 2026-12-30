"""Publishes Bifrost's own budget totals for Prometheus, behind the admin login.

Bifrost v2.10.0 has no budget metric, and its cost counter restarts with the
process, so only the budgets API knows what was spent this month.
"""
import base64
import json
import os
import urllib.request
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer

AUTH = "Basic " + base64.b64encode(
    f"{os.environ['BIFROST_ADMIN_USERNAME']}:{os.environ['BIFROST_ADMIN_PASSWORD']}".encode()
).decode()
BUDGETS = "http://127.0.0.1:8081/api/governance/budgets"


class Handler(BaseHTTPRequestHandler):
    def log_message(self, *args):
        pass

    def send(self, status, text=""):
        data = text.encode()
        self.send_response(status)
        self.send_header("content-type", "text/plain; version=0.0.4")
        self.send_header("content-length", str(len(data)))
        self.end_headers()
        self.wfile.write(data)

    def do_GET(self):
        if self.headers.get("authorization") != AUTH:
            return self.send(401)
        try:
            request = urllib.request.Request(BUDGETS, headers={"authorization": AUTH})
            with urllib.request.urlopen(request, timeout=8) as reply:
                budgets = json.load(reply)["budgets"]
            lines = [f'bifrost_budget_usage_dollars{{budget="{b["id"]}"}} {b["current_usage"]}\n' for b in budgets]
        except (OSError, ValueError, KeyError):
            # A failed scrape shows as down; a made-up zero would hide spending.
            return self.send(503)
        self.send(200, "".join(lines))


ThreadingHTTPServer(("0.0.0.0", 9100), Handler).serve_forever()
