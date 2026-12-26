"""Desktop adaptation of one explicitly selected DB2 package and frozen target split."""

import copy
import uuid
import numpy as np
from ..four_channel import require_four_channel, signal_qc
from ..processing.four_channel import matrix, C_VARIANT, G_VERSION
from ..signals import signal_digest
from ..storage.store import now
from .db2_four_channel import checksum, cascade, predict
from .methods import fit_method, adapt_method
from .metrics import classification_metrics


def run(service, dataset_id, source_model_id, condition, budget, name, reference):
    if (
        condition not in {"source_only", "target_only", "personalised"}
        or type(budget) is not int
        or budget not in {1, 2, 3}
    ):
        raise ValueError("Choose a supported condition and K=1,2,3")
    dataset = service.registry.get("datasets", dataset_id)
    service._validated_members(dataset)
    source = service.registry.get("models", source_model_id)
    service.model_path(source_model_id)
    if not service.source_eligible(source):
        raise ValueError("A validated source package is required")
    artifact = source["artifact"]
    before = checksum(artifact)
    key = (
        "C"
        if artifact.get("variant") == C_VARIANT
        else "G" if artifact["feature_config"]["version"] == G_VERSION else "H"
    )
    needs_rest = key in {"G", "C"}
    if needs_rest and (
        not reference or reference["participant_key"] != dataset["participant_key"]
    ):
        raise ValueError(
            "Bind a separate rest reference for this participant/setup before personalisation"
        )
    source_dataset = service.registry.get("datasets", source["dataset_id"])
    if dataset["participant_key"] in {
        m["participant_key"] for m in source_dataset["members"]
    }:
        raise ValueError("Source and target participants must be disjoint")
    target_ids = {m["recording_id"] for m in dataset["members"]}
    if needs_rest and reference["recording_id"] in target_ids:
        raise ValueError("Rest reference cannot be a calibration/test trial")
    trials = []
    for member in dataset["members"]:
        if member["role"] not in {"calibration", "test"}:
            continue
        row = service.store.require_saved(member["recording_id"])
        require_four_channel(row["metadata"])
        chunks = list(service.store.chunks(row["id"]))
        if signal_digest(row["metadata"], chunks) != row["sha256"]:
            raise ValueError("Trial checksum mismatch")
        values = signal_qc(
            [sample for chunk in chunks for sample in chunk],
            adc=row["metadata"]["units"] == "ADC counts",
        )
        if len(values) != 6000:
            raise ValueError(
                "DB2 personalisation requires complete 6-second guided trials"
            )
        trial = dict(
            id=row["id"],
            gesture=member["gesture"],
            repetition=member["repetition"],
            role=member["role"],
            H=matrix(values[500:-500]),
        )
        if needs_rest:
            trial["G"] = matrix(values[500:-500], "G", reference["baseline"])
        trials.append(trial)
    calibration = [
        t for t in trials if t["role"] == "calibration" and t["repetition"] <= budget
    ]
    tests = [t for t in trials if t["role"] == "test"]
    classes = artifact["classes"]
    if any(sum(t["gesture"] == c for t in tests) != 2 for c in classes):
        raise ValueError("Need two independent test trials per class")
    if condition != "source_only" and any(
        sum(t["gesture"] == c for t in calibration) != budget for c in classes
    ):
        raise ValueError("K means complete repetitions of every class")
    if condition == "source_only":
        fitted = copy.deepcopy(artifact)
    else:

        def branch_fit(original, branch):
            x = np.concatenate([t[branch] for t in calibration])
            y = [t["gesture"] for t in calibration for _ in t[branch]]
            fitted = (
                adapt_method(original, x, y, budget=budget)
                if condition == "personalised"
                else fit_method(original["family"], x, y, original["feature_config"])
            )
            fitted["experimental"] = True
            return fitted

        fitted = (
            cascade(
                branch_fit(artifact["components"]["H"], "H"),
                branch_fit(artifact["components"]["G"], "G"),
            )
            if key == "C"
            else branch_fit(artifact, key)
        )
    # Freeze recipe-specific snapshot with exactly the original trial IDs and roles.
    frozen = {
        k: copy.deepcopy(v) for k, v in dataset.items() if k not in {"id", "sha256"}
    }
    frozen.update(
        id=str(uuid.uuid4()),
        feature_contract=artifact["feature_config"],
        parent_dataset_id=dataset_id,
        source_model_id=source_model_id,
        rest_reference=copy.deepcopy(reference) if needs_rest else None,
    )
    frozen["sha256"] = checksum(frozen)
    service.registry.put("datasets", frozen)
    title = (
        name
        or f'{source["name"]} · {condition} · K={0 if condition=="source_only" else budget}'
    )
    run_id = str(uuid.uuid4())
    model_id = source_model_id if condition == "source_only" else str(uuid.uuid4())
    if condition != "source_only":
        fitted.setdefault("training", {}).update(
            fit_recording_ids=[t["id"] for t in calibration],
            parent_model_id=source_model_id if condition == "personalised" else None,
            manifest_sha256=frozen["sha256"],
            kind="research-calibration-v1",
            target_weight=budget / (budget + 3) if condition == "personalised" else 1,
        )
        model = dict(
            id=model_id,
            name=title,
            run_id=run_id,
            dataset_id=frozen["id"],
            family=artifact["family"],
            condition=condition,
            classes=classes,
            feature_contract=artifact["feature_config"],
            artifact=fitted,
            sha256=checksum(fitted),
            parent_model_id=source_model_id if condition == "personalised" else None,
            source_kind="device",
            created_at=now(),
            local_only=True,
            adaptation_method="branchwise_statistics" if key == "C" else "standard",
        )
        service._save_model(model)
    else:
        model = source
    y = [t["gesture"] for t in tests for _ in t["H"]]
    predictions = [p for t in tests for p in predict(fitted, t, key)]
    effective = 0 if condition == "source_only" else budget
    result = dict(
        id=str(uuid.uuid4()),
        run_id=run_id,
        model_id=model_id,
        dataset_id=frozen["id"],
        family=artifact["family"],
        condition=condition,
        budget=effective,
        metrics=classification_metrics(y, predictions, classes),
        target_participant_key=dataset["participant_key"],
        source_kind="device",
        created_at=now(),
        calibration_recording_ids=(
            [] if not effective else [t["id"] for t in calibration]
        ),
        test_recording_ids=[t["id"] for t in tests],
        scope="Held-out trials from one device session; local-only",
        manifest_sha256=frozen["sha256"],
        rest_reference_id=reference["id"] if needs_rest else None,
    )
    job = dict(
        id=run_id,
        name=title,
        kind=(
            "evaluate"
            if not effective
            else "personalise" if condition == "personalised" else "target_train"
        ),
        status="succeeded",
        condition=condition,
        budget=effective,
        seed=7,
        family=artifact["family"],
        dataset_id=frozen["id"],
        model_id=model_id,
        result_id=result["id"],
        created_at=now(),
        completed_at=now(),
        execution_location="local_workstation",
        target_participant_key=dataset["participant_key"],
        parent_model_id=source_model_id if condition == "personalised" else None,
        parameters={"source_version": before},
    )
    service.registry.put("runs", job)
    service.registry.put("results", result)
    if checksum(artifact) != before:
        raise AssertionError("Source mutation")
    return dict(model=model, run=job, result=result)


