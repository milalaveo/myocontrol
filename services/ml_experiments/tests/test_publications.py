import copy
from datetime import datetime, timezone
import os
from pathlib import Path
import sys
import tempfile
import threading
import unittest
from unittest.mock import patch
from uuid import uuid4

from fastapi.testclient import TestClient
from pydantic import ValidationError

from ml_experiments.publication_schemas import ResearchPublication, checksum

sys.path.insert(0, str(Path(__file__).resolve().parents[3] / "local-runtime" / "tests"))
from four_channel_support import prepare_fixture


def publication_fixture():
    identifier = lambda: str(uuid4())
    dataset_id, train_id, model_id, evaluation_id, result_id = [
        identifier() for _ in range(5)
    ]
    contract = {
        "version": "time-domain-4ch-dc-v1",
        "channels": 4,
        "channel_map": [0, 1, 2, 3],
        "sample_rate_hz": 1000,
        "units": "dataset-native",
        "window_ms": 200,
        "step_ms": 100,
    }
    members = []
    for role, participant in (
        ("source_train", "demo-source"),
        ("calibration", "demo-target"),
        ("test", "demo-target"),
    ):
        for gesture in ("rest", "fist"):
            members.append(
                {
                    "recording_id": identifier(),
                    "participant_key": participant,
                    "role": role,
                    "gesture": gesture,
                    "repetition": 1,
                    "sha256": checksum([role, gesture, participant]),
                    "source_start_sample": 0,
                    "source_end_sample": 6000,
                }
            )
    dataset = {
        "id": dataset_id,
        "name": "Synthetic protocol",
        "source_kind": "synthetic",
        "classes": ["rest", "fist"],
        "members": members,
        "feature_contract": contract,
    }
    dataset["sha256"] = checksum(dataset)
    time = datetime.now(timezone.utc).isoformat()
    base = {
        "family": "lda",
        "condition": "source_only",
        "execution_location": "local_workstation",
        "dataset_id": dataset_id,
        "manifest_id": dataset_id,
        "manifest_sha256": dataset["sha256"],
        "target_participant_id": None,
        "calibration_subset_id": None,
        "parent_model_id": None,
        "evaluated_model_id": None,
        "parameters": {},
        "seed": 7,
        "software_version": "test-v1",
        "created_at": time,
        "started_at": time,
        "completed_at": time,
        "status": "succeeded",
        "error": None,
    }
    train = {
        **base,
        "id": train_id,
        "name": "Synthetic source training",
        "kind": "source_train",
    }
    evaluation = {
        **base,
        "id": evaluation_id,
        "name": "Synthetic evaluation",
        "kind": "evaluate",
        "target_participant_id": identifier(),
        "evaluated_model_id": model_id,
    }
    artifact = {
        "family": "lda",
        "classes": ["rest", "fist"],
        "coefficients": [[0.0] * 20, [0.1] * 20],
        "intercepts": [0.0, 0.0],
        "feature_config": contract,
        "training": {
            "source_recording_ids": [
                member["recording_id"]
                for member in members
                if member["role"] == "source_train"
            ]
        },
    }
    model = {
        "id": model_id,
        "run_id": train_id,
        "name": "Synthetic source model",
        "family": "lda",
        "condition": "source_only",
        "dataset_id": dataset_id,
        "feature_contract": contract,
        "sha256": checksum(artifact),
        "artifact": artifact,
        "adaptation_method": "none",
    }
    result = {
        "id": result_id,
        "run_id": evaluation_id,
        "model_id": model_id,
        "dataset_id": dataset_id,
        "metrics": {
            "class_order": ["rest", "fist"],
            "confusion_matrix": [[8, 2], [1, 9]],
            "accuracy": 0.85,
            "macro_f1": (16 / 19 + 18 / 21) / 2,
            "rest_false_activation_rate": 0.2,
            "rest_missing_reason": None,
        },
    }
    return {
        "format": "myocontrol-research-v1",
        "publication_id": identifier(),
        "datasets": [dataset],
        "runs": [evaluation, train],
        "models": [model],
        "results": [result],
    }


