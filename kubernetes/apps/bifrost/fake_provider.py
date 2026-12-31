"""Stand-in for Anthropic, OpenAI and OpenRouter. It holds no keys and calls nothing.

Words in the request text choose the reply:
  FAKE_COST=<usd>    report this cost in the usage block
  FAKE_SLEEP=<secs>  answer late
  FAKE_STATUS=<code> fail with this status
  FAKE_PLAN_LIMIT    fail with 429 and a plan-limit message, not an ordinary 429
  FAKE_NOUSAGE       answer chat completions with no usage block, so no price
  FAKE_ECHO          fail with 400 and quote the request, as some providers do

It prints one line per request (path, model, field names and whether a Claude
subscription token came with it, never message text or the token), so a check can
see which provider was called.
"""
import json
import re
import sys
import time
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer

REPLY = "fake-provider-reply"


def log(entry):
    # One write per line: print() sends the newline separately, and replies
    # served at the same moment would share a line.
    sys.stdout.write(json.dumps(entry) + "\n")
    sys.stdout.flush()


class Handler(BaseHTTPRequestHandler):
    def log_message(self, *args):
        pass

    def send(self, status, body):
        data = json.dumps(body).encode()
        self.send_response(status)
        self.send_header("content-type", "application/json")
        self.send_header("content-length", str(len(data)))
        self.end_headers()
        self.wfile.write(data)

    def do_GET(self):
        if self.path != "/health":
            log({"method": "GET", "path": self.path})
        self.send(200, {"object": "list", "data": []})

    def do_POST(self):
        raw = self.rfile.read(int(self.headers.get("content-length", 0)))
        text = raw.decode(errors="replace")
        try:
            body = json.loads(raw)
            model, fields = body.get("model", ""), sorted(body)
        except (ValueError, AttributeError, TypeError):
            model, fields = "", []
        # Whether a subscription token arrived, never its value: it must only reach its own provider.
        subscription = "sk-ant-oat" in self.headers.get("authorization", "")
        log({"method": "POST", "path": self.path, "model": model, "fields": fields, "subscription": subscription})

        def option(name):
            found = re.search(name + r"=([0-9.]+)", text)
            return float(found.group(1)) if found else None

        time.sleep(option("FAKE_SLEEP") or 0)
        if status := option("FAKE_STATUS"):
            return self.send(int(status), {"error": {"type": "fake_error", "message": "fake failure"}})
        if "FAKE_PLAN_LIMIT" in text:
            return self.send(429, {"type": "error", "error": {
                "type": "rate_limit_error", "message": "You have reached your plan usage limit."}})
        if "FAKE_ECHO" in text:
            return self.send(400, {"error": {"type": "invalid_request_error", "message": "Could not process: " + text}})

        cost = option("FAKE_COST")
        usage = {} if cost is None else {"cost": cost}
        if self.path.endswith("/messages"):
            usage.update(input_tokens=10, output_tokens=10)
            return self.send(200, {
                "id": "msg_fake", "type": "message", "role": "assistant", "model": model,
                "content": [{"type": "text", "text": REPLY}], "stop_reason": "end_turn", "usage": usage,
            })
        if self.path.endswith("/responses"):
            usage.update(input_tokens=10, output_tokens=10, total_tokens=20)
            return self.send(200, {
                "id": "resp_fake", "object": "response", "created_at": 1, "status": "completed", "model": model,
                "output": [{"type": "message", "id": "m", "role": "assistant", "status": "completed",
                            "content": [{"type": "output_text", "text": REPLY, "annotations": []}]}],
                "usage": usage,
            })
        usage.update(prompt_tokens=10, completion_tokens=10, total_tokens=20)
        if "FAKE_NOUSAGE" in text:
            usage = None
        return self.send(200, {
            "id": "chatcmpl-fake", "object": "chat.completion", "created": 1, "model": model,
            "choices": [{"index": 0, "message": {"role": "assistant", "content": REPLY}, "finish_reason": "stop"}],
            "usage": usage,
        })


ThreadingHTTPServer(("0.0.0.0", 8080), Handler).serve_forever()
