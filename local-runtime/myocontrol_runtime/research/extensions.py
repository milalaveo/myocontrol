"""Portable source packages, frozen-model evaluation and derived repetitions."""

import json
import time
import uuid
from pathlib import Path

from ..calibration.training import atomic_json
from ..recognition.classifier import Classifier
from ..signals import canonical, signal_digest
from ..storage.store import now
from .demo import checksum, stable_id
from .lda import CLASSES
from .metrics import classification_metrics

PACKAGE_FORMAT = "myocontrol-source-package-v1"


def export_package(service, model_id, path):
    model = service.registry.get("models", model_id)
    destination = Path(path)
    if destination.exists():
        raise ValueError("Choose a new file to preserve existing packages")
    if (
        model.get("condition") != "source_only"
        or not service.source_eligible(model)
        or model.get("parent_model_id")
        or not model.get("run_id")
        or not model.get("dataset_id")
    ):
        atomic_json(destination, model["artifact"])
        return {"model_id": model_id, "sha256": model["sha256"], "format": "model-json"}
    package = {
        "format": PACKAGE_FORMAT,
        "model": model,
        "run": service.registry.get("runs", model["run_id"]),
        "dataset": service.registry.get("datasets", model["dataset_id"]),
    }
    atomic_json(destination, package)
    return {"model_id": model_id, "sha256": checksum(package)}


def import_package(service, path):
    source = Path(path)
    if not source.is_file() or source.stat().st_size > 8_000_000:
        raise ValueError("Choose a source package JSON of at most 8 MB")
    return register_package_bytes(service, source.read_bytes())


def register_package_bytes(service, payload):
    if len(payload) > 8_000_000:
        raise ValueError("Package exceeds 8 MB")
    package = json.loads(payload)
    if not isinstance(package, dict) or package.get("format") not in {
        PACKAGE_FORMAT,
        "myocontrol-demo-source-v1",
    }:
        raise ValueError(
            "Choose a MyoControl source package, rather than a bare model file"
        )
    model, run, dataset = (package.get(key) for key in ("model", "run", "dataset"))
    if any(not isinstance(item, dict) for item in (model, run, dataset)):
        raise ValueError(
            "Source package must contain a model, source run and frozen dataset"
        )
    for item in (model, run, dataset):
        uuid.UUID(item["id"])
    if (
        checksum(model["artifact"]) != model["sha256"]
        or checksum({key: value for key, value in dataset.items() if key != "sha256"})
        != dataset["sha256"]
    ):
        raise ValueError("Source package checksum mismatch")
    Classifier.from_bytes(canonical(model["artifact"]).encode(), model["name"])
    if (
        model["run_id"] != run["id"]
        or model["dataset_id"] != dataset["id"]
        or run.get("model_id") != model["id"]
        or run.get("kind") != "source_train"
        or run.get("status") != "succeeded"
        or model.get("condition") != "source_only"
        or model.get("parent_model_id") is not None
        or model["family"] != model["artifact"].get("family", "lda")
        or model["family"] != run.get("family")
        or run.get("dataset_id") != dataset["id"]
        or run.get("manifest_id") != dataset["id"]
        or run.get("condition") != "source_only"
        or run.get("execution_location") != "local_workstation"
        or run.get("manifest_sha256") != dataset["sha256"]
        or model["feature_contract"] != model["artifact"]["feature_config"]
        or model["feature_contract"] != dataset.get("feature_contract")
        or model["classes"] != CLASSES
    ):
        raise ValueError(
            "Source package provenance or feature contract is inconsistent"
        )
    source_members = [
        member
        for member in dataset.get("members", [])
        if member.get("role") == "source_train"
    ]
    if not source_members or len(source_members) > 10000:
        raise ValueError("A source package requires bounded original source membership")
    training = model["artifact"].get("training", {})
    fitted = training.get("source_recording_ids")
    if (
        not isinstance(fitted, list)
        or not fitted
        or len(set(fitted)) != len(fitted)
        or not set(fitted) <= {member["recording_id"] for member in source_members}
        or training.get("manifest_sha256") != dataset["sha256"]
    ):
        raise ValueError("Source fitting membership or frozen manifest is not explicit")
    if set(run.get("parameters", {}).get("fit_roles", ["source_train"])) != {
        "source_train"
    }:
        raise ValueError("Source fitting must use source-training data only")
    artifact = model["artifact"]
    material = (
        all(c.get("source_statistics") for c in artifact["components"].values())
        if artifact.get("variant")
        in {"rest-gated-lda-4ch-v1", "rest-gated-lda-4ch-v2-5class"}
        else bool(
            artifact.get("source_statistics")
            or artifact.get("source_pool")
            or artifact.get("replay_pool")
        )
    )
    if not material:
        raise ValueError(
            "A source package requires validated adaptation statistics or pools"
        )
    if len({m["recording_id"] for m in source_members}) != len(source_members):
        raise ValueError("Source membership contains duplicate recording IDs")
    if service is None:
        return model
    for collection, item in (("datasets", dataset), ("runs", run), ("models", model)):
        try:
            existing = service.registry.get(collection, item["id"])
        except ValueError:
            existing = None
        if existing is not None and existing != item:
            raise ValueError(
                "A package identity conflicts with a saved immutable version"
            )
    service.registry.put("datasets", dataset)
    service.registry.put("runs", run)
    service._save_model(model)
    return {**model, "source_model_eligible": service.source_eligible(model)}


