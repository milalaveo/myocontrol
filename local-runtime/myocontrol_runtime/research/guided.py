"""Interruptible guided collection with separate calibration and test repetitions."""

import copy
import threading
import uuid

from ..storage.store import now
from .lda import CLASSES

MAX_SESSION_ATTEMPTS = 120


class GuidedCalibration:
    def __init__(self, engine):
        self.engine = engine
        self.thread = None
        self.cancelled = threading.Event()
        self.review_ready = threading.Event()
        self.review_action = None
        self.session = engine.research.registry.find(
            "sessions", protocol_version="guided-whole-repetitions-v1"
        )

    @property
    def active(self):
        return self.thread is not None and self.thread.is_alive()

    def status(self):
        with self.engine.lock:
            return copy.deepcopy(self.session)

    def update(self, **changes):
        with self.engine.lock:
            self.session.update(changes)
            self.engine.research.registry.put("sessions", self.session, replace=True)
            snapshot = copy.deepcopy(self.session)
        self.engine.emit("calibration", snapshot)
        self.engine.emit("status", self.engine.status())

    def start(
        self,
        address,
        participant_key,
        budget=1,
        test_repetitions=2,
        channels=None,
        duration_seconds=6,
        rest_seconds=3,
        prepare_seconds=3,
        placement_note="",
        review_each_repetition=False,
        test_only=False,
    ):
        self.engine.require_idle()
        if not isinstance(address, str) or not address.strip():
            raise ValueError("Select a paired sensor before guided collection")
        if (
            not isinstance(participant_key, str)
            or not 1 <= len(participant_key.strip()) <= 100
        ):
            raise ValueError("Enter a participant pseudonym")
        if type(test_only) is not bool:
            raise ValueError("Test-only must be a boolean")
        if test_only:
            budget = 0
        if type(budget) is not int or budget not in ({0} if test_only else {1, 2, 3}):
            raise ValueError(
                "Calibration budget must be 1, 2 or 3 repetitions per gesture"
            )
        if type(test_repetitions) is not int or not 1 <= test_repetitions <= 5:
            raise ValueError("Choose 1–5 independent test repetitions per gesture")
        channels = [0, 1, 2, 3] if channels is None else channels
        if (
            not isinstance(channels, list)
            or channels != [0, 1, 2, 3]
            or any(
                type(channel) is not int or channel not in range(6)
                for channel in channels
            )
            or len(set(channels)) != len(channels)
        ):
            raise ValueError("Requires four physical inputs A1?A4")
        if type(duration_seconds) is not int or not 2 <= duration_seconds <= 30:
            raise ValueError("Guided repetitions must last 2–30 seconds")
        if any(
            type(value) is not int or not 0 <= value <= 30
            for value in [rest_seconds, prepare_seconds]
        ):
            raise ValueError("Preparation and rest must last 0–30 seconds")
        if not isinstance(placement_note, str) or len(placement_note) > 1000:
            raise ValueError("Electrode placement note must not exceed 1000 characters")
        if type(review_each_repetition) is not bool:
            raise ValueError("Per-repetition review must be enabled or disabled")
        self.cancelled.clear()
        self.review_ready.clear()
        self.review_action = None
        self.session = {
            "id": str(uuid.uuid4()),
            "name": ("Test session · " if test_only else "Guided calibration · ") + participant_key.strip(),
            "participant_key": participant_key.strip(),
            "status": "running",
            "phase": "prepare",
            "gesture": CLASSES[0],
            "role": "test" if test_only else "calibration",
            "repetition": 1,
            "step": 1,
            "total_steps": len(CLASSES) * (budget + test_repetitions),
            "remaining_seconds": prepare_seconds,
            "recording_ids": [],
            "attempt_recording_ids": [],
            "rejected_recording_ids": [],
            "review_each_repetition": review_each_repetition,
            "review_recording_id": None,
            "review_can_accept": False,
            "attempt": 1,
            "calibration_recording_ids": [],
            "test_recording_ids": [],
            "dataset_id": None,
            "message": "Prepare for guided recording",
            "budget": budget,
            "test_only": test_only,
            "test_repetitions": test_repetitions,
            "channels": list(channels),
            "sample_rate_hz": 1000,
            "duration_seconds": duration_seconds,
            "rest_seconds": rest_seconds,
            "prepare_seconds": prepare_seconds,
            "placement_note": placement_note.strip(),
            "label_source": "Operator-followed timed whole-pose prompts; labels are not model predictions",
            "protocol_version": "guided-whole-repetitions-v1",
            "created_at": now(),
            "completed_at": None,
        }
        self.engine.research.registry.put("sessions", self.session)
        self.thread = threading.Thread(
            target=self._collect,
            args=(address, list(channels)),
            name="guided-calibration",
            daemon=True,
        )
        self.thread.start()
        return self.status()

    def _countdown(self, phase, duration, message):
        for remaining in range(duration, 0, -1):
            self.update(phase=phase, remaining_seconds=remaining, message=message)
            if self.cancelled.wait(1):
                return False
        return not self.cancelled.is_set()

    def review(self, recording_id, action):
        if not isinstance(action, str) or action not in {"accept", "retry"}:
            raise ValueError("Choose accept or retry for the current repetition")
        with self.engine.lock:
            if (
                not self.active
                or self.cancelled.is_set()
                or not self.session
                or self.session["status"] != "running"
                or self.session["phase"] != "review"
                or self.session.get("review_recording_id") != recording_id
                or self.review_ready.is_set()
            ):
                raise ValueError("This recording is no longer awaiting review")
            if action == "accept" and not self.session["review_can_accept"]:
                raise ValueError(
                    "An incomplete or failed recording must be recorded again"
                )
            self.review_action = action
            self.review_ready.set()
            return copy.deepcopy(self.session)

    def _await_review(self, row):
        with self.engine.lock:
            self.review_action = None
            self.review_ready.clear()
            self.update(
                phase="review",
                remaining_seconds=0,
                review_recording_id=row["id"],
                review_can_accept=row["status"] == "completed",
                message=(
                    "Review this repetition, then accept it or record it again"
                    if row["status"] == "completed"
                    else (row.get("reason") or "Recording did not complete")[:300]
                ),
            )
        self.engine.emit("recordings", {})
        while not self.cancelled.is_set():
            if self.review_ready.wait(0.1):
                with self.engine.lock:
                    return None if self.cancelled.is_set() else self.review_action
        return None

    def _reject_attempt(self, recording_id):
        with self.engine.lock:
            annotation = self.engine.research.registry.get("annotations", recording_id)
            annotation.pop("session_id", None)
            annotation["capture_session_id"] = self.session["id"]
            annotation["review_action"] = "rejected"
            for segment in annotation["segments"]:
                segment["role"] = "research"
            self.engine.research.registry.put("annotations", annotation, replace=True)
            self.session["recording_ids"].remove(recording_id)
            self.session["rejected_recording_ids"].append(recording_id)
            self.update(review_recording_id=None, review_can_accept=False)
        self.engine.emit("recordings", {})

    def _record_attempt(self, address, channels, role, code, repetition):
        with self.engine.lock:
            if self.cancelled.is_set():
                return None
            capture = self.engine.start_capture(
                address=address,
                participant_key=self.session["participant_key"],
                sample_rate_hz=1000,
                channels=channels,
                duration_seconds=self.session["duration_seconds"],
                purpose="calibration",
                draft=False,
                gesture=code,
            )
            recording_id = capture["recording_id"]
            self.session["recording_ids"].append(recording_id)
            self.session["attempt_recording_ids"].append(recording_id)
        self.update(
            phase="recording",
            remaining_seconds=self.session["duration_seconds"],
            message="Hold: " + code.replace("_", " "),
        )
        while self.engine.thread and self.engine.thread.is_alive():
            self.engine.thread.join(0.1)
            count = self.engine.store.get(recording_id)["sample_count"]
            remaining = max(0, self.session["duration_seconds"] - count // 1000)
            if remaining != self.session["remaining_seconds"]:
                self.update(remaining_seconds=remaining)
        row = self.engine.store.get(recording_id)
        self.engine.research.registry.put(
            "annotations",
            {
                "id": recording_id,
                "session_id": self.session["id"],
                "segments": (
                    [
                        {
                            "gesture": code,
                            "start_sample": 0,
                            "end_sample": row["sample_count"],
                            "role": role,
                            "repetition": repetition,
                        }
                    ]
                    if row["sample_count"]
                    else []
                ),
            },
        )
        return row

    def _collect(self, address, channels):
        try:
            steps = [
                (role, code, repetition)
                for role, count in (
                    ("calibration", self.session["budget"]),
                    ("test", self.session["test_repetitions"]),
                )
                for code in CLASSES
                for repetition in range(1, count + 1)
            ]
            for index, (role, code, repetition) in enumerate(steps):
                attempt = 1
                while not self.cancelled.is_set():
                    self.update(
                        step=index + 1,
                        role=role,
                        gesture=code,
                        repetition=repetition,
                        attempt=attempt,
                        review_recording_id=None,
                        review_can_accept=False,
                    )
                    if not self._countdown(
                        "prepare",
                        self.session["prepare_seconds"],
                        "Prepare: " + code.replace("_", " "),
                    ):
                        break
                    if (
                        len(self.session["attempt_recording_ids"])
                        >= MAX_SESSION_ATTEMPTS
                    ):
                        raise ValueError(
                            f"This session reached {MAX_SESSION_ATTEMPTS} recording attempts; start a new session"
                        )
                    row = self._record_attempt(
                        address, channels, role, code, repetition
                    )
                    if row is None or self.cancelled.is_set():
                        break
                    if self.session["review_each_repetition"]:
                        action = self._await_review(row)
                        if action is None:
                            break
                        if action == "retry":
                            self._reject_attempt(row["id"])
                            attempt += 1
                            continue
                    elif row["status"] != "completed":
                        raise ValueError(row["reason"] or "Guided recording failed")
                    with self.engine.lock:
                        self.session[role + "_recording_ids"].append(row["id"])
                        self.update(
                            phase="rest",
                            review_recording_id=None,
                            review_can_accept=False,
                        )
                    break
                if self.cancelled.is_set():
                    break
                if index < len(steps) - 1 and not self._countdown(
                    "rest",
                    self.session["rest_seconds"],
                    "Relax before the next repetition",
                ):
                    break
            if self.cancelled.is_set():
                self.update(
                    status="stopped",
                    review_recording_id=None,
                    review_can_accept=False,
                    phase="stopped",
                    remaining_seconds=0,
                    completed_at=now(),
                    message="Guided session stopped; acquired recordings are preserved",
                )
            else:
                dataset = self.engine.research.create_dataset(
                    self.session["name"],
                    self.session["calibration_recording_ids"],
                    self.session["test_recording_ids"],
                    test_only=self.session.get("test_only", False),
                )
                self.update(
                    status="completed",
                    review_recording_id=None,
                    review_can_accept=False,
                    phase="completed",
                    remaining_seconds=0,
                    completed_at=now(),
                    dataset_id=dataset["id"],
                    message=("Test recordings are ready; no model was trained" if self.session.get("test_only") else "Calibration and independent test recordings are ready"),
                )
        except Exception as error:
            self.update(
                status="failed",
                review_recording_id=None,
                review_can_accept=False,
                phase="failed",
                remaining_seconds=0,
                completed_at=now(),
                message=str(error)[:300],
            )
        finally:
            self.engine.emit("research", {})
            self.engine.emit("recordings", {})
            self.engine.publish(
                state="failed" if self.session["status"] == "failed" else "idle",
                command="neutral",
                message=self.session["message"],
            )
