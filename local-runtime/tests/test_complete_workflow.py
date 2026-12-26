from four_channel_support import prepare_fixture
import copy
import json
from pathlib import Path
import tempfile
import unittest
import uuid

from myocontrol_runtime.research.demo import checksum
from myocontrol_runtime.research.service import ResearchService
from myocontrol_runtime.research.source_training import train_source, publication
from myocontrol_runtime.storage.store import Store


class CompleteWorkflowTests(unittest.TestCase):
    def setUp(self):
        self.temporary = tempfile.TemporaryDirectory()
        self.addCleanup(self.temporary.cleanup)
        self.store = Store(self.temporary.name)
        self.service = ResearchService(self.store)
        self.library = prepare_fixture(self.service)
        self.dataset = self.library["datasets"][0]

    def test_all_families_and_conditions_run_without_hardware_on_same_frozen_test(self):
        manifests = set()
        for family in ("lda", "svm", "mlp"):
            for condition in ("source_only", "personalised", "target_only"):
                with self.subTest(family=family, condition=condition):
                    outcome = self.service.run(
                        self.dataset["id"], condition, family=family
                    )
                    self.assertEqual(outcome["run"]["status"], "succeeded")
                    self.assertEqual(outcome["model"]["family"], family)
                    self.assertGreater(outcome["result"]["metrics"]["test_windows"], 0)
                    self.assertGreater(
                        outcome["result"]["execution_measurements"]["elapsed_seconds"],
                        0,
                    )
                    manifests.add(
                        (
                            outcome["result"]["manifest_sha256"],
                            tuple(outcome["result"]["test_recording_ids"]),
                        )
                    )
        self.assertEqual(len(manifests), 1)

    def test_workstation_source_package_adapts_to_another_frozen_dataset(self):
        source_ids = self.dataset["source_recording_ids"]
        target = self.service.create_dataset(
            "Own frozen target",
            self.dataset["calibration_recording_ids"],
            self.dataset["test_recording_ids"],
        )
        for family in ("lda", "svm", "mlp"):
            package = train_source(self.service, source_ids, family=family)
            path = Path(self.temporary.name) / f"source-{family}.json"
            self.service.export_package(package["model"]["id"], path)
            model = self.service.import_package(path)
            self.assertTrue(model["source_model_eligible"])
            outcome = self.service.run(
                target["id"],
                "personalised",
                2,
                family=family,
                source_model_id=model["id"],
            )
            bundle = self.service.export_bundle(outcome["result"]["id"])
            self.assertEqual(len(bundle["datasets"]), 2)
            self.assertEqual(outcome["model"]["parent_model_id"], model["id"])
            source_bundle = publication(package)
            self.assertEqual(source_bundle["results"], [])
            self.assertEqual(
                self.service.export_bundle(package["run"]["id"])["publication_id"],
                package["run"]["id"],
            )

    def test_imported_model_evaluation_keeps_unknown_training_honest_and_exportable(
        self,
    ):
        outcome = self.service.run(self.dataset["id"], "target_only")
        with tempfile.TemporaryDirectory() as profile:
            other = ResearchService(Store(profile))
            data = prepare_fixture(other)["datasets"][0]
            imported = other.register_model_artifact(
                outcome["model"]["artifact"], "Imported pilot"
            )
            self.assertEqual(imported["training_provenance"], "unknown")
            self.assertFalse(other.source_eligible(imported))
            result = other.evaluate(data["id"], imported["id"])
            self.assertEqual(result["run"]["parameters"]["evaluation_only"], True)
            self.assertEqual(result["result"]["calibration_recording_ids"], [])
            bundle = other.export_bundle(result["result"]["id"])
            self.assertEqual(len(bundle["datasets"]), 2)
            self.assertTrue(
                any(run["kind"] == "import_model" for run in bundle["runs"])
            )

    def test_package_corruption_rejected_without_mutating_source_version(self):
        source = next(
            model for model in self.library["models"] if model["family"] == "svm"
        )
        path = Path(self.temporary.name) / "source.json"
        self.service.export_package(source["id"], path)
        package = json.loads(path.read_bytes())
        package["model"]["artifact"]["coefficients"][0][0] += 1
        path.write_text(json.dumps(package))
        with self.assertRaisesRegex(ValueError, "checksum"):
            self.service.import_package(path)
        self.assertEqual(
            self.service.registry.get("models", source["id"])["sha256"],
            source["sha256"],
        )
        package["model"]["artifact"]["coefficients"][0][0] -= 1
        package["model"]["sha256"] = checksum(package["model"]["artifact"])
        package["run"]["manifest_id"] = str(uuid.uuid4())
        path.write_text(json.dumps(package))
        with self.assertRaisesRegex(ValueError, "provenance"):
            self.service.import_package(path)

    def test_target_fitted_model_cannot_be_relabelled_as_source(self):
        model = self.service.run(self.dataset["id"], "target_only")["model"]
        self.assertFalse(self.service.source_eligible(model))
        for condition in ("source_only", "personalised"):
            with self.assertRaisesRegex(ValueError, "source-only package"):
                self.service.run(
                    self.dataset["id"], condition, source_model_id=model["id"]
                )

    def test_known_distinct_sessions_create_independent_session_protocol(self):
        original_session = self.service.registry.get(
            "annotations", self.dataset["test_recording_ids"][0]
        )["session_id"]
        session_id = str(uuid.uuid4())
        for identifier in self.dataset["test_recording_ids"]:
            annotation = self.service.registry.get("annotations", identifier)
            annotation["session_id"] = session_id
            self.service.registry.put("annotations", annotation, replace=True)
        dataset = self.service.create_dataset(
            "Independent sessions",
            self.dataset["calibration_recording_ids"],
            self.dataset["test_recording_ids"],
        )
        self.assertEqual(dataset["validation_scope"], "independent_session")
        self.assertEqual(dataset["calibration_session_id"], original_session)
        self.assertEqual(dataset["test_session_id"], session_id)

    def test_nested_derived_intervals_cannot_cross_calibration_test_roles(self):
        selected = [
            self.store.get(identifier)
            for identifier in self.dataset["calibration_recording_ids"][:2]
        ]
        origin = "a" * 64
        for index, row in enumerate(selected):
            annotation = self.service.registry.get("annotations", row["id"])
            annotation.update(
                original_recording_id=str(
                    uuid.uuid5(uuid.NAMESPACE_URL, "continuous-original")
                ),
                original_sha256=origin,
                original_start_sample=index * 1000,
                original_end_sample=index * 1000 + row["sample_count"],
            )
            self.service.registry.put("annotations", annotation, replace=True)
        with self.assertRaisesRegex(ValueError, "overlap"):
            self.service.create_dataset(
                "Overlapping origin intervals",
                self.dataset["calibration_recording_ids"],
                self.dataset["test_recording_ids"],
            )

    def test_recording_and_research_pagination_reaches_beyond_200(self):
        for index in range(205):
            identifier = self.store.create(
                {"source_name": "Pagination fixture"}, "participant-page"
            )
            self.service.registry.put(
                "datasets", {"id": identifier, "name": "Older searchable fixture"}
            )
        recording_ids, dataset_ids = [], []
        for offset in range(0, 205, 50):
            recording_ids.extend(
                row["id"]
                for row in self.store.page(50, offset, "participant-page")["items"]
            )
            dataset_ids.extend(
                row["id"]
                for row in self.service.registry.page(
                    "datasets", 50, offset, "searchable fixture"
                )["items"]
            )
        self.assertEqual(len(set(recording_ids)), 205)
        self.assertEqual(set(recording_ids), set(dataset_ids))
