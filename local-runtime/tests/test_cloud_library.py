import copy
import tempfile
import unittest
import uuid
from unittest.mock import patch

from myocontrol_runtime.engine import Engine
from myocontrol_runtime.research.service import ResearchService
from myocontrol_runtime.signals import signal_digest
from myocontrol_runtime.storage.store import Store
from myocontrol_runtime.sync.library import CloudLibrary


class CloudLibraryTests(unittest.TestCase):
    def setUp(self):
        self.directory = tempfile.TemporaryDirectory()
        self.addCleanup(self.directory.cleanup)
        self.store = Store(self.directory.name)
        self.library = CloudLibrary(self.store, ResearchService(self.store))
        self.credentials = {
            "base": "http://localhost:8000",
            "token": "test-token",
            "operator_id": str(uuid.uuid4()),
            "expires_at": "2099-01-01T00:00:00Z",
        }
        self.identifier = str(uuid.uuid4())
        self.metadata = {
            "sample_rate_hz": 1000.0,
            "channel_map": [0, 1, 2, 3],
            "units": "ADC counts",
            "source_kind": "device",
            "source_name": "BITalino",
            "source_version": "test",
        }
        self.samples = [
            [500.0, 501.0, 502.0, 503.0],
            [502.0, 503.0, 504.0, 505.0],
            [504.0, 505.0, 506.0, 507.0],
            [506.0, 507.0, 508.0, 509.0],
        ]
        self.detail = {
            **self.metadata,
            "id": self.identifier,
            "source_participant_key": "p-01",
            "completeness": "complete",
            "original_recording_status": "completed",
            "original_sample_count": 4,
            "original_sha256": signal_digest(self.metadata, [self.samples]),
            "segments": [{"gesture_code": "fist", "start_sample": 0, "end_sample": 4}],
        }
        self.window = {
            **self.metadata,
            "recording_id": self.identifier,
            "samples": self.samples,
            "start_sample": 0,
            "end_sample": 4,
            "next_start_sample": None,
        }

    def test_download_preserves_labels_identity_and_checked_cache(self):
        with patch(
            "myocontrol_runtime.sync.library.CloudClient.call",
            side_effect=[self.detail, self.window],
        ) as call:
            row = self.library.download(self.credentials, self.identifier)
            self.assertEqual(call.call_count, 2)
        self.assertEqual(row["gesture"], "fist")
        self.assertEqual(row["purpose"], "calibration")
        self.assertEqual(row["sha256"], self.detail["original_sha256"])
        with patch(
            "myocontrol_runtime.sync.library.CloudClient.call", return_value=self.detail
        ) as call:
            cached = self.library.download(self.credentials, self.identifier)
            self.assertEqual(call.call_count, 1)
        self.assertEqual(cached["id"], row["id"])
        self.assertEqual(len(self.store.list()), 1)
        engine = Engine(self.directory.name, lambda *_: None)
        self.addCleanup(engine.close)
        engine.sync.close()
        engine.sync.credentials = self.credentials
        engine.queue_upload(row["id"])
        self.assertEqual(self.store.outbox(self.credentials["operator_id"]), [])

    def test_corrupted_download_is_not_published_as_complete(self):
        broken = copy.deepcopy(self.window)
        broken["samples"][0][0] = 999.0
        with patch(
            "myocontrol_runtime.sync.library.CloudClient.call",
            side_effect=[self.detail, broken],
        ):
            with self.assertRaisesRegex(ValueError, "checksum"):
                self.library.download(self.credentials, self.identifier)
        self.assertEqual(self.store.list()[0]["status"], "failed")

    def test_incomplete_data_and_discontinuous_windows_are_rejected(self):
        for changes in (
            {"completeness": "partial"},
            {"original_sample_count": 1000001},
        ):
            with patch(
                "myocontrol_runtime.sync.library.CloudClient.call",
                return_value={**self.detail, **changes},
            ):
                with self.assertRaises(ValueError):
                    self.library.download(self.credentials, self.identifier)
        with patch(
            "myocontrol_runtime.sync.library.CloudClient.call",
            side_effect=[self.detail, {**self.window, "start_sample": 1}],
        ):
            with self.assertRaisesRegex(ValueError, "discontinuous"):
                self.library.download(self.credentials, self.identifier)

    def test_expired_or_missing_account_never_starts_a_download(self):
        with patch("myocontrol_runtime.sync.library.CloudClient.call") as call:
            for credentials in (
                None,
                {**self.credentials, "expires_at": "2000-01-01T00:00:00Z"},
            ):
                with self.assertRaises(ValueError):
                    self.library.download(credentials, self.identifier)
            call.assert_not_called()

    def test_upgrade_preserves_legacy_pending_payload_for_idempotent_retry(self):
        identifier = self.store.create(self.metadata, "p-01")
        self.store.append(identifier, 0, self.samples)
        self.store.finish(identifier, "completed", "test")
        self.store.queue(identifier, self.credentials["operator_id"])
        entry = self.store.outbox(self.credentials["operator_id"])[0]
        original = self.store.upload_body(entry)
        self.assertEqual(original.pop("original_sample_count"), 4)
        self.assertEqual(original.pop("original_recording_status"), "completed")
        # This disposable fixture emulates an existing v1 profile from a previous app release.
        with self.store.connect() as connection:
            connection.execute("ALTER TABLE outbox DROP COLUMN payload_version")
            connection.execute("PRAGMA user_version=1")
        upgraded = Store(self.directory.name)
        upgraded.queue(identifier, self.credentials["operator_id"])
        retried = upgraded.outbox(self.credentials["operator_id"])[0]
        self.assertEqual(retried["id"], entry["id"])
        self.assertEqual(upgraded.upload_body(retried), original)
        self.assertEqual(retried["payload_version"], 1)

    def test_stopped_or_unknown_capture_never_becomes_calibration_after_download(self):
        for status in (None, "stopped"):
            identifier = str(uuid.uuid4())
            detail = {
                **self.detail,
                "id": identifier,
                "original_recording_status": status,
            }
            window = {**self.window, "recording_id": identifier}
            with patch(
                "myocontrol_runtime.sync.library.CloudClient.call",
                side_effect=[detail, window],
            ):
                row = self.library.download(self.credentials, identifier)
            self.assertEqual(row["purpose"], "research")
            self.assertIsNone(row["gesture"])
            self.assertEqual(row["status"], status or "completed")

    def test_v3_annotations_are_frozen_at_queue_and_v2_retries_remain_exact(self):
        research = self.library.research
        identifier = self.store.create(self.metadata, "p-01", "calibration", "fist")
        self.store.append(identifier, 0, self.samples)
        self.store.finish(identifier, "completed", "test")
        segment = {
            "gesture": "fist",
            "start_sample": 0,
            "end_sample": 4,
            "role": "test",
            "repetition": 2,
        }
        research.registry.put("annotations", {"id": identifier, "segments": [segment]})
        owner = self.credentials["operator_id"]
        self.store.queue(identifier, owner)
        entry = self.store.outbox(owner)[0]
        self.assertEqual(entry["payload_version"], 3)
        frozen = self.store.upload_body(entry)
        self.assertEqual(frozen["original_annotations"]["segments"], [segment])
        research.registry.put(
            "annotations", {"id": identifier, "segments": []}, replace=True
        )
        self.store.queue(identifier, owner)
        self.assertEqual(self.store.upload_body(self.store.outbox(owner)[0]), frozen)
        with self.store.connect() as connection:
            connection.execute("UPDATE outbox SET payload_version=2")
        old_entry = self.store.outbox(owner)[0]
        v2 = self.store.upload_body(old_entry)
        self.assertNotIn("original_annotations", v2)
        self.store.queue(identifier, owner)
        self.assertEqual(self.store.upload_body(self.store.outbox(owner)[0]), v2)

    def test_malformed_original_annotations_never_create_a_recording(self):
        segment = {
            "gesture": "fist",
            "start_sample": 0,
            "end_sample": 4,
            "role": "test",
            "repetition": 1,
        }
        for changes in (
            {"end_sample": 5},
            {"start_sample": True},
            {"role": "invented"},
            {"repetition": 0},
        ):
            detail = {
                **self.detail,
                "original_annotations": {"segments": [{**segment, **changes}]},
            }
            with patch(
                "myocontrol_runtime.sync.library.CloudClient.call", return_value=detail
            ):
                with self.assertRaises(ValueError):
                    self.library.download(self.credentials, self.identifier)
        self.assertEqual(self.store.list(), [])
