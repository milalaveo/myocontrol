"""Subject-disjoint experiments with immutable test trials and nested budgets."""

from pathlib import Path
import numpy as np
from .db2_four_channel import (
    CLASSES,
    fit_models,
    adapt_models,
    predict,
    export_models,
    rows,
    write_json,
    write_csv,
    checksum,
)


def metrics(truth, predicted):
    cm = np.zeros((len(CLASSES), len(CLASSES)), dtype=int)
    for y, p in zip(truth, predicted):
        cm[CLASSES.index(y), CLASSES.index(p)] += 1
    tp = np.diag(cm).astype(float)
    recall = np.divide(tp, cm.sum(1), out=np.zeros(len(CLASSES)), where=cm.sum(1) > 0)
    precision = np.divide(
        tp, cm.sum(0), out=np.zeros(len(CLASSES)), where=cm.sum(0) > 0
    )
    f1 = np.divide(
        2 * recall * precision,
        recall + precision,
        out=np.zeros(len(CLASSES)),
        where=(recall + precision) > 0,
    )
    result = dict(
        accuracy=float(tp.sum() / max(cm.sum(), 1)),
        balanced_accuracy=float(recall.mean()),
        macro_f1=float(f1.mean()),
        false_motion_at_rest=float(cm[0, 1:].sum() / max(cm[0].sum(), 1)),
        missed_motion=float(cm[1:, 0].sum() / max(cm[1:].sum(), 1)),
        movement_confusion=float(
            (cm[1:, 1:].sum() - np.trace(cm[1:, 1:])) / max(cm[1:].sum(), 1)
        ),
        count=int(cm.sum()),
        confusion_matrix=cm.tolist(),
    )
    for i, code in enumerate(CLASSES):
        result.update(
            {
                code + "_precision": float(precision[i]),
                code + "_recall": float(recall[i]),
                code + "_f1": float(f1[i]),
            }
        )
    return result


def evaluate_conditions(models, calibration, test, subject, seed=7, budgets=(1, 2, 3)):
    before = checksum(models)
    all_predictions, all_metrics = [], []
    conditions = [("frozen", 0, models)]
    for k in budgets:
        reps = sorted({t["repetition"] for t in calibration})[:k]
        selected = [t for t in calibration if t["repetition"] in reps]
        if len(reps) != k or any(
            sum(t["gesture"] == c for t in selected) != k for c in CLASSES
        ):
            raise ValueError(
                "Calibration budget requires K complete repetitions of every class"
            )
        conditions.extend(
            [
                ("target_only", k, fit_models(selected, seed, source=False)),
                ("personalised", k, adapt_models(models, selected, k, seed)),
            ]
        )
    for condition, k, variants in conditions:
        for key, model in variants.items():
            mode = (
                ("rest_only" if key in {"G", "C"} else "source_only")
                if condition == "frozen"
                else condition
            )
            truth, predictions, trial_truth, trial_predictions = [], [], [], []
            for trial in test:
                labels = predict(model, trial, key)
                truth.extend([trial["gesture"]] * len(labels))
                predictions.extend(labels)
                majority = CLASSES[int(np.argmax([labels.count(c) for c in CLASSES]))]
                trial_truth.append(trial["gesture"])
                trial_predictions.append(majority)
                for index, label in enumerate(labels):
                    all_predictions.append(
                        dict(
                            subject=subject,
                            model=key,
                            condition=mode,
                            K=k,
                            trial_id=trial["id"],
                            repetition=trial["repetition"],
                            window=index,
                            truth=trial["gesture"],
                            prediction=label,
                            trial_prediction=majority,
                        )
                    )
            for unit, y, p in [
                ("window", truth, predictions),
                ("trial", trial_truth, trial_predictions),
            ]:
                all_metrics.append(
                    dict(
                        subject=subject,
                        model=key,
                        condition=mode,
                        K=k,
                        unit=unit,
                        trials=len(test),
                        **metrics(y, p),
                    )
                )
    if before != checksum(models):
        raise AssertionError("Adaptation mutated frozen source models")
    return all_predictions, all_metrics


