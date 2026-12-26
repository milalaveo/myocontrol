import os
import tempfile
import unittest
import uuid
from unittest.mock import patch

from fastapi.testclient import TestClient
from data_protocol.main import app


@unittest.skipUnless(
    os.getenv("DATA_DATABASE_URL"), "Requires a migrated disposable PostgreSQL"
)
class PublicationTests(unittest.TestCase):
    def setUp(self):
        self.directory = tempfile.TemporaryDirectory()
        self.addCleanup(self.directory.cleanup)
        self.environment = patch.dict(
            os.environ,
            {
                "CLOUD_INTERNAL_KEY": "publication-test-" * 4,
                "DATA_ARTIFACT_ROOT": self.directory.name,
            },
        )
        self.environment.start()
        self.addCleanup(self.environment.stop)
        self.client = TestClient(app)
        self.addCleanup(self.client.close)
        self.headers = {
            "X-Cloud-Key": "publication-test-" * 4,
            "X-Operator-ID": str(uuid.uuid4()),
            "X-Client-ID": str(uuid.uuid4()),
        }
        self.body = {
            "local_recording_id": str(uuid.uuid4()),
            "participant_key": "test-participant",
            "sample_rate_hz": 1000,
            "channel_map": [0, 1, 2, 3],
            "samples": [[1, 2, 3, 4], [2, 3, 4, 5]],
            "source_kind": "synthetic",
            "source_name": "test",
            "source_version": "1",
            "units": "dataset-native",
            "original_signal_key": str(uuid.uuid4()),
            "original_sha256": "a" * 64,
            "original_start_sample": 200,
        }

    def publish(self, body=None, headers=None):
        return self.client.post(
            "/v1/client-recordings",
            json=body or self.body,
            headers=headers or self.headers,
        )

    def test_publication_retry_client_rotation_and_conflicting_payload(self):
        first = self.publish()
        self.assertEqual(first.status_code, 201, first.text)
        self.assertEqual(self.publish().json(), first.json())
        rotated = {**self.headers, "X-Client-ID": str(uuid.uuid4())}
        self.assertEqual(self.publish(headers=rotated).json(), first.json())
        self.assertEqual(
            self.publish({**self.body, "samples": [[9, 8, 7, 6]]}).status_code, 409
        )
        items = self.client.get("/v1/client-recordings", headers=self.headers).json()[
            "items"
        ]
        self.assertEqual(len(items), 1)
        self.assertEqual(items[0]["original_start_sample"], 200)
        self.assertEqual(items[0]["original_end_sample"], 202)

    def test_four_channel_roundtrip_and_foreign_owner_isolation(self):
        invalid = {**self.body, "channel_map": [2, 5], "samples": [[1.5, 2.5], [3.5, 4.5]]}
        self.assertEqual(self.publish(invalid).status_code, 422)
        body = {**self.body, "channel_map": [0, 1, 2, 3], "samples": [[1.5, 2.5, 3.5, 4.5], [2.5, 3.5, 4.5, 5.5]]}
        result = self.publish(body)
        self.assertEqual(result.status_code, 201, result.text)
        identifier = result.json()["recording_id"]
        signal = self.client.get(
            f"/v1/client-recordings/{identifier}/signal", headers=self.headers
        )
        self.assertEqual(signal.status_code, 200, signal.text)
        self.assertEqual(signal.json()["samples"], body["samples"])
        self.assertEqual(signal.json()["channel_map"], [0, 1, 2, 3])
        foreign = {**self.headers, "X-Operator-ID": str(uuid.uuid4())}
        self.assertEqual(
            self.client.get("/v1/client-recordings", headers=foreign).json()["items"],
            [],
        )
        self.assertEqual(
            self.client.get(
                f"/v1/client-recordings/{identifier}/signal", headers=foreign
            ).status_code,
            404,
        )
        legacy = self.client.get(f"/v1/recordings/{identifier}/signal")
        self.assertEqual(legacy.status_code, 200)
        self.assertEqual(legacy.json()["samples"], body["samples"])
        row = self.client.get("/v1/client-recordings", headers=self.headers).json()[
            "items"
        ][0]
        from pathlib import Path

        (Path(self.directory.name) / row["artifact_sha256"]).write_text("corrupted")
        self.assertEqual(
            self.client.get(
                f"/v1/client-recordings/{identifier}/signal", headers=self.headers
            ).status_code,
            503,
        )

    def test_boundary_validation_and_read_without_client(self):
        self.assertEqual(self.client.get("/v1/client-recordings").status_code, 401)
        self.assertEqual(
            self.publish(headers={**self.headers, "X-Cloud-Key": "spoof"}).status_code,
            401,
        )
        read_headers = {
            key: value for key, value in self.headers.items() if key != "X-Client-ID"
        }
        self.assertEqual(
            self.client.get("/v1/client-recordings", headers=read_headers).status_code,
            200,
        )
        self.assertEqual(self.publish(headers=read_headers).status_code, 403)
        for changes in (
            {"channel_map": [0, 0, 2, 3]},
            {"samples": [[1, 2]]},
            {"purpose": "calibration"},
            {"participant_key": " "},
            {"source_kind": "unknown"},
        ):
            with self.subTest(changes=changes):
                self.assertEqual(
                    self.publish({**self.body, **changes}).status_code, 422
                )
        self.assertEqual(
            self.client.get(
                "/v1/client-recordings?limit=101", headers=self.headers
            ).status_code,
            422,
        )
        with patch.dict(os.environ, {"CLOUD_INTERNAL_KEY": ""}):
            self.assertEqual(
                self.client.get(
                    "/v1/client-recordings", headers=self.headers
                ).status_code,
                503,
            )

    def test_calibration_label_is_stored_as_a_segment(self):
        result = self.publish(
            {**self.body, "purpose": "calibration", "gesture_code": "rest"}
        )
        self.assertEqual(result.status_code, 201, result.text)
        from data_protocol.db import get_session
        from sqlalchemy import text

        with next(get_session()) as session:
            row = session.execute(
                text(
                    "SELECT gesture_code,start_sample,end_sample FROM data_protocol.labelled_segments WHERE recording_id=:id"
                ),
                {"id": result.json()["recording_id"]},
            ).one()
        self.assertEqual(tuple(row), ("rest", 0, 2))

    def test_original_library_gestures_use_authoritative_labels_and_legacy_fallback(
        self,
    ):
        legacy = {**self.body, "purpose": "calibration", "gesture_code": "rest"}
        self.assertEqual(self.publish(legacy).status_code, 201)
        annotations = {
            "segments": [
                {
                    "gesture": "rest",
                    "role": "research",
                    "repetition": 1,
                    "start_sample": 0,
                    "end_sample": 1,
                },
                {
                    "gesture": "fist",
                    "role": "research",
                    "repetition": 2,
                    "start_sample": 1,
                    "end_sample": 2,
                },
            ]
        }
        annotated = {
            **self.body,
            "local_recording_id": str(uuid.uuid4()),
            "original_signal_key": str(uuid.uuid4()),
            "original_start_sample": 0,
            "original_sample_count": 2,
            "original_recording_status": "completed",
            "original_annotations": annotations,
            "purpose": "research",
            "gesture_code": None,
        }
        result = self.publish(annotated)
        self.assertEqual(result.status_code, 201, result.text)
        response = self.client.get(
            "/v1/client-recordings/library", headers=self.headers
        )
        self.assertEqual(response.status_code, 200, response.text)
        codes = {item["id"]: item["gesture_codes"] for item in response.json()["items"]}
        self.assertEqual(codes[legacy["original_signal_key"]], ["rest"])
        self.assertEqual(codes[annotated["original_signal_key"]], ["fist", "rest"])
        path = "/v1/client-recordings/library/" + annotated["original_signal_key"]
        self.assertEqual(
            self.client.get(path, headers=self.headers).json()["gesture_codes"],
            ["fist", "rest"],
        )
        self.assertEqual(
            self.client.get(path + "/preview", headers=self.headers).json()[
                "recording"
            ]["gesture_codes"],
            ["fist", "rest"],
        )

    def test_original_library_reassembles_parts_and_preserves_annotation_offsets(self):
        body = {
            **self.body,
            "original_start_sample": 0,
            "original_sample_count": 4,
            "purpose": "calibration",
            "gesture_code": "fist",
        }
        first = self.publish(body)
        self.assertEqual(first.status_code, 201, first.text)
        path = "/v1/client-recordings/library/" + body["original_signal_key"]
        partial = self.client.get(path, headers=self.headers)
        self.assertEqual(partial.status_code, 200, partial.text)
        self.assertEqual(partial.json()["completeness"], "partial")
        self.assertEqual(
            self.client.get(path + "/signal", headers=self.headers).status_code, 409
        )
        second = {
            **body,
            "local_recording_id": str(uuid.uuid4()),
            "original_start_sample": 2,
            "samples": [[3, 4, 5, 6], [4, 5, 6, 7]],
        }
        self.assertEqual(self.publish(second).status_code, 201)
        self.assertEqual(self.publish(second).json(), self.publish(second).json())
        detail = self.client.get(path, headers=self.headers).json()
        self.assertEqual(detail["completeness"], "complete")
        self.assertEqual(detail["part_count"], 2)
        self.assertEqual(detail["received_samples"], 4)
        self.assertEqual(
            [(item["start_sample"], item["end_sample"]) for item in detail["segments"]],
            [(0, 2), (2, 4)],
        )
        listing = self.client.get("/v1/client-recordings/library", headers=self.headers)
        self.assertEqual(listing.status_code, 200, listing.text)
        self.assertEqual(len(listing.json()["items"]), 1)
        preview = self.client.get(
            path + "/preview?max_points=100", headers=self.headers
        )
        self.assertEqual(preview.status_code, 200, preview.text)
        self.assertEqual(
            [point["sample"] for point in preview.json()["points"]], [0, 1, 2, 3]
        )
        window = self.client.get(
            path + "/signal?start_sample=1&limit=2", headers=self.headers
        )
        self.assertEqual(window.status_code, 200, window.text)
        self.assertEqual(
            window.json()["samples"], [body["samples"][1], second["samples"][0]]
        )
        self.assertEqual(window.json()["next_start_sample"], 3)
        self.assertEqual(
            self.client.get(
                path + "/signal?start_sample=4", headers=self.headers
            ).status_code,
            416,
        )
        foreign = {**self.headers, "X-Operator-ID": str(uuid.uuid4())}
        self.assertEqual(self.client.get(path, headers=foreign).status_code, 404)

    def test_original_library_rejects_overlaps_and_changed_identity(self):
        body = {**self.body, "original_start_sample": 0, "original_sample_count": 4}
        self.assertEqual(self.publish(body).status_code, 201)
        for changes in (
            {"original_start_sample": 1},
            {"original_start_sample": 2, "original_sample_count": 5},
            {"original_start_sample": 2, "participant_key": "different"},
            {"original_start_sample": 2, "units": "ADC counts"},
        ):
            candidate = {**body, "local_recording_id": str(uuid.uuid4()), **changes}
            response = self.publish(candidate)
            self.assertEqual(response.status_code, 409, response.text)

    def test_legacy_recording_completeness_is_unknown(self):
        self.assertEqual(
            self.publish({**self.body, "original_start_sample": 0}).status_code, 201
        )
        path = "/v1/client-recordings/library/" + self.body["original_signal_key"]
        response = self.client.get(path, headers=self.headers)
        self.assertEqual(response.status_code, 200, response.text)
        self.assertEqual(response.json()["completeness"], "unknown")
        self.assertIsNone(response.json()["original_recording_status"])
        self.assertEqual(
            self.client.get(path + "/signal", headers=self.headers).status_code, 409
        )

    def test_original_session_outcome_is_immutable_and_not_upload_completeness(self):
        body = {
            **self.body,
            "original_start_sample": 0,
            "original_sample_count": 4,
            "original_recording_status": "stopped",
        }
        first = self.publish(body)
        self.assertEqual(first.status_code, 201, first.text)
        self.assertEqual(first.json(), self.publish(body).json())
        second = {
            **body,
            "local_recording_id": str(uuid.uuid4()),
            "original_start_sample": 2,
        }
        for status in ("completed", None):
            response = self.publish({**second, "original_recording_status": status})
            self.assertEqual(response.status_code, 409, response.text)
        response = self.publish(second)
        self.assertEqual(response.status_code, 201, response.text)
        path = "/v1/client-recordings/library/" + body["original_signal_key"]
        detail = self.client.get(path, headers=self.headers).json()
        self.assertEqual(detail["completeness"], "complete")
        self.assertEqual(detail["original_recording_status"], "stopped")

    def test_original_session_status_requires_total_length(self):
        self.assertEqual(
            self.publish(
                {**self.body, "original_recording_status": "completed"}
            ).status_code,
            422,
        )

    def test_original_annotations_are_authoritative_and_immutable_between_parts(self):
        annotations = {
            "segments": [
                {
                    "gesture": "rest",
                    "start_sample": 0,
                    "end_sample": 1,
                    "role": "research",
                    "repetition": 1,
                },
                {
                    "gesture": "fist",
                    "start_sample": 2,
                    "end_sample": 4,
                    "role": "test",
                    "repetition": 2,
                },
            ]
        }
        body = {
            **self.body,
            "original_start_sample": 0,
            "original_sample_count": 4,
            "original_recording_status": "completed",
            "original_annotations": annotations,
        }
        first = self.publish(body)
        self.assertEqual(first.status_code, 201, first.text)
        second = {
            **body,
            "local_recording_id": str(uuid.uuid4()),
            "original_start_sample": 2,
        }
        for altered in (None, {"segments": []}):
            response = self.publish({**second, "original_annotations": altered})
            self.assertEqual(response.status_code, 409, response.text)
        self.assertEqual(self.publish(second).status_code, 201)
        path = "/v1/client-recordings/library/" + body["original_signal_key"]
        detail = self.client.get(path, headers=self.headers).json()
        self.assertEqual(
            detail["original_annotations"]["segments"], annotations["segments"]
        )
        self.assertEqual(
            [
                (label["start_sample"], label["end_sample"], label["role"])
                for label in detail["segments"]
            ],
            [(0, 1, "research"), (2, 4, "test")],
        )

    def test_source_upload_server_download_preserves_partial_stopped_session(self):
        from pathlib import Path
        from myocontrol_runtime.storage.store import Store
        from myocontrol_runtime.research.service import ResearchService
        from myocontrol_runtime.sync.library import CloudLibrary

        metadata = {
            key: self.body[key]
            for key in (
                "sample_rate_hz",
                "channel_map",
                "source_kind",
                "source_name",
                "source_version",
                "units",
            )
        }
        metadata["sample_rate_hz"] = float(metadata["sample_rate_hz"])
        source = Store(Path(self.directory.name) / "source")
        research = ResearchService(source)
        ids = []
        for index, (role, status) in enumerate(
            (
                ("calibration", "completed"),
                ("test", "completed"),
                ("calibration", "stopped"),
            )
        ):
            identifier = source.create(
                metadata, "test-participant", "calibration", "fist"
            )
            ids.append(identifier)
            source.append(
                identifier,
                0,
                [[float(value) for value in sample] for sample in self.body["samples"]],
            )
            source.finish(identifier, status, "actual capture outcome")
            research.registry.put(
                "annotations",
                {
                    "id": identifier,
                    "session_id": str(uuid.UUID(int=123)),
                    "segments": [
                        {
                            "gesture": "fist",
                            "start_sample": 0,
                            "end_sample": 2,
                            "role": role,
                            "repetition": index + 1,
                        }
                    ],
                },
            )
        descriptor = {
            "id": str(uuid.UUID(int=123)),
            "participant_key": "test-participant",
            "status": "stopped",
            "budget": 1,
            "test_repetitions": 1,
            "recording_ids": ids,
            "calibration_recording_ids": ids[:1],
            "test_recording_ids": ids[1:2],
            "placement_note": "Marked forearm placement",
        }
        research.registry.put("sessions", descriptor)
        owner = self.headers["X-Operator-ID"]
        for identifier in ids:
            source.queue(identifier, owner)
        for entry in source.outbox(owner):
            response = self.publish(source.upload_body(entry))
            self.assertEqual(response.status_code, 201, response.text)
        destination = Store(Path(self.directory.name) / "destination")
        destination_research = ResearchService(destination)
        library = CloudLibrary(destination, destination_research)
        client = self.client
        headers = self.headers

        class Adapter:
            def call(self, method, path):
                response = client.request(
                    method,
                    path.replace(
                        "/cloud/v1/recordings/library", "/v1/client-recordings/library"
                    ),
                    headers=headers,
                )
                if response.status_code != 200:
                    raise AssertionError(response.text)
                return response.json()

        credentials = {"operator_id": owner}
        with patch.object(CloudLibrary, "client", return_value=Adapter()):
            first = library.download(credentials, ids[0])
            annotation = destination_research.registry.get("annotations", first["id"])
            session = destination_research.registry.get(
                "sessions", annotation["session_id"]
            )
            self.assertEqual(session["membership_status"], "partial")
            self.assertEqual(session["recording_ids"], [first["id"]])
            self.assertEqual(annotation["segments"][0]["role"], "calibration")
            second = library.download(credentials, ids[1])
            stopped = library.download(credentials, ids[2])
        self.assertEqual(stopped["status"], "stopped")
        self.assertEqual(stopped["purpose"], "research")
        session = destination_research.registry.get(
            "sessions", annotation["session_id"]
        )
        self.assertEqual(session["membership_status"], "complete")
        self.assertEqual(session["status"], "stopped")
        self.assertEqual(session["test_recording_ids"], [second["id"]])
        self.assertEqual(session["placement_note"], descriptor["placement_note"])
        self.assertNotEqual(session["id"], descriptor["id"])

    def test_sync_worker_accepts_exact_v1_v2_and_v3_receipts_with_optional_session(
        self,
    ):
        import hashlib
        import json
        from pathlib import Path
        from myocontrol_runtime.storage.store import Store
        from myocontrol_runtime.research.service import ResearchService
        from myocontrol_runtime.signals import canonical
        from myocontrol_runtime.sync.worker import SyncWorker

        metadata = {
            key: self.body[key]
            for key in (
                "sample_rate_hz",
                "channel_map",
                "source_kind",
                "source_name",
                "source_version",
                "units",
            )
        }
        metadata["sample_rate_hz"] = float(metadata["sample_rate_hz"])
        store = Store(Path(self.directory.name) / "receipt-profile")
        research = ResearchService(store)
        owner = self.headers["X-Operator-ID"]
        worker = SyncWorker(store, lambda *_: None)
        worker.close()  # Exercise once() deterministically, without its background thread.
        worker.credentials = {
            "operator_id": owner,
            "base": "http://localhost:8000",
            "token": "test",
            "expires_at": "2099-01-01T00:00:00+00:00",
        }
        worker.research = research
        for version, explicit_session in (
            (1, False),
            (2, False),
            (3, False),
            (3, True),
        ):
            identifier = store.create(metadata, "test-participant", "research", None)
            store.append(
                identifier,
                0,
                [[float(value) for value in sample] for sample in self.body["samples"]],
            )
            store.finish(identifier, "completed", "test")
            research.registry.put(
                "annotations",
                {
                    "id": identifier,
                    "segments": [
                        {
                            "gesture": "fist",
                            "start_sample": 0,
                            "end_sample": 2,
                            "role": "research",
                            "repetition": 1,
                        }
                    ],
                },
            )
            store.queue(identifier, owner)
            entry = next(
                item
                for item in store.outbox(owner)
                if item["recording_id"] == identifier
            )
            with store.connect() as connection:
                connection.execute(
                    "UPDATE outbox SET payload_version=? WHERE id=?",
                    (version, entry["id"]),
                )
                if explicit_session:
                    annotation = json.loads(entry["original_annotations"])
                    annotation["session"] = None
                    connection.execute(
                        "UPDATE outbox SET original_annotations=? WHERE id=?",
                        (canonical(annotation), entry["id"]),
                    )
            entry = next(
                item
                for item in store.outbox(owner)
                if item["recording_id"] == identifier
            )
            body = store.upload_body(entry)
            expected = hashlib.sha256(canonical(body).encode()).hexdigest()

            def publish_exact(method, path, payload):
                self.assertEqual(method, "POST")
                response = self.publish(payload)
                self.assertEqual(response.status_code, 201, response.text)
                self.assertEqual(response.json()["payload_sha256"], expected)
                return response.json()

            with patch(
                "myocontrol_runtime.sync.worker.CloudClient.call",
                side_effect=publish_exact,
            ):
                self.assertTrue(worker.once())
            acknowledged = next(
                item for item in store.outbox(owner) if item["id"] == entry["id"]
            )
            self.assertEqual(acknowledged["state"], "synced", acknowledged)
            retry = self.publish(body)
            self.assertEqual(retry.status_code, 201, retry.text)
            self.assertEqual(retry.json()["payload_sha256"], expected)

    def test_original_annotations_cannot_upgrade_legacy_metadata_mid_upload(self):
        body = {**self.body, "original_start_sample": 0, "original_sample_count": 4}
        self.assertEqual(self.publish(body).status_code, 201)
        changed = {
            **body,
            "local_recording_id": str(uuid.uuid4()),
            "original_start_sample": 2,
            "original_annotations": {"segments": []},
        }
        response = self.publish(changed)
        self.assertEqual(response.status_code, 409, response.text)