class PublicationContractTests(unittest.TestCase):
    def test_accepts_consistent_precomputed_report_and_safe_model(self):
        body = publication_fixture()
        self.assertEqual(2, len(ResearchPublication.model_validate(body).runs))

    def test_rejects_forged_metrics_and_corrupt_model(self):
        for field in ("accuracy", "macro_f1", "rest_false_activation_rate"):
            body = publication_fixture()
            body["results"][0]["metrics"][field] = 0.123
            with self.assertRaises(ValidationError):
                ResearchPublication.model_validate(body)
        body = publication_fixture()
        body["models"][0]["artifact"]["intercepts"][0] = 100
        with self.assertRaises(ValidationError):
            ResearchPublication.model_validate(body)

    def test_rejects_source_target_leakage_and_reused_intervals(self):
        for mode in ("participant", "recording", "sha256", "original_signal_key"):
            body = publication_fixture()
            dataset = body["datasets"][0]
            source, target = dataset["members"][0], dataset["members"][-1]
            key = {"participant": "participant_key", "recording": "recording_id"}.get(
                mode, mode
            )
            if mode == "original_signal_key":
                source[key] = "shared-original"
            target[key] = source[key]
            dataset["sha256"] = checksum(
                {key: value for key, value in dataset.items() if key != "sha256"}
            )
            with self.assertRaises(ValidationError):
                ResearchPublication.model_validate(body)

    def test_rejects_inconsistent_optional_metrics(self):
        for extra in (
            {"balanced_accuracy": 0.5},
            {"test_windows": 21},
            {"per_class": []},
            {
                "per_class": [
                    {
                        "class_code": "rest",
                        "support": 10,
                        "precision": 0.5,
                        "recall": 0.8,
                        "f1": 16 / 19,
                    },
                    {
                        "class_code": "fist",
                        "support": 10,
                        "precision": 9 / 11,
                        "recall": 0.9,
                        "f1": 18 / 21,
                    },
                ]
            },
        ):
            body = publication_fixture()
            body["results"][0]["metrics"].update(extra)
            with self.assertRaises(ValidationError):
                ResearchPublication.model_validate(body)

    def test_missing_rest_is_explicit_and_nonfinite_values_are_rejected(self):
        body = publication_fixture()
        body["results"][0]["metrics"]["confusion_matrix"] = [[0, 0], [1, 9]]
        body["results"][0]["metrics"].update(
            accuracy=0.9,
            macro_f1=18 / 19 / 2,
            rest_false_activation_rate=None,
            rest_missing_reason="No rest test windows",
        )
        ResearchPublication.model_validate(body)
        body["runs"][0]["parameters"]["invalid"] = float("nan")
        with self.assertRaises(ValidationError):
            ResearchPublication.model_validate(body)

    def test_malformed_nested_json_returns_validation_errors(self):
        for field, value in (
            ("classes", None),
            ("classes", [["rest"], "fist"]),
            ("coefficients", None),
            ("feature_config", []),
        ):
            body = publication_fixture()
            body["models"][0]["artifact"][field] = value
            body["models"][0]["sha256"] = checksum(body["models"][0]["artifact"])
            with self.subTest(field=field, value=value), self.assertRaises(
                ValidationError
            ):
                ResearchPublication.model_validate(body)
        body = publication_fixture()
        body["results"][0]["metrics"]["class_order"] = [["rest"], "fist"]
        with self.assertRaises(ValidationError):
            ResearchPublication.model_validate(body)


