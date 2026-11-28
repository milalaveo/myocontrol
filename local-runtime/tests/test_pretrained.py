import hashlib
import json
from pathlib import Path
import tempfile
import unittest
from unittest.mock import patch

from myocontrol_runtime.engine import Engine
from myocontrol_runtime.recognition.classifier import Classifier
from myocontrol_runtime.recognition.pretrained import (
    PretrainedCatalog,
    builtin_packages,
)

ROOT = Path(__file__).resolve().parents[2]
DB2 = ROOT / "data/artifacts/db2-s1-lda-baseline/model.json"
REPLAY = DB2.with_name("test-replay.json")


class PretrainedTests(unittest.TestCase):
    def setUp(self):
        self.directory = tempfile.TemporaryDirectory()
        self.addCleanup(self.directory.cleanup)
        self.root = Path(self.directory.name)

    def engine(self, assets=None):
        engine = Engine(self.root / "profile", lambda *_: None, pretrained_dir=assets)
        self.addCleanup(engine.close)
        engine.sync.close()
        return engine

    def external(self, filename="external-lda.json"):
        assets = self.root / "assets"
        assets.mkdir(exist_ok=True)
        payload = json.dumps(
            builtin_packages()["builtin-lda"]["model"]["artifact"]
        ).encode()
        (assets / "external-lda.json").write_bytes(payload)
        entry = {
            "id": "external-lda",
            "name": "External safe model",
            "file": filename,
            "sha256": hashlib.sha256(payload).hexdigest(),
            "source_kind": "dataset",
            "description": "Offline replay",
            "scope": "Inference only; provenance unknown",
        }
        (assets / "catalog.json").write_text(
            json.dumps(
                {"format": "myocontrol-pretrained-catalog-v1", "models": [entry]}
            )
        )
        return assets, entry

    def test_all_builtins_select_without_importing_recordings_or_source_fitting(self):
        engine = self.engine()
        self.assertEqual(
            {item["id"] for item in engine.list_pretrained_models()["items"]},
            {"builtin-lda", "builtin-svm", "builtin-mlp"},
        )
        self.assertEqual(engine.recordings()["items"], [])
        with patch(
            "myocontrol_runtime.research.workstation.build_demo_package",
            side_effect=AssertionError("Source fitting forbidden"),
        ), patch.object(
            engine.research,
            "prepare_demo",
            side_effect=AssertionError("Demo import forbidden"),
        ):
            for family in ("lda", "svm", "mlp"):
                summary = engine.use_pretrained_model("builtin-" + family)
                self.assertEqual(summary["family"], family)
                self.assertIn(family.upper(), summary["name"])
                self.assertEqual(engine.recordings()["items"], [])
        library = engine.research.library()
        self.assertEqual(len(library["models"]), 3)
        self.assertEqual(len(library["runs"]), 3)
        self.assertEqual(library["results"], [])
        self.assertTrue(
            all(model["source_model_eligible"] for model in library["models"])
        )
        restored = engine.model_selection.restore()
        self.assertEqual(restored.family, "mlp")
        self.assertEqual(restored.name, summary["name"])

    def test_builtin_selection_stays_compatible_with_later_demo_import(self):
        engine = self.engine()
        engine.use_pretrained_model("builtin-svm")
        before = engine.research.library()["models"][0]["sha256"]
        library = engine.prepare_demo()
        self.assertEqual(len(engine.recordings()["items"]), 39)
        self.assertEqual(
            next(
                model["sha256"]
                for model in library["models"]
                if model["family"] == "svm"
            ),
            before,
        )

    def test_external_checksum_failure_does_not_hide_or_disable_builtins(self):
        assets, _ = self.external()
        (assets / "external-lda.json").write_text("{}")
        engine = self.engine(assets)
        listing = engine.list_pretrained_models()
        self.assertEqual(len(listing["items"]), 3)
        self.assertIn("checksum", listing["warnings"][0])
        with self.assertRaisesRegex(ValueError, "checksum"):
            engine.use_pretrained_model("external-lda")
        engine.use_pretrained_model("builtin-lda")
        self.assertEqual(engine.recordings()["items"], [])

    def test_external_paths_and_reserved_ids_are_rejected(self):
        for changes in (
            {"file": "../escape.json"},
            {"id": "builtin-lda"},
            {"id": "catalog"},
        ):
            assets, entry = self.external()
            (assets / "catalog.json").write_text(
                json.dumps(
                    {
                        "format": "myocontrol-pretrained-catalog-v1",
                        "models": [{**entry, **changes}],
                    }
                )
            )
            catalog = PretrainedCatalog(assets)
            self.assertEqual(len(catalog.list()["items"]), 3)
            self.assertTrue(catalog.list()["warnings"])
            with self.assertRaises(ValueError):
                catalog.select(self.engine().research, "external-lda")

    def test_external_inference_model_keeps_unknown_source_provenance(self):
        assets, _ = self.external()
        engine = self.engine(assets)
        entry = next(
            item
            for item in engine.list_pretrained_models()["items"]
            if item["id"] == "external-lda"
        )
        self.assertFalse(entry["adaptation_supported"])
        engine.use_pretrained_model("external-lda")
        model = engine.research.library()["models"][0]
        self.assertEqual(model["training_provenance"], "unknown")
        self.assertFalse(model["source_model_eligible"])
        self.assertEqual(
            engine.research.registry.get("runs", model["run_id"])["kind"],
            "import_model",
        )
        self.assertEqual(engine.research.library()["results"], [])
        self.assertEqual(engine.recordings()["items"], [])

    @unittest.skipUnless(
        DB2.exists() and REPLAY.exists(), "Optional local DB2 pilot assets are absent"
    )
    def test_real_db2_packaged_model_has_identical_predictions_and_rejects_device_contract(
        self,
    ):
        payload = DB2.read_bytes()
        assets, entry = self.external()
        (assets / "external-lda.json").write_bytes(payload)
        entry.update(sha256=hashlib.sha256(payload).hexdigest(), name="DB2 pilot")
        (assets / "catalog.json").write_text(
            json.dumps(
                {"format": "myocontrol-pretrained-catalog-v1", "models": [entry]}
            )
        )
        engine = self.engine(assets)
        metadata = next(
            item
            for item in engine.list_pretrained_models()["items"]
            if item["id"] == "external-lda"
        )
        self.assertEqual(metadata["channels"], 4)
        self.assertEqual(metadata["channel_map"], [0, 2, 4, 6])
        self.assertEqual(len(metadata["classes"]), 5)
        self.assertEqual(metadata["units"], "unspecified")
        summary = engine.use_pretrained_model("external-lda")
        original = Classifier(DB2)
        replay = json.loads(REPLAY.read_bytes())
        source = {
            key: replay[key]
            for key in (
                "sample_rate_hz",
                "channel_map",
                "source_kind",
                "source_name",
                "source_version",
                "units",
            )
        }
        original.prepare(source)
        engine.classifier.prepare(source)
        expected, actual = [], []
        for start in range(0, 5000, 73):
            samples = replay["samples"][start : min(start + 73, 5000)]
            expected.extend(original.feed(samples))
            actual.extend(engine.classifier.feed(samples))
        self.assertEqual(
            [item["gesture"] for item in actual], [item["gesture"] for item in expected]
        )
        self.assertEqual(summary["sha256"], hashlib.sha256(payload).hexdigest())
        with self.assertRaises(ValueError):
            engine.classifier.prepare(
                {**source, "source_kind": "device", "units": "ADC counts"}
            )
        self.assertEqual(engine.recordings()["items"], [])
