"""Source training for separately provisioned workstations; never an Electron command."""

import platform
import uuid

import numpy as np

from ..signals import signal_digest
from ..storage.store import now
from .demo import checksum, stable_id
from .lda import CLASSES, SOFTWARE_VERSION, feature_contract
from .methods import fit_method, measure_operation


def train_source(
    service,
    recording_ids,
    *,
    family="lda",
    name="Source model",
    seed=7,
    parameters=None,
    identity=None,
    recording_keys=None,
    started_at=None
):
    if (
        not isinstance(recording_ids, list)
        or not 3 <= len(recording_ids) <= 2000
        or len(set(recording_ids)) != len(recording_ids)
    ):
        raise ValueError("Choose 3–2000 distinct source recordings")
    if not isinstance(name, str) or not 1 <= len(name.strip()) <= 160:
        raise ValueError("Enter a source model name (1–160 characters)")
    parameters = {} if parameters is None else parameters
    rows = [service.store.get(identifier) for identifier in recording_ids]
    first = rows[0]
    if any(
        row["status"] != "completed"
        or row["gesture"] not in CLASSES
        or row["metadata"] != first["metadata"]
        for row in rows
    ):
        raise ValueError(
            "Source training requires completed labelled repetitions with identical signal settings"
        )
    if {row["gesture"] for row in rows} != set(CLASSES):
        raise ValueError(
            "Source training requires every declared gesture including rest"
        )
    if len({row["sha256"] for row in rows}) != len(rows):
        raise ValueError("Duplicate source signal content must not be counted twice")
    config = feature_contract(first["metadata"])
    members = []
    for index, row in enumerate(rows, 1):
        if (
            signal_digest(row["metadata"], service.store.chunks(row["id"]))
            != row["sha256"]
        ):
            raise ValueError("A source recording failed its checksum")
        members.append(
            {
                "recording_id": row["id"],
                "participant_key": row["participant_key"],
                "gesture": row["gesture"],
                "role": "source_train",
                "repetition": index,
                "sha256": row["sha256"],
                "original_signal_key": (recording_keys or {}).get(row["id"], row["id"]),
                "source_start_sample": 0,
                "source_end_sample": row["sample_count"],
            }
        )
    identity = identity or stable_id(
        "source-fit-v1:"
        + checksum(
            {
                "members": members,
                "family": family,
                "parameters": parameters,
                "seed": seed,
            }
        )
    )
    uuid.UUID(identity)
    dataset_id = str(uuid.uuid5(uuid.UUID(identity), "source-dataset"))
    run_id = str(uuid.uuid5(uuid.UUID(identity), "source-run"))
    model_id = str(uuid.uuid5(uuid.UUID(identity), "source-model"))
    timestamp = started_at or now()
    body = {
        "id": dataset_id,
        "name": name.strip(),
        "source_kind": first["metadata"]["source_kind"],
        "classes": CLASSES,
        "members": members,
        "source_recording_ids": recording_ids,
        "recording_ids": recording_ids,
        "calibration_recording_ids": [],
        "test_recording_ids": [],
        "source_participants": len({row["participant_key"] for row in rows}),
        "feature_contract": config,
        "created_at": max(row["created_at"] for row in rows),
        "protocol_version": "source-training-v1",
    }
    dataset = {**body, "sha256": checksum(body)}
    try:
        previous = service.registry.get("runs", run_id)
    except ValueError:
        previous = None
    if previous is not None:
        if (
            previous["status"] != "succeeded"
            or previous["manifest_sha256"] != dataset["sha256"]
            or previous["family"] != family
            or previous["seed"] != seed
            or previous["parameters"].get("optimizer_parameters") != parameters
        ):
            raise ValueError(
                "Source job identity conflicts with saved fitting provenance"
            )
        model = service.registry.get("models", previous["model_id"])
        service.model_path(model["id"])
        return {
            "format": "myocontrol-source-package-v1",
            "model": model,
            "run": previous,
            "dataset": service.registry.get("datasets", dataset_id),
        }
    with measure_operation() as measurement:
        features, labels = service._matrix(members, config)
        artifact = fit_method(
            family, features, labels, config, seed=seed, parameters=parameters
        )
    artifact["training"] = {
        **artifact.get("training", {}),
        "kind": "source-only-research-v1",
        "seed": seed,
        "software_version": SOFTWARE_VERSION,
        "fit_roles": ["source_train"],
        "source_recording_ids": recording_ids,
        "manifest_sha256": dataset["sha256"],
    }
    run = {
        "id": run_id,
        "name": name.strip(),
        "kind": "source_train",
        "family": family,
        "condition": "source_only",
        "execution_location": "local_workstation",
        "dataset_id": dataset_id,
        "manifest_id": dataset_id,
        "manifest_sha256": dataset["sha256"],
        "target_participant_id": None,
        "target_participant_key": None,
        "budget": 0,
        "calibration_subset_id": None,
        "parent_model_id": None,
        "evaluated_model_id": None,
        "feature_contract": config,
        "parameters": {
            **parameters,
            "optimizer_parameters": dict(parameters),
            "source_recording_ids": [
                (recording_keys or {}).get(identifier, identifier)
                for identifier in recording_ids
            ],
            "fit_roles": ["source_train"],
            "numpy_version": np.__version__,
            "python_version": platform.python_version(),
        },
        "seed": seed,
        "software_version": SOFTWARE_VERSION,
        "status": "succeeded",
        "created_at": timestamp,
        "started_at": timestamp,
        "completed_at": now(),
        "error": None,
        "model_id": model_id,
        "result_id": None,
        "source_kind": body["source_kind"],
        "execution_measurements": measurement,
    }
    model = {
        "id": model_id,
        "name": name.strip(),
        "run_id": run_id,
        "family": family,
        "condition": "source_only",
        "parent_model_id": None,
        "calibration_subset_id": None,
        "dataset_id": dataset_id,
        "feature_contract": config,
        "classes": CLASSES,
        "adaptation_method": "none",
        "source_kind": body["source_kind"],
        "created_at": timestamp,
        "artifact": artifact,
        "sha256": checksum(artifact),
    }
    service.registry.put("datasets", dataset)
    service.registry.put("runs", run)
    service._save_model(model)
    return {
        "format": "myocontrol-source-package-v1",
        "model": model,
        "run": run,
        "dataset": dataset,
    }


def publication(package):
    return {
        "format": "myocontrol-research-v1",
        "publication_id": package["run"]["id"],
        "datasets": [package["dataset"]],
        "runs": [package["run"]],
        "models": [package["model"]],
        "results": [],
    }
