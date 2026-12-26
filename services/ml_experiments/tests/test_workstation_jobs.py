import copy
import os
import tempfile
from concurrent.futures import ThreadPoolExecutor
from uuid import uuid4
from unittest.mock import patch
import unittest

from fastapi.testclient import TestClient
from sqlalchemy import text

from test_publications import publication_fixture
from ml_experiments.publication_schemas import checksum


@unittest.skipUnless(
    os.getenv("ML_DATABASE_URL"), "Requires isolated migrated PostgreSQL"
)
class WorkstationJobsTests(unittest.TestCase):
    def setUp(self):
        from ml_experiments.main import app

        self.environment = patch.dict(
            os.environ, {"CLOUD_INTERNAL_KEY": "job-review-secret-" * 4}
        )
        self.environment.start()
        self.addCleanup(self.environment.stop)
        self.client = TestClient(app)
        self.addCleanup(self.client.close)
        self.headers = {
            "X-Cloud-Key": "job-review-secret-" * 4,
            "X-Operator-ID": str(uuid4()),
            "X-Client-ID": str(uuid4()),
            "X-Client-Scope": "training_worker",
        }
        self.spec = {
            "format": "myocontrol-source-job-v1",
            "family": "lda",
            "name": "Review source model",
            "recording_ids": ["original-rest", "original-fist"],
            "parameters": {},
            "seed": 7,
        }

    def submit(self, **extra):
        body = {"submission_key": str(uuid4()), "specification": self.spec, **extra}
        response = self.client.post(
            "/v1/research-jobs", json=body, headers=self.headers
        )
        self.assertEqual(response.status_code, 201, response.text)
        return response.json(), body

    def claim(self, headers=None, claim_id=None):
        return self.client.post(
            "/v1/research-jobs/claim",
            json={"claim_id": claim_id or str(uuid4())},
            headers=headers or self.headers,
        )

    def bundle(self):
        bundle = publication_fixture()
        bundle["results"] = []
        bundle["runs"] = [
            run for run in bundle["runs"] if run["kind"] == "source_train"
        ]
        dataset = bundle["datasets"][0]
        dataset["members"] = [
            member for member in dataset["members"] if member["role"] == "source_train"
        ]
        for member, original in zip(dataset["members"], self.spec["recording_ids"]):
            member["original_signal_key"] = original
        dataset["sha256"] = checksum(
            {k: v for k, v in dataset.items() if k != "sha256"}
        )
        bundle["runs"][0]["manifest_sha256"] = dataset["sha256"]
        bundle["runs"][0]["parameters"]["source_recording_ids"] = self.spec[
            "recording_ids"
        ]
        return bundle

    def test_submit_retry_owner_and_worker_scope(self):
        job, body = self.submit()
        retried = self.client.post("/v1/research-jobs", json=body, headers=self.headers)
        self.assertEqual(retried.json(), job)
        changed = copy.deepcopy(body)
        changed["specification"]["seed"] = 8
        self.assertEqual(
            self.client.post(
                "/v1/research-jobs", json=changed, headers=self.headers
            ).status_code,
            409,
        )
        foreign = {**self.headers, "X-Operator-ID": str(uuid4())}
        self.assertEqual(
            self.client.get(
                "/v1/research-jobs/" + job["id"], headers=foreign
            ).status_code,
            404,
        )
        self.assertEqual(
            self.client.get("/v1/research-jobs", headers=foreign).json()["items"], []
        )
        self.assertEqual(
            self.claim({**self.headers, "X-Client-Scope": "desktop"}).status_code, 403
        )

    def test_exclusive_claim_heartbeat_atomic_completion_and_retries(self):
        job, _ = self.submit()
        with ThreadPoolExecutor(max_workers=2) as executor:
            responses = list(executor.map(lambda _: self.claim(), range(2)))
        self.assertEqual([200, 200], [r.status_code for r in responses])
        acquired = [r.json() for r in responses if r.json()["job"]]
        self.assertEqual(len(acquired), 1)
        claimed = acquired[0]
        lease = {"lease_token": claimed["lease_token"]}
        path = "/v1/research-jobs/" + job["id"]
        wrong = {**self.headers, "X-Client-ID": str(uuid4())}
        self.assertEqual(
            self.client.post(
                path + "/heartbeat", json=lease, headers=wrong
            ).status_code,
            409,
        )
        self.assertEqual(
            self.client.post(
                path + "/heartbeat", json=lease, headers=self.headers
            ).status_code,
            200,
        )
        bundle = self.bundle()
        malformed = copy.deepcopy(bundle)
        malformed["models"][0]["artifact"]["intercepts"][0] = 99
        self.assertEqual(
            self.client.post(
                path + "/complete",
                json={**lease, "publication": malformed},
                headers=self.headers,
            ).status_code,
            422,
        )
        self.assertEqual(
            self.client.get(path, headers=self.headers).json()["status"], "running"
        )
        response = self.client.post(
            path + "/complete",
            json={**lease, "publication": bundle},
            headers=self.headers,
        )
        self.assertEqual(response.status_code, 200, response.text)
        completed = response.json()
        self.assertEqual(completed["status"], "succeeded")
        self.assertEqual(len(completed["receipt"]["model_ids"]), 1)
        retried = self.client.post(
            path + "/complete",
            json={**lease, "publication": bundle},
            headers=self.headers,
        )
        self.assertEqual(retried.json(), completed)
        self.assertEqual(
            self.client.post(
                path + "/fail", json={**lease, "error": "late"}, headers=self.headers
            ).status_code,
            409,
        )

    def test_expired_lease_terminal_history_new_retry_and_failure_idempotency(self):
        job, _ = self.submit()
        claimed = self.claim().json()
        from ml_experiments.db import session_factory

        with session_factory()() as session:
            session.execute(
                text(
                    "UPDATE ml_experiments.workstation_jobs SET heartbeat_at=started_at,lease_expires_at=started_at+interval '1 microsecond' WHERE id=:id"
                ),
                {"id": job["id"]},
            )
            session.commit()
        lease = {"lease_token": claimed["lease_token"]}
        path = "/v1/research-jobs/" + job["id"]
        response = self.client.post(
            path + "/heartbeat", json=lease, headers=self.headers
        )
        self.assertEqual(response.status_code, 409, response.text)
        self.assertEqual(
            self.client.get(path, headers=self.headers).json()["status"], "interrupted"
        )
        retry, _ = self.submit(retry_of_id=job["id"])
        claim_id = str(uuid4())
        next_claim = self.claim(claim_id=claim_id).json()
        self.assertEqual(next_claim, self.claim(claim_id=claim_id).json())
        self.assertEqual(next_claim["job"]["id"], retry["id"])
        failure = {
            "lease_token": next_claim["lease_token"],
            "error": "Input recording is incomplete",
        }
        failpath = "/v1/research-jobs/" + retry["id"] + "/fail"
        failed = self.client.post(failpath, json=failure, headers=self.headers)
        self.assertEqual(failed.status_code, 200, failed.text)
        self.assertEqual(
            failed.json(),
            self.client.post(failpath, json=failure, headers=self.headers).json(),
        )
        self.assertEqual(
            self.client.post(
                failpath, json={**failure, "error": "Changed"}, headers=self.headers
            ).status_code,
            409,
        )

    def test_parameters_cannot_request_code_or_silently_ignored_configuration(self):
        for family, parameters in [
            ("lda", {"shrinkage": 0.2}),
            ("svm", {"shell": "x"}),
            ("mlp", {"max_epochs": 1}),
            ("svm", {"max_iterations": 10.5}),
        ]:
            response = self.client.post(
                "/v1/research-jobs",
                json={
                    "submission_key": str(uuid4()),
                    "specification": {
                        **self.spec,
                        "family": family,
                        "parameters": parameters,
                    },
                },
                headers=self.headers,
            )
            self.assertEqual(response.status_code, 422, response.text)

    def test_real_workstation_worker_all_families_and_durable_lost_completion(self):
        from datetime import datetime, timedelta, timezone
        from four_channel_support import generate_repetitions
        from myocontrol_runtime.gestures import CLASSES
        from myocontrol_runtime.research.worker import WorkstationWorker
        from myocontrol_runtime.sync.client import CloudError

        examples = {}
        for item in generate_repetitions():
            if item["participant_key"] == "demo-source-01" and item["repetition"] == 1:
                examples["original-" + item["gesture"]] = item
            if len(examples) == len(CLASSES):
                break
        for family in ("lda", "svm", "mlp"):
            self.spec.update(family=family, recording_ids=list(examples))
            job, _ = self.submit()
            complete_hashes = []
            dropped = [False]
            test = self

            class Adapter:
                def call(self, method, path, body=None):
                    if path == "/auth/v1/me":
                        return {
                            "scope": "training_worker",
                            "operator_id": test.headers["X-Operator-ID"],
                        }
                    is_complete = path.endswith("/complete")
                    if is_complete:
                        complete_hashes.append(checksum(body))
                    if is_complete and family == "mlp" and not dropped[0]:
                        dropped[0] = True
                        raise CloudError("Connection lost before request delivery", 502)
                    response = test.client.request(
                        method,
                        path.replace("/cloud/v1/", "/v1/"),
                        json=body,
                        headers=test.headers,
                    )
                    if response.status_code >= 400:
                        raise CloudError(response.text, response.status_code)
                    if is_complete and family == "svm" and not dropped[0]:
                        dropped[0] = True
                        raise CloudError("Connection lost after server commit", 502)
                    return response.json()

            credentials = {
                "base": "http://testserver",
                "token": "test-only",
                "operator_id": self.headers["X-Operator-ID"],
                "expires_at": (
                    datetime.now(timezone.utc) + timedelta(hours=1)
                ).isoformat(),
            }
            with tempfile.TemporaryDirectory() as directory:
                worker = WorkstationWorker(directory, credentials, client=Adapter())

                def download(_credentials, original):
                    item = examples[original]
                    identifier = worker.store.create(
                        item["metadata"],
                        item["participant_key"],
                        "research",
                        item["gesture"],
                    )
                    worker.store.append(identifier, 0, item["samples"])
                    return worker.store.finish(
                        identifier, "completed", "Downloaded test fixture"
                    )

                with patch.object(
                    worker.library, "download", side_effect=download
                ) as downloaded:
                    if family == "lda":
                        outcome = worker.once()
                    else:
                        with self.assertRaises(CloudError):
                            worker.once()
                        self.assertTrue(worker.publication_path.exists())
                        with patch(
                            "myocontrol_runtime.research.worker.train_source",
                            side_effect=AssertionError("A retry must not fit again"),
                        ):
                            outcome = worker.once()
                    self.assertEqual(downloaded.call_count, len(CLASSES))
                self.assertEqual(outcome["status"], "succeeded")
                self.assertEqual(outcome["id"], job["id"])
                self.assertEqual(len(outcome["receipt"]["model_ids"]), 1)
                self.assertFalse(worker.publication_path.exists())
                if family == "mlp":
                    self.assertEqual(len(complete_hashes), 2)
                    self.assertEqual(complete_hashes[0], complete_hashes[1])
