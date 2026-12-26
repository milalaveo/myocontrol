"""Four-channel generated fixtures, exclusively for isolated automated tests."""

import json
from functools import lru_cache
from myocontrol_runtime.research.lda import SOFTWARE_VERSION, windows

"""Deterministic synthetic engineering data, never represented as measured EMG."""

import hashlib
import uuid

import numpy as np

from myocontrol_runtime.signals import canonical, signal_digest
from myocontrol_runtime.research.lda import CLASSES, feature_contract

NAMESPACE = uuid.UUID("863ddf89-057a-4279-91f7-b9b129d6f4c2")
DEMO_VERSION = "synthetic-research-v1"
DEMO_CREATED_AT = "2026-11-28T00:00:00+00:00"


def stable_id(value):
    return str(uuid.uuid5(NAMESPACE, value))


def checksum(body):
    return hashlib.sha256(canonical(body).encode()).hexdigest()


def generate_repetitions():
    metadata = {
        "sample_rate_hz": 1000.0,
        "channel_map": [0, 1, 2, 3],
        "units": "dataset-native",
        "source_kind": "synthetic",
        "source_name": "MyoControl research demo",
        "source_version": DEMO_VERSION,
    }
    time = np.arange(4000, dtype=np.float64) / 1000
    amplitudes = {
        "rest": [0.15, 0.12, 0.13, 0.16],
        "fist": [1.6, 0.45, 0.8, 0.3],
        "finger_spread": [0.4, 1.5, 0.35, 0.9],
        "wrist_flexion": [0.8, 0.3, 1.8, 0.2],
        "wrist_extension": [0.2, 0.8, 0.3, 1.8],
    }
    for participant_index, participant in enumerate(
        ["demo-source-01", "demo-source-02", "demo-target-01"]
    ):
        for gesture_index, gesture in enumerate(CLASSES):
            for repetition in range(1, 6 if participant_index == 2 else 5):
                role = (
                    "source_train"
                    if participant_index < 2
                    else "calibration" if repetition <= 3 else "test"
                )
                identity = f"{DEMO_VERSION}:{participant}:{gesture}:{repetition}"
                seed = int.from_bytes(
                    hashlib.sha256(identity.encode()).digest()[:8], "big"
                )
                rng = np.random.default_rng(seed)
                gain = 1 + participant_index * 0.1 + rng.normal(0, 0.03)
                samples = []
                for channel, amplitude in enumerate(amplitudes[gesture]):
                    envelope = 1 + 0.12 * np.sin(2 * np.pi * 1.3 * time + repetition)
                    carrier = np.sin(
                        2 * np.pi * (67 + channel * 19) * time + rng.uniform(0, 6)
                    ) + 0.4 * np.sin(2 * np.pi * 131 * time)
                    samples.append(
                        gain * amplitude * envelope * carrier
                        + rng.normal(0, 0.08, len(time))
                    )
                values = np.round(np.column_stack(samples), 6).tolist()
                yield {
                    "id": stable_id(identity),
                    "participant_key": participant,
                    "gesture": gesture,
                    "role": role,
                    "repetition": repetition,
                    "metadata": dict(metadata),
                    "samples": values,
                    "sha256": signal_digest(metadata, [values]),
                }


def demo_dataset(repetitions):
    members = [
        {
            "recording_id": row["id"],
            "participant_key": row["participant_key"],
            "gesture": row["gesture"],
            "role": row["role"],
            "repetition": row["repetition"],
            "sha256": row["sha256"],
            "source_start_sample": 0,
            "source_end_sample": len(row["samples"]),
        }
        for row in repetitions
    ]
    calibration = [
        row["recording_id"] for row in members if row["role"] == "calibration"
    ]
    tests = [row["recording_id"] for row in members if row["role"] == "test"]
    body = {
        "id": stable_id(DEMO_VERSION + ":dataset"),
        "name": "Synthetic EMG research demo",
        "source_kind": "synthetic",
        "participant_key": "demo-target-01",
        "target_participant_key": "demo-target-01",
        "target_participant_id": stable_id("demo-target-01"),
        "classes": CLASSES,
        "channels": 4,
        "sample_rate_hz": 1000,
        "feature_contract": feature_contract(repetitions[0]["metadata"]),
        "source_participants": 2,
        "calibration_repetitions": 3,
        "test_repetitions": 2,
        "source_recording_ids": [
            row["recording_id"] for row in members if row["role"] == "source_train"
        ],
        "calibration_recording_ids": calibration,
        "test_recording_ids": tests,
        "test_recording_id": tests[0],
        "recording_ids": [row["recording_id"] for row in members],
        "members": members,
        "created_at": DEMO_CREATED_AT,
        "description": "Synthetic engineering demo; recognition metrics do not describe measured EMG performance.",
        "protocol_version": DEMO_VERSION,
    }
    return {**body, "sha256": checksum(body)}