class AnnotationValidationTests(unittest.TestCase):
    def test_annotations_reject_ranges_unknown_roles_overlaps_and_wrong_membership(
        self,
    ):
        from pydantic import ValidationError
        from data_protocol.publications import ClientRecordingCreate

        recording_id = str(uuid.uuid4())
        segment = {
            "gesture": "fist",
            "start_sample": 0,
            "end_sample": 2,
            "role": "calibration",
            "repetition": 1,
        }
        body = {
            "local_recording_id": str(uuid.uuid4()),
            "participant_key": "p-01",
            "sample_rate_hz": 1000,
            "channel_map": [0, 1, 2, 3],
            "samples": [[1, 2, 3, 4], [2, 3, 4, 5]],
            "source_kind": "device",
            "source_name": "BITalino",
            "source_version": "1",
            "units": "ADC counts",
            "original_signal_key": recording_id,
            "original_sha256": "a" * 64,
            "original_start_sample": 0,
            "original_sample_count": 2,
            "original_annotations": {"segments": [segment]},
        }
        ClientRecordingCreate.model_validate(body)
        for changed in (
            {"end_sample": 3},
            {"start_sample": True},
            {"role": "invented"},
            {"repetition": 0},
        ):
            candidate = {
                **body,
                "original_annotations": {"segments": [{**segment, **changed}]},
            }
            with self.assertRaises(ValidationError):
                ClientRecordingCreate.model_validate(candidate)
        with self.assertRaises(ValidationError):
            ClientRecordingCreate.model_validate(
                {**body, "original_annotations": {"segments": [segment, segment]}}
            )
        session = {
            "id": str(uuid.uuid4()),
            "participant_key": "p-01",
            "status": "completed",
            "budget": 1,
            "test_repetitions": 1,
            "recording_ids": [recording_id],
            "calibration_recording_ids": [],
            "test_recording_ids": [recording_id],
            "placement_note": "",
        }
        with self.assertRaises(ValidationError):
            ClientRecordingCreate.model_validate(
                {
                    **body,
                    "original_annotations": {"segments": [segment], "session": session},
                }
            )
        with self.assertRaises(ValidationError):
            ClientRecordingCreate.model_validate(
                {**body, "original_sample_count": None}
            )
