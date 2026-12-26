"""Reproducible DB2 preparation and source fitting, independent of desktop storage."""

import copy
import csv
import hashlib
import json
import platform
from pathlib import Path
import subprocess
import uuid
import numpy as np
from ..signals import canonical
from ..processing.four_channel import config, matrix, quiet_reference, C_VARIANT
from .lda import CLASSES
from ..gestures import DB2_LABELS
from .methods import fit_method, adapt_method, decision_scores

DB2_COLUMNS = [8, 9, 0, 4]
VERSION = "db2-e1-four-channel-five-class-v2"
NAMES = {
    "H": ("db2-td-lda-4ch", "DB2 · TD-LDA"),
    "G": ("db2-relative-rms-lda-4ch", "DB2 · Relative RMS LDA"),
    "C": ("db2-two-stage-lda-4ch", "DB2 · Two-stage LDA"),
    "svm": ("db2-linear-svm-4ch", "DB2 · Linear SVM"),
    "mlp": ("db2-mlp-4ch", "DB2 · MLP"),
}


def checksum(value):
    return hashlib.sha256(canonical(value).encode()).hexdigest()


def file_hash(path):
    with Path(path).open("rb") as stream:
        return hashlib.file_digest(stream, "sha256").hexdigest()


def write_json(path, value):
    Path(path).write_text(
        json.dumps(value, ensure_ascii=False, indent=2, allow_nan=False) + "\n",
        encoding="utf-8",
    )


def write_csv(path, rows):
    keys = list(dict.fromkeys(key for row in rows for key in row)) or ["reason"]
    with Path(path).open("w", newline="", encoding="utf-8") as stream:
        writer = csv.DictWriter(stream, fieldnames=keys)
        writer.writeheader()
        writer.writerows(rows)


def parse_subjects(text):
    result = []
    for token in text.split(","):
        if "-" in token:
            a, b = map(int, token.split("-"))
            result.extend(range(a, b + 1))
        else:
            result.append(int(token))
    if (
        not result
        or len(set(result)) != len(result)
        or any(s not in range(1, 41) for s in result)
    ):
        raise ValueError("Specify unique DB2 subjects 1–40")
    return sorted(result)


def intervals(stimulus, repetition):
    y, r = np.asarray(stimulus).ravel(), np.asarray(repetition).ravel()
    if (
        len(y) != len(r)
        or not len(y)
        or not np.isfinite(y).all()
        or not np.isfinite(r).all()
        or np.any(y != np.floor(y))
        or np.any(r != np.floor(r))
    ):
        raise ValueError(
            "Corrected stimulus/repetition labels must be finite integers of equal length"
        )
    edges = np.r_[0, np.flatnonzero((y[1:] != y[:-1]) | (r[1:] != r[:-1])) + 1, len(y)]
    return [
        (int(a), int(b), int(y[a]), int(r[a])) for a, b in zip(edges[:-1], edges[1:])
    ]


def select_intervals(stimulus, repetition, *, strict=True):
    blocks, selected, excluded = intervals(stimulus, repetition), [], []
    for rep in range(1, 7):
        groups = {
            code: [i for i, block in enumerate(blocks) if block[2:] == (code, rep)]
            for code in (5, 6, 13, 14)
        }
        reason = None
        if any(len(group) != 1 for group in groups.values()):
            reason = "Expected exactly one contiguous movement 5, 6, 13 and 14"
        else:
            before = groups[5][0] - 1
            if before < 0 or blocks[before][2:] != (0, rep):
                reason = "Missing immediately preceding rest with same repetition"
        if reason:
            if strict:
                raise ValueError(f"Repetition {rep}: {reason}")
            excluded.append(dict(repetition=rep, reason=reason))
            continue
        for code, index in [
            (0, before),
            (6, groups[6][0]),
            (5, groups[5][0]),
            (13, groups[13][0]),
            (14, groups[14][0]),
        ]:
            selected.append(
                dict(
                    start=blocks[index][0],
                    stop=blocks[index][1],
                    code=code,
                    repetition=rep,
                    gesture=DB2_LABELS[code],
                )
            )
    return selected, excluded


