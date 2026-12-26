from four_channel_support import prepare_fixture
import copy
import json
from pathlib import Path
import tempfile
import unittest
from unittest.mock import patch
import uuid
import time

import numpy as np

from myocontrol_runtime.research.demo import checksum
from myocontrol_runtime.research.metrics import classification_metrics
from myocontrol_runtime.research.service import ResearchService
from myocontrol_runtime.signals import signal_digest
from myocontrol_runtime.storage.store import Store
from myocontrol_runtime.engine import Engine
from myocontrol_runtime.recognition.classifier import Classifier


class ResearchTests(unittest.TestCase):
    def setUp(self):
        self.temporary = tempfile.TemporaryDirectory()
        self.store = Store(self.temporary.name)
        self.research = ResearchService(self.store)
        with patch(
            "myocontrol_runtime.research.workstation.build_demo_package",
            side_effect=AssertionError("Desktop must not fit source"),
        ):
            self.library = prepare_fixture(self.research)
        self.dataset = self.library["datasets"][0]

    def tearDown(self):
        self.temporary.cleanup()

    def test_demo_reuses_identities_and_source_package_without_source_fitting(self):
        first_ids = {row["id"] for row in self.store.list()}
        prepare_fixture(self.research)
        self.assertEqual(first_ids, {row["id"] for row in self.store.list()})
        self.assertEqual(len(first_ids), 65)
        self.assertEqual(self.dataset["source_kind"], "synthetic")
        self.assertEqual(self.library["models"][0]["condition"], "source_only")
        self.assertEqual(
            self.library["runs"][0]["execution_location"], "local_workstation"
        )

    def test_imported_model_rejects_nonobject_config_and_invalid_class_codes(self):
        artifact = copy.deepcopy(self.library["models"][0]["artifact"])
        artifact["classes"][1] = 123
        with self.assertRaisesRegex(ValueError, "gesture codes"):
            Classifier.from_bytes(json.dumps(artifact).encode(), "invalid.json")
        with self.assertRaisesRegex(ValueError, "feature configuration"):
            Classifier.from_bytes(b'{"feature_config":null}', "invalid.json")

    def test_budgets_are_nested_and_test_stays_frozen(self):
        results = [
            self.research.run(self.dataset["id"], "target_only", budget)["result"]
            for budget in (1, 2, 3)
        ]
        self.assertTrue(
            set(results[0]["calibration_recording_ids"])
            < set(results[1]["calibration_recording_ids"])
            < set(results[2]["calibration_recording_ids"])
        )
        self.assertEqual(
            results[0]["test_recording_ids"], results[2]["test_recording_ids"]
        )
        self.assertFalse(
            set(results[2]["test_recording_ids"])
            & set(results[2]["calibration_recording_ids"])
        )
        self.assertEqual(len(results[0]["calibration_recording_ids"]), 5)

    def test_test_signals_cannot_change_target_fitted_weights(self):
        original = self.research.run(self.dataset["id"], "target_only", 1)["model"][
            "artifact"
        ]
        modified = copy.deepcopy(self.dataset)
        for member in modified["members"]:
            if member["role"] != "test":
                continue
            row = self.store.get(member["recording_id"])
            chunks = [
                (np.asarray(chunk) * 3).tolist()
                for chunk in self.store.chunks(row["id"])
            ]
            digest = signal_digest(row["metadata"], chunks)
            with self.store.connect() as connection:
                start = 0
                for chunk in chunks:
                    connection.execute(
                        "UPDATE chunks SET samples=? WHERE recording_id=? AND start_sample=?",
                        (json.dumps(chunk), row["id"], start),
                    )
                    start += len(chunk)
                connection.execute(
                    "UPDATE recordings SET sha256=? WHERE id=?", (digest, row["id"])
                )
            member["sha256"] = digest
        modified["sha256"] = checksum(
            {key: value for key, value in modified.items() if key != "sha256"}
        )
        self.research.registry.put("datasets", modified, replace=True)
        second = self.research.run(modified["id"], "target_only", 1)["model"][
            "artifact"
        ]
        self.assertEqual(original["coefficients"], second["coefficients"])
        self.assertEqual(original["intercepts"], second["intercepts"])

    def test_statistics_adaptation_has_parent_and_exports_complete_dependencies(self):
        output = self.research.run(self.dataset["id"], "personalised", 2)
        self.assertEqual(output["model"]["adaptation_method"], "lda_statistics")
        self.assertEqual(output["model"]["artifact"]["training"]["target_weight"], 0.4)
        self.assertIsNotNone(output["model"]["parent_model_id"])
        bundle = self.research.export_bundle(output["run"]["id"])
        self.assertEqual(len(bundle["models"]), 2)
        self.assertEqual(len(bundle["runs"]), 3)
        self.assertEqual(bundle["publication_id"], output["result"]["id"])
        self.assertTrue(
            all(
                model["sha256"] == checksum(model["artifact"])
                for model in bundle["models"]
            )
        )
        restarted = ResearchService(Store(self.temporary.name))
        self.assertEqual(
            restarted.registry.get("results", output["result"]["id"]), output["result"]
        )
        self.assertTrue(restarted.model_path(output["model"]["id"]).is_file())

    def test_saved_dataset_rejects_overlap_and_allows_explicit_target_only_split(self):
        with self.assertRaisesRegex(ValueError, "overlap"):
            self.research.create_dataset(
                "Invalid",
                self.dataset["calibration_recording_ids"],
                self.dataset["calibration_recording_ids"],
            )
        saved = self.research.create_dataset(
            "Explicit split",
            self.dataset["calibration_recording_ids"],
            self.dataset["test_recording_ids"],
        )
        self.assertEqual(
            self.research.run(saved["id"], "target_only", 1)["run"]["status"],
            "succeeded",
        )
        with self.assertRaisesRegex(ValueError, "source model"):
            self.research.run(saved["id"], "personalised", 1)

    def test_failure_is_persisted_and_model_selection_is_not_replaced(self):
        with patch.object(
            self.research, "_matrix", side_effect=ValueError("Bad source data")
        ):
            with self.assertRaisesRegex(ValueError, "Bad source data"):
                self.research.run(self.dataset["id"], "target_only", 1)
        failed = [
            row
            for row in self.research.registry.list("runs")
            if row["status"] == "failed"
        ]
        self.assertEqual(len(failed), 1)
        self.assertEqual(failed[0]["error"], "Bad source data")
        self.assertEqual(len(self.research.registry.list("models")), 3)
        bundle = self.research.export_bundle(failed[0]["id"])
        self.assertEqual(bundle["publication_id"], failed[0]["id"])
        self.assertEqual(bundle["results"], [])
        self.assertEqual(bundle["models"], [])

    def test_preview_is_bounded_and_labels_are_preserved(self):
        preview = self.research.recording_detail(self.dataset["test_recording_id"], 100)
        self.assertLessEqual(len(preview["signal"]["samples"]), 100)
        self.assertEqual(preview["segments"][0]["role"], "test")
        self.assertEqual(preview["segments"][0]["gesture"], "rest")
        self.assertEqual(preview["recording"]["sample_count"], 4000)
        session = self.research.session_detail(preview["recording"]["session_id"], 100)
        self.assertEqual(len(session["recordings"]), 25)
        self.assertTrue(
            all(
                len(record["signal"]["samples"]) <= 100
                for record in session["recordings"]
            )
        )

    def test_publication_queue_is_bound_to_one_operator(self):
        run = self.research.run(self.dataset["id"], "target_only", 1)["result"][
            "run_id"
        ]
        operator = str(uuid.uuid4())
        self.research.registry.queue_publication(run, operator)
        with self.assertRaisesRegex(ValueError, "another operator"):
            self.research.registry.queue_publication(run, str(uuid.uuid4()))
        self.assertIsNotNone(self.research.registry.pending_publication(operator))
        self.assertIsNone(self.research.registry.pending_publication(str(uuid.uuid4())))


