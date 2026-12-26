from four_channel_support import prepare_fixture
import hashlib
import tempfile
import time
import unittest
import uuid
from unittest.mock import patch

from myocontrol_runtime.engine import Engine
from myocontrol_runtime.signals import canonical
from myocontrol_runtime.sync.client import CloudError


class ResearchSyncTests(unittest.TestCase):
    def setUp(self):
        self.directory = tempfile.TemporaryDirectory()
        self.addCleanup(self.directory.cleanup)
        self.engine = Engine(self.directory.name, lambda *_: None)
        self.addCleanup(self.engine.close)
        self.engine.sync.close()
        library = prepare_fixture(self.engine)
        outcome = self.engine.run_research(library["datasets"][0]["id"], budget=1)
        self.result_id = outcome["result"]["id"]
        self.credentials = {
            "base": "http://localhost:8000",
            "token": "test-token",
            "operator_id": str(uuid.uuid4()),
            "expires_at": "2099-01-01T00:00:00Z",
        }
        self.engine.sync.configure(self.credentials)
        self.engine.queue_research_upload(self.result_id)

    def entries(self):
        return self.engine.sync.status()["research_entries"]

    def test_exact_report_receipt_marks_publication_synced_without_duplicate_send(self):
        sent = []

        def publish(method, path, body=None):
            sent.append(body)
            self.assertEqual(
                (method, path), ("POST", "/cloud/v1/research-publications")
            )
            return {
                "publication_id": body["publication_id"],
                "payload_sha256": hashlib.sha256(canonical(body).encode()).hexdigest(),
                "received_at": "2026-11-28T00:00:00Z",
                **{
                    key: [
                        str(
                            uuid.uuid5(
                                uuid.UUID(self.credentials["operator_id"]), item["id"]
                            )
                        )
                        for item in body[collection]
                    ]
                    for key, collection in (
                        ("run_ids", "runs"),
                        ("model_ids", "models"),
                        ("result_ids", "results"),
                    )
                },
            }

        original_metrics = self.engine.research.registry.get("results", self.result_id)[
            "metrics"
        ]
        with patch(
            "myocontrol_runtime.sync.worker.CloudClient.call", side_effect=publish
        ):
            self.assertTrue(self.engine.sync.once())
            self.assertFalse(self.engine.sync.once())
        self.assertEqual(len(sent), 1)
        self.assertEqual(sent[0]["results"][0]["metrics"], original_metrics)
        self.assertEqual(self.entries()[0]["state"], "synced")

    def test_network_retry_and_conflict_do_not_lose_or_relabel_report(self):
        with patch(
            "myocontrol_runtime.sync.worker.CloudClient.call",
            side_effect=CloudError("offline", 503),
        ):
            self.engine.sync.once()
        entry = self.entries()[0]
        self.assertEqual(entry["state"], "pending")
        self.assertGreater(entry["next_attempt"], time.time())
        self.engine.sync.configure(self.credentials)
        with patch(
            "myocontrol_runtime.sync.worker.CloudClient.call",
            side_effect=CloudError("conflict", 409),
        ):
            self.engine.sync.once()
        self.assertEqual(self.entries()[0]["state"], "conflict")
        self.engine.sync.configure(self.credentials)
        self.assertFalse(self.engine.sync.once())
        self.assertEqual(self.entries()[0]["state"], "conflict")

    def test_forged_receipt_is_not_accepted_as_synced(self):
        with patch(
            "myocontrol_runtime.sync.worker.CloudClient.call",
            return_value={"publication_id": self.result_id, "payload_sha256": "0" * 64},
        ):
            self.engine.sync.once()
        self.assertEqual(self.entries()[0]["state"], "pending")
        self.assertEqual(len(self.engine.research.registry.list("results")), 1)