def evaluate_saved(service, dataset_id, model_id, name, reference):
    from ..recognition.classifier import Classifier
    from ..signals import canonical

    dataset = service.registry.get("datasets", dataset_id)
    service._validated_members(dataset)
    model = service.registry.get("models", model_id)
    service.model_path(model_id)
    classifier = Classifier.from_bytes(
        canonical(model["artifact"]).encode(), model["name"]
    )
    if classifier.requires_rest:
        if not reference or reference["participant_key"] != dataset["participant_key"]:
            raise ValueError(
                "Bind compatible separate rest before evaluating this model"
            )
        classifier.set_rest(reference["baseline"])
    tests = [m for m in dataset["members"] if m["role"] == "test"]
    test_ids = {m["recording_id"] for m in tests}
    test_hashes = {m["sha256"] for m in tests}
    ancestor = model
    visited = set()
    while ancestor:
        if ancestor["id"] in visited:
            raise ValueError("Cyclic model lineage")
        visited.add(ancestor["id"])
        trained = set(
            ancestor["artifact"].get("training", {}).get("fit_recording_ids", [])
        )
        if trained & test_ids:
            raise ValueError("Test trials were used for fitting")
        if ancestor.get("dataset_id"):
            origin = service.registry.get("datasets", ancestor["dataset_id"])
            members = [
                m
                for m in origin["members"]
                if m["role"] == "source_train" or m["recording_id"] in trained
            ]
            if test_hashes & {m["sha256"] for m in members}:
                raise ValueError("Test signal overlaps training")
        ancestor = (
            service.registry.get("models", ancestor["parent_model_id"])
            if ancestor.get("parent_model_id")
            else None
        )
    truth = []
    predicted = []
    for member in tests:
        row = service.store.require_saved(member["recording_id"])
        chunks = list(service.store.chunks(row["id"]))
        if signal_digest(row["metadata"], chunks) != row["sha256"]:
            raise ValueError("Trial checksum mismatch")
        values = signal_qc(
            [v for chunk in chunks for v in chunk],
            adc=row["metadata"]["units"] == "ADC counts",
        )
        if len(values) != 6000:
            raise ValueError("Expected complete six-second test trial")
        classifier.prepare(row["metadata"])
        predictions = classifier.feed(values[500:-500])
        truth.extend([member["gesture"]] * len(predictions))
        predicted.extend(p["gesture"] for p in predictions)
    job = service._run_record(
        dataset,
        "source_only",
        0,
        name or model["name"] + " evaluation",
        "evaluate",
        model,
    )
    result = dict(
        id=str(uuid.uuid4()),
        run_id=job["id"],
        model_id=model_id,
        dataset_id=dataset_id,
        family=model["family"],
        condition="rest_only" if classifier.requires_rest else "source_only",
        budget=0,
        metrics=classification_metrics(truth, predicted, model["classes"]),
        created_at=now(),
        source_kind=dataset["source_kind"],
        target_participant_key=dataset["participant_key"],
        calibration_recording_ids=[],
        test_recording_ids=sorted(test_ids),
        scope="Frozen model evaluation; no fitting",
        rest_reference_id=reference["id"] if classifier.requires_rest else None,
        manifest_sha256=dataset["sha256"],
    )
    job.update(
        status="succeeded",
        completed_at=now(),
        model_id=model_id,
        result_id=result["id"],
        family=model["family"],
    )
    service.registry.put("runs", job)
    service.registry.put("results", result)
    return dict(model=model, run=job, result=result)