class MetricsTests(unittest.TestCase):
    def test_known_confusion_and_missing_class_use_fixed_vocabulary(self):
        result = classification_metrics(
            ["rest", "rest", "fist", "finger_spread"],
            ["rest", "fist", "fist", "fist"],
            ["rest", "fist", "finger_spread"],
        )
        self.assertEqual(result["accuracy"], 0.5)
        self.assertAlmostEqual(result["macro_f1"], 7 / 18)
        self.assertEqual(result["rest_false_activation_rate"], 0.5)
        missing = classification_metrics(
            ["fist"], ["fist"], ["rest", "fist", "finger_spread"]
        )
        self.assertIsNone(missing["rest_false_activation_rate"])
        self.assertIsNotNone(missing["rest_missing_reason"])
        self.assertAlmostEqual(missing["macro_f1"], 1 / 3)

    def test_unknown_predictions_and_empty_evaluations_are_rejected(self):
        with self.assertRaises(ValueError):
            classification_metrics(["rest"], ["unknown"], ["rest", "fist"])
        with self.assertRaises(ValueError):
            classification_metrics([], [], ["rest", "fist"])


class GuidedAndImportTests(unittest.TestCase):
    def setUp(self):
        self.temporary = tempfile.TemporaryDirectory()
        self.counter = 0

        def source_factory(address, rate, channels):
            self.counter += 1
            seed = self.counter

            class Source:
                def __init__(self):
                    self.channels = channels
                    self.position = 0

                def open(self):
                    return None

                def close(self):
                    return None

                def read(self):
                    positions = np.arange(self.position, self.position + 100)
                    self.position += 100
                    return np.column_stack(
                        [
                            512
                            + (10 + seed + index)
                            * np.sin(positions * (0.13 + index * 0.02) + seed)
                            for index in range(len(channels))
                        ]
                    ).tolist()

            return Source()

        self.engine = Engine(self.temporary.name, lambda *args: None, source_factory)

    def tearDown(self):
        self.engine.close()
        self.temporary.cleanup()

    def wait_for_guided(self):
        deadline = time.monotonic() + 10
        while self.engine.guided.active and time.monotonic() < deadline:
            self.engine.guided.thread.join(0.05)
        self.assertFalse(self.engine.guided.active)
        return self.engine.guided_calibration_status()

    def test_guided_collection_keeps_explicit_calibration_and_test_roles(self):
        self.engine.start_guided_calibration(
            "fixture",
            "participant-guided",
            budget=1,
            test_repetitions=1,
            duration_seconds=2,
            rest_seconds=0,
            prepare_seconds=0,
        )
        session = self.wait_for_guided()
        self.assertEqual(session["status"], "completed", session["message"])
        self.assertEqual(len(session["calibration_recording_ids"]), 5)
        self.assertEqual(len(session["test_recording_ids"]), 5)
        self.assertFalse(
            set(session["calibration_recording_ids"])
            & set(session["test_recording_ids"])
        )
        dataset = self.engine.research.registry.get("datasets", session["dataset_id"])
        self.assertEqual(dataset["calibration_repetitions"], 1)
        detail = self.engine.recording_detail(session["test_recording_ids"][0])
        self.assertEqual(detail["segments"][0]["role"], "test")
        self.assertEqual(self.engine.status()["state"], "idle")

    def test_stop_during_prompt_keeps_model_actions_gated_and_cancels_session(self):
        self.engine.start_guided_calibration(
            "fixture", "participant-guided", prepare_seconds=10
        )
        self.assertEqual(self.engine.status()["state"], "connecting")
        with self.assertRaisesRegex(ValueError, "guided"):
            self.engine.clear_model()
        self.engine.stop()
        session = self.wait_for_guided()
        self.assertEqual(session["status"], "stopped")
        self.assertEqual(session["recording_ids"], [])

    def test_export_import_preserves_recording_identity_labels_and_status(self):
        prepare_fixture(self.engine)
        dataset = self.engine.research_library()["datasets"][0]
        identifier = dataset["calibration_recording_ids"][0]
        destination = Path(self.temporary.name) / "export.json"
        self.engine.store.export(identifier, destination)
        document = json.loads(destination.read_bytes())
        self.assertEqual(document["gesture"], "rest")
        self.assertEqual(document["segments"][0]["role"], "calibration")
        repeated = self.engine.import_recording(destination)
        self.assertEqual(repeated["id"], identifier)
        with tempfile.TemporaryDirectory() as other_directory:
            other = Engine(other_directory, lambda *args: None)
            try:
                imported = other.import_recording(destination)
                self.assertEqual(imported["id"], identifier)
                self.assertEqual(imported["purpose"], "calibration")
                self.assertEqual(imported["gesture"], "rest")
                self.assertEqual(
                    other.recording_detail(identifier)["segments"], document["segments"]
                )
                changed = dict(document, participant_key="different-person")
                destination.write_text(json.dumps(changed), encoding="utf-8")
                with self.assertRaisesRegex(ValueError, "conflicts"):
                    other.import_recording(destination)
            finally:
                other.close()
