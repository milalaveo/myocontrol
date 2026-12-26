"""Opt-in localhost acceptance with real gateway/Data/ML processes and synthetic data.

Requires TEST_DATABASE_URL naming a migrated myocontrol_review_* database.
No production endpoint or database is accepted; credentials never enter stdout.
"""

import os
from pathlib import Path
import secrets
import socket
import subprocess
import sys
import tempfile
import time
from collections import Counter
import traceback
from uuid import uuid4

ROOT = Path(__file__).resolve().parents[3]
for directory in (".deps", "local-runtime", "local-runtime/tests"):
    sys.path.insert(0, str(ROOT / directory))

import httpx
import psycopg
from argon2 import PasswordHasher


def port():
    with socket.socket() as listener:
        listener.bind(("127.0.0.1", 0))
        return listener.getsockname()[1]


def wait_until(predicate, seconds=45):
    deadline = time.monotonic() + seconds
    while time.monotonic() < deadline:
        if predicate():
            return
        time.sleep(0.1)
    raise AssertionError("Timed out waiting for acceptance checkpoint")


def main():
    dsn = os.environ["TEST_DATABASE_URL"]
    assert psycopg.conninfo.conninfo_to_dict(dsn).get("host") in {
        "127.0.0.1",
        "localhost",
        "::1",
    }
    with psycopg.connect(dsn) as connection:
        assert (
            connection.execute("SELECT current_database()")
            .fetchone()[0]
            .startswith("myocontrol_review_")
        )
    sql_url = dsn.replace("postgresql://", "postgresql+psycopg://", 1)
    ports = {name: port() for name in ("data", "ml", "gateway")}
    base = f"http://127.0.0.1:{ports['gateway']}"
    processes = []
    engine = None
    checkpoint = "initialization"
    operators = []
    with tempfile.TemporaryDirectory(prefix="myocontrol-network-review-") as directory:
        temporary = Path(directory)
        environment = {
            **os.environ,
            "PYTHONPATH": os.pathsep.join(
                str(ROOT / d)
                for d in (
                    ".deps",
                    "services/data_protocol",
                    "services/ml_experiments",
                    "gateway",
                    "local-runtime",
                )
            ),
            "DATA_DATABASE_URL": sql_url,
            "ML_DATABASE_URL": sql_url,
            "IDENTITY_DATABASE_URL": sql_url,
            "DATA_SERVICE_URL": f"http://127.0.0.1:{ports['data']}",
            "ML_SERVICE_URL": f"http://127.0.0.1:{ports['ml']}",
            "CLOUD_INTERNAL_KEY": secrets.token_urlsafe(48),
            "DATA_ARTIFACT_ROOT": str(temporary / "artifacts"),
            "GATEWAY_REQUESTS_PER_MINUTE": "10000",
            "GATEWAY_USERNAME": "network-review",
            "GATEWAY_PASSWORD": secrets.token_urlsafe(32),
        }
        try:
            for service, module in (
                ("data", "data_protocol.main:app"),
                ("ml", "ml_experiments.main:app"),
                ("gateway", "gateway.main:app"),
            ):
                stream = (temporary / (service + ".log")).open("wb")
                process = subprocess.Popen(
                    [
                        sys.executable,
                        "-m",
                        "uvicorn",
                        module,
                        "--host",
                        "127.0.0.1",
                        "--port",
                        str(ports[service]),
                        "--log-level",
                        "warning",
                        "--no-access-log",
                    ],
                    cwd=ROOT,
                    env=environment,
                    stdout=stream,
                    stderr=stream,
                    creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0),
                )
                processes.append((process, stream))
            checkpoint = "loopback service startup"

            def ready():
                try:
                    return all(
                        httpx.get(
                            f"http://127.0.0.1:{number}/health/live", timeout=0.5
                        ).status_code
                        == 200
                        for number in ports.values()
                    )
                except httpx.HTTPError:
                    return False

            wait_until(ready, 20)
            print(
                "PASS: three temporary services listening only on loopback", flush=True
            )
            password = secrets.token_urlsafe(32)
            email = "network-" + uuid4().hex + "@example.test"
            with psycopg.connect(dsn) as connection:
                identifier = connection.execute(
                    "INSERT INTO identity.operators(email,display_name,password_hash) VALUES (%s,'Synthetic network acceptance',%s) RETURNING id",
                    (email, PasswordHasher().hash(password)),
                ).fetchone()[0]
                operators.append(identifier)
            with httpx.Client(base_url=base, timeout=15) as browser:
                checkpoint = "real identity session and client provisioning"
                login = browser.post(
                    "/auth/v1/sessions", json={"email": email, "password": password}
                )
                assert login.status_code == 200
                owner = str(login.json()["operator"]["id"])

                def register(kind):
                    response = browser.post(
                        "/auth/v1/clients",
                        json={
                            "kind": kind,
                            "name": "Synthetic " + kind,
                            "platform": "network-review",
                        },
                        headers={"X-MyoControl-Web": "1"},
                    )
                    assert response.status_code == 201
                    body = response.json()
                    return {
                        "base": base,
                        "token": body["access_token"],
                        "operator_id": owner,
                        "expires_at": body["expires_at"],
                    }, body["client_id"]

                desktop, desktop_id = register("desktop")
                worker, worker_id = register("training_worker")
                unauthorized = httpx.get(base + "/cloud/v1/models", timeout=5)
                assert unauthorized.status_code == 401
                forbidden = httpx.post(
                    base + "/cloud/v1/research-jobs/claim",
                    json={"claim_id": str(uuid4())},
                    headers={"Authorization": "Bearer " + desktop["token"]},
                    timeout=5,
                )
                assert forbidden.status_code == 403
                origin = browser.get(
                    "/cloud/v1/models",
                    headers={"Origin": "https://untrusted.example.test"},
                )
                assert "access-control-allow-origin" not in origin.headers
                print(
                    "PASS: cookie sessions, scoped desktop/worker tokens, unauthorized access and cross-origin boundary",
                    flush=True,
                )
                from myocontrol_runtime.engine import Engine
                from myocontrol_runtime.research.worker import WorkstationWorker

                engine = Engine(temporary / "desktop", lambda *_args: None)
                from four_channel_support import prepare_fixture

                checkpoint = "isolated four-channel test fixture preparation"
                dataset = prepare_fixture(engine)["datasets"][0]
                engine.sync.configure(desktop)
                checkpoint = (
                    "real demo experiment publication through SyncWorker and gateway"
                )
                result = engine.run_research(
                    dataset["id"], condition="personalised", budget=1, family="lda"
                )
                engine.queue_research_upload(result["result"]["id"])

                def synced_research():
                    entries = engine.research.registry.publication_entries(owner)
                    if any(item["state"] == "rejected" for item in entries):
                        raise AssertionError("Demo publication rejected")
                    return entries and all(
                        item["state"] == "synced" for item in entries
                    )

                wait_until(synced_research)
                for collection in ("runs", "models", "results"):
                    response = browser.get("/cloud/v1/" + collection)
                    assert response.status_code == 200 and response.json()["items"]
                print(
                    "PASS: Engine demo -> SyncWorker -> network gateway -> immutable registry -> browser reads",
                    flush=True,
                )
                checkpoint = "upload and download original source recordings"
                source_ids = []
                seen = set()
                for member in dataset["members"]:
                    if (
                        member["role"] == "source_train"
                        and member["gesture"] not in seen
                    ):
                        seen.add(member["gesture"])
                        source_ids.append(member["recording_id"])
                for recording_id in source_ids:
                    engine.queue_upload(recording_id)

                def synced_recordings():
                    entries = engine.store.outbox(owner)
                    if any(item["state"] == "rejected" for item in entries):
                        raise AssertionError("Original recording upload rejected")
                    return entries and all(
                        item["state"] == "synced" for item in entries
                    )

                wait_until(synced_recordings)
                listing = browser.get("/cloud/v1/recordings/library").json()["items"]
                assert len(listing) == len(dataset["classes"]) == 5 and all(
                    row["completeness"] == "complete"
                    and row["original_recording_status"] == "completed"
                    for row in listing
                )
                print(
                    "PASS: real v3 original signal/annotation uploads and complete owner-scoped library",
                    flush=True,
                )
                checkpoint = "actual HTTP workstation source job"
                specification = {
                    "format": "myocontrol-source-job-v1",
                    "family": "svm",
                    "name": "Network acceptance source SVM",
                    "recording_ids": source_ids,
                    "parameters": {},
                    "seed": 7,
                }
                request = {
                    "submission_key": "network-" + uuid4().hex,
                    "specification": specification,
                }
                assert (
                    browser.post("/cloud/v1/research-jobs", json=request).status_code
                    == 403
                )
                submitted = browser.post(
                    "/cloud/v1/research-jobs",
                    json=request,
                    headers={"X-MyoControl-Web": "1"},
                )
                assert submitted.status_code == 201
                workstation = WorkstationWorker(temporary / "workstation", worker)
                terminal = workstation.once()
                assert (
                    terminal["id"] == submitted.json()["id"]
                    and terminal["status"] == "succeeded"
                )
                model_id = terminal["receipt"]["model_ids"][0]
                artifact = browser.get("/cloud/v1/models/" + model_id + "/artifact")
                assert (
                    artifact.status_code == 200 and artifact.json()["family"] == "svm"
                )
                assert (
                    browser.get("/cloud/v1/models/" + model_id + "/report").status_code
                    == 200
                )
                print(
                    "PASS: cookie source-job submit -> scoped HTTP worker -> actual raw download/fitting -> atomic publication -> browser package/report",
                    flush=True,
                )
                checkpoint = "live token revocation"
                revoked = browser.delete(
                    "/auth/v1/clients/" + worker_id, headers={"X-MyoControl-Web": "1"}
                )
                assert revoked.status_code == 204
                assert (
                    httpx.get(
                        base + "/auth/v1/me",
                        headers={"Authorization": "Bearer " + worker["token"]},
                        timeout=5,
                    ).status_code
                    == 401
                )
                assert (
                    browser.delete(
                        "/auth/v1/clients/" + desktop_id,
                        headers={"X-MyoControl-Web": "1"},
                    ).status_code
                    == 204
                )
                assert (
                    browser.delete(
                        "/auth/v1/sessions/current", headers={"X-MyoControl-Web": "1"}
                    ).status_code
                    == 204
                )
                print(
                    "PASS: immediate client revocation and browser logout", flush=True
                )
        except Exception as error:
            print(
                "FAIL checkpoint:",
                checkpoint,
                "error:",
                type(error).__name__,
                flush=True,
            )
            if engine:
                print(
                    "Recording outbox states:",
                    dict(
                        Counter(
                            item["state"]
                            for item in engine.store.outbox(
                                str(operators[0]) if operators else None
                            )
                        )
                    ),
                    flush=True,
                )
                try:
                    engine.sync.once()
                except Exception as sync_error:
                    print(
                        "Sync failure frames:",
                        type(sync_error).__name__,
                        [
                            (Path(frame.filename).name, frame.name, frame.lineno)
                            for frame in traceback.extract_tb(sync_error.__traceback__)
                        ],
                        flush=True,
                    )
            raise SystemExit(1) from None
        finally:
            if engine:
                engine.close()
            for process, _stream in processes:
                process.terminate()
            for process, stream in processes:
                try:
                    process.wait(timeout=10)
                except subprocess.TimeoutExpired:
                    process.kill()
                    process.wait(timeout=5)
                stream.close()
            with psycopg.connect(dsn) as connection:
                for identifier in operators:
                    connection.execute(
                        "UPDATE identity.operators SET state='disabled' WHERE id=%s",
                        (identifier,),
                    )
            print(
                "CLEANUP: temporary servers stopped; synthetic operator disabled; credentials not printed",
                flush=True,
            )


if __name__ == "__main__":
    main()
