import copy
import importlib.util
import json
from pathlib import Path
import tempfile
import unittest
import numpy as np
from myocontrol_runtime.four_channel import require_four_channel
from myocontrol_runtime.gestures import CLASSES
from myocontrol_runtime.processing.four_channel import (
    config,
    matrix,
    quiet_reference,
    rest_reference,
)
from myocontrol_runtime.research.db2_four_channel import (
    cascade,
    select_intervals,
    checksum,
    fit_models,
    adapt_models,
    export_models,
)
from myocontrol_runtime.recognition.classifier import Classifier
from myocontrol_runtime.research.methods import decision_scores
from myocontrol_runtime.signals import canonical

HERE = Path(__file__).parent / "fixtures" / "db2_reference"
spec = importlib.util.spec_from_file_location("pilot_oracle", HERE / "verify_pilot.py")
oracle = importlib.util.module_from_spec(spec)
spec.loader.exec_module(oracle)


def reference_models():
    result = {}
    for key, name in [("H", "offline_db2_4ch.json"), ("G", "offline_level_4ch.json")]:
        raw = json.loads((HERE / name).read_text())
        result[key] = dict(
            family="lda",
            classes=list(oracle.CLASSES),
            coefficients=raw["coefficients"],
            intercepts=raw["intercepts"],
            feature_config=config(key),
            experimental=True,
        )
    result["C"] = cascade(result["H"], result["G"])
    return result