def load_db2(root, subjects, *, strict=True):
    from scipy.io import loadmat
    from scipy.signal import resample_poly

    root = Path(root)
    paths = {}
    for subject in subjects:
        candidates = list(root.rglob(f"S{subject}_E1_A1.mat"))
        if len(candidates) != 1:
            raise ValueError(
                f"Need exactly one S{subject}_E1_A1.mat under {root}; found {len(candidates)}. Обучение на DB2 не выполнено."
            )
        paths[subject] = candidates[0]
    trials, sources, excluded = [], [], []
    for subject, path in paths.items():
        digest = file_hash(path)
        data = loadmat(
            path,
            variable_names=[
                "emg",
                "subject",
                "exercise",
                "restimulus",
                "rerepetition",
                "frequency",
                "sample_rate_hz",
            ],
        )
        x = data.get("emg")
        if (
            data.get("subject", np.array([-1])).item() != subject
            or data.get("exercise", np.array([-1])).item() != 1
            or x is None
            or x.ndim != 2
            or x.shape[1] != 12
            or not np.isfinite(x).all()
        ):
            raise ValueError(f"Invalid E1 subject/exercise/EMG shape: {path.name}")
        for field in ("frequency", "sample_rate_hz"):
            if field in data and data[field].item() != 2000:
                raise ValueError("DB2 source frequency must be 2000 Hz")
        if len(data["restimulus"]) != len(x) or len(data["rerepetition"]) != len(x):
            raise ValueError("EMG and corrected labels have different lengths")
        source = dict(
            subject=subject,
            file=path.name,
            bytes=path.stat().st_size,
            sha256=digest,
            exercise=1,
            sample_rate_hz=2000,
            rate_provenance="Official DB2 acquisition specification; checked if present in MAT",
            emg_rows=len(x),
            emg_channels=12,
        )
        origin = path.with_suffix(".origin.json")
        if origin.exists():
            source["origin"] = json.loads(origin.read_text())
        sources.append(source)
        selected, failures = select_intervals(
            data["restimulus"], data["rerepetition"], strict=strict
        )
        excluded.extend(dict(subject=subject, **f) for f in failures)
        subject_trials = []
        for item in selected:
            z = resample_poly(
                x[item["start"] : item["stop"], DB2_COLUMNS].astype(np.float64),
                1,
                2,
                axis=0,
            )[500:-500]
            if len(z) < 900:
                reason = dict(
                    subject=subject,
                    repetition=item["repetition"],
                    gesture=item["gesture"],
                    reason="Less than 900 samples after resampling and trim",
                )
                if strict:
                    raise ValueError(str(reason))
                excluded.append(reason)
                continue
            offset = (len(z) - 900) // 2
            prepared = z[offset : offset + 900]
            # Validate every window before any fitting.
            h = matrix(prepared)
            trial_id = str(
                uuid.uuid5(
                    uuid.NAMESPACE_URL,
                    f'{digest}:{item["start"]}:{item["stop"]}:{VERSION}',
                )
            )
            subject_trials.append(
                dict(
                    **item,
                    subject=subject,
                    id=trial_id,
                    source_sha256=digest,
                    after_trim_n=len(z),
                    center_offset=offset,
                    windows=len(h),
                    prepared=prepared,
                    H=h,
                )
            )
        # A partial triple must never change calibration budgets implicitly.
        complete = {
            r
            for r in range(1, 7)
            if {t["gesture"] for t in subject_trials if t["repetition"] == r}
            == set(CLASSES)
        }
        for trial in subject_trials:
            if trial["repetition"] in complete:
                trials.append(trial)
            else:
                excluded.append(
                    dict(
                        subject=subject,
                        repetition=trial["repetition"],
                        gesture=trial["gesture"],
                        reason="Incomplete five-class repetition",
                    )
                )
        del data, x
    for subject in subjects:
        quiet = [
            t
            for t in trials
            if t["subject"] == subject
            and t["repetition"] == 1
            and t["gesture"] == "rest"
        ]
        if len(quiet) != 1:
            raise ValueError(f"S{subject}: no independent repetition-1 rest")
        baseline = quiet_reference(quiet[0]["prepared"])
        for trial in trials:
            if trial["subject"] == subject:
                trial["G"] = matrix(trial["prepared"], "G", baseline)
    return trials, sources, excluded