def save_results(out, predictions, results, splits, segments, exclusions, seed=7):
    out = Path(out)
    out.mkdir(parents=True, exist_ok=True)
    write_json(out / "splits.json", splits)
    write_csv(out / "segments.csv", segments)
    write_csv(out / "exclusions.csv", exclusions)
    write_csv(out / "predictions.csv", predictions)
    write_json(
        out / "confusion_matrices.json",
        {
            "orientation": "rows=true, columns=predicted; rest,fist,finger_spread,wrist_flexion,wrist_extension",
            "zero_division": 0,
            "items": results,
        },
    )
    write_csv(
        out / "metrics_by_subject.csv",
        [{k: v for k, v in row.items() if k != "confusion_matrix"} for row in results],
    )
    summary = []
    groups = sorted({(r["model"], r["condition"], r["K"], r["unit"]) for r in results})
    for model, condition, k, unit in groups:
        selected = [
            r
            for r in results
            if (r["model"], r["condition"], r["K"], r["unit"])
            == (model, condition, k, unit)
        ]
        summary.append(
            dict(
                model=model,
                condition=condition,
                K=k,
                unit=unit,
                subjects=len(selected),
                **{
                    m: float(np.mean([r[m] for r in selected]))
                    for m in [
                        "macro_f1",
                        "accuracy",
                        "balanced_accuracy",
                        "false_motion_at_rest",
                        "missed_motion",
                        "movement_confusion",
                    ]
                },
            )
        )
    write_csv(out / "summary.csv", summary)
    paired = []
    for model in ("H", "G", "C", "svm", "mlp"):
        for k in (1, 2, 3):
            subjects = sorted({r["subject"] for r in results})
            differences = []
            for subject in subjects:
                found = {
                    r["condition"]: r["macro_f1"]
                    for r in results
                    if r["subject"] == subject
                    and r["model"] == model
                    and r["K"] == k
                    and r["unit"] == "window"
                }
                if {"personalised", "target_only"} <= found.keys():
                    differences.append(found["personalised"] - found["target_only"])
            if not differences:
                continue
            rng = np.random.default_rng(seed)
            ci = (
                np.quantile(
                    np.mean(
                        rng.choice(
                            differences, size=(10000, len(differences)), replace=True
                        ),
                        axis=1,
                    ),
                    [0.025, 0.975],
                )
                if len(differences) >= 5
                else [None, None]
            )
            paired.append(
                dict(
                    model=model,
                    K=k,
                    subjects=len(differences),
                    mean_delta=float(np.mean(differences)),
                    ci95_lower=ci[0],
                    ci95_upper=ci[1],
                    primary=model == "H" and k == 2,
                )
            )
    write_csv(out / "paired_differences.csv", paired)
    primary = next((r for r in paired if r["primary"]), None)
    report = (
        "Разведочное сравнение DB2 → DB2, LOSO. Каждый источник обучен заново без отложенного человека.\n"
        "Основное сравнение: TD-LDA, K=2, personalised минус target_only Macro-F1.\n"
        f"{primary}\n"
        "Bootstrap выполнен по людям, а не по перекрывающимся окнам. Нулевые знаменатели дают 0.\n"
        "DB2 → BITalino: ВСТАВИТЬ ПОЗЖЕ — нужны отдельный фон и 25 размеченных проб.\n"
        "Неразмеченная запись не является оценкой точности. Ложные команды в минуту не оценивались.\n"
    )
    (out / "report_ru.md").write_text(report, encoding="utf-8")


def loso(trials, sources, excluded, out, seed=7):
    out = Path(out)
    out.mkdir(parents=True, exist_ok=False)
    subjects = sorted({t["subject"] for t in trials})
    if len(subjects) < 2:
        raise ValueError("LOSO requires at least two subjects")
    predictions, results = [], []
    splits = [
        dict(
            held_out=held,
            source_subjects=[s for s in subjects if s != held],
            calibration_ids=[
                t["id"]
                for t in trials
                if t["subject"] == held and t["repetition"] in (2, 3, 4)
            ],
            test_ids=[
                t["id"]
                for t in trials
                if t["subject"] == held and t["repetition"] in (5, 6)
            ],
            rest_reference_ids=[
                t["id"]
                for t in trials
                if t["subject"] == held
                and t["repetition"] == 1
                and t["gesture"] == "rest"
            ],
        )
        for held in subjects
    ]
    write_json(out / "splits.json", splits)
    write_json(
        out / "protocol.json",
        dict(
            classes=CLASSES,
            seed=seed,
            primary="H K=2 personalised - target_only Macro-F1",
            bootstrap_unit="subject",
            test_repetitions=[5, 6],
            calibration_repetitions=[2, 3, 4],
            baseline_repetition=1,
        ),
    )
    for held in subjects:
        source = [t for t in trials if t["subject"] != held]
        target = [t for t in trials if t["subject"] == held]
        calibration = [t for t in target if t["repetition"] in (2, 3, 4)]
        test = [t for t in target if t["repetition"] in (5, 6)]
        print(f"LOSO S{held}: training {len(source)} source trials", flush=True)
        models = fit_models(source, seed)
        export_models(
            models,
            source,
            [s for s in sources if s["subject"] != held],
            excluded,
            out / f"fold-S{held}",
            seed,
        )
        p, m = evaluate_conditions(models, calibration, test, held, seed)
        predictions.extend(p)
        results.extend(m)
        save_results(out, predictions, results, splits, rows(trials), excluded, seed)
    write_json(
        out / "training_manifest.json",
        dict(
            protocol="loso",
            seed=seed,
            subjects=subjects,
            sources=sources,
            primary="H K=2 personalised - target_only Macro-F1",
            bootstrap_unit="subject",
            bootstrap_samples=10000,
        ),
    )
