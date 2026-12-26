"""Small deterministic synthetic publication examples; no measured research claims."""

import hashlib
import json
from copy import deepcopy


def sha(value):
    return hashlib.sha256(
        json.dumps(
            value, sort_keys=True, separators=(",", ":"), allow_nan=False
        ).encode()
    ).hexdigest()


def examples(uid, timestamp):
    contract = {
        "version": "time-domain-4ch-dc-v1",
        "channels": 4,
        "channel_map": [0, 1, 2, 3],
        "units": "dataset-native",
        "sample_rate_hz": 1000,
        "window_ms": 200,
        "step_ms": 100,
    }
    dataset = {
        "id": uid(50),
        "name": "Synthetic documentation protocol",
        "source_kind": "synthetic",
        "classes": ["rest", "fist"],
        "feature_contract": contract,
        "members": [],
    }
    for index, (role, participant) in enumerate(
        (
            ("source_train", "demo-source"),
            ("calibration", "demo-target"),
            ("test", "demo-target"),
        )
    ):
        dataset["members"].append(
            {
                "recording_id": uid(60 + index),
                "participant_key": participant,
                "role": role,
                "gesture": "rest",
                "repetition": 1,
                "sha256": sha([role, participant, index]),
                "source_start_sample": 0,
                "source_end_sample": 6000,
            }
        )
    dataset["sha256"] = sha(dataset)
    run = {
        "id": uid(51),
        "name": "Synthetic source training",
        "kind": "source_train",
        "family": "lda",
        "condition": "source_only",
        "execution_location": "local_workstation",
        "dataset_id": dataset["id"],
        "manifest_id": dataset["id"],
        "manifest_sha256": dataset["sha256"],
        "target_participant_id": None,
        "calibration_subset_id": None,
        "parent_model_id": None,
        "evaluated_model_id": None,
        "parameters": {},
        "seed": 7,
        "software_version": "documentation-v1",
        "status": "succeeded",
        "created_at": timestamp,
        "started_at": timestamp,
        "completed_at": timestamp,
        "error": None,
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
                for member in dataset["members"]
                if member["role"] == "source_train"
            ]
        },
    }
    model = {
        "id": uid(52),
        "run_id": run["id"],
        "name": "Synthetic source model",
        "family": "lda",
        "condition": "source_only",
        "dataset_id": dataset["id"],
        "feature_contract": contract,
        "sha256": sha(artifact),
        "artifact": artifact,
        "adaptation_method": "none",
    }
    evaluation = {
        **run,
        "id": uid(53),
        "name": "Synthetic evaluation",
        "kind": "evaluate",
        "evaluated_model_id": model["id"],
        "target_participant_id": uid(55),
    }
    result = {
        "id": uid(54),
        "run_id": evaluation["id"],
        "model_id": model["id"],
        "dataset_id": dataset["id"],
        "metrics": {
            "class_order": ["rest", "fist"],
            "confusion_matrix": [[5, 0], [0, 5]],
            "accuracy": 1.0,
            "macro_f1": 1.0,
            "rest_false_activation_rate": 0.0,
            "rest_missing_reason": None,
        },
    }
    bundle = {
        "format": "myocontrol-research-v1",
        "publication_id": uid(56),
        "datasets": [dataset],
        "runs": [run, evaluation],
        "models": [model],
        "results": [result],
    }
    receipt = {
        "publication_id": bundle["publication_id"],
        "payload_sha256": sha(bundle),
        "received_at": timestamp,
        "run_ids": [run["id"], evaluation["id"]],
        "model_ids": [model["id"]],
        "result_ids": [result["id"]],
        "maps": {
            "runs": {run["id"]: run["id"], evaluation["id"]: evaluation["id"]},
            "models": {model["id"]: model["id"]},
            "results": {result["id"]: result["id"]},
        },
    }
    specification = {
        "format": "myocontrol-source-job-v1",
        "family": "lda",
        "name": "Synthetic source model",
        "recording_ids": ["original-rest", "original-fist"],
        "parameters": {},
        "seed": 7,
    }
    job = {
        "id": uid(80),
        "submission_key": "tutorial-source-1",
        "retry_of_id": None,
        "specification": specification,
        "status": "queued",
        "worker_client_id": None,
        "created_at": timestamp,
        "started_at": None,
        "heartbeat_at": None,
        "lease_expires_at": None,
        "completed_at": None,
        "error": None,
        "receipt": None,
        "phase": None,
    }
    source_dataset = deepcopy(dataset)
    source_dataset["members"] = [
        deepcopy(dataset["members"][0]),
        {
            **deepcopy(dataset["members"][0]),
            "recording_id": uid(63),
            "gesture": "fist",
            "sha256": sha("source-fist"),
        },
    ]
    for member, original in zip(
        source_dataset["members"], specification["recording_ids"]
    ):
        member["original_signal_key"] = original
    source_dataset["sha256"] = sha(
        {k: v for k, v in source_dataset.items() if k != "sha256"}
    )
    source_run = {
        **deepcopy(run),
        "manifest_sha256": source_dataset["sha256"],
        "parameters": {"source_recording_ids": specification["recording_ids"]},
    }
    source_model = deepcopy(model)
    source_model["artifact"]["training"]["source_recording_ids"] = [
        member["recording_id"] for member in source_dataset["members"]
    ]
    source_model["sha256"] = sha(source_model["artifact"])
    source_bundle = {
        "format": bundle["format"],
        "publication_id": source_run["id"],
        "datasets": [source_dataset],
        "runs": [source_run],
        "models": [source_model],
        "results": [],
    }
    return {
        "SourceJobSpecification": specification,
        "SourceJobCreate": {
            "submission_key": job["submission_key"],
            "specification": specification,
        },
        "WorkstationJob": job,
        "WorkstationJobPage": {"items": [job], "next_offset": None},
        "WorkstationClaim": {"claim_id": uid(81)},
        "WorkstationClaimResponse": {
            "job": None,
            "lease_token": None,
            "lease_expires_at": None,
        },
        "WorkstationLease": {"lease_token": "b" * 64},
        "WorkstationHeartbeat": {"lease_token": "b" * 64, "phase": "fitting"},
        "WorkstationComplete": {"lease_token": "b" * 64, "publication": source_bundle},
        "ModelSourcePackage": {
            "format": "myocontrol-source-package-v1",
            "model": source_model,
            "run": source_run,
            "dataset": source_dataset,
        },
        "WorkstationFailure": {
            "lease_token": "b" * 64,
            "error": "Input recording failed checksum validation",
        },
        "ResearchPublication": bundle,
        "ResearchPublicationReceipt": receipt,
        "DatasetDocument": dataset,
        "RunDocument": run,
        "ModelDocument": model,
        "ResultDocument": result,
        "PublishedModelArtifact": artifact,
        "PublishedDataset": {
            "id": dataset["id"],
            "local_id": dataset["id"],
            "sha256": dataset["sha256"],
            "snapshot": dataset,
        },
        "PublishedResearchReport": {
            "format": "myocontrol-model-report-v1",
            "model": {key: value for key, value in model.items() if key != "artifact"},
            "run": run,
            "dataset": dataset,
            "results": [result],
            "links": {
                "model_id": model["id"],
                "run_id": run["id"],
                "dataset_id": dataset["id"],
                "result_ids": [result["id"]],
            },
        },
    }
