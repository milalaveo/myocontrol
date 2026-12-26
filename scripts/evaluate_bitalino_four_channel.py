"""Evaluate 25 explicitly labelled BITalino trials plus a separate 10 s rest export."""

import argparse
import json
from pathlib import Path
import sys

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "local-runtime"))
import numpy as np
from myocontrol_runtime.signals import read_signal, signal_digest
from myocontrol_runtime.four_channel import signal_qc
from myocontrol_runtime.processing.four_channel import matrix, rest_reference
from myocontrol_runtime.research.db2_four_channel import (
    NAMES,
    CLASSES,
    rows,
    write_json,
)
from myocontrol_runtime.research.four_channel_evaluation import (
    evaluate_conditions,
    save_results,
)
from myocontrol_runtime.recognition.classifier import Classifier
from myocontrol_runtime.signals import canonical


def load_export(path):
    metadata, samples, body = read_signal(path, include_document=True)
    if (
        body.get("format") != "myocontrol-signal-v1"
        or body.get("source_kind") != "device"
        or body.get("status") != "completed"
    ):
        raise ValueError(f"{path}: need a completed device export")
    if not body.get("recording_id") or not body.get("participant_key"):
        raise ValueError("Missing explicit recording/participant identity")
    if signal_digest(metadata, [samples]) != body.get("original_sha256"):
        raise ValueError(f"{path}: signal checksum mismatch")
    values = signal_qc(samples, adc=True)
    return body, values


def load_session(directory, rest_path):
    rest, quiet = load_export(rest_path)
    if rest.get("segments") or rest.get("gesture") is not None:
        raise ValueError("The separate rest reference cannot contain labelled trials")
    baseline = rest_reference(quiet)
    ids = {rest["recording_id"]}
    hashes = {rest["original_sha256"]}
    trials = []
    sessions = set()
    keys = set()
    for path in sorted(Path(directory).glob("*.json")):
        if path.resolve() == Path(rest_path).resolve():
            continue
        body, values = load_export(path)
        segments = body.get("segments", [])
        if len(segments) != 1 or values.shape != (6000, 4):
            raise ValueError(f"{path}: exactly one 6 s labelled trial is required")
        segment = segments[0]
        role = segment.get("role")
        rep = segment.get("repetition")
        gesture = segment.get("gesture")
        if (
            role not in {"calibration", "test"}
            or type(rep) is not int
            or rep not in range(1, 4 if role == "calibration" else 3)
        ):
            raise ValueError("Use segment role/repetition from accepted guided trials")
        if (
            segment.get("start_sample") != 0
            or segment.get("end_sample") != 6000
            or gesture not in CLASSES
            or body.get("gesture") != gesture
        ):
            raise ValueError("Trial boundaries or gesture are inconsistent")
        if body["participant_key"] != rest["participant_key"] or not body.get(
            "session_id"
        ):
            raise ValueError(
                "Trials require one participant and an explicit guided session"
            )
        key = (role, rep, gesture)
        if (
            key in keys
            or body["recording_id"] in ids
            or body["original_sha256"] in hashes
        ):
            raise ValueError("Duplicate trial identity, role or signal content")
        keys.add(key)
        ids.add(body["recording_id"])
        hashes.add(body["original_sha256"])
        sessions.add(body["session_id"])
        trials.append(
            dict(
                id=body["recording_id"],
                subject=body["participant_key"],
                role=role,
                repetition=rep,
                gesture=gesture,
                source_sha256=body["original_sha256"],
                H=matrix(values[500:-500]),
                G=matrix(values[500:-500], "G", baseline),
            )
        )
    expected = {
        (role, rep, c)
        for role, reps in [("calibration", range(1, 4)), ("test", range(1, 3))]
        for rep in reps
        for c in CLASSES
    }
    if keys != expected or len(sessions) != 1:
        raise ValueError(
            "Need 15 calibration and 10 test trials in one session, plus separate rest"
        )
    return trials, rest, next(iter(sessions))


if __name__ == "__main__":
    p = argparse.ArgumentParser(description=__doc__)
    for key in ("packages", "session", "rest", "out"):
        p.add_argument("--" + key, type=Path, required=True)
    p.add_argument("--budgets", default="1,2,3")
    p.add_argument("--seed", type=int, default=7)
    p.add_argument(
        "--setup",
        required=True,
        help="Explicit electrode-placement identity shared by these recordings",
    )
    p.add_argument("--hand", choices=["left", "right"], default="right")
    a = p.parse_args()
    if a.out.exists():
        p.error("Choose a new output directory")
    trials, rest, session = load_session(a.session, a.rest)
    models = {}
    for key, (identifier, _) in NAMES.items():
        package = json.loads(
            (a.packages / (identifier + ".json")).read_text(encoding="utf-8")
        )
        models[key] = package["model"]["artifact"]
        Classifier.from_bytes(canonical(models[key]).encode(), identifier)
    calibration = [t for t in trials if t["role"] == "calibration"]
    test = [t for t in trials if t["role"] == "test"]
    predictions, results = evaluate_conditions(
        models,
        calibration,
        test,
        rest["participant_key"],
        a.seed,
        tuple(map(int, a.budgets.split(","))),
    )
    split = dict(
        session_id=session,
        setup=a.setup,
        hand=a.hand,
        rest_id=rest["recording_id"],
        rest_sha256=rest["original_sha256"],
        calibration_ids=[t["id"] for t in calibration],
        test_ids=[t["id"] for t in test],
    )
    save_results(a.out, predictions, results, split, rows(trials), [], a.seed)
    write_json(
        a.out / "training_manifest.json",
        dict(
            protocol="DB2-to-BITalino-single-session",
            seed=a.seed,
            split=split,
            rest_cost_seconds=10,
            calibration_windows={1: 245, 2: 490, 3: 735},
            test_windows=490,
        ),
    )
    (a.out / "report_ru.md").write_text(
        "DB2 → BITalino: одна размеченная сессия одного человека.\nСравнения и отрицательные результаты сохранены в summary.csv и paired_differences.csv.\nВыводы не распространяются на других людей или установки электродов.\n",
        encoding="utf-8",
    )
