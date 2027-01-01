"""Check the rendered Bifrost configuration offline with kubectl and yq v4."""
import json
import re
import subprocess
import unittest
from pathlib import Path

from test_proxy import CLAUDE_FIELDS, CODEX_FIELDS


def unique_fields(pairs):
    fields = dict(pairs)
    if len({name.casefold() for name, _ in pairs}) != len(pairs):
        raise ValueError("duplicate JSON field in rendered Bifrost configuration")
    # Optional fields could otherwise appear absent under a different spelling.
    optional = {"base_url", "extra_headers", "keys", "allow_all_keys", "value",
                "routing_rules", "model_routers", "plugins"}
    if any(name != name.casefold() and name.casefold() in optional for name in fields):
        raise ValueError("noncanonical policy field in rendered Bifrost configuration")
    return fields


class LogConfigTest(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        app = Path(__file__).resolve().parent
        rendered = subprocess.check_output(["kubectl", "kustomize", str(app)])
        resources = json.loads(subprocess.check_output(
            ["yq", "eval-all", "-o=json", "[.]", "-"], input=rendered,
        ))
        objects = {(r["kind"], r["metadata"]["name"]): r for r in resources}
        cls.deployment = objects["Deployment", "bifrost"]["spec"]
        cls.pod = cls.deployment["template"]["spec"]
        cls.volumes = {v["name"]: v for v in cls.pod["volumes"]}
        config_map = cls.volumes["config"]["configMap"]["name"]
        cls.config = json.loads(objects["ConfigMap", config_map]["data"]["config.json"],
                                object_pairs_hook=unique_fields)
        sidecars = cls.volumes["sidecars"]["configMap"]["name"]
        cls.nginx = objects["ConfigMap", sidecars]["data"]["nginx.conf"]
        cls.claims = {name: r for (kind, name), r in objects.items() if kind == "PersistentVolumeClaim"}

    def test_native_header_fixture_coverage(self):
        # Shared headers live in a separate include. Compare only the directives
        # declared directly in each native location with its wire fixture.
        for path, fields in (("/anthropic/", CLAUDE_FIELDS), ("/chatgpt_passthrough/", CODEX_FIELDS)):
            with self.subTest(path=path):
                heading = rf"^(?P<indent>[ \t]*)location[ \t]+{re.escape(path)}[ \t]*\{{"
                matches = list(re.finditer(heading, self.nginx, re.MULTILINE))
                self.assertEqual(len(matches), 1, f"expected one location for {path}")
                start = matches[0]
                # The first line back at the heading's indent must close the location.
                tail = self.nginx[start.end():]
                end = re.search(rf"^{start['indent']}(\S.*)$", tail, re.MULTILINE)
                self.assertIsNotNone(end, f"missing closing brace for {path}")
                self.assertTrue(end[1].rstrip() == "}", f"expected closing brace for {path}")
                body = tail[:end.start()]
                names = re.findall(r"(?m)^\s*proxy_set_header\s+(\S+)", body)
                self.assertTrue(sorted(name.lower() for name in names) == sorted(name.lower() for name in fields),
                                "native header names differ from fixture")

    def test_capture_policy(self):
        client = self.config["client"]
        self.assertIs(client["enable_logging"], True)
        self.assertIs(client["disable_content_logging"], True)
        self.assertEqual(client["log_retention_days"], 7)
        self.assertTrue(client["logging_headers"] == [], "expected empty logging headers")
        self.assertIs(client["enforce_auth_on_inference"], True)
        self.assertTrue(client["whitelisted_routes"] == [], "expected empty route whitelist")
        for flag in ("allow_direct_keys", "allow_per_request_content_storage_override",
                     "allow_per_request_raw_override", "retain_content_in_object_storage",
                     "dump_errors_in_console_logs"):
            self.assertTrue(client[flag] is False, flag)
        keys = self.config["governance"]["virtual_keys"]
        capture_ids = [k["id"] for k in keys if k.get("disable_content_logging") is False]
        self.assertTrue(capture_ids == ["plans"], "only plans may enable content capture")
        for provider in self.config["providers"].values():
            for flag in ("store_raw_request_response", "send_back_raw_request", "send_back_raw_response"):
                self.assertTrue(provider[flag] is False, flag)

    def test_plans_grants(self):
        for name, value in self.config.items():
            if name.casefold() == "version":
                self.assertTrue(name == "version" and type(value) is int and value == 2,
                                "omit version or set it to integer 2")
        keys = self.config["governance"]["virtual_keys"]
        ids = [key["id"] for key in keys]
        for field in ("id", "name", "value"):
            self.assertEqual(len({key[field] for key in keys}), len(keys), f"duplicate virtual key {field}")
        self.assertTrue({"plans", "openrouter-models"}.issubset(ids), "missing virtual key")
        for key in keys:
            self.assertTrue(key["is_active"] is (key["id"] == "plans"), "only plans may be active")

        plans, = [key for key in keys if key["id"] == "plans"]
        grants = plans["provider_configs"]
        self.assertTrue(sorted(g["provider"] for g in grants) == ["anthropic", "openai"],
                        "expected one plans grant each for anthropic and openai")
        for grant in grants:
            with self.subTest(provider=grant["provider"]):
                self.assertTrue(grant["allowed_models"] == ["*"], "expected native model grant")
                self.assertTrue(grant["key_ids"] == [], "plans must declare empty key_ids")
                self.assertTrue(grant.get("keys", []) == [], "plans must have no stored keys")
                self.assertTrue(grant.get("allow_all_keys", False) is False, "wildcard key selection")

    def test_upstream_provider_policy(self):
        providers = self.config["providers"]
        self.assertTrue(set(providers) == {"anthropic", "openai", "openrouter"},
                        "expected only the two native providers and reserved OpenRouter")
        for name, provider in providers.items():
            with self.subTest(provider=name):
                self.assertTrue(provider["passthrough"]["allowed_routes"] == [],
                                "expected empty provider passthrough routes")
                self.assertTrue(all(field.casefold() != "proxy_config" for field in provider),
                                "unexpected provider proxy configuration")
                network = provider["network_config"]
                self.assertTrue(network.get("allow_private_network") is False,
                                "expected allow_private_network to be false")
                self.assertTrue(network.get("base_url", "") == "", "unexpected upstream base URL")
                self.assertTrue(network.get("extra_headers", {}) == {}, "unexpected upstream headers")
                retries = network["max_retries"]
                self.assertTrue(type(retries) is int and retries == 0, "expected zero retries")
                keys = provider["keys"]
                self.assertTrue(isinstance(keys, list) and keys, "missing placeholder keys")
                self.assertEqual(len({key["name"] for key in keys}), len(keys),
                                 "duplicate upstream key name")
                for key in keys:
                    self.assertTrue(key["enabled"] is False, "upstream key must be disabled")
                    self.assertTrue(key.get("value", "") == "", "populated upstream key value")
                    self.assertTrue(set(key) <= {"name", "enabled", "value", "weight", "models"},
                                    "unexpected placeholder key field")

    def test_declared_routing(self):
        self.assertTrue(self.config["source_of_truth"] == "config.json", "expected file policy")
        for section, field in ((self.config["governance"], "routing_rules"),
                               (self.config, "model_routers"), (self.config, "plugins")):
            self.assertTrue(section.get(field, []) == [], f"unexpected {field} declaration")

    def test_separate_sqlite_claims(self):
        self.assertEqual(self.deployment["replicas"], 1)
        self.assertEqual(self.deployment["strategy"]["type"], "Recreate")
        self.assertIs(self.config["logs_store"]["capture_client_ip"], False)
        for field in ("object_storage", "object_storage_peers", "object_storage_routes"):
            self.assertNotIn(field, self.config["logs_store"])
        for store, path, volume, claim in (
            ("config_store", "/app/data/config.db", "data", "bifrost-data"),
            ("logs_store", "/app/logs/logs.db", "logs", "bifrost-logs"),
        ):
            with self.subTest(store=store):
                settings = self.config[store]
                self.assertIs(settings["enabled"], True)
                self.assertEqual(settings["type"], "sqlite")
                self.assertEqual(settings["config"]["path"], path)
                self.assertEqual(self.volumes[volume]["persistentVolumeClaim"]["claimName"], claim)
                mounts = [(c["name"], m["mountPath"]) for c in self.pod["containers"]
                          for m in c["volumeMounts"] if m["name"] == volume]
                self.assertEqual(mounts, [("bifrost", str(Path(path).parent))])
                pvc = self.claims[claim]
                options = pvc["metadata"]["annotations"]["argocd.argoproj.io/sync-options"]
                options = [option.strip() for option in options.split(",")]
                for safeguard in ("Delete", "Prune"):
                    matching = [option for option in options if option.startswith(f"{safeguard}=")]
                    self.assertEqual(matching, [f"{safeguard}=false"])
                spec = pvc["spec"]
                self.assertEqual(spec["accessModes"], ["ReadWriteOnce"])
                self.assertEqual(spec["storageClassName"], "ceph-block-retain")
                self.assertEqual(spec["resources"]["requests"]["storage"], "5Gi")


if __name__ == "__main__":
    unittest.main()
