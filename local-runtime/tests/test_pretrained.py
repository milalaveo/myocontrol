"""Ready-made catalog: complete four-channel packages, no shipped demo models."""

import copy
import hashlib
import json
from pathlib import Path
import tempfile
import unittest
from four_channel_support import fixture_package
from myocontrol_runtime.engine import Engine
from myocontrol_runtime.recognition.pretrained import (
    PretrainedCatalog,
    builtin_packages,
)


class PretrainedTests(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.addCleanup(self.temp.cleanup)
        self.root = Path(self.temp.name)
        self.assets = self.root / "assets"
        self.assets.mkdir()
        self.engine = Engine(
            self.root / "profile", lambda *_: None, pretrained_dir=self.assets
        )
        self.addCleanup(self.engine.close)
        self.engine.sync.close()

    def package(self, identifier="test-lda"):
        body = copy.deepcopy(fixture_package("lda"))
        body["format"] = "myocontrol-source-package-v1"
        payload = json.dumps(body).encode()
        (self.assets / (identifier + ".json")).write_bytes(payload)
        entry = dict(
            id=identifier,
            name="Test fixture",
            file=identifier + ".json",
            sha256=hashlib.sha256(payload).hexdigest(),
            source_kind="synthetic",
            description="Isolated test only",
            scope="No physical measurements",
        )
        return entry, body

    def catalog(self, entries):
        (self.assets / "catalog.json").write_text(
            json.dumps(dict(format="myocontrol-pretrained-catalog-v1", models=entries))
        )

    def test_empty_catalog_and_archived_demo(self):
        self.assertEqual(builtin_packages(), {})
        self.assertEqual(self.engine.list_pretrained_models()["items"], [])
        with self.assertRaises(ValueError):
            self.engine.prepare_demo()
        with self.assertRaises(ValueError):
            self.engine.use_pretrained_model("builtin-lda")
        self.assertEqual(self.engine.store.list(), [])

    def test_package_registration_idempotent_and_restored(self):
        entry, body = self.package()
        self.catalog([entry])
        self.assertTrue(
            self.engine.list_pretrained_models()["items"][0]["adaptation_supported"]
        )
        first = self.engine.use_pretrained_model("test-lda")
        self.engine.use_pretrained_model("test-lda")
        self.assertEqual(len(self.engine.research.library()["models"]), 1)
        self.assertEqual(self.engine.model_selection.restore().summary(), first)
        self.assertEqual(self.engine.store.list(), [])
        self.assertTrue(self.engine.research.source_eligible(body["model"]))

    def test_bad_optional_package_does_not_hide_valid_package(self):
        good, _ = self.package("valid-lda")
        bad, _ = self.package("broken-lda")
        (self.assets / "broken-lda.json").write_text("{}")
        self.catalog([bad, good])
        result = self.engine.list_pretrained_models()
        self.assertEqual([m["id"] for m in result["items"]], ["valid-lda"])
        self.assertTrue(result["warnings"])
        self.engine.use_pretrained_model("valid-lda")

    def test_paths_reserved_ids_and_corrupt_provenance(self):
        entry, body = self.package()
        for change in [
            dict(file="../test-lda.json"),
            dict(id="builtin-lda"),
            dict(sha256="0" * 64),
        ]:
            self.catalog([{**entry, **change}])
            self.assertEqual(self.engine.list_pretrained_models()["items"], [])
        body["run"]["model_id"] = "00000000-0000-0000-0000-000000000000"
        payload = json.dumps(body).encode()
        (self.assets / "test-lda.json").write_bytes(payload)
        self.catalog([{**entry, "sha256": hashlib.sha256(payload).hexdigest()}])
        self.assertEqual(self.engine.list_pretrained_models()["items"], [])
        self.assertEqual(self.engine.research.library()["models"], [])

    def test_bare_json_cannot_claim_personalisation(self):
        entry, body = self.package()
        payload = json.dumps(body["model"]["artifact"]).encode()
        (self.assets / "test-lda.json").write_bytes(payload)
        self.catalog([{**entry, "sha256": hashlib.sha256(payload).hexdigest()}])
        self.assertEqual(self.engine.list_pretrained_models()["items"], [])


if __name__ == "__main__":
    unittest.main()