def evaluate(service, dataset_id, model_id, name=None):
    from .methods import predict_method

    dataset = service.registry.get("datasets", dataset_id)
    model = service.registry.get("models", model_id)
    service._validated_members(dataset)
    service.model_path(model_id)
    if (
        model["feature_contract"] != dataset["feature_contract"]
        or model["classes"] != dataset["classes"]
    ):
        raise ValueError(
            "Model and test data must use identical signal, feature and class contracts"
        )
    if name is not None and (
        not isinstance(name, str) or not 1 <= len(name.strip()) <= 160
    ):
        raise ValueError("Evaluation name must contain 1–160 characters")
    tests = [member for member in dataset["members"] if member["role"] == "test"]
    # A saved model may only be evaluated on data absent from every fitting ancestor.
    test_hashes = {member["sha256"] for member in tests}
    ancestor, visited = model, set()
    while ancestor:
        if ancestor["id"] in visited:
            raise ValueError("Model lineage contains a cycle")
        visited.add(ancestor["id"])
        if ancestor.get("dataset_id"):
            origin = service.registry.get("datasets", ancestor["dataset_id"])
            training_ids = set(
                ancestor["artifact"].get("training", {}).get("fit_recording_ids", [])
            )
            fitted = [
                member
                for member in origin.get("members", [])
                if member["role"] == "source_train"
                or member["recording_id"] in training_ids
            ]
            if test_hashes & {member["sha256"] for member in fitted}:
                raise ValueError("Evaluation recordings overlap model fitting data")
        ancestor = (
            service.registry.get("models", ancestor["parent_model_id"])
            if ancestor.get("parent_model_id")
            else None
        )
    condition = (
        "source_only" if model["condition"] == "imported" else model["condition"]
    )
    run = service._run_record(
        dataset,
        condition,
        0,
        name.strip() if name else model["name"] + " · evaluation",
        "evaluate",
        model,
    )
    run["family"] = model["family"]
    run["parameters"].update(
        evaluation_only=True,
        training_provenance=model.get("provenance_status", "registered"),
        calibration_recording_ids=[],
        test_recording_ids=[member["recording_id"] for member in tests],
    )
    run["calibration_subset_id"] = None
    service.registry.put("runs", run)
    started = time.perf_counter()
    try:
        features, labels = service._matrix(tests, dataset["feature_contract"])
        result = {
            "id": str(uuid.uuid4()),
            "run_id": run["id"],
            "model_id": model_id,
            "dataset_id": dataset_id,
            "manifest_sha256": dataset["sha256"],
            "target_participant_key": dataset["participant_key"],
            "target_participant_id": dataset["target_participant_id"],
            "budget": 0,
            "family": model["family"],
            "condition": condition,
            "source_kind": dataset["source_kind"],
            "calibration_recording_ids": [],
            "test_recording_ids": [member["recording_id"] for member in tests],
            "metrics": classification_metrics(
                labels, predict_method(model["artifact"], features), dataset["classes"]
            ),
            "created_at": now(),
            "scope": "Frozen-model evaluation; no fitting or adaptation performed; imported training provenance may be unknown",
            "execution_measurements": {
                "elapsed_seconds": time.perf_counter() - started
            },
        }
        service.registry.put("results", result)
        run.update(
            status="succeeded",
            completed_at=now(),
            model_id=model_id,
            result_id=result["id"],
        )
        service.registry.put("runs", run, replace=True)
        return {"run": run, "model": model, "result": result}
    except Exception as error:
        run.update(status="failed", completed_at=now(), error=str(error)[:300])
        service.registry.put("runs", run, replace=True)
        raise


def split_recording(service, recording_id):
    row = service.store.require_saved(recording_id)
    if row["status"] != "completed":
        raise ValueError("Only completed recordings can supply research repetitions")
    annotation = service.registry.get("annotations", recording_id)
    intervals = annotation.get("segments", [])
    valid = [
        segment
        for segment in intervals
        if segment["gesture"] in CLASSES
        and 2
        <= (segment["end_sample"] - segment["start_sample"])
        / row["metadata"]["sample_rate_hz"]
        <= 30
    ]
    if not valid or len(valid) > 120:
        raise ValueError(
            "Select a recording with 1–120 labelled intervals lasting 2–30 seconds"
        )
    if (
        signal_digest(row["metadata"], service.store.chunks(recording_id))
        != row["sha256"]
    ):
        raise ValueError("Original recording checksum mismatch")
    derived = []
    for segment in valid:
        start, end = segment["start_sample"], segment["end_sample"]
        identifier = stable_id(
            f"derived-repetition-v1:{recording_id}:{row['sha256']}:{start}:{end}:{segment['gesture']}"
        )
        try:
            existing = service.store.get(identifier)
        except ValueError:
            existing = None
        if existing is not None:
            if existing["status"] != "completed":
                raise ValueError(
                    "An interrupted derived repetition must be removed or reviewed before retry"
                )
            derived.append(existing)
            continue
        identifier = service.store.create(
            row["metadata"],
            row["participant_key"],
            "calibration",
            segment["gesture"],
            recording_id=identifier,
        )
        position, written = 0, 0
        try:
            for chunk in service.store.chunks(recording_id):
                selected = chunk[
                    max(0, start - position) : max(0, min(len(chunk), end - position))
                ]
                if selected:
                    service.store.append(identifier, written, selected)
                    written += len(selected)
                position += len(chunk)
                if position >= end:
                    break
            completed = service.store.finish(
                identifier,
                "completed",
                "Derived from an explicitly labelled original interval",
            )
            service.registry.put(
                "annotations",
                {
                    "id": identifier,
                    "session_id": annotation.get("session_id"),
                    "original_recording_id": recording_id,
                    "original_sha256": row["sha256"],
                    "original_start_sample": start,
                    "original_end_sample": end,
                    "segments": [{**segment, "start_sample": 0, "end_sample": written}],
                },
            )
            derived.append(completed)
        except Exception:
            service.store.finish(identifier, "failed", "Derived repetition incomplete")
            raise
    return derived
