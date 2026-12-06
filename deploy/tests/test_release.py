import importlib.util
import json
from pathlib import Path
import tempfile
import unittest


SOURCE = Path(__file__).resolve().parents[1] / "release.py"
spec = importlib.util.spec_from_file_location("release", SOURCE)
release = importlib.util.module_from_spec(spec)
spec.loader.exec_module(release)
SHA = "a" * 40


class ReleaseTests(unittest.TestCase):
    def config(self):
        return {"services": {
            "gateway": {"image": "old-gateway", "environment": {"IDENTITY_DB_PASSWORD": "private"}},
            "data-protocol": {"image": "old-data", "environment": {"DB_HOST": "external-db"}, "volumes": [{"source": "signals", "target": "/signal-data"}]},
            "ml-experiments": {"image": "old-ml"},
            "frontend": {"image": "old-web", "build": "/old/path", "volumes": [{"target": "/etc/nginx/conf.d/default.conf", "source": "/old/nginx"}]},
        }, "volumes": {"signals": {"name": "existing-signals"}}}

    def test_release_preserves_data_and_runtime_settings_and_does_not_mutate_input(self):
        current = self.config()
        updated, services = release.release_config(current, "ghcr.io/example", SHA, Path("/release/nginx.conf"))
        self.assertEqual(current["volumes"], updated["volumes"])
        self.assertEqual(current["services"]["data-protocol"]["volumes"], updated["services"]["data-protocol"]["volumes"])
        self.assertEqual("external-db", updated["services"]["data-protocol"]["environment"]["DB_HOST"])
        self.assertEqual("private", updated["services"]["gateway"]["environment"]["IDENTITY_DB_PASSWORD"])
        self.assertEqual("old-web", current["services"]["frontend"]["image"])
        self.assertNotIn("build", updated["services"]["frontend"])
        self.assertEqual(4, len(services))
        self.assertTrue(all(updated["services"][name]["image"].endswith(":" + SHA) for name in services))

    def test_release_rejects_an_unpinned_revision_or_cloud_training_worker(self):
        with self.assertRaises(ValueError):
            release.release_config(self.config(), "ghcr.io/example", "latest", Path("/nginx"))
        config = self.config()
        config["services"]["experiment-worker"] = {}
        with self.assertRaises(ValueError):
            release.release_config(config, "ghcr.io/example", SHA, Path("/nginx"))

    def test_api_launchers_use_image_instrumentation_and_worker_commands_are_preserved(self):
        config = self.config()
        config["services"]["gateway"].update(command=["uvicorn", "gateway.main:app"], entrypoint=["old-wrapper"])
        config["services"]["outbox-publisher"] = {"image": "old-ml", "command": ["python", "-m", "ml_experiments.outbox_worker"]}
        updated, _ = release.release_config(config, "ghcr.io/example", SHA, Path("/nginx"))
        self.assertNotIn("command", updated["services"]["gateway"])
        self.assertNotIn("entrypoint", updated["services"]["gateway"])
        self.assertEqual("false", updated["services"]["gateway"]["environment"]["OTEL_SDK_DISABLED"])
        self.assertEqual(config["services"]["outbox-publisher"]["command"], updated["services"]["outbox-publisher"]["command"])

    def test_failed_public_smoke_restores_exact_previous_configuration(self):
        with tempfile.TemporaryDirectory() as temporary:
            current, candidate = Path(temporary) / "current", Path(temporary) / "candidate"
            previous = json.dumps(self.config()).encode()
            current.write_bytes(previous)
            candidate.write_text('{"services":{}}')
            calls = []

            def failing_check():
                self.assertEqual(candidate.read_bytes(), current.read_bytes())
                raise RuntimeError("public endpoint is unavailable")

            with self.assertRaises(RuntimeError):
                release.activate(current, candidate, ["gateway"], failing_check, runner=lambda command: calls.append(command))
            self.assertEqual(previous, current.read_bytes())
            self.assertEqual(2, len(calls))

    def test_successful_activation_checks_public_endpoint_and_keeps_candidate(self):
        with tempfile.TemporaryDirectory() as temporary:
            current, candidate = Path(temporary) / "current", Path(temporary) / "candidate"
            current.write_text("old")
            candidate.write_text("new")
            checks = []
            release.activate(current, candidate, ["gateway"], lambda: checks.append(True), runner=lambda command: None)
            self.assertEqual("new", current.read_text())
            self.assertEqual([True], checks)


if __name__ == "__main__":
    unittest.main()
