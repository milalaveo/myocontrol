"""Interactive review preserves rejected traces without contaminating the frozen split."""

import json
from pathlib import Path
import tempfile
import time
import unittest
from unittest.mock import patch
from uuid import uuid4

import numpy as np

from myocontrol_runtime.engine import Engine
from myocontrol_runtime.research.annotations import validate_annotations


class GuidedReviewTests(unittest.TestCase):
    def setUp(self):
        self.temporary = tempfile.TemporaryDirectory()
        self.attempts = 0
        self.fail_first = False

        def factory(_address, _rate, channels):
            self.attempts += 1
            attempt = self.attempts
            failed = self.fail_first and attempt == 1

            class Sensor:
                position = 0

                def __init__(self):
                    self.channels = channels

                def open(self):
                    if failed:
                        raise OSError("Controlled capture failure")

                def close(self):
                    pass

                def read(self):
                    positions = np.arange(self.position, self.position + 100)
                    self.position += 100
                    return np.column_stack(
                        [
                            512
                            + (10 + attempt + channel)
                            * np.sin(positions * (0.13 + 0.02 * channel) + attempt)
                            for channel in range(len(channels))
                        ]
                    ).tolist()

            return Sensor()

        self.factory = factory
        self.engine = Engine(
            self.temporary.name, lambda *_args: None, source_factory=factory
        )

    def tearDown(self):
        self.engine.close()
        self.temporary.cleanup()

    def start(self):
        return self.engine.start_guided_calibration(
            "fixture",
            "review-participant",
            budget=1,
            test_repetitions=1,
            duration_seconds=2,
            rest_seconds=0,
            prepare_seconds=0,
            review_each_repetition=True,
        )

    def test_test_only_session_has_no_calibration_or_training(self):
        self.engine.start_guided_calibration(
            "fixture", "review-participant", test_only=True,
            test_repetitions=2, duration_seconds=6, rest_seconds=0,
            prepare_seconds=0, review_each_repetition=False,
        )
        self.engine.guided.thread.join(20)
        session = self.engine.guided.status()
        self.assertEqual(session["status"], "completed", session["message"])
        self.assertEqual(session["total_steps"], 10)
        self.assertEqual(session["calibration_recording_ids"], [])
        dataset = self.engine.research.registry.get("datasets", session["dataset_id"])
        self.assertEqual(len(dataset["members"]), 10)
        self.assertTrue(all(m["role"] == "test" for m in dataset["members"]))
        self.assertEqual(self.engine.research.registry.list("models"), [])
        self.assertEqual(self.engine.research.registry.list("runs"), [])

    def pending(self, previous=None):
        deadline = time.monotonic() + 5
        while time.monotonic() < deadline:
            session = self.engine.guided_calibration_status()
            if session["status"] != "running":
                return session
            if (
                session["phase"] == "review"
                and session.get("review_recording_id")
                and session["review_recording_id"] != previous
            ):
                return session
            time.sleep(0.005)
        self.fail("No review checkpoint arrived")

    def test_retry_retains_trace_and_only_accepted_attempts_reach_dataset_or_session_descriptor(
        self,
    ):
        self.start()
        first = self.pending()
        rejected = first["review_recording_id"]
        original = self.engine.store.get(rejected)
        self.engine.review_guided_repetition(rejected, "retry")
        with self.assertRaises(ValueError):
            self.engine.review_guided_repetition(rejected, "accept")
        second = self.pending(rejected)
        accepted = second["review_recording_id"]
        self.assertNotEqual(accepted, rejected)
        self.assertEqual(
            (first["role"], first["gesture"], first["repetition"], first["step"]),
            (second["role"], second["gesture"], second["repetition"], second["step"]),
        )
        self.assertEqual(second["attempt"], 2)
        current = second
        while current["status"] == "running":
            pending = current["review_recording_id"]
            self.engine.review_guided_repetition(pending, "accept")
            current = self.pending(pending)
        self.assertEqual(current["status"], "completed", current["message"])
        self.assertEqual(len(current["attempt_recording_ids"]), 11)
        self.assertEqual(len(current["recording_ids"]), 10)
        self.assertEqual(current["rejected_recording_ids"], [rejected])
        dataset = self.engine.research.registry.get("datasets", current["dataset_id"])
        self.assertNotIn(rejected, dataset["recording_ids"])
        self.assertIn(accepted, dataset["recording_ids"])
        self.assertEqual(self.engine.store.get(rejected)["sha256"], original["sha256"])
        annotation = self.engine.research.registry.get("annotations", rejected)
        self.assertNotIn("session_id", annotation)
        self.assertEqual(annotation["capture_session_id"], current["id"])
        self.assertEqual(annotation["segments"][0]["role"], "research")
        owner = str(uuid4())
        for identifier in (rejected, accepted):
            self.engine.store.queue(identifier, owner)
        entries = {
            entry["recording_id"]: entry for entry in self.engine.store.outbox(owner)
        }
        rejected_body = self.engine.store.upload_body(entries[rejected])
        accepted_body = self.engine.store.upload_body(entries[accepted])
        self.assertNotIn("session", rejected_body["original_annotations"])
        self.assertNotIn(
            rejected, accepted_body["original_annotations"]["session"]["recording_ids"]
        )
        for body in (rejected_body, accepted_body):
            validate_annotations(
                body["original_annotations"],
                body["original_sample_count"],
                body["original_signal_key"],
                body["participant_key"],
            )
        exported = Path(self.temporary.name) / "rejected.json"
        self.engine.store.export(rejected, exported)
        exported_body = json.loads(exported.read_bytes())
        self.assertNotIn("session_id", exported_body)
        self.assertEqual(exported_body["segments"][0]["role"], "research")

    def test_failed_capture_cannot_be_accepted_and_stop_during_review_is_clean(self):
        self.fail_first = True
        self.start()
        failed = self.pending()
        self.assertFalse(failed["review_can_accept"])
        failed_id = failed["review_recording_id"]
        with self.assertRaises(ValueError):
            self.engine.review_guided_repetition(failed_id, "accept")
        self.engine.review_guided_repetition(failed_id, "retry")
        second = self.pending(failed_id)
        self.assertTrue(second["review_can_accept"])
        self.engine.stop()
        self.assertFalse(self.engine.guided.active)
        stopped = self.engine.guided_calibration_status()
        self.assertEqual(stopped["status"], "stopped")
        self.assertIsNone(stopped["dataset_id"])
        self.assertEqual(stopped["calibration_recording_ids"], [])
        self.assertEqual(len(stopped["attempt_recording_ids"]), 2)

    def test_restart_during_review_is_interrupted_and_does_not_accept_the_recording(
        self,
    ):
        self.start()
        snapshot = self.pending()
        self.engine.close()
        self.engine.research.registry.put("sessions", snapshot, replace=True)
        self.engine = Engine(
            self.temporary.name, lambda *_args: None, source_factory=self.factory
        )
        recovered = self.engine.guided_calibration_status()
        self.assertEqual(recovered["status"], "interrupted")
        self.assertEqual(
            recovered["attempt_recording_ids"], snapshot["attempt_recording_ids"]
        )
        self.assertEqual(recovered["calibration_recording_ids"], [])
        self.assertIsNone(recovered["dataset_id"])
        with self.assertRaises(ValueError):
            self.engine.review_guided_repetition(
                snapshot["review_recording_id"], "accept"
            )

    def test_attempt_bound_stops_retry_loop_without_erasing_a_recording(self):
        with patch("myocontrol_runtime.research.guided.MAX_SESSION_ATTEMPTS", 1):
            self.start()
            first = self.pending()
            identifier = first["review_recording_id"]
            self.engine.review_guided_repetition(identifier, "retry")
            terminal = self.pending(identifier)
            self.assertEqual(terminal["status"], "failed")
            self.assertIn("recording attempts", terminal["message"])
            self.assertEqual(terminal["attempt_recording_ids"], [identifier])
            self.assertEqual(self.engine.store.get(identifier)["status"], "completed")
