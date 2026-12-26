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
    raise ValueError(
        "Historical demo generation is archived; test fixtures live outside the runtime"
    )


def demo_dataset(repetitions):
    raise ValueError("Historical demo datasets are archived")
