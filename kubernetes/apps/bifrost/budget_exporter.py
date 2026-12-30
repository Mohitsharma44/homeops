"""Publishes Bifrost's own budget totals for Prometheus.

It holds no login: the caller's is passed to Bifrost, which checks it and counts
the refusals that the refused-logins alert reads.

Bifrost v2.10.0 has no budget metric, and its cost counter restarts with the
process, so only the budgets API knows what was spent this month.
"""
import json
import urllib.error
import urllib.request
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer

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
        login = self.headers.get("authorization")
        try:
            request = urllib.request.Request(BUDGETS, headers={"authorization": login} if login else {})
            with urllib.request.urlopen(request, timeout=8) as reply:
                budgets = json.load(reply)["budgets"]
            lines = [f'bifrost_budget_usage_dollars{{budget="{b["id"]}"}} {b["current_usage"]}\n' for b in budgets]
        except urllib.error.HTTPError as error:
            return self.send(401 if error.code == 401 else 503)
        except (OSError, ValueError, KeyError):
            # A failed scrape shows as down; a made-up zero would hide spending.
            return self.send(503)
        self.send(200, "".join(lines))


ThreadingHTTPServer(("0.0.0.0", 9100), Handler).serve_forever()
