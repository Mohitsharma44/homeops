"""Check the spare HTTPS policy offline with kubectl kustomize and yq v4."""
import json
import re
import subprocess
import unittest
from pathlib import Path


HOST = "bifrost.sharmamohit.com"
CODEX = "/chatgpt_passthrough/backend-api/codex"
PAIRS = [
    ("POST", "/anthropic/v1/messages"), ("POST", "/anthropic/v1/messages/count_tokens"),
    ("GET", CODEX + "/models"), ("POST", CODEX + "/responses"), ("POST", CODEX + "/responses/compact"),
]
TARGET = {"group": "gateway.networking.k8s.io", "kind": "HTTPRoute", "name": "bifrost-models"}
LAN = {"action": "Allow", "principal": {"clientCIDRs": ["192.168.10.0/24"]}}
SPARE = {"clientCIDRs": ["192.168.30.68/32"]}
EXCLUDED = (
    "proxy-authorization cookie upgrade x-bf-direct-key x-bf-api-key x-bf-api-key-id "
    "x-api-key api-key x-goog-api-key xi-api-key ocp-apim-subscription-key"
).split()
ATTACHMENT = {"hostnames": [HOST], "parentRefs": [
    {"name": "eg-home", "namespace": "envoy-gateway-system", "sectionName": "https"},
]}
BACKEND = {"backendRefs": [{"name": "bifrost", "port": 8080}]}
MODEL_BACKEND = {**BACKEND, "timeouts": {"request": "0s"}}