class FourChannelTests(unittest.TestCase):
    def test_contract_rejects_all_alternatives(self):
        good = dict(
            channel_map=[0, 1, 2, 3],
            sample_rate_hz=1000,
            units="ADC counts",
            source_kind="device",
        )
        require_four_channel(good)
        for mapping in [
            None,
            [],
            [0],
            [0, 1],
            [0, 1, 2],
            [0, 1, 2, 3, 4],
            list(range(6)),
            [0, 1, 2, 2],
            [1, 0, 2, 3],
            [False, 1, 2, 3],
        ]:
            with self.subTest(mapping=mapping), self.assertRaises(ValueError):
                require_four_channel({**good, "channel_map": mapping})
        for field, value in [("sample_rate_hz", 2000), ("units", "unspecified")]:
            with self.assertRaises(ValueError):
                require_four_channel({**good, field: value})

    def test_all_35_oracle_windows_and_irregular_stream(self):
        signal, quiet = oracle.fixture()
        baseline = quiet_reference(quiet)
        expected = json.loads((HERE / "expected_fixture.json").read_text())
        np.testing.assert_allclose(
            baseline, expected["reference"], atol=1e-9, rtol=1e-9
        )
        models = reference_models()
        for key in ("H", "G"):
            values = matrix(signal, key, baseline)
            np.testing.assert_allclose(
                values, expected[key.lower()], atol=1e-9, rtol=1e-9
            )
            np.testing.assert_allclose(
                decision_scores(models[key], values),
                expected["scores_" + key.lower()],
                atol=1e-9,
                rtol=1e-9,
            )
        for key, body in models.items():
            model = Classifier.from_bytes(canonical(body).encode(), key)
            if model.requires_rest:
                model.set_rest(baseline)
            metadata = dict(
                channel_map=[0, 1, 2, 3],
                sample_rate_hz=1000,
                units="ADC counts",
                source_kind="device",
            )
            model.prepare(metadata)
            whole = model.feed(signal)
            model.prepare(metadata)
            chunked = []
            position = 0
            for size in [1, 37, 201, 999, 41, 7, 3000]:
                chunked.extend(model.feed(signal[position : position + size]))
                position += size
            self.assertEqual(
                [p["gesture"] for p in whole], [p["gesture"] for p in chunked]
            )
            self.assertEqual(
                [p["start_sample"] for p in whole], list(range(0, 3500, 100))
            )
            self.assertEqual(
                [oracle.CLASSES.index(p["gesture"]) for p in whole],
                expected["labels_" + key.lower()],
            )

    def test_rest_trim_and_missing_rest(self):
        _, quiet = oracle.fixture()
        np.testing.assert_allclose(
            rest_reference(quiet), quiet_reference(quiet[500:-500])
        )
        self.assertEqual(matrix(quiet[500:-500]).shape, (89, 20))
        model = Classifier.from_bytes(canonical(reference_models()["G"]).encode(), "G")
        with self.assertRaises(ValueError):
            model.prepare(
                dict(
                    channel_map=[0, 1, 2, 3],
                    sample_rate_hz=1000,
                    units="ADC counts",
                    source_kind="device",
                )
            )
        for invalid in [np.zeros((10000, 4)), quiet[:9000], np.full((10000, 4), 1023)]:
            with self.assertRaises(ValueError):
                rest_reference(invalid)

    def test_contiguous_selection(self):
        y = []
        r = []
        for rep in range(1, 7):
            for code in [0, 5, 0, 6, 0, 13, 0, 14, 0]:
                y.extend([code] * 20)
                r.extend([rep] * 20)
        selected, excluded = select_intervals(y, r)
        self.assertEqual(len(selected), 30)
        self.assertEqual(excluded, [])
        self.assertEqual(selected[0]["start"], 0)
        y[25] = 0
        with self.assertRaises(ValueError):
            select_intervals(y, r)
        selected, excluded = select_intervals(y, r, strict=False)
        self.assertEqual(len(selected), 25)
        self.assertEqual(len(excluded), 1)

    def test_personalisation_immutable_and_export_roundtrip(self):
        rng = np.random.default_rng(7)
        trials = []
        for rep in range(1, 7):
            for i, code in enumerate(CLASSES):
                x = rng.normal(size=(900, 4)) * np.array([1 + i, 2, 3 - i * 0.5, 1])
                trials.append(
                    dict(
                        id=f"{rep}-{code}",
                        subject=1,
                        repetition=rep,
                        gesture=code,
                        H=matrix(x),
                        G=matrix(x, "G", np.ones(4)),
                        prepared=x,
                        source_sha256="0" * 64,
                        start=0,
                        stop=1800,
                        windows=8,
                    )
                )
        models = fit_models(trials, extras=False)
        before = checksum(models)
        for k in (1, 2, 3):
            adapted = adapt_models(
                models, [t for t in trials if t["repetition"] in range(2, k + 2)], k
            )
            self.assertEqual(checksum(models), before)
            self.assertNotEqual(checksum(adapted), before)
            for model in adapted.values():
                Classifier.from_bytes(canonical(model).encode(), "adapted")
        broken = copy.deepcopy(models["C"])
        broken["components"]["H"]["intercepts"][0] += 1
        with self.assertRaises(ValueError):
            Classifier.from_bytes(canonical(broken).encode(), "bad")

    def test_desktop_package_personalisation_with_independent_rest(self):
        from myocontrol_runtime.engine import Engine
        from myocontrol_runtime.research.extensions import register_package_bytes
        import uuid

        rng = np.random.default_rng(42)
        trials = []
        for rep in range(1, 7):
            for index, code in enumerate(CLASSES):
                values = rng.normal(size=(900, 4)) * np.array([index + 1, 2, 3, 1])
                trials.append(
                    dict(
                        id=str(uuid.uuid4()),
                        subject=1,
                        repetition=rep,
                        gesture=code,
                        H=matrix(values),
                        G=matrix(values, "G", np.ones(4)),
                        prepared=values,
                        source_sha256="0" * 64,
                        start=(rep * 3 + index) * 2000,
                        stop=(rep * 3 + index) * 2000 + 1800,
                        windows=8,
                    )
                )
        with tempfile.TemporaryDirectory() as temporary:
            root = Path(temporary)
            engine = Engine(root / "profile", lambda *_: None)
            engine.sync.close()
            try:
                export_models(
                    fit_models(trials, extras=False), trials, [], [], root / "packages"
                )
                models = [
                    register_package_bytes(engine.research, p.read_bytes())
                    for p in (root / "packages").glob("db2-*.json")
                ]
                metadata = dict(
                    sample_rate_hz=1000,
                    channel_map=[0, 1, 2, 3],
                    units="ADC counts",
                    source_kind="device",
                    source_name="BITalino",
                    source_version="test",
                )
                ids = {"calibration": [], "test": []}
                session = str(uuid.uuid4())
                for role, count in [("calibration", 3), ("test", 2)]:
                    for rep in range(1, count + 1):
                        for code in CLASSES:
                            recording = engine.store.create(
                                metadata, "target-P", "calibration", code
                            )
                            engine.store.append(
                                recording,
                                0,
                                rng.integers(490, 535, (6000, 4))
                                .astype(float)
                                .tolist(),
                            )
                            engine.store.finish(recording, "completed", "test")
                            engine.research.registry.put(
                                "annotations",
                                dict(
                                    id=recording,
                                    session_id=session,
                                    segments=[
                                        dict(
                                            role=role,
                                            repetition=rep,
                                            gesture=code,
                                            start_sample=0,
                                            end_sample=6000,
                                        )
                                    ],
                                ),
                            )
                            ids[role].append(recording)
                dataset = engine.research.create_dataset(
                    "Frozen target", ids["calibration"], ids["test"]
                )
                gated = next(
                    m
                    for m in models
                    if m["artifact"]["feature_config"]["version"]
                    == "relative-log-rms-4ch-v1"
                )
                with self.assertRaises(ValueError):
                    engine.run_research(
                        dataset["id"], "personalised", 2, source_model_id=gated["id"]
                    )
                rest = engine.store.create(metadata, "target-P", "research", None)
                engine.store.append(
                    rest, 0, rng.integers(508, 517, (10000, 4)).astype(float).tolist()
                )
                engine.store.finish(rest, "completed", "test")
                engine.use_rest_reference(rest, "target-P", "placement-1", "COM7")
                reference_status = engine.status()["rest_reference"]
                self.assertEqual(reference_status["recording_id"], rest)
                self.assertNotIn("baseline", reference_status)
                engine.use_research_model(gated["id"])
                self.assertTrue(engine.status()["model"]["rest_ready"])
                self.assertEqual(engine.status()["rest_reference"], reference_status)
                test_dataset = engine.research.create_dataset(
                    "Test only", [], ids["test"], test_only=True
                )
                for source in models:
                    before = copy.deepcopy(
                        engine.research.registry.get("models", source["id"])
                    )
                    result = engine.run_research(
                        dataset["id"], "personalised", 2, source_model_id=source["id"]
                    )
                    self.assertEqual(result["result"]["metrics"]["test_windows"], 490)
                    self.assertEqual(result["run"]["target_participant_key"], dataset["participant_key"])
                    self.assertEqual(result["model"]["parent_model_id"], source["id"])
                    self.assertEqual(
                        engine.research.registry.get("models", source["id"]), before
                    )
                    self.assertEqual(
                        len(result["result"]["calibration_recording_ids"]), 10
                    )
                    evaluated = engine.evaluate_research_model(
                        test_dataset["id"], result["model"]["id"]
                    )
                    self.assertEqual(
                        evaluated["result"]["metrics"], result["result"]["metrics"]
                    )
                engine.clear_rest_reference()
                self.assertIsNone(engine.status()["rest_reference"])
                normalized = next(
                    item for item in engine.research.registry.list("datasets")
                    if item.get("feature_contract", {}).get("preprocessing")
                    == "window-dc-common-rms-v1"
                    and item.get("participant_key") == "target-P"
                )
                target = engine.run_research(normalized["id"], "target_only", 2)
                self.assertEqual(target["run"]["status"], "succeeded")
                self.assertTrue(target["model"]["artifact"]["experimental"])
                self.assertIsNone(target["model"]["parent_model_id"])
                self.assertEqual(target["result"]["metrics"]["test_windows"], 490)
                self.assertEqual(
                    set(target["result"]["test_recording_ids"]), set(ids["test"])
                )
                engine.use_research_model(target["model"]["id"])
                evaluated = engine.evaluate_research_model(test_dataset["id"], target["model"]["id"])
                self.assertEqual(evaluated["result"]["calibration_recording_ids"], [])
                self.assertEqual(evaluated["result"]["metrics"], target["result"]["metrics"])
                with self.assertRaises(ValueError):
                    engine.run_research(
                        dataset["id"], "personalised", 2, source_model_id=gated["id"]
                    )
            finally:
                engine.close()


if __name__ == "__main__":
    unittest.main()
