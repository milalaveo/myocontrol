"""Durable draft decisions and non-persisted live recognition lifecycle."""

import json
import math
from pathlib import Path
import tempfile
import threading
import time
import unittest
import uuid

from myocontrol_runtime.engine import Engine
from myocontrol_runtime.research.lda import feature_contract
from myocontrol_runtime.signals import signal_digest
from myocontrol_runtime.storage.store import Store

META = {
    "sample_rate_hz": 1000.0,
    "channel_map": [0, 1, 2, 3],
    "source_kind": "device",
    "source_name": "BITalino",
    "source_version": "bitalino-python-1.2.6",
    "units": "ADC counts",
}


class TickSource:
    def __init__(self, address, rate, channels):
        self.channels = channels
        self.position = 0
        self.closed = False

    def open(self):
        pass

    def read(self):
        time.sleep(0.005)
        values = [
            [500 + 20 * math.sin((self.position + index) * 0.2)] * len(self.channels)
            for index in range(100)
        ]
        self.position += len(values)
        return values

    def close(self):
        self.closed = True


class DraftTests(unittest.TestCase):
    def setUp(self):
        self.temporary = tempfile.TemporaryDirectory()
        self.addCleanup(self.temporary.cleanup)
        self.root = Path(self.temporary.name)
        self.events = []

    def engine(self, factory=TickSource):
        engine = Engine(
            self.root / "profile",
            lambda event, data: self.events.append((event, data)),
            source_factory=factory,
        )
        self.addCleanup(engine.close)
        engine.sync.close()
        return engine

    def model(self, engine):
        path = self.root / "mock-compatible.json"
        path.write_text(
            json.dumps(
                {
                    "family": "lda",
                    "classes": ["rest", "fist"],
                    "coefficients": [[0.0] * 20],
                    "intercepts": [1.0],
                    "feature_config": feature_contract(META),
                }
            )
        )
        engine.load_model(path)

    def wait(self, condition):
        deadline = time.monotonic() + 3
        while not condition() and time.monotonic() < deadline:
            threading.Event().wait(0.01)
        self.assertTrue(
            condition(), "Mocked acquisition did not reach expected lifecycle state"
        )

    def test_capture_stop_creates_hidden_durable_draft_until_explicit_save(self):
        engine = self.engine()
        self.model(engine)
        state = engine.start_capture(
            "mock", "participant", channels=[0, 1, 2, 3], duration_seconds=10
        )
        identifier = state["recording_id"]
        self.wait(lambda: engine.store.get(identifier)["sample_count"] >= 300)
        self.assertEqual(engine.recordings()["items"], [])
        self.assertEqual(engine.recording_page()["total"], 0)
        with self.assertRaisesRegex(ValueError, "Stop"):
            engine.save_recording_draft(identifier)
        engine.stop()
        row = engine.list_recording_drafts()["items"][0]
        self.assertEqual(row["status"], "stopped")
        self.assertEqual(
            [event for event, _ in self.events if event == "prediction"], []
        )
        preview = engine.recording_detail(identifier, 100)
        self.assertEqual(preview["recording"]["id"], identifier)
        saved = engine.save_recording_draft(identifier, name="Forearm session A")
        self.assertFalse(saved["is_draft"])
        self.assertEqual(saved["display_name"], "Forearm session A")
        self.assertEqual(saved["status"], "stopped")
        self.assertEqual(engine.list_recording_drafts()["items"], [])
        self.assertEqual(engine.recording_page(search="Forearm")["total"], 1)

    def test_duration_completion_still_waits_for_save_and_keeps_completed_status(self):
        engine = self.engine()
        state = engine.start_capture(
            "mock", "participant", channels=[0, 1, 2, 3], duration_seconds=1
        )
        engine.thread.join(2)
        self.assertFalse(engine.thread.is_alive())
        identifier = state["recording_id"]
        draft = engine.list_recording_drafts()["items"][0]
        self.assertEqual(draft["status"], "completed")
        self.assertEqual(draft["sample_count"], 1000)
        self.assertEqual(engine.recordings()["items"], [])
        saved = engine.save_recording_draft(identifier)
        self.assertEqual(saved["status"], "completed")
        self.assertIsNone(engine.status()["recording_draft_id"])

    def test_recovered_interrupted_draft_keeps_samples_and_actual_outcome(self):
        store = Store(self.root)
        identifier = store.create(META, "participant", draft=True)
        samples = [[500.0, 510.0], [501.0, 511.0]]
        store.append(identifier, 0, samples)
        recovered = Store(self.root)
        draft = recovered.drafts()["items"][0]
        self.assertEqual(draft["status"], "interrupted")
        self.assertEqual(draft["sample_count"], 2)
        self.assertEqual(recovered.list(), [])
        saved = recovered.save_draft(identifier, "Recovered signal")
        self.assertEqual(saved["status"], "interrupted")
        self.assertEqual(saved["sha256"], signal_digest(META, [samples]))
        self.assertEqual(
            Store(self.root).get(identifier)["display_name"], "Recovered signal"
        )

    def test_discard_removes_only_stopped_draft_samples_and_rejects_active_or_saved(
        self,
    ):
        store = Store(self.root)
        identifier = store.create(META, "participant", draft=True)
        store.append(identifier, 0, [[500.0, 501.0]])
        with self.assertRaisesRegex(ValueError, "Stop"):
            store.discard_draft(identifier)
        store.finish(identifier, "stopped", "operator")
        self.assertTrue(store.discard_draft(identifier)["discarded"])
        with self.assertRaises(ValueError):
            store.get(identifier)
        with store.connect() as connection:
            self.assertEqual(
                connection.execute("SELECT count(*) FROM chunks").fetchone()[0], 0
            )
        saved = store.create(META, "participant")
        store.finish(saved, "completed", "test")
        with self.assertRaisesRegex(ValueError, "draft not found"):
            store.discard_draft(saved)

    def test_unsaved_drafts_cannot_be_exported_uploaded_replayed_or_used_for_fitting(
        self,
    ):
        engine = self.engine()
        identifier = engine.store.create(META, "participant", draft=True)
        engine.store.append(identifier, 0, [[500.0, 501.0]])
        engine.store.finish(identifier, "completed", "test")
        with self.assertRaisesRegex(ValueError, "Save"):
            engine.store.export(identifier, self.root / "export.json")
        with self.assertRaisesRegex(ValueError, "Save"):
            engine.store.queue(identifier, str(uuid.uuid4()))
        with self.assertRaisesRegex(ValueError, "Save"):
            engine.start_replay(identifier)
        with self.assertRaisesRegex(ValueError, "Save"):
            engine.research._matrix(
                [{"recording_id": identifier}], feature_contract(META)
            )
        self.assertFalse((self.root / "export.json").exists())

    def test_live_recognition_writes_no_recordings_or_chunks_without_explicit_toggle(
        self,
    ):
        engine = self.engine()
        self.model(engine)
        state = engine.start_live_recognition(
            "mock", "participant", channels=[0, 1, 2, 3]
        )
        self.assertEqual(state["mode"], "live")
        self.assertIsNone(state["recording_id"])
        self.wait(lambda: engine.status()["sample_count"] >= 500)
        engine.stop()
        self.assertEqual(engine.recordings()["items"], [])
        self.assertEqual(engine.list_recording_drafts()["items"], [])
        predictions = [data for event, data in self.events if event == "prediction"]
        self.assertGreater(len(predictions), 0)
        self.assertTrue(all(item["recording_id"] is None for item in predictions))
        with engine.store.connect() as connection:
            self.assertEqual(
                connection.execute("SELECT count(*) FROM chunks").fetchone()[0], 0
            )

    def test_live_recording_toggle_has_separate_sample_clock_and_can_save_while_live(
        self,
    ):
        engine = self.engine()
        self.model(engine)
        engine.start_live_recognition("mock", "participant", channels=[0, 1, 2, 3])
        self.wait(lambda: engine.status()["sample_count"] >= 300)
        first = engine.start_live_recording()["recording_id"]
        with self.assertRaisesRegex(ValueError, "Stop"):
            engine.discard_recording_draft(first)
        self.wait(lambda: engine.store.get(first)["sample_count"] >= 300)
        row = engine.stop_live_recording()
        self.assertEqual(row["id"], first)
        self.assertEqual(row["status"], "stopped")
        self.assertEqual(engine.status()["state"], "running")
        engine.save_recording_draft(first, "Chosen live snippet")
        continued = engine.status()["sample_count"]
        self.wait(lambda: engine.status()["sample_count"] > continued)
        second = engine.start_live_recording()["recording_id"]
        self.wait(lambda: engine.store.get(second)["sample_count"] >= 200)
        engine.stop()
        self.assertEqual(engine.list_recording_drafts()["items"][0]["id"], second)
        self.assertEqual(engine.store.get(second)["status"], "stopped")
        with engine.store.connect() as connection:
            self.assertEqual(
                connection.execute(
                    "SELECT min(start_sample) FROM chunks WHERE recording_id=?",
                    (first,),
                ).fetchone()[0],
                0,
            )
            self.assertEqual(
                connection.execute(
                    "SELECT min(start_sample) FROM chunks WHERE recording_id=?",
                    (second,),
                ).fetchone()[0],
                0,
            )
        self.assertEqual(len(engine.recordings()["items"]), 1)

    def test_live_requires_compatible_model_and_empty_failed_draft_remains_discardable(
        self,
    ):
        engine = self.engine()
        with self.assertRaisesRegex(ValueError, "compatible selected model"):
            engine.start_live_recognition("mock", "participant", channels=[0, 1, 2, 3])
        self.assertEqual(engine.list_recording_drafts()["items"], [])

        class FailingSource(TickSource):
            def open(self):
                raise OSError("mock connection failure")

        engine.source_factory = FailingSource
        engine.start_capture("mock", "participant", channels=[0, 1, 2, 3])
        engine.thread.join(2)
        row = engine.list_recording_drafts()["items"][0]
        self.assertEqual(row["status"], "failed")
        with self.assertRaisesRegex(ValueError, "no samples"):
            engine.save_recording_draft(row["id"])
        engine.discard_recording_draft(row["id"])
        self.assertEqual(engine.list_recording_drafts()["items"], [])