def rows(trials):
    return [
        {k: v for k, v in t.items() if k not in {"prepared", "H", "G"}} for t in trials
    ]


def design(trials, branch):
    return np.concatenate([t[branch] for t in trials]), [
        t["gesture"] for t in trials for _ in t[branch]
    ]


def cascade(h, g):
    return dict(
        family="lda",
        variant=C_VARIANT if len(h["classes"]) == 5 else "rest-gated-lda-4ch-v1",
        classes=list(h["classes"]),
        experimental=True,
        feature_config=config("H"),
        components={"H": copy.deepcopy(h), "G": copy.deepcopy(g)},
        component_sha256={"H": checksum(h), "G": checksum(g)},
    )


def fit_models(trials, seed=7, *, extras=True, source=True):
    h, labels = design(trials, "H")
    g_trials = [t for t in trials if t["repetition"] != 1] if source else trials
    g, g_labels = design(g_trials, "G")
    models = {
        "H": fit_method("lda", h, labels, config("H"), seed=seed),
        "G": fit_method("lda", g, g_labels, config("G"), seed=seed),
    }
    if extras:
        for family in ("svm", "mlp"):
            models[family] = fit_method(family, h, labels, config("H"), seed=seed)
    for model in models.values():
        model["experimental"] = True
    models["C"] = cascade(models["H"], models["G"])
    return models


def adapt_models(models, trials, budget, seed=7):
    result = {}
    for branch, model in models.items():
        if branch == "C":
            continue
        x, y = design(trials, "G" if branch == "G" else "H")
        result[branch] = adapt_method(model, x, y, budget=budget, seed=seed)
        result[branch]["experimental"] = True
    result["C"] = cascade(result["H"], result["G"])
    return result


def predict(model, trial, key):
    if key == "C":
        h = decision_scores(model["components"]["H"], trial["H"])
        g = decision_scores(model["components"]["G"], trial["G"])
        indices = np.where(
            np.argmax(g, axis=1) == 0, 0, 1 + np.argmax(h[:, 1:], axis=1)
        )
    else:
        indices = np.argmax(
            decision_scores(model, trial["G" if key == "G" else "H"]), axis=1
        )
    return [model["classes"][int(i)] for i in indices]


