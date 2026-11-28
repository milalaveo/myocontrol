"""Research publication authorization, body bounds and identity forwarding."""

import os
import unittest
from unittest.mock import AsyncMock, patch
from uuid import uuid4

import httpx
from fastapi.testclient import TestClient

from gateway.identity import principal
from gateway.main import app, requests_by_client


class ResearchBoundaryTests(unittest.TestCase):
    def setUp(self):
        requests_by_client.clear()
        self.actor = {
            "operator_id": uuid4(),
            "client_id": uuid4(),
            "scope": "desktop",
            "role": "operator",
        }
        app.dependency_overrides[principal] = lambda: self.actor
        self.addCleanup(app.dependency_overrides.clear)
        env = patch.dict(
            os.environ,
            {
                "CLOUD_INTERNAL_KEY": "research-test-internal-" * 3,
                "ML_SERVICE_URL": "http://ml",
                "GATEWAY_REQUESTS_PER_MINUTE": "1000",
                "GATEWAY_USERNAME": "dev",
                "GATEWAY_PASSWORD": "test-only",
            },
        )
        env.start()
        self.addCleanup(env.stop)
        self.client = TestClient(app)
        self.addCleanup(self.client.close)
        self.transport = AsyncMock()
        self.transport.__aenter__.return_value.request.return_value = httpx.Response(
            201, json={"publication_id": str(uuid4())}
        )
        mock = patch("gateway.research.httpx.AsyncClient", return_value=self.transport)
        mock.start()
        self.addCleanup(mock.stop)

    def test_publication_derives_identity_and_requires_nonreviewer_client(self):
        response = self.client.post(
            "/cloud/v1/research-publications",
            json={"format": "test"},
            headers={
                "X-Operator-ID": str(uuid4()),
                "X-Client-ID": str(uuid4()),
                "X-Cloud-Key": "spoof",
            },
        )
        self.assertEqual(201, response.status_code, response.text)
        call = self.transport.__aenter__.return_value.request.call_args
        self.assertEqual(("POST", "http://ml/v1/research-publications"), call.args[:2])
        self.assertEqual(
            str(self.actor["operator_id"]), call.kwargs["headers"]["X-Operator-ID"]
        )
        self.assertEqual(
            str(self.actor["client_id"]), call.kwargs["headers"]["X-Client-ID"]
        )
        for change in ({"scope": "web"}, {"role": "reviewer"}, {"client_id": None}):
            saved = dict(self.actor)
            self.actor.update(change)
            self.assertEqual(
                403,
                self.client.post(
                    "/cloud/v1/research-publications", json={}
                ).status_code,
            )
            self.actor = saved
        self.actor["scope"] = "training_worker"
        self.assertEqual(
            201,
            self.client.post("/cloud/v1/research-publications", json={}).status_code,
        )

    def test_large_publication_is_rejected_before_upstream(self):
        response = self.client.post(
            "/cloud/v1/research-publications", content=b"x" * 2_000_001
        )
        self.assertEqual(413, response.status_code)
        self.transport.__aenter__.return_value.request.assert_not_called()

    def test_package_download_and_provenance_are_owner_authenticated_literal_routes(
        self,
    ):
        identifier = uuid4()
        self.transport.__aenter__.return_value.request.return_value = httpx.Response(
            200,
            content=b'{"family":"svm","value":30.0}',
            headers={
                "ETag": '"example-sha"',
                "Content-Disposition": 'attachment; filename="model.json"',
            },
        )
        for suffix, upstream in (
            (f"models/{identifier}/package", f"registry/models/{identifier}/package"),
            (f"models/{identifier}/artifact", f"registry/models/{identifier}/artifact"),
            (f"models/{identifier}/report", f"registry/models/{identifier}/report"),
            (f"datasets/{identifier}", f"research-documents/datasets/{identifier}"),
        ):
            response = self.client.get("/cloud/v1/" + suffix)
            self.assertEqual(200, response.status_code, response.text)
            self.assertEqual(response.content, b'{"family":"svm","value":30.0}')
            self.assertEqual("no-store", response.headers["Cache-Control"])
            self.assertEqual('"example-sha"', response.headers["ETag"])
            call = self.transport.__aenter__.return_value.request.call_args
            self.assertEqual(("GET", "http://ml/v1/" + upstream), call.args[:2])

    def test_development_basic_proxy_cannot_access_publication(self):
        for path in (
            "research-publications",
            "research-jobs",
            "research-documents/datasets/" + str(uuid4()),
        ):
            response = self.client.get(
                "/experiments/v1/" + path, auth=("dev", "test-only")
            )
            self.assertEqual(403, response.status_code, response.text)

    def test_job_worker_scope_is_trusted_and_web_owner_may_submit(self):
        self.actor.update(scope="web", client_id=None)
        response = self.client.post("/cloud/v1/research-jobs", json={})
        self.assertEqual(response.status_code, 201, response.text)
        self.assertEqual(
            self.client.post("/cloud/v1/research-jobs/claim", json={}).status_code, 403
        )
        self.actor.update(scope="training_worker", client_id=uuid4())
        response = self.client.post(
            "/cloud/v1/research-jobs/claim",
            json={},
            headers={"X-Client-Scope": "desktop"},
        )
        self.assertEqual(response.status_code, 201, response.text)
        call = self.transport.__aenter__.return_value.request.call_args
        self.assertEqual(call.kwargs["headers"]["X-Client-Scope"], "training_worker")


if __name__ == "__main__":
    unittest.main()