@unittest.skipUnless(
    os.environ.get("ML_DATABASE_URL"),
    "ML_DATABASE_URL must provide a local PostgreSQL connection with CREATEDB",
)
class ResearchPublicationIntegrationTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        from sqlalchemy import create_engine
        from sqlalchemy.engine import make_url
        from sqlalchemy.orm import sessionmaker

        url = make_url(os.environ["ML_DATABASE_URL"])
        if url.host not in {"localhost", "127.0.0.1", "::1"}:
            raise RuntimeError("Publication tests require a local PostgreSQL server")
        # Never migrate or write into the caller's database. Own the test DB and
        # its complete lifecycle instead of requiring a particular external name.
        name = "myocontrol_review_publications_" + uuid4().hex
        admin = create_engine(url, isolation_level="AUTOCOMMIT")
        cls.addClassCleanup(admin.dispose)
        quoted = admin.dialect.identifier_preparer.quote(name)
        with admin.connect() as connection:
            connection.exec_driver_sql("CREATE DATABASE " + quoted)

        def drop_owned_database():
            with admin.connect() as connection:
                connection.exec_driver_sql("DROP DATABASE " + quoted)

        cls.addClassCleanup(drop_owned_database)
        cls.engine = create_engine(url.set(database=name))
        cls.addClassCleanup(cls.engine.dispose)
        cls.sessions = sessionmaker(cls.engine, expire_on_commit=False)
        migrations = Path(__file__).resolve().parents[1] / "migrations"
        with cls.engine.begin() as connection:
            # These are complete PostgreSQL scripts, including PL/pgSQL %ROWTYPE;
            # execute without parameter interpolation or statement preparation.
            with connection.connection.driver_connection.cursor() as cursor:
                for migration in sorted(migrations.glob("*.sql")):
                    cursor.execute(migration.read_text(encoding="utf-8"), prepare=False)

    def setUp(self):
        from sqlalchemy import text
        from ml_experiments.db import get_session
        from ml_experiments.main import app

        with self.sessions() as session:
            self.assertTrue(
                session.execute(text("SELECT current_database()"))
                .scalar_one()
                .startswith("myocontrol_review_"),
                "Publication integration tests require an isolated review database",
            )

        def isolated_session():
            with self.sessions() as session:
                yield session

        overrides = app.dependency_overrides.copy()
        app.dependency_overrides[get_session] = isolated_session

        def restore_overrides():
            app.dependency_overrides.clear()
            app.dependency_overrides.update(overrides)

        self.addCleanup(restore_overrides)
        self.environment = patch.dict(
            os.environ, {"CLOUD_INTERNAL_KEY": "publication-test-only-" + "x" * 32}
        )
        self.environment.start()
        self.addCleanup(self.environment.stop)
        self.client = TestClient(app)
        self.addCleanup(self.client.close)
        self.owner, self.other, self.device = uuid4(), uuid4(), uuid4()
        self.headers = {
            "X-Cloud-Key": os.environ["CLOUD_INTERNAL_KEY"],
            "X-Operator-ID": str(self.owner),
            "X-Client-ID": str(self.device),
        }

    def test_uses_its_own_database_instead_of_the_configured_database(self):
        from sqlalchemy import text
        from sqlalchemy.engine import make_url

        with self.sessions() as session:
            actual = session.execute(text("SELECT current_database()")).scalar_one()
        self.assertNotEqual(actual, make_url(os.environ["ML_DATABASE_URL"]).database)
        self.assertTrue(actual.startswith("myocontrol_review_publications_"))

    def test_atomic_publication_idempotency_ownership_and_model_download(self):
        body = publication_fixture()
        response = self.client.post(
            "/v1/research-publications", json=body, headers=self.headers
        )
        self.assertEqual(201, response.status_code, response.text)
        receipt = response.json()
        self.assertEqual(checksum(body), receipt["payload_sha256"])
        self.assertEqual(
            receipt,
            self.client.post(
                "/v1/research-publications", json=body, headers=self.headers
            ).json(),
        )
        self.assertEqual(
            receipt,
            self.client.get(
                "/v1/research-publications/" + body["publication_id"],
                headers=self.headers,
            ).json(),
        )
        model_id = receipt["model_ids"][0]
        downloaded = self.client.get(
            f"/v1/registry/models/{model_id}/artifact", headers=self.headers
        )
        self.assertEqual(200, downloaded.status_code, downloaded.text)
        self.assertEqual(body["models"][0]["sha256"], checksum(downloaded.json()))
        report = self.client.get(
            f"/v1/registry/models/{model_id}/report", headers=self.headers
        )
        self.assertEqual(200, report.status_code, report.text)
        self.assertEqual(
            body["results"][0]["metrics"], report.json()["results"][0]["metrics"]
        )
        dataset_id = report.json()["links"]["dataset_id"]
        dataset = self.client.get(
            f"/v1/research-documents/datasets/{dataset_id}", headers=self.headers
        )
        self.assertEqual(200, dataset.status_code, dataset.text)
        self.assertEqual(body["datasets"][0], dataset.json()["snapshot"])
        foreign = {**self.headers, "X-Operator-ID": str(self.other)}
        self.assertEqual(
            404,
            self.client.get(
                f"/v1/registry/models/{model_id}/artifact", headers=foreign
            ).status_code,
        )
        self.assertEqual(
            404,
            self.client.get(
                f"/v1/registry/models/{model_id}/report", headers=foreign
            ).status_code,
        )
        self.assertEqual(
            404,
            self.client.get(
                f"/v1/research-documents/datasets/{dataset_id}", headers=foreign
            ).status_code,
        )
        # Bundled source IDs may be reused safely by different accounts.
        foreign_receipt = self.client.post(
            "/v1/research-publications", json=body, headers=foreign
        )
        self.assertEqual(201, foreign_receipt.status_code, foreign_receipt.text)
        self.assertNotEqual(model_id, foreign_receipt.json()["model_ids"][0])
        changed = copy.deepcopy(body)
        changed["runs"][0]["name"] = "Conflicting content"
        self.assertEqual(
            409,
            self.client.post(
                "/v1/research-publications", json=changed, headers=self.headers
            ).status_code,
        )
        registry = self.client.get("/v1/registry/results", headers=self.headers)
        self.assertEqual(200, registry.status_code, registry.text)
        self.assertEqual(1, len(registry.json()["items"]))

    def test_rejects_missing_client_and_rolls_back_missing_dependencies(self):
        body = publication_fixture()
        self.assertEqual(
            403,
            self.client.post(
                "/v1/research-publications",
                json=body,
                headers={
                    key: value
                    for key, value in self.headers.items()
                    if key != "X-Client-ID"
                },
            ).status_code,
        )
        body["runs"] = [body["runs"][0]]
        body["models"] = []
        response = self.client.post(
            "/v1/research-publications", json=body, headers=self.headers
        )
        self.assertEqual(422, response.status_code, response.text)
        self.assertEqual(
            [],
            self.client.get("/v1/registry/runs", headers=self.headers).json()["items"],
        )

    def test_failed_and_interrupted_history_can_publish_without_models_or_scores(self):
        for status in ("failed", "interrupted"):
            body = publication_fixture()
            run = body["runs"][-1]
            run.update(
                status=status,
                error="Synthetic executor stopped before producing a model",
            )
            body.update(runs=[run], models=[], results=[])
            response = self.client.post(
                "/v1/research-publications", json=body, headers=self.headers
            )
            self.assertEqual(201, response.status_code, response.text)
            self.assertEqual([], response.json()["model_ids"])
            self.assertEqual([], response.json()["result_ids"])
        runs = self.client.get("/v1/registry/runs", headers=self.headers).json()[
            "items"
        ]
        self.assertEqual({"failed", "interrupted"}, {run["status"] for run in runs})

    def test_real_runtime_exports_all_conditions_and_preserves_computed_reports(self):
        runtime = Path(__file__).resolve().parents[3] / "local-runtime"
        sys.path.insert(0, str(runtime))
        from myocontrol_runtime.research.service import ResearchService
        from myocontrol_runtime.storage.store import Store

        with tempfile.TemporaryDirectory() as directory:
            service = ResearchService(Store(directory))
            dataset = prepare_fixture(service)["datasets"][0]
            for family, condition in (
                (family, condition)
                for family in ("lda", "svm", "mlp")
                for condition in ("source_only", "target_only", "personalised")
            ):
                with self.subTest(family=family, condition=condition):
                    local = service.run(
                        dataset["id"], condition=condition, budget=2, family=family
                    )
                    bundle = service.export_bundle(local["result"]["id"])
                    response = self.client.post(
                        "/v1/research-publications", json=bundle, headers=self.headers
                    )
                    self.assertEqual(201, response.status_code, response.text)
                    receipt = response.json()
                    result_id = receipt["maps"]["results"][local["result"]["id"]]
                    published = self.client.get(
                        f"/v1/registry/results/{result_id}", headers=self.headers
                    )
                    self.assertEqual(200, published.status_code, published.text)
                    self.assertEqual(
                        local["result"]["metrics"]["macro_f1"],
                        published.json()["macro_f1"],
                    )
                    self.assertEqual(
                        receipt,
                        self.client.post(
                            "/v1/research-publications",
                            json=bundle,
                            headers=self.headers,
                        ).json(),
                    )

    def test_sync_worker_survives_lost_receipt_and_reuses_published_source_dependencies(
        self,
    ):
        runtime = Path(__file__).resolve().parents[3] / "local-runtime"
        sys.path.insert(0, str(runtime))
        from myocontrol_runtime.research.service import ResearchService
        from myocontrol_runtime.storage.store import Store
        from myocontrol_runtime.sync.client import CloudClient, CloudError
        from myocontrol_runtime.sync.worker import SyncWorker

        with tempfile.TemporaryDirectory() as directory:
            store = Store(directory)
            research = ResearchService(store)
            dataset = prepare_fixture(research)["datasets"][0]
            worker = SyncWorker.__new__(SyncWorker)
            worker.store, worker.research, worker.lock = (
                store,
                research,
                threading.Lock(),
            )
            worker.emit = lambda *args: None
            worker.credentials = {
                "operator_id": str(self.owner),
                "base": "https://example.test",
                "token": "test-token",
                "expires_at": "2099-01-01T00:00:00Z",
            }
            lose_receipt = [True]

            def bridge(_client, method, path, body=None):
                response = self.client.request(
                    method,
                    path.replace("/cloud/v1/", "/v1/"),
                    json=body,
                    headers=self.headers,
                )
                if response.status_code >= 400:
                    raise CloudError(response.text, response.status_code)
                if lose_receipt[0]:
                    lose_receipt[0] = False
                    raise CloudError("Connection lost after server commit", 502)
                return response.json()

            with patch.object(CloudClient, "call", bridge):
                for index, condition in enumerate(
                    ("source_only", "personalised", "target_only", "target_only")
                ):
                    local = research.run(dataset["id"], condition=condition, budget=2)
                    research.registry.queue_publication(
                        local["run"]["id"], str(self.owner)
                    )
                    self.assertTrue(worker.once())
                    if index == 0:
                        entry = research.registry.publication_entries(str(self.owner))[
                            0
                        ]
                        self.assertEqual("pending", entry["state"])
                        research.registry.retry_publications(str(self.owner))
                        self.assertTrue(worker.once())
                    entry = next(
                        item
                        for item in research.registry.publication_entries(
                            str(self.owner)
                        )
                        if item["run_id"] == local["run"]["id"]
                    )
                    self.assertEqual("synced", entry["state"], entry)
                    self.assertEqual(
                        local["result"]["id"], entry["receipt"]["publication_id"]
                    )
                    self.assertIn(
                        local["model"]["id"], entry["receipt"]["maps"]["models"]
                    )
                with patch(
                    "myocontrol_runtime.research.methods.sufficient_statistics",
                    side_effect=ValueError("Synthetic fitting failure"),
                ):
                    with self.assertRaises(ValueError):
                        research.run(dataset["id"], condition="target_only", budget=1)
                failed = next(
                    item
                    for item in research.library()["runs"]
                    if item["status"] == "failed"
                )
                research.registry.queue_publication(failed["id"], str(self.owner))
                self.assertTrue(worker.once())
                failed_entry = next(
                    item
                    for item in research.registry.publication_entries(str(self.owner))
                    if item["run_id"] == failed["id"]
                )
                self.assertEqual("synced", failed_entry["state"], failed_entry)
                self.assertEqual([], failed_entry["receipt"]["result_ids"])
            results = self.client.get(
                "/v1/registry/results", headers=self.headers
            ).json()["items"]
            models = self.client.get(
                "/v1/registry/models", headers=self.headers
            ).json()["items"]
            self.assertEqual(4, len(results))
            self.assertEqual(4, len(models))

    def test_real_safe_svm_mlp_artifacts_publish_and_reject_corruption(self):
        import numpy as np
        from myocontrol_runtime.research.methods import fit_method

        for family in ("svm", "mlp"):
            body = publication_fixture()
            body["runs"] = [
                run for run in body["runs"] if run["kind"] == "source_train"
            ]
            body["runs"][0]["family"] = family
            body["results"] = []
            model = body["models"][0]
            random = np.random.default_rng(7)
            features = np.concatenate(
                [random.normal(-2, 0.1, (12, 20)), random.normal(2, 0.1, (12, 20))]
            )
            artifact = fit_method(
                family,
                features,
                ["rest"] * 12 + ["fist"] * 12,
                model["feature_contract"],
            )
            artifact["training"]["source_recording_ids"] = model["artifact"][
                "training"
            ]["source_recording_ids"]
            model.update(family=family, artifact=artifact, sha256=checksum(artifact))
            dataset = body["datasets"][0]
            dataset["classes"] = artifact["classes"]
            dataset["sha256"] = checksum(
                {k: v for k, v in dataset.items() if k != "sha256"}
            )
            body["runs"][0]["manifest_sha256"] = dataset["sha256"]
            response = self.client.post(
                "/v1/research-publications", json=body, headers=self.headers
            )
            self.assertEqual(response.status_code, 201, response.text)
            remote = response.json()["model_ids"][0]
            downloaded = self.client.get(
                f"/v1/registry/models/{remote}/artifact", headers=self.headers
            )
            self.assertEqual(downloaded.json(), artifact)
            broken = copy.deepcopy(body)
            pool = broken["models"][0]["artifact"][
                "source_pool" if family == "svm" else "replay_pool"
            ]
            pool["features"][0][0] += 1
            broken["models"][0]["sha256"] = checksum(broken["models"][0]["artifact"])
            self.assertEqual(
                self.client.post(
                    "/v1/research-publications", json=broken, headers=self.headers
                ).status_code,
                422,
            )

    def test_honest_import_and_explicit_evaluation_on_new_frozen_test_set(self):
        imported = publication_fixture()
        imported["runs"] = [
            run for run in imported["runs"] if run["kind"] == "source_train"
        ]
        imported["runs"][0].update(
            kind="import_model",
            parameters={"training_provenance": "unknown"},
            execution_location="desktop",
        )
        imported["results"] = []
        manifest = imported["datasets"][0]
        manifest.update(source_kind="imported", members=[])
        manifest["sha256"] = checksum(
            {k: v for k, v in manifest.items() if k != "sha256"}
        )
        imported["runs"][0]["manifest_sha256"] = manifest["sha256"]
        imported["models"][0]["artifact"].pop("training")
        imported["models"][0]["sha256"] = checksum(imported["models"][0]["artifact"])
        response = self.client.post(
            "/v1/research-publications", json=imported, headers=self.headers
        )
        self.assertEqual(response.status_code, 201, response.text)
        evaluation = publication_fixture()
        remote_import = response.json()["model_ids"][0]
        self.assertEqual(
            self.client.get(
                f"/v1/registry/models/{remote_import}/package", headers=self.headers
            ).status_code,
            409,
        )
        evaluation["runs"] = [
            run for run in evaluation["runs"] if run["kind"] == "evaluate"
        ]
        evaluation["runs"][0]["evaluated_model_id"] = imported["models"][0]["id"]
        evaluation["runs"][0]["parameters"]["evaluation_only"] = True
        evaluation["models"] = []
        evaluation["results"][0]["model_id"] = imported["models"][0]["id"]
        response = self.client.post(
            "/v1/research-publications", json=evaluation, headers=self.headers
        )
        self.assertEqual(response.status_code, 201, response.text)

    def test_portable_source_package_raw_bytes_import_all_families(self):
        from myocontrol_runtime.engine import Engine
        from myocontrol_runtime.research.service import ResearchService
        from myocontrol_runtime.storage.store import Store
        from ml_experiments.publication_schemas import canonical

        with tempfile.TemporaryDirectory() as directory:
            source = ResearchService(Store(Path(directory) / "source"))
            library = prepare_fixture(source)
            destination = Engine(Path(directory) / "destination", lambda *_: None)
            try:
                for family in ("lda", "svm", "mlp"):
                    selected = next(
                        model
                        for model in library["models"]
                        if model["family"] == family
                        and model["condition"] == "source_only"
                    )
                    model = source.registry.get("models", selected["id"])
                    run = source.registry.get("runs", model["run_id"])
                    dataset = source.registry.get("datasets", model["dataset_id"])
                    bundle = {
                        "format": "myocontrol-research-v1",
                        "publication_id": run["id"],
                        "datasets": [dataset],
                        "runs": [run],
                        "models": [model],
                        "results": [],
                    }
                    published = self.client.post(
                        "/v1/research-publications", json=bundle, headers=self.headers
                    )
                    self.assertEqual(published.status_code, 201, published.text)
                    remote = published.json()["model_ids"][0]
                    response = self.client.get(
                        f"/v1/registry/models/{remote}/package", headers=self.headers
                    )
                    self.assertEqual(response.status_code, 200, response.text)
                    expected = {
                        "format": "myocontrol-source-package-v1",
                        "model": response.json()["model"],
                        "run": response.json()["run"],
                        "dataset": response.json()["dataset"],
                    }
                    self.assertEqual(response.content, canonical(expected))
                    self.assertIn(
                        "attachment;", response.headers["Content-Disposition"]
                    )
                    if family == "svm":
                        pool = response.json()["model"]["artifact"]["source_pool"]
                        self.assertTrue(
                            any(
                                type(value) is float and value == 30.0
                                for row in pool["features"]
                                for value in row
                            )
                        )
                        self.assertIn(b"30.0", response.content)
                    path = Path(directory) / (family + ".json")
                    path.write_bytes(response.content)
                    imported = destination.import_research_package(str(path))
                    self.assertEqual(imported["sha256"], model["sha256"])
                    self.assertTrue(imported["source_model_eligible"])
                    foreign = {**self.headers, "X-Operator-ID": str(self.other)}
                    self.assertEqual(
                        self.client.get(
                            f"/v1/registry/models/{remote}/package", headers=foreign
                        ).status_code,
                        404,
                    )
                for condition in ("target_only", "personalised"):
                    result = source.run(
                        library["datasets"][0]["id"], condition=condition, budget=1
                    )
                    response = self.client.post(
                        "/v1/research-publications",
                        json=source.export_bundle(result["result"]["id"]),
                        headers=self.headers,
                    )
                    self.assertEqual(response.status_code, 201, response.text)
                    remote = response.json()["maps"]["models"][result["model"]["id"]]
                    self.assertEqual(
                        self.client.get(
                            f"/v1/registry/models/{remote}/package",
                            headers=self.headers,
                        ).status_code,
                        409,
                    )
            finally:
                destination.close()


if __name__ == "__main__":
    unittest.main()
