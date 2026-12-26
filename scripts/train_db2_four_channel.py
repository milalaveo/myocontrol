"""Train source packages from original NinaPro DB2 E1 MAT files, never reference weights."""

import argparse
from pathlib import Path
import sys

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "local-runtime"))
from myocontrol_runtime.research.db2_four_channel import (
    load_db2,
    parse_subjects,
    fit_models,
    export_models,
)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--db2", required=True, type=Path)
    parser.add_argument("--subjects", default="1-10")
    parser.add_argument("--seed", type=int, default=7)
    parser.add_argument("--out", required=True, type=Path)
    parser.add_argument(
        "--research-qc",
        action="store_true",
        help="Log incomplete triples instead of failing immediately",
    )
    args = parser.parse_args()
    if args.out.exists():
        parser.error("Choose a new output directory; previous runs are immutable")
    try:
        trials, sources, excluded = load_db2(
            args.db2, parse_subjects(args.subjects), strict=not args.research_qc
        )
        print(
            f'Loaded {len(trials)} trials, {sum(t["windows"] for t in trials)} H windows',
            flush=True,
        )
        models = fit_models(trials, args.seed)
        export_models(models, trials, sources, excluded, args.out, args.seed)
        print(f"Trained H, G, C, SVM, MLP: {args.out}", flush=True)
    except (ValueError, KeyError) as error:
        parser.exit(2, str(error) + "\n")


if __name__ == "__main__":
    main()
