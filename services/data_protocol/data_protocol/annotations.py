"""Bounded recording labels and session descriptors for safe JSON round trips."""

import copy
import json
import re
from uuid import UUID

ROLES = {"research", "source_train", "calibration", "test"}
SESSION_FIELDS = {
    "id",
    "participant_key",
    "status",
    "budget",
    "test_repetitions",
    "recording_ids",
    "calibration_recording_ids",
    "test_recording_ids",
    "placement_note",
}


def validate_annotations(value, sample_count, recording_id=None, participant_key=None):
    if value is None:
        return None
    if not isinstance(value, dict) or set(value) - {"segments", "session"}:
        raise ValueError("Invalid original annotations object")
    if len(json.dumps(value, allow_nan=False, separators=(",", ":")).encode()) > 262144:
        raise ValueError("Original annotations exceed 256 KiB")
    segments = value.get("segments")
    if not isinstance(segments, list) or len(segments) > 1000:
        raise ValueError("Original annotations require at most 1000 intervals")
    previous = 0
    for segment in segments:
        if not isinstance(segment, dict) or set(segment) != {
            "gesture",
            "start_sample",
            "end_sample",
            "role",
            "repetition",
        }:
            raise ValueError("Invalid original label interval fields")
        start, end = segment["start_sample"], segment["end_sample"]
        if (
            type(start) is not int
            or type(end) is not int
            or not previous <= start < end <= sample_count
        ):
            raise ValueError(
                "Original labels must be ordered, disjoint and within the signal"
            )
        if (
            not isinstance(segment["gesture"], str)
            or re.fullmatch(r"[A-Za-z0-9_-]{1,100}", segment["gesture"]) is None
            or not isinstance(segment["role"], str)
            or segment["role"] not in ROLES
        ):
            raise ValueError("Invalid gesture or annotation role")
        if (
            type(segment["repetition"]) is not int
            or not 1 <= segment["repetition"] <= 10000
        ):
            raise ValueError("Invalid repetition number")
        previous = end
    session = value.get("session")
    if session is not None:
        if not isinstance(session, dict) or set(session) != SESSION_FIELDS:
            raise ValueError("Invalid guided session descriptor fields")
        if not isinstance(session["id"], str):
            raise ValueError("Invalid session identity")
        UUID(session["id"])
        if not isinstance(session["status"], str) or session["status"] not in {
            "completed",
            "stopped",
            "failed",
            "interrupted",
        }:
            raise ValueError("Only terminal guided sessions may be synchronized")
        if (
            not isinstance(session["participant_key"], str)
            or not 1 <= len(session["participant_key"]) <= 100
            or (
                participant_key is not None
                and session["participant_key"] != participant_key
            )
        ):
            raise ValueError("Session participant does not match recording")
        for key, upper in (("budget", 3), ("test_repetitions", 5)):
            if type(session[key]) is not int or not 1 <= session[key] <= upper:
                raise ValueError("Invalid session repetition budget")
        if (
            not isinstance(session["placement_note"], str)
            or len(session["placement_note"]) > 1000
        ):
            raise ValueError("Invalid electrode placement note")
        for key in ("recording_ids", "calibration_recording_ids", "test_recording_ids"):
            ids = session[key]
            if (
                not isinstance(ids, list)
                or len(ids) > 120
                or any(not isinstance(identifier, str) for identifier in ids)
                or len(set(ids)) != len(ids)
            ):
                raise ValueError("Invalid session recording membership")
            for identifier in ids:
                UUID(identifier)
        all_ids = set(session["recording_ids"])
        calibration, test = set(session["calibration_recording_ids"]), set(
            session["test_recording_ids"]
        )
        if (
            not (calibration | test) <= all_ids
            or calibration & test
            or (recording_id is not None and recording_id not in all_ids)
        ):
            raise ValueError("Session membership is inconsistent")
        if (
            len(calibration) > 5 * session["budget"]
            or len(test) > 5 * session["test_repetitions"]
            or len(all_ids) > 5 * (session["budget"] + session["test_repetitions"])
        ):
            raise ValueError("Session membership exceeds declared repetition budgets")
        if session["status"] == "completed" and (
            not any(
                len(calibration) == count * session["budget"]
                and len(test) == count * session["test_repetitions"]
                for count in (3, 5)  # Preserve completed legacy sessions.
            )
            or calibration | test != all_ids
        ):
            raise ValueError(
                "Completed guided session requires every planned repetition"
            )
        if recording_id in calibration and any(
            segment["role"] != "calibration" for segment in segments
        ):
            raise ValueError("Session calibration membership conflicts with labels")
        if recording_id in test and any(
            segment["role"] != "test" for segment in segments
        ):
            raise ValueError("Session test membership conflicts with labels")
    return copy.deepcopy(value)


from typing import Literal
from pydantic import BaseModel, ConfigDict, Field


class OriginalLabel(BaseModel):
    model_config = ConfigDict(extra="forbid", strict=True)
    gesture: str = Field(pattern=r"^[A-Za-z0-9_-]{1,100}$")
    start_sample: int = Field(ge=0)
    end_sample: int = Field(ge=1)
    role: Literal["research", "source_train", "calibration", "test"]
    repetition: int = Field(ge=1, le=10000)


class GuidedSessionDescriptor(BaseModel):
    model_config = ConfigDict(extra="forbid", strict=True)
    id: str
    participant_key: str = Field(min_length=1, max_length=100)
    status: Literal["completed", "stopped", "failed", "interrupted"]
    budget: int = Field(ge=1, le=3)
    test_repetitions: int = Field(ge=1, le=5)
    recording_ids: list[str] = Field(max_length=120)
    calibration_recording_ids: list[str] = Field(max_length=120)
    test_recording_ids: list[str] = Field(max_length=120)
    placement_note: str = Field(max_length=1000)


class OriginalAnnotations(BaseModel):
    model_config = ConfigDict(extra="forbid", strict=True)
    segments: list[OriginalLabel] = Field(max_length=1000)
    session: GuidedSessionDescriptor | None = None