def build_demo_package(family="lda"):
    from myocontrol_runtime.research.methods import fit_method

    recordings = list(generate_repetitions())
    dataset = demo_dataset(recordings)
    source = [row for row in recordings if row["role"] == "source_train"]
    features = [windows(row["samples"], dataset["feature_contract"]) for row in source]
    labels = [row["gesture"] for row, matrix in zip(source, features) for _ in matrix]
    artifact = fit_method(
        family, np.concatenate(features), labels, dataset["feature_contract"]
    )
    suffix = "" if family == "lda" else ":" + family
    source_run_id, model_id = stable_id("demo-source-run-v1" + suffix), stable_id(
        "demo-source-model-v1" + suffix
    )
    artifact["training"] = {
        **artifact.get("training", {}),
        "kind": "source-only-research-v1",
        "seed": 7,
        "software_version": SOFTWARE_VERSION,
        "fit_roles": ["source_train"],
        "source_recording_ids": dataset["source_recording_ids"],
        "manifest_sha256": dataset["sha256"],
    }
    run = {
        "id": source_run_id,
        "name": "Bundled synthetic source " + family.upper(),
        "kind": "source_train",
        "family": family,
        "condition": "source_only",
        "execution_location": "local_workstation",
        "dataset_id": dataset["id"],
        "manifest_id": dataset["id"],
        "manifest_sha256": dataset["sha256"],
        "target_participant_id": None,
        "target_participant_key": None,
        "budget": 0,
        "calibration_subset_id": None,
        "parent_model_id": None,
        "evaluated_model_id": None,
        "feature_contract": dataset["feature_contract"],
        "parameters": {"shrinkage": 0.1, "trim_seconds": 0.5},
        "seed": 7,
        "software_version": SOFTWARE_VERSION,
        "status": "succeeded",
        "created_at": DEMO_CREATED_AT,
        "started_at": DEMO_CREATED_AT,
        "completed_at": DEMO_CREATED_AT,
        "error": None,
        "model_id": model_id,
        "result_id": None,
        "source_kind": "synthetic",
    }
    model = {
        "id": model_id,
        "name": "Demo source " + family.upper() + " · 4 channels",
        "run_id": source_run_id,
        "family": family,
        "condition": "source_only",
        "parent_model_id": None,
        "calibration_subset_id": None,
        "dataset_id": dataset["id"],
        "feature_contract": dataset["feature_contract"],
        "classes": artifact["classes"],
        "adaptation_method": "none",
        "source_kind": "synthetic",
        "created_at": DEMO_CREATED_AT,
        "artifact": artifact,
        "sha256": checksum(artifact),
    }
    return {
        "format": "myocontrol-demo-source-v1",
        "dataset": dataset,
        "run": run,
        "model": model,
    }


@lru_cache(maxsize=3)
def fixture_package(family):
    return build_demo_package(family)


