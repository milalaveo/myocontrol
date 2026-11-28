"""Authenticated lease-based workstation worker, with durable publication retries."""

import argparse
import json
from pathlib import Path
import threading
import uuid

from ..calibration.training import atomic_json
from ..storage.store import Store
from ..sync.client import CloudClient, CloudError
from ..sync.library import CloudLibrary
from .service import ResearchService
from .source_training import train_source, publication


class WorkstationWorker:
    def __init__(self, directory, credentials, client=None):
        self.credentials = credentials
        self.store = Store(directory)
        self.service = ResearchService(self.store)
        self.client = client or CloudClient(credentials["base"], credentials["token"])
        self.library = CloudLibrary(self.store, self.service)
        self.state_path = self.store.directory / "workstation-lease.json"
        self.publication_path = self.store.directory / "workstation-publication.json"

    def verify_identity(self):
        actor = self.client.call("GET", "/auth/v1/me")
        if (
            actor.get("scope") != "training_worker"
            or str(actor.get("operator_id")) != self.credentials["operator_id"]
        ):
            raise ValueError("Use a training-worker token belonging to this operator")

    def once(self):
        self.verify_identity()
        if self.state_path.exists():
            state = json.loads(self.state_path.read_bytes())
            if state.get("operator_id") != self.credentials["operator_id"]:
                raise ValueError("This worker profile belongs to another operator")
        else:
            state = {
                "claim_id": str(uuid.uuid4()),
                "operator_id": self.credentials["operator_id"],
            }
            atomic_json(self.state_path, state)
        if not state.get("job"):
            claim = self.client.call(
                "POST", "/cloud/v1/research-jobs/claim", {"claim_id": state["claim_id"]}
            )
            if not claim.get("job"):
                self.state_path.unlink(missing_ok=True)
                return None
            state.update(claim)
            atomic_json(self.state_path, state)
        job = state["job"]
        path = "/cloud/v1/research-jobs/" + str(uuid.UUID(job["id"]))
        current = self.client.call("GET", path)
        if current["status"] in {"succeeded", "failed", "interrupted"}:
            self.state_path.unlink(missing_ok=True)
            self.publication_path.unlink(missing_ok=True)
            return current
        lease = {"lease_token": state["lease_token"]}
        stop, lost = threading.Event(), threading.Event()
        phase = ["downloading"]

        def heartbeat():
            while not stop.wait(15):
                try:
                    self.client.call(
                        "POST", path + "/heartbeat", {**lease, "phase": phase[0]}
                    )
                except (CloudError, OSError, ValueError):
                    lost.set()
                    return

        self.client.call("POST", path + "/heartbeat", {**lease, "phase": phase[0]})
        thread = threading.Thread(
            target=heartbeat, name="workstation-heartbeat", daemon=True
        )
        thread.start()
        try:
            if self.publication_path.exists():
                saved = json.loads(self.publication_path.read_bytes())
                if saved.get("job_id") != job["id"]:
                    raise ValueError("Pending publication belongs to a different job")
                bundle = saved["publication"]
            else:
                spec = job["specification"]
                rows, keys = [], {}
                for recording_id in spec["recording_ids"]:
                    if lost.is_set():
                        raise CloudError(
                            "Worker lease could not be renewed; publication paused"
                        )
                    row = self.library.download(self.credentials, recording_id)
                    rows.append(row["id"])
                    keys[row["id"]] = recording_id
                phase[0] = "fitting"
                self.client.call(
                    "POST", path + "/heartbeat", {**lease, "phase": phase[0]}
                )
                package = train_source(
                    self.service,
                    rows,
                    family=spec["family"],
                    name=spec["name"],
                    seed=spec["seed"],
                    parameters=spec["parameters"],
                    identity=job["id"],
                    recording_keys=keys,
                    started_at=job["started_at"],
                )
                bundle = publication(package)
                atomic_json(
                    self.publication_path, {"job_id": job["id"], "publication": bundle}
                )
            if lost.is_set():
                raise CloudError(
                    "Worker lease could not be renewed; publication paused"
                )
            phase[0] = "publishing"
            self.client.call("POST", path + "/heartbeat", {**lease, "phase": phase[0]})
            result = self.client.call(
                "POST", path + "/complete", {**lease, "publication": bundle}
            )
            self.state_path.unlink(missing_ok=True)
            self.publication_path.unlink(missing_ok=True)
            return result
        except CloudError:
            # Preserve the exact publication and lease for a lost-response retry.
            raise
        except (ValueError, OSError, KeyError, TypeError) as error:
            if not lost.is_set():
                self.client.call(
                    "POST", path + "/fail", {**lease, "error": str(error)[:500]}
                )
                self.state_path.unlink(missing_ok=True)
                self.publication_path.unlink(missing_ok=True)
            raise
        finally:
            stop.set()
            thread.join(timeout=6)


def main():
    parser = argparse.ArgumentParser(
        description="Run permitted source-training jobs on this workstation"
    )
    parser.add_argument("--data-dir", required=True, type=Path)
    parser.add_argument(
        "--credentials",
        required=True,
        type=Path,
        help="Private scoped-token JSON; never a database password",
    )
    parser.add_argument("--once", action="store_true")
    args = parser.parse_args()
    credentials = json.loads(args.credentials.read_bytes())
    worker = WorkstationWorker(args.data_dir, credentials)
    closed = threading.Event()
    try:
        while not closed.is_set():
            try:
                outcome = worker.once()
                print(
                    (
                        "No queued job"
                        if outcome is None
                        else f"Job {outcome['id']}: {outcome['status']}"
                    ),
                    flush=True,
                )
            except (CloudError, ValueError, OSError) as error:
                print(str(error), flush=True)
                if args.once:
                    raise SystemExit(1) from None
            if args.once:
                break
            closed.wait(5)
    except KeyboardInterrupt:
        closed.set()


if __name__ == "__main__":
    main()
