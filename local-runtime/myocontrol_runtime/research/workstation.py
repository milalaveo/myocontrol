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
    raise ValueError("Legacy demo training is archived; use train_db2_four_channel.py")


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