def prepare_fixture(self):
    if hasattr(self, "research"):
        self = self.research
    BUNDLED_SOURCE_JSON = json.dumps(fixture_package("lda"))

    package = json.loads(BUNDLED_SOURCE_JSON)
    repetitions = list(generate_repetitions())
    dataset = demo_dataset(repetitions)
    if (
        dataset != package["dataset"]
        or checksum(package["model"]["artifact"]) != package["model"]["sha256"]
    ):
        raise ValueError("Bundled demo package integrity check failed")
    for row in repetitions:
        try:
            existing = self.store.get(row["id"])
        except ValueError:
            existing = None
        if existing:
            if existing["status"] != "completed":
                prefix = [
                    sample for chunk in self.store.chunks(row["id"]) for sample in chunk
                ]
                if (
                    existing["metadata"] != row["metadata"]
                    or existing["participant_key"] != row["participant_key"]
                    or prefix != row["samples"][: len(prefix)]
                    or len(prefix) > len(row["samples"])
                ):
                    raise ValueError(
                        "A partial demo recording conflicts with its reproducible source"
                    )
                with self.store.connect() as connection:
                    connection.execute(
                        "UPDATE recordings SET status='recording',ended_at=NULL,sha256=NULL,reason=NULL WHERE id=?",
                        (row["id"],),
                    )
                for start in range(len(prefix), len(row["samples"]), 1000):
                    self.store.append(
                        row["id"], start, row["samples"][start : start + 1000]
                    )
                self.store.finish(
                    row["id"], "completed", "Recovered synthetic research demo"
                )
            elif existing["sha256"] != row["sha256"]:
                raise ValueError(
                    "A demo recording conflicts with an existing local identity"
                )
        else:
            with self.store.connect() as connection:
                connection.execute(
                    "INSERT INTO recordings(id,metadata,participant_key,purpose,gesture,created_at,status) VALUES (?,?,?,?,?,?,'recording')",
                    (
                        row["id"],
                        canonical(row["metadata"]),
                        row["participant_key"],
                        "calibration",
                        row["gesture"],
                        DEMO_CREATED_AT,
                    ),
                )
            for start in range(0, len(row["samples"]), 1000):
                self.store.append(
                    row["id"], start, row["samples"][start : start + 1000]
                )
            self.store.finish(row["id"], "completed", "Synthetic research demo")
        annotation = {
            "id": row["id"],
            "session_id": stable_id("demo-session:" + row["participant_key"]),
            "segments": [
                {
                    "gesture": row["gesture"],
                    "start_sample": 0,
                    "end_sample": len(row["samples"]),
                    "repetition": row["repetition"],
                    "role": row["role"],
                }
            ],
        }
        try:
            previous_annotation = self.registry.get("annotations", row["id"])
        except ValueError:
            previous_annotation = None
        upgrade_session = (
            previous_annotation is not None
            and "session_id" not in previous_annotation
            and previous_annotation["segments"] == annotation["segments"]
        )
        self.registry.put("annotations", annotation, replace=upgrade_session)
    for participant in sorted({row["participant_key"] for row in repetitions}):
        rows = [row for row in repetitions if row["participant_key"] == participant]
        self.registry.put(
            "sessions",
            {
                "id": stable_id("demo-session:" + participant),
                "name": "Synthetic demo · " + participant,
                "participant_key": participant,
                "source_kind": "synthetic",
                "status": "completed",
                "phase": "completed",
                "recording_ids": [row["id"] for row in rows],
                "calibration_recording_ids": [
                    row["id"] for row in rows if row["role"] == "calibration"
                ],
                "test_recording_ids": [
                    row["id"] for row in rows if row["role"] == "test"
                ],
                "source_recording_ids": [
                    row["id"] for row in rows if row["role"] == "source_train"
                ],
                "created_at": DEMO_CREATED_AT,
                "completed_at": DEMO_CREATED_AT,
                "protocol_version": "synthetic-research-v1",
                "message": "Synthetic engineering session; no hardware was used",
            },
        )
    self.registry.put("datasets", dataset)
    self._save_model(package["model"])
    self.registry.put("runs", package["run"])
    BUNDLED_METHODS_JSON = json.dumps([fixture_package("svm"), fixture_package("mlp")])

    for body in json.loads(BUNDLED_METHODS_JSON):
        if (
            body["dataset"] != dataset
            or checksum(body["model"]["artifact"]) != body["model"]["sha256"]
        ):
            raise ValueError("Bundled method source package integrity check failed")
        self._save_model(body["model"])
        self.registry.put("runs", body["run"])
    return self.library()