def export_models(models, trials, sources, excluded, out, seed=7):
    import scipy

    out = Path(out)
    out.mkdir(parents=True, exist_ok=False)
    try:
        commit = subprocess.check_output(
            ["git", "rev-parse", "HEAD"], text=True
        ).strip()
    except (OSError, subprocess.SubprocessError):
        commit = "unknown"
    from datetime import datetime, timezone

    timestamp = datetime.now(timezone.utc).isoformat()
    manifest = dict(
        created_at=timestamp,
        version=VERSION,
        seed=seed,
        sources=sources,
        subjects=sorted({t["subject"] for t in trials}),
        db2_columns_zero_based=DB2_COLUMNS,
        device_inputs=[0, 1, 2, 3],
        classes=CLASSES,
        hand="right per DB2 acquisition protocol",
        placement="A3/A4 correspondence is a hypothesis",
        preprocessing="per-interval resample_poly(1,2); trim 500 each edge; central 900; windows 200/100",
        python=platform.python_version(),
        numpy=np.__version__,
        scipy=scipy.__version__,
        commit=commit,
        scope="Source fitting; hardware and independent transfer accuracy unvalidated",
    )
    code_root = Path(__file__).resolve().parents[2]
    manifest["code_sha256"] = {
        str(p.relative_to(code_root)): file_hash(p)
        for p in sorted((code_root / "myocontrol_runtime").rglob("*.py"))
    }
    write_json(out / "training_manifest.json", manifest)
    write_csv(out / "segments.csv", rows(trials))
    write_csv(out / "exclusions.csv", excluded)
    write_json(
        out / "splits.json",
        {
            "source_subjects": manifest["subjects"],
            "H_repetitions": list(range(1, 7)),
            "G_repetitions": list(range(2, 7)),
            "G_rest_reference": 1,
        },
    )
    entries = []
    exported = {}
    for key in ("H", "G", "C", "svm", "mlp"):
        if key not in models:
            continue
        artifact = (
            cascade(exported["H"], exported["G"])
            if key == "C"
            else copy.deepcopy(models[key])
        )
        identifier, name = NAMES[key]
        selected = [t for t in trials if key != "G" or t["repetition"] != 1]
        identity = str(
            uuid.uuid5(
                uuid.NAMESPACE_URL,
                checksum({"manifest": manifest, "key": key, "artifact": artifact}),
            )
        )
        ids = {
            k: str(uuid.uuid5(uuid.UUID(identity), k))
            for k in ("model", "run", "dataset")
        }
        members = [
            dict(
                recording_id=t["id"],
                participant_key=f'S{t["subject"]}',
                gesture=t["gesture"],
                repetition=t["repetition"],
                role="source_train",
                sha256=t["source_sha256"],
                source_start_sample=t["start"],
                source_end_sample=t["stop"],
            )
            for t in selected
        ]
        dataset = dict(
            id=ids["dataset"],
            name=name,
            source_kind="dataset",
            classes=CLASSES,
            feature_contract=artifact["feature_config"],
            members=members,
            source_recording_ids=[t["id"] for t in selected],
            recording_ids=[t["id"] for t in selected],
            calibration_recording_ids=[],
            test_recording_ids=[],
            protocol_version=VERSION,
            source_participants=len(manifest["subjects"]),
            provenance=manifest,
            created_at=timestamp,
        )
        dataset["sha256"] = checksum(dataset)
        artifact.setdefault("training", {}).update(
            kind="source-only-research-v1",
            seed=seed,
            source_recording_ids=dataset["source_recording_ids"],
            manifest_sha256=dataset["sha256"],
            fit_roles=["source_train"],
            training_windows=sum(t["windows"] for t in selected),
        )
        exported[key] = copy.deepcopy(artifact)
        model = dict(
            id=ids["model"],
            name=name,
            family=artifact["family"],
            run_id=ids["run"],
            dataset_id=ids["dataset"],
            condition="source_only",
            parent_model_id=None,
            feature_contract=artifact["feature_config"],
            classes=CLASSES,
            source_kind="dataset",
            artifact=artifact,
            sha256=checksum(artifact),
            adaptation_method="none",
            local_only=True,
            created_at=timestamp,
        )
        run = dict(
            id=ids["run"],
            model_id=ids["model"],
            dataset_id=ids["dataset"],
            manifest_id=ids["dataset"],
            manifest_sha256=dataset["sha256"],
            kind="source_train",
            status="succeeded",
            family=model["family"],
            condition="source_only",
            execution_location="local_workstation",
            seed=seed,
            budget=0,
            parameters={"fit_roles": ["source_train"]},
            provenance=manifest,
            created_at=timestamp,
            completed_at=timestamp,
        )
        package = dict(
            format="myocontrol-source-package-v1", model=model, run=run, dataset=dataset
        )
        path = out / (identifier + ".json")
        write_json(path, package)
        if path.stat().st_size > 8_000_000:
            raise ValueError("Package exceeds 8 MB")
        entries.append(
            dict(
                id=identifier,
                name=name,
                path=path.name,
                source_kind="dataset",
                optional=False,
                description="NinaPro DB2 E1; rest, fist, finger_spread, wrist_flexion, wrist_extension; A1–A4; 1000 Hz. "
                + (
                    "Separate rest required."
                    if key in {"G", "C"}
                    else "No rest reference required."
                ),
                scope="Experimental; trained from MAT; independent BITalino validation pending",
            )
        )
    write_json(
        out / "pretrained-config.json",
        {"format": "myocontrol-pretrained-config-v1", "models": entries},
    )
    return manifest
