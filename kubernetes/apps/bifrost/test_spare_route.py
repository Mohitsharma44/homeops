"""Check the spare receipt contract offline with kubectl kustomize and yq v4."""
import json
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
        lan, spare = scoped["authorization"]["rules"]
        self.assertEqual(lan, LAN)
        self.assertEqual(spare["action"], "Allow")
        self.assertEqual(spare["principal"], {"clientCIDRs": ["192.168.30.68/32"]})
        headers = ("authorization proxy-authorization cookie upgrade x-bf-vk x-bf-direct-key "
                   "x-bf-api-key x-bf-api-key-id x-api-key api-key x-goog-api-key xi-api-key "
                   "ocp-apim-subscription-key chatgpt-account-id").split()
        required = [f"connection.requested_server_name == '{HOST}'", "request.path == request.url_path"]
        required.extend(f"!('{h}' in request.headers)" for h in headers)
        self.assertCountEqual([term.strip() for term in spare["cel"].split("&&")], required)


if __name__ == "__main__":
    unittest.main()
