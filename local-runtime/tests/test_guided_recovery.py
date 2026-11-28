"""A crashed guided session remains reviewable and never becomes completed on restart."""

import tempfile
import unittest
from uuid import uuid4

from myocontrol_runtime.engine import Engine
from myocontrol_runtime.research.service import ResearchService
from myocontrol_runtime.storage.store import Store, now


class GuidedRestartTests(unittest.TestCase):
    def test_restart_preserves_interrupted_session_and_allows_a_fresh_attempt(self):
        with tempfile.TemporaryDirectory() as directory:
            store = Store(directory)
            research = ResearchService(store)
            metadata = {
                "sample_rate_hz": 1000.0,
                "channel_map": [0, 1],
                "source_kind": "device",
                "source_name": "BITalino",
                "source_version": "test",
                "units": "ADC counts",
            }
            completed = store.create(
                metadata, "participant-restart", "calibration", "rest"
            )
            store.append(completed, 0, [[500.0, 501.0], [502.0, 503.0]])
            saved = store.finish(
                completed, "completed", "Completed before interruption"
            )
            partial = store.create(
                metadata, "participant-restart", "calibration", "fist"
            )
            store.append(partial, 0, [[510.0, 511.0]])
            session_id = str(uuid4())
            research.registry.put(
                "sessions",
                {
                    "id": session_id,
                    "status": "running",
                    "phase": "recording",
                    "gesture": "fist",
                    "participant_key": "participant-restart",
                    "recording_ids": [completed, partial],
                    "calibration_recording_ids": [completed],
                    "test_recording_ids": [],
                    "dataset_id": None,
                    "created_at": now(),
                    "completed_at": None,
                    "remaining_seconds": 4,
                    "protocol_version": "guided-whole-repetitions-v1",
                    "message": "Recording before process interruption",
                },
            )

            def no_hardware(*_args):
                raise AssertionError("Restart/retry preparation must not open a sensor")

            engine = Engine(directory, lambda *_args: None, source_factory=no_hardware)
            try:
                recovered = engine.guided_calibration_status()
                self.assertEqual(recovered["id"], session_id)
                self.assertEqual(recovered["status"], "interrupted")
                self.assertEqual(recovered["phase"], "interrupted")
                self.assertIsNotNone(recovered["completed_at"])
                self.assertIsNone(recovered["dataset_id"])
                self.assertEqual(recovered["recording_ids"], [completed, partial])
                self.assertEqual(engine.store.get(completed)["sha256"], saved["sha256"])
                self.assertEqual(engine.store.get(completed)["status"], "completed")
                self.assertEqual(engine.store.get(partial)["status"], "interrupted")
                self.assertFalse(engine.guided.active)
                fresh = engine.start_guided_calibration(
                    "fixture", "participant-restart", prepare_seconds=30
                )
                self.assertNotEqual(fresh["id"], session_id)
                engine.stop()
                engine.guided.thread.join(3)
                self.assertFalse(engine.guided.active)
                self.assertEqual(
                    engine.guided_calibration_status()["status"], "stopped"
                )
                previous = engine.research.registry.get("sessions", session_id)
                self.assertEqual(previous["status"], "interrupted")
                self.assertEqual(previous["recording_ids"], [completed, partial])
            finally:
                engine.close()
