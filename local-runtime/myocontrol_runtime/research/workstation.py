"""Reproducible source fitting CLI; never called by the Electron command surface."""

import argparse
import json
from pathlib import Path

import numpy as np

from .demo import (
    DEMO_CREATED_AT,
    checksum,
    demo_dataset,
    generate_repetitions,
    stable_id,
)
from .lda import SOFTWARE_VERSION, model_from_statistics, sufficient_statistics, windows


def build_demo_package(family="lda"):
    from .methods import fit_method

    recordings = list(generate_repetitions())
    dataset = demo_dataset(recordings)
    source = [row for row in recordings if row["role"] == "source_train"]
    features = [windows(row["samples"], dataset["feature_contract"]) for row in source]
    labels = [row["gesture"] for row, matrix in zip(source, features) for _ in matrix]
    artifact = fit_method(
        family, np.concatenate(features), labels, dataset["feature_contract"]
    )
    suffix = "" if family == "lda" else ":" + family
    source_run_id, model_id = stable_id("demo-source-run-v1" + suffix), stable_id(
        "demo-source-model-v1" + suffix
    )
    artifact["training"] = {
        **artifact.get("training", {}),
        "kind": "source-only-research-v1",
        "seed": 7,
        "software_version": SOFTWARE_VERSION,
        "fit_roles": ["source_train"],
        "source_recording_ids": dataset["source_recording_ids"],
        "manifest_sha256": dataset["sha256"],
    }
    run = {
        "id": source_run_id,
        "name": "Bundled synthetic source " + family.upper(),
        "kind": "source_train",
        "family": family,
        "condition": "source_only",
        "execution_location": "local_workstation",
        "dataset_id": dataset["id"],
        "manifest_id": dataset["id"],
        "manifest_sha256": dataset["sha256"],
        "target_participant_id": None,
        "target_participant_key": None,
        "budget": 0,
        "calibration_subset_id": None,
        "parent_model_id": None,
        "evaluated_model_id": None,
        "feature_contract": dataset["feature_contract"],
        "parameters": {"shrinkage": 0.1, "trim_seconds": 0.5},
        "seed": 7,
        "software_version": SOFTWARE_VERSION,
        "status": "succeeded",
        "created_at": DEMO_CREATED_AT,
        "started_at": DEMO_CREATED_AT,
        "completed_at": DEMO_CREATED_AT,
        "error": None,
        "model_id": model_id,
        "result_id": None,
        "source_kind": "synthetic",
    }
    model = {
        "id": model_id,
        "name": "Demo source " + family.upper() + " · 2 channels",
        "run_id": source_run_id,
        "family": family,
        "condition": "source_only",
        "parent_model_id": None,
        "calibration_subset_id": None,
        "dataset_id": dataset["id"],
        "feature_contract": dataset["feature_contract"],
        "classes": artifact["classes"],
        "adaptation_method": "none",
        "source_kind": "synthetic",
        "created_at": DEMO_CREATED_AT,
        "artifact": artifact,
        "sha256": checksum(artifact),
    }
    return {
        "format": "myocontrol-demo-source-v1",
        "dataset": dataset,
        "run": run,
        "model": model,
    }


def main():
    parser = argparse.ArgumentParser(
        description="Prepare the reproducible synthetic source LDA package on a workstation"
    )
    parser.add_argument("--output", required=True, type=Path)
    parser.add_argument("--family", choices=("lda", "svm", "mlp"), default="lda")
    parser.add_argument(
        "--data-dir",
        type=Path,
        help="Existing local recording profile for real source fitting",
    )
    parser.add_argument(
        "--recording-id",
        action="append",
        default=[],
        help="Explicit source-training membership; repeat for every recording",
    )
    parser.add_argument("--name", default="Workstation source model")
    parser.add_argument("--seed", type=int, default=7)
    parser.add_argument(
        "--parameters",
        type=Path,
        help="JSON optimizer configuration, never executable code",
    )
    args = parser.parse_args()
    if args.output.exists():
        parser.error(
            "Output already exists; choose a new path to preserve published packages"
        )
    if args.data_dir:
        from ..storage.store import Store
        from .service import ResearchService
        from .source_training import train_source

        package = train_source(
            ResearchService(Store(args.data_dir)),
            args.recording_id,
            family=args.family,
            name=args.name,
            seed=args.seed,
            parameters=(
                json.loads(args.parameters.read_bytes()) if args.parameters else {}
            ),
        )
    else:
        if args.recording_id or args.parameters or args.seed != 7:
            parser.error(
                "Custom source membership, parameters and seed require --data-dir"
            )
        package = build_demo_package(args.family)
    args.output.parent.mkdir(parents=True, exist_ok=True)
    args.output.write_text(
        json.dumps(package, sort_keys=True, separators=(",", ":"), allow_nan=False)
        + "\n",
        encoding="utf-8",
    )
    print(f"Prepared synthetic source model {package['model']['sha256']}")


if __name__ == "__main__":
    main()