class SpareRouteTest(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        gateway = Path(__file__).resolve().parents[2] / "infrastructure/gateway"
        rendered = subprocess.check_output(["kubectl", "kustomize", str(gateway)])
        resources = json.loads(subprocess.check_output(
            ["yq", "eval-all", "-o=json", "[.]", "-"], input=rendered,
        ))
        cls.specs = {(r["kind"], r["metadata"]["name"]): r["spec"] for r in resources
                     if r["metadata"].get("namespace") == "bifrost"}

    def test_receipt_matches(self):
        route = self.specs["HTTPRoute", "bifrost-models"]
        rule, = [r for r in route["rules"] if r.get("name") == "native-spare"]
        self.assertCountEqual(rule["matches"], [
            {"method": method, "path": {"type": "Exact", "value": path}} for method, path in PAIRS
        ])
        self.assertEqual({k: v for k, v in rule.items() if k != "matches"},
                         {"name": "native-spare", **MODEL_BACKEND})

    def test_existing_routes_and_streams(self):
        route = self.specs["HTTPRoute", "bifrost-models"]
        self.assertEqual({k: v for k, v in route.items() if k != "rules"}, ATTACHMENT)
        prefixes = (
            "/v1 /openai /anthropic /openai_passthrough /anthropic_passthrough /chatgpt_passthrough /litellm /langchain",
            "/pydanticai /genai /cohere /bedrock /cursor /typesafe",
        )
        self.assertEqual([r for r in route["rules"] if r.get("name") != "native-spare"], [
            {**MODEL_BACKEND, "matches": [{"path": {"type": "PathPrefix", "value": path}}
                                         for path in group.split()]} for group in prefixes
        ])
        self.assertEqual(self.specs["HTTPRoute", "bifrost-dashboard"], {**ATTACHMENT, "rules": [BACKEND]})
        self.assertEqual(self.specs["BackendTrafficPolicy", "bifrost-models"], {
            "targetRefs": [TARGET], "timeout": {"http": {"streamIdleTimeout": "900s"}},
        })

    def test_policy_scope_and_fallback(self):
        baseline = self.specs["SecurityPolicy", "bifrost-lan"]
        self.assertCountEqual(baseline["targetRefs"], [TARGET, {**TARGET, "name": "bifrost-dashboard"}])
        self.assertEqual(baseline["authorization"], {"defaultAction": "Deny", "rules": [LAN]})
        scoped = self.specs["SecurityPolicy", "bifrost-native-spare"]
        self.assertEqual(scoped["targetRefs"], [{**TARGET, "sectionName": "native-spare"}])
        self.assertEqual(scoped["authorization"]["defaultAction"], "Deny")
        lan, receipt, signed = scoped["authorization"]["rules"]
        self.assertEqual(lan, LAN)
        for rule in (receipt, signed):
            self.assertEqual({k: v for k, v in rule.items() if k != "cel"},
                             {"action": "Allow", "principal": SPARE})
        headers = [*EXCLUDED, "authorization", "x-bf-vk", "chatgpt-account-id"]
        required = [f"connection.requested_server_name == '{HOST}'", "request.path == request.url_path"]
        required.extend(f"!('{h}' in request.headers)" for h in headers)
        self.assertCountEqual([term.strip() for term in receipt["cel"].split("&&")], required)

    def test_signed_grant(self):
        policy = self.specs["SecurityPolicy", "bifrost-native-spare"]
        signed = policy["authorization"]["rules"][2]["cel"]
        self.assertLessEqual(len(signed), 4096)  # SecurityPolicy CELExpression maximum

        # Check the rendered boolean grouping, then exercise the literal matchers
        # it contains. These patterns use the common ASCII subset of RE2 and re.
        matcher = r"\.matches\(r'([^']+)'\)"
        vk, claude, messages, account, codex, models = re.findall(matcher, signed)
        guards, branches = re.sub(matcher, ".matches(_)", signed).split("\n(", 1)
        terms = guards.removesuffix(" &&").split(" &&\n")
        host_guard, = [term for term in terms if term.startswith("request.host in ")]
        authorities = json.loads(host_guard.removeprefix("request.host in "))
        self.assertIsInstance(authorities, list)
        self.assertCountEqual(authorities, [HOST, f"{HOST}:443"])
        self.assertNotIn(f"{HOST}:8443", authorities)
        expected = [f"connection.requested_server_name == '{HOST}'", host_guard,
                    "'x-bf-vk' in request.headers", "request.headers['x-bf-vk'].matches(_)",
                    "'authorization' in request.headers"]
        expected.extend(f"!('{h}' in request.headers)" for h in EXCLUDED)
        self.assertCountEqual(terms, expected)
        self.assertEqual(branches.split(), """
            (
              !('chatgpt-account-id' in request.headers) &&
              request.headers['authorization'].matches(_) &&
              request.method == 'POST' &&
              request.path.matches(_)
            ) ||
            (
              (!('chatgpt-account-id' in request.headers) || request.headers['chatgpt-account-id'].matches(_)) &&
              request.headers['authorization'].matches(_) &&
              (
                (request.method == 'GET' &&
                 request.path.matches(_)) ||
                (request.method == 'POST' && request.path == '/chatgpt_passthrough/backend-api/codex/responses')
              )
            )
          )""".split())

        msg = "/anthropic/v1/messages"
        catalog = CODEX + "/models"
        for pattern, allowed, denied in (
            (vk, ["sk-bf-example"], ["", "sk-bf-", "other", "sk-bf-a,sk-bf-b"]),
            (claude, ["Bearer sk-ant-oat-example"], ["", "Bearer sk-ant-oat", "Bearer eyJx.y.z"]),
            (account, ["example-account"], ["", " ", "one,two"]),
            (codex, ["Bearer eyJx.y.z"], ["", "Bearer sk-ant-oat-example", "Bearer eyJx..z", "Bearer eyJx.y.z.w"]),
            (messages, [p + q for p in (msg, msg + "/count_tokens") for q in ("", "?beta=true")],
             [msg + "/", msg + "?", msg + "?beta=%74rue", msg + "?beta=true&beta=true", CODEX + "/responses"]),
            (models, [catalog + "?client_version=" + v for v in ("0.180.0", "9999.9999.9999")],
             [catalog, catalog + "?", catalog + "?client_version=1.2", catalog + "?client_version=12345.2.3",
              catalog + "?client_version=1.2.3&extra=1", catalog + "?client_version=1%2E2.3",
              CODEX + "/responses/compact?client_version=1.2.3"]),
        ):
            for value in allowed:
                with self.subTest(pattern=pattern, allowed=value):
                    self.assertRegex(value, pattern)
            for value in denied:
                with self.subTest(pattern=pattern, denied=value):
                    self.assertNotRegex(value, pattern)


if __name__ == "__main__":
    unittest.main()
