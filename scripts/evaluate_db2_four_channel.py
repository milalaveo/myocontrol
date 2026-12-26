import argparse
from pathlib import Path
import sys

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "local-runtime"))
from myocontrol_runtime.research.db2_four_channel import load_db2, parse_subjects
from myocontrol_runtime.research.four_channel_evaluation import loso

if __name__ == "__main__":
    p = argparse.ArgumentParser(
        description="Subject-disjoint DB2 experiments; frozen test repetitions 5/6"
    )
    p.add_argument("--db2", required=True, type=Path)
    p.add_argument("--subjects", default="1-10")
    p.add_argument("--protocol", choices=["loso"], default="loso")
    p.add_argument("--seed", type=int, default=7)
    p.add_argument("--out", required=True, type=Path)
    a = p.parse_args()
    trials, sources, excluded = load_db2(a.db2, parse_subjects(a.subjects))
    loso(trials, sources, excluded, a.out, a.seed)
