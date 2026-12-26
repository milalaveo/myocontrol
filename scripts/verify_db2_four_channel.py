"""Verify trained packages against offline, streaming, replay and reimport paths."""

import argparse
import json
from pathlib import Path
import sys
import tempfile
from unittest.mock import patch
import numpy as np

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "local-runtime"))
from myocontrol_runtime.research.db2_four_channel import (
    load_db2,
    NAMES,
    predict,
    write_json,
    checksum,
)
from myocontrol_runtime.processing.four_channel import quiet_reference
from myocontrol_runtime.recognition.classifier import Classifier
from myocontrol_runtime.research.extensions import register_package_bytes
from myocontrol_runtime.engine import Engine
from myocontrol_runtime.signals import canonical, read_signal


def main():
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument("--packages", type=Path, required=True)
    p.add_argument("--db2", type=Path, required=True)
    p.add_argument("--out", type=Path, required=True)
    p.add_argument("--signal", type=Path)
    a = p.parse_args()
    trials, _, _ = load_db2(a.db2, [1])
    baseline = quiet_reference(
        next(t for t in trials if t["gesture"] == "rest" and t["repetition"] == 1)[
            "prepared"
        ]
    )
    report = {"hardware_test": False, "window_accumulation_ms": 200, "results": {}}
    with tempfile.TemporaryDirectory() as temporary:
        emitted = []
        engine = Engine(temporary, lambda event, data: emitted.append((event, data)))
        engine.sync.close()
        try:
            for key, (identifier, _) in NAMES.items():
                payload = (a.packages / (identifier + ".json")).read_bytes()
                model = register_package_bytes(engine.research, payload)
                register_package_bytes(engine.research, payload)
                body = model["artifact"]
                latencies = []
                count = 0
                for trial in trials:
                    expected = predict(body, trial, key)
                    loaded = Classifier.from_bytes(canonical(body).encode(), identifier)
                    loaded.set_rest(baseline)
                    meta = dict(
                        sample_rate_hz=1000,
                        channel_map=[0, 1, 2, 3],
                        units="dataset-native",
                        source_kind="dataset",
                        source_name="DB2 validation",
                        source_version="1",
                    )
                    loaded.prepare(meta)
                    actual = []
                    for start in range(0, 900, 73):
                        actual.extend(
                            loaded.feed(trial["prepared"][start : start + 73])
                        )
                    assert [p["gesture"] for p in actual] == expected
                    latencies.extend(p["processing_ms"] for p in actual)
                    count += len(actual)
                    record = engine.store.create(meta, "S1")
                    engine.store.append(record, 0, trial["prepared"].tolist())
                    row = engine.store.finish(record, "completed", "test")
                    engine.classifier = loaded
                    loaded.prepare(meta)
                    emitted.clear()
                    with patch.object(engine.stop_event, "wait", return_value=False):
                        engine.replay(row, True)
                    commands = [
                        d["gesture"] for event, d in emitted if event == "prediction"
                    ]
                    if not commands:
                        raise AssertionError("Replay emitted no predictions")
                    assert commands == expected, (key, commands, expected)
                report["results"][key] = dict(
                    windows=count,
                    missed_windows=0,
                    median_processing_ms=float(np.median(latencies)),
                    p95_processing_ms=float(np.percentile(latencies, 95)),
                    package_sha256=checksum(json.loads(payload)),
                    offline_stream_replay_equal=True,
                    reimport_idempotent=True,
                )
            if a.signal:
                meta, values = read_signal(a.signal)
                # This unlabelled development trace is never a rest reference or accuracy test.
                report["unlabelled_signal"] = dict(
                    samples=len(values),
                    channels=len(meta["channel_map"]),
                    accuracy=None,
                    used_for_training=False,
                    used_as_rest=False,
                )
                for key in ("H", "svm", "mlp"):
                    body = json.loads(
                        (a.packages / (NAMES[key][0] + ".json")).read_text(
                            encoding="utf-8"
                        )
                    )["model"]["artifact"]
                    model = Classifier.from_bytes(canonical(body).encode(), key)
                    model.prepare(meta)
                    predictions = model.feed(values)
                    report["unlabelled_signal"][key] = dict(
                        windows=len(predictions),
                        class_counts={
                            c: sum(p["gesture"] == c for p in predictions)
                            for c in model.classes
                        },
                    )
            report["registered_models"] = len(engine.research.library()["models"])
        finally:
            engine.close()
    write_json(a.out, report)
    print(json.dumps(report, indent=2))


if __name__ == "__main__":
    main()
