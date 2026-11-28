"""Algorithm/reference checks independent of research UI and cloud persistence."""

import copy
import json
from pathlib import Path
import tempfile
import unittest

import numpy as np

from myocontrol_runtime.processing.features import extract_features
from myocontrol_runtime.recognition.classifier import Classifier
from myocontrol_runtime.recognition.selection import ModelSelection
from myocontrol_runtime.research.demo import demo_dataset, generate_repetitions
from myocontrol_runtime.research.lda import windows
from myocontrol_runtime.research.methods import (
    adapt_method,
    decision_scores,
    fit_method,
    measure_operation,
    predict_method,
    validate_method_artifact,
)


class MethodTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.rows = list(generate_repetitions())
        cls.config = demo_dataset(cls.rows)["feature_contract"]

        def matrix(role):
            entries = [
                (row, windows(row["samples"], cls.config))
                for row in cls.rows
                if row["role"] == role
            ]
            return np.concatenate([matrix for _, matrix in entries]), [
                row["gesture"] for row, matrix in entries for _ in matrix
            ]

        cls.source, cls.source_labels = matrix("source_train")
        cls.target, cls.target_labels = matrix("calibration")
        cls.test, cls.test_labels = matrix("test")

    def test_linear_svm_matches_closed_form_active_margin_solution(self):
        features = np.zeros((4, 10))
        features[:, 0] = [-2, -2, 2, 2]
        labels = ["rest", "rest", "fist", "fist"]
        artifact = fit_method("svm", features, labels, self.config)
        # In standardized coordinates every margin is active. With lambda=C=1,
        # the independent closed-form optimum is w=2/3; raw coordinates divide by 2.
        for index, code in enumerate(artifact["classes"]):
            self.assertAlmostEqual(
                artifact["coefficients"][index][0],
                1 / 3 if code == "fist" else -1 / 3,
                places=5,
            )
            np.testing.assert_allclose(
                artifact["coefficients"][index][1:], 0, atol=1e-10
            )
            self.assertAlmostEqual(artifact["intercepts"][index], 0, places=7)
        self.assertEqual(predict_method(artifact, features), labels)
        self.assertTrue(artifact["training"]["converged"])

    def test_mlp_scores_match_independent_tanh_reference(self):
        first = np.zeros((10, 2))
        first[0] = [1, -1]
        artifact = {
            "family": "mlp",
            "activation": "tanh",
            "classes": ["rest", "fist"],
            "feature_config": self.config,
            "feature_transform": {"mean": [0] * 10, "scale": [1] * 10},
            "layers": [
                {"weights": first.tolist(), "bias": [0, 0]},
                {"weights": [[-1, 1], [1, -1]], "bias": [0, 0]},
            ],
        }
        values = np.zeros((2, 10))
        values[:, 0] = [-1, 1]
        expected = np.array(
            [[2 * np.tanh(1), -2 * np.tanh(1)], [-2 * np.tanh(1), 2 * np.tanh(1)]]
        )
        np.testing.assert_allclose(
            decision_scores(artifact, values), expected, atol=1e-12
        )
        self.assertEqual(predict_method(artifact, values), ["rest", "fist"])

    def test_every_family_exports_and_streams_the_same_predictions(self):
        row = next(
            row
            for row in self.rows
            if row["role"] == "test" and row["gesture"] == "fist"
        )
        values = row["samples"]
        reference = [
            extract_features(
                values[start : start + 200], 2, self.config["preprocessing"]
            )
            for start in range(0, len(values) - 199, 100)
        ]
        for family in ("lda", "svm", "mlp"):
            with self.subTest(family=family):
                artifact = fit_method(
                    family, self.source, self.source_labels, self.config
                )
                parsed = Classifier.from_bytes(
                    json.dumps(artifact).encode(), family + ".json"
                )
                parsed.prepare(row["metadata"])
                predictions = []
                for start in range(0, len(values), 73):
                    predictions.extend(parsed.feed(values[start : start + 73]))
                self.assertEqual(
                    [prediction["gesture"] for prediction in predictions],
                    predict_method(artifact, reference),
                )
                self.assertEqual(parsed.summary()["family"], family)

    def test_repeated_fits_are_deterministic_and_test_inference_cannot_mutate_weights(
        self,
    ):
        for family in ("svm", "mlp"):
            with self.subTest(family=family):
                first = fit_method(
                    family, self.source, self.source_labels, self.config, seed=17
                )
                second = fit_method(
                    family, self.source, self.source_labels, self.config, seed=17
                )
                self.assertEqual(first, second)
                saved = copy.deepcopy(first)
                predict_method(first, self.test * 100)
                self.assertEqual(first, saved)

    def test_adaptation_preserves_fixed_source_material_and_source_model(self):
        for family, key in (("svm", "source_pool"), ("mlp", "replay_pool")):
            with self.subTest(family=family):
                source = fit_method(
                    family,
                    self.source,
                    self.source_labels,
                    self.config,
                    parameters={"pool_per_class": 8},
                )
                before = copy.deepcopy(source)
                adapted = adapt_method(
                    source, self.target, self.target_labels, budget=2
                )
                self.assertEqual(source, before)
                self.assertEqual(adapted[key], source[key])
                self.assertEqual(len(source[key]["features"]), 24)
                self.assertEqual(adapted["training"]["target_weight"], 0.4)
                if family == "mlp":
                    self.assertEqual(
                        adapted["feature_transform"], source["feature_transform"]
                    )
                    self.assertFalse(
                        np.array_equal(
                            adapted["layers"][0]["weights"],
                            source["layers"][0]["weights"],
                        )
                    )
                self.assertTrue(
                    set(predict_method(adapted, self.test)).issubset(
                        set(source["classes"])
                    )
                )

    def test_adaptation_requires_valid_untampered_source_pool(self):
        for family, key in (("svm", "source_pool"), ("mlp", "replay_pool")):
            artifact = fit_method(family, self.source, self.source_labels, self.config)
            missing = copy.deepcopy(artifact)
            missing.pop(key)
            with self.subTest(family=family), self.assertRaisesRegex(
                ValueError, "pool"
            ):
                adapt_method(missing, self.target, self.target_labels)
            artifact[key]["features"][0][0] += 1
            with self.assertRaisesRegex(ValueError, "checksum"):
                adapt_method(artifact, self.target, self.target_labels)

    def test_safe_artifacts_reject_nonfinite_shapes_scales_and_unsupported_kernels(
        self,
    ):
        svm = fit_method("svm", self.source, self.source_labels, self.config)
        svm["kernel"] = "rbf"
        with self.assertRaisesRegex(ValueError, "linear"):
            validate_method_artifact(svm, 2)
        mlp = fit_method("mlp", self.source, self.source_labels, self.config)
        mlp["feature_transform"]["scale"][0] = 0
        with self.assertRaisesRegex(ValueError, "positive"):
            validate_method_artifact(mlp, 2)
        mlp["feature_transform"]["scale"][0] = 1
        mlp["layers"][0]["weights"][0][0] = float("inf")
        with self.assertRaisesRegex(ValueError, "nonfinite"):
            validate_method_artifact(mlp, 2)

    def test_serialized_models_survive_profile_selection_without_original_files(self):
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            selection = ModelSelection(root)
            for family in ("svm", "mlp"):
                artifact = fit_method(
                    family, self.source, self.source_labels, self.config
                )
                path = root / (family + ".json")
                path.write_text(json.dumps(artifact), encoding="utf-8")
                selected = selection.import_model(path)
                path.unlink()
                restored = selection.restore()
                self.assertEqual(restored.summary(), selected.summary())

    def test_training_validation_and_nonconverged_svm_fail_explicitly(self):
        with self.assertRaisesRegex(ValueError, "every class"):
            adapt_method(
                fit_method("svm", self.source, self.source_labels, self.config),
                self.target[:3],
                self.target_labels[:3],
            )
        with self.assertRaisesRegex(ValueError, "converge"):
            fit_method(
                "svm",
                self.source,
                self.source_labels,
                self.config,
                parameters={"max_iterations": 10, "tolerance": 1e-10},
            )
        with self.assertRaises(ValueError):
            fit_method(
                "mlp",
                self.source,
                self.source_labels,
                self.config,
                parameters={"hidden_units": 1000},
            )

    def test_unknown_optimizer_parameters_are_rejected_for_fit_and_adaptation(self):
        for family in ("lda", "svm", "mlp"):
            with self.assertRaisesRegex(ValueError, "Unknown optimizer"):
                fit_method(
                    family,
                    self.source,
                    self.source_labels,
                    self.config,
                    parameters={"typo": 1},
                )
            artifact = fit_method(family, self.source, self.source_labels, self.config)
            with self.assertRaisesRegex(ValueError, "Unknown optimizer"):
                adapt_method(
                    artifact, self.target, self.target_labels, parameters={"typo": 1}
                )

    def test_binary_lda_training_and_legacy_single_discriminant_both_work(self):
        selected = np.asarray(self.source_labels) != "finger_spread"
        artifact = fit_method(
            "lda",
            self.source[selected],
            list(np.asarray(self.source_labels)[selected]),
            self.config,
        )
        self.assertEqual(len(artifact["coefficients"]), 2)
        self.assertEqual(len(predict_method(artifact, self.source[:2])), 2)
        legacy = copy.deepcopy(artifact)
        legacy.pop("source_statistics")
        legacy["coefficients"] = [[0.0] * 10]
        legacy["intercepts"] = [1.0]
        self.assertEqual(
            predict_method(legacy, self.source[:2]), [legacy["classes"][1]] * 2
        )

    def test_invalid_lda_source_statistics_cannot_enter_adaptation(self):
        artifact = fit_method("lda", self.source, self.source_labels, self.config)
        artifact["source_statistics"]["covariances"][0][0][0] = -1e20
        with self.assertRaisesRegex(ValueError, "positive semidefinite"):
            adapt_method(artifact, self.target, self.target_labels)

    def test_measurement_labels_its_boundary(self):
        with measure_operation() as measurement:
            values = np.ones(1000)
            self.assertEqual(float(values.sum()), 1000)
        self.assertGreaterEqual(measurement["duration_seconds"], 0)
        self.assertGreater(measurement["python_tracked_peak_bytes"], 0)
        self.assertIn("not process RSS", measurement["memory_boundary"])
