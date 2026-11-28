"""Deterministic synthetic engineering data, never represented as measured EMG."""

import hashlib
import uuid

import numpy as np

from ..signals import canonical, signal_digest
from .lda import CLASSES, feature_contract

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
        "channel_map": [0, 1],
        "units": "synthetic amplitude",
        "source_kind": "synthetic",
        "source_name": "MyoControl research demo",
        "source_version": DEMO_VERSION,
    }
    time = np.arange(4000, dtype=np.float64) / 1000
    amplitudes = {
        "rest": [0.15, 0.12],
        "fist": [1.6, 0.45],
        "finger_spread": [0.4, 1.5],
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
        "channels": 2,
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
