"""Check the rendered dashboard logging policy offline with kubectl and yq v4."""
import json
import re
import subprocess
import unittest
from pathlib import Path

from test_proxy import CLAUDE_FIELDS, CODEX_FIELDS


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
        cls.config = json.loads(objects["ConfigMap", config_map]["data"]["config.json"])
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
                self.assertEqual(end[1].rstrip(), "}", f"expected closing brace for {path}")
                body = tail[:end.start()]
                names = re.findall(r"(?m)^\s*proxy_set_header\s+(\S+)", body)
                self.assertEqual({name.lower() for name in names}, {name.lower() for name in fields})

    def test_capture_policy(self):
        client = self.config["client"]
        self.assertIs(client["enable_logging"], True)
        self.assertIs(client["disable_content_logging"], True)
        self.assertEqual(client["log_retention_days"], 7)
        self.assertEqual(client["logging_headers"], [])
        self.assertIs(client["enforce_auth_on_inference"], True)
        self.assertEqual(client["whitelisted_routes"], [])
        for flag in ("allow_direct_keys", "allow_per_request_content_storage_override",
                     "allow_per_request_raw_override", "retain_content_in_object_storage",
                     "dump_errors_in_console_logs"):
            self.assertIs(client[flag], False, flag)
        keys = self.config["governance"]["virtual_keys"]
        self.assertEqual([k["id"] for k in keys if k.get("disable_content_logging") is False], ["plans"])
        providers = self.config["providers"]
        for name in ("anthropic", "openai", "openrouter"):
            self.assertIn(name, providers)
        for name, provider in providers.items():
            for flag in ("store_raw_request_response", "send_back_raw_request", "send_back_raw_response"):
                self.assertIs(provider[flag], False, f"{name}.{flag}")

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
