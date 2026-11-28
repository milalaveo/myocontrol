"""Research workflows over immutable recording identities and explicit test sets."""

import json
import math
import uuid
import time
import tracemalloc

import numpy as np

from ..calibration.training import atomic_json
from ..recognition.classifier import Classifier
from ..signals import canonical, signal_digest
from ..storage.store import now
from .demo import (
    DEMO_CREATED_AT,
    checksum,
    demo_dataset,
    generate_repetitions,
    stable_id,
)
from .lda import (
    CLASSES,
    SOFTWARE_VERSION,
    combine_statistics,
    feature_contract,
    model_from_statistics,
    predict,
    sufficient_statistics,
    windows,
)
from .metrics import classification_metrics
from .registry import ResearchStore


class ResearchService:
    def __init__(self, store):
        self.store = store
        self.registry = ResearchStore(store)

    def library(self):
        library = {
            collection: self.registry.list(collection)
            for collection in ("datasets", "runs", "models", "results")
        }
        for model in library["models"]:
            model["source_model_eligible"] = self.source_eligible(model)
        return library

    @staticmethod
    def source_eligible(model):
        artifact = model["artifact"]
        return (
            model.get("condition") == "source_only"
            and model.get("training_provenance") != "unknown"
            and bool(
                artifact.get("source_statistics")
                or artifact.get("source_pool")
                or artifact.get("replay_pool")
            )
        )

    def prepare_demo(self):
        from .bundled_source import BUNDLED_SOURCE_JSON

        package = json.loads(BUNDLED_SOURCE_JSON)
        repetitions = list(generate_repetitions())
        dataset = demo_dataset(repetitions)
        if (
            dataset != package["dataset"]
            or checksum(package["model"]["artifact"]) != package["model"]["sha256"]
        ):
            raise ValueError("Bundled demo package integrity check failed")
        for row in repetitions:
            try:
                existing = self.store.get(row["id"])
            except ValueError:
                existing = None
            if existing:
                if existing["status"] != "completed":
                    prefix = [
                        sample
                        for chunk in self.store.chunks(row["id"])
                        for sample in chunk
                    ]
                    if (
                        existing["metadata"] != row["metadata"]
                        or existing["participant_key"] != row["participant_key"]
                        or prefix != row["samples"][: len(prefix)]
                        or len(prefix) > len(row["samples"])
                    ):
                        raise ValueError(
                            "A partial demo recording conflicts with its reproducible source"
                        )
                    with self.store.connect() as connection:
                        connection.execute(
                            "UPDATE recordings SET status='recording',ended_at=NULL,sha256=NULL,reason=NULL WHERE id=?",
                            (row["id"],),
                        )
                    for start in range(len(prefix), len(row["samples"]), 1000):
                        self.store.append(
                            row["id"], start, row["samples"][start : start + 1000]
                        )
                    self.store.finish(
                        row["id"], "completed", "Recovered synthetic research demo"
                    )
                elif existing["sha256"] != row["sha256"]:
                    raise ValueError(
                        "A demo recording conflicts with an existing local identity"
                    )
            else:
                with self.store.connect() as connection:
                    connection.execute(
                        "INSERT INTO recordings(id,metadata,participant_key,purpose,gesture,created_at,status) VALUES (?,?,?,?,?,?,'recording')",
                        (
                            row["id"],
                            canonical(row["metadata"]),
                            row["participant_key"],
                            "calibration",
                            row["gesture"],
                            DEMO_CREATED_AT,
                        ),
                    )
                for start in range(0, len(row["samples"]), 1000):
                    self.store.append(
                        row["id"], start, row["samples"][start : start + 1000]
                    )
                self.store.finish(row["id"], "completed", "Synthetic research demo")
            annotation = {
                "id": row["id"],
                "session_id": stable_id("demo-session:" + row["participant_key"]),
                "segments": [
                    {
                        "gesture": row["gesture"],
                        "start_sample": 0,
                        "end_sample": len(row["samples"]),
                        "repetition": row["repetition"],
                        "role": row["role"],
                    }
                ],
            }
            try:
                previous_annotation = self.registry.get("annotations", row["id"])
            except ValueError:
                previous_annotation = None
            upgrade_session = (
                previous_annotation is not None
                and "session_id" not in previous_annotation
                and previous_annotation["segments"] == annotation["segments"]
            )
            self.registry.put("annotations", annotation, replace=upgrade_session)
        for participant in sorted({row["participant_key"] for row in repetitions}):
            rows = [row for row in repetitions if row["participant_key"] == participant]
            self.registry.put(
                "sessions",
                {
                    "id": stable_id("demo-session:" + participant),
                    "name": "Synthetic demo · " + participant,
                    "participant_key": participant,
                    "source_kind": "synthetic",
                    "status": "completed",
                    "phase": "completed",
                    "recording_ids": [row["id"] for row in rows],
                    "calibration_recording_ids": [
                        row["id"] for row in rows if row["role"] == "calibration"
                    ],
                    "test_recording_ids": [
                        row["id"] for row in rows if row["role"] == "test"
                    ],
                    "source_recording_ids": [
                        row["id"] for row in rows if row["role"] == "source_train"
                    ],
                    "created_at": DEMO_CREATED_AT,
                    "completed_at": DEMO_CREATED_AT,
                    "protocol_version": "synthetic-research-v1",
                    "message": "Synthetic engineering session; no hardware was used",
                },
            )
        self.registry.put("datasets", dataset)
        self._save_model(package["model"])
        self.registry.put("runs", package["run"])
        from .bundled_methods import BUNDLED_METHODS_JSON

        for body in json.loads(BUNDLED_METHODS_JSON):
            if (
                body["dataset"] != dataset
                or checksum(body["model"]["artifact"]) != body["model"]["sha256"]
            ):
                raise ValueError("Bundled method source package integrity check failed")
            self._save_model(body["model"])
            self.registry.put("runs", body["run"])
        return self.library()

    def _save_model(self, model):
        Classifier.from_bytes(canonical(model["artifact"]).encode(), model["name"])
        directory = self.store.directory / "models"
        directory.mkdir(exist_ok=True)
        path = directory / f"research-{model['id']}.json"
        atomic_json(path, model["artifact"])
        self.registry.put("models", model)

    def register_model_artifact(self, artifact, name, local_training=False):
        artifact = {**artifact, "family": artifact.get("family", "lda")}
        digest = checksum(artifact)
        saved = self.registry.find("models", sha256=digest)
        if saved:
            return saved
        Classifier.from_bytes(canonical(artifact).encode(), name)
        model = {
            "id": stable_id("imported-model:" + digest),
            "name": str(name)[:160],
            "run_id": None,
            "dataset_id": None,
            "family": artifact.get("family", "lda"),
            "condition": "source_only",
            "classes": artifact["classes"],
            "feature_contract": artifact["feature_config"],
            "parent_model_id": None,
            "calibration_subset_id": None,
            "adaptation_method": "none",
            "source_kind": "device" if local_training else "imported",
            "created_at": now(),
            "artifact": artifact,
            "sha256": digest,
            "provenance_status": (
                "Legacy local calibration; research training provenance is not registered"
                if local_training
                else "Imported model; training provenance is not registered"
            ),
        }
        if not model.get("run_id"):
            timestamp = model["created_at"]
            body = {
                "id": stable_id("imported-manifest:" + digest),
                "name": "Imported model · training provenance unknown",
                "members": [],
                "classes": artifact["classes"],
                "source_kind": "imported",
                "feature_contract": artifact["feature_config"],
                "created_at": timestamp,
                "training_provenance": "unknown",
                "protocol_version": "imported-artifact-v1",
            }
            dataset = {**body, "sha256": checksum(body)}
            run_id = stable_id("imported-run:" + digest)
            model.update(
                run_id=run_id, dataset_id=dataset["id"], training_provenance="unknown"
            )
            run = {
                "id": run_id,
                "name": "Import · " + model["name"][:145],
                "kind": "import_model",
                "family": model["family"],
                "condition": "source_only",
                "execution_location": "desktop",
                "dataset_id": dataset["id"],
                "manifest_id": dataset["id"],
                "manifest_sha256": dataset["sha256"],
                "target_participant_id": None,
                "target_participant_key": None,
                "budget": 0,
                "calibration_subset_id": None,
                "parent_model_id": None,
                "evaluated_model_id": None,
                "feature_contract": model["feature_contract"],
                "parameters": {"training_provenance": "unknown", "budget": 0},
                "seed": 7,
                "software_version": SOFTWARE_VERSION,
                "status": "succeeded",
                "created_at": timestamp,
                "started_at": timestamp,
                "completed_at": timestamp,
                "error": None,
                "model_id": model["id"],
                "result_id": None,
                "source_kind": "imported",
            }
            self.registry.put("datasets", dataset)
            self.registry.put("runs", run)
        self._save_model(model)
        return model

    def model_path(self, model_id):
        model = self.registry.get("models", model_id)
        if checksum(model["artifact"]) != model["sha256"]:
            raise ValueError("Saved model failed its integrity check")
        path = self.store.directory / "models" / f"research-{model_id}.json"
        if (
            not path.exists()
            or checksum(json.loads(path.read_bytes())) != model["sha256"]
        ):
            raise ValueError("Saved model file is missing or corrupted")
        return path

    def import_package(self, path):
        from .extensions import import_package

        return import_package(self, path)

    def export_package(self, model_id, path):
        from .extensions import export_package

        return export_package(self, model_id, path)

    def evaluate(self, dataset_id, model_id, name=None):
        from .extensions import evaluate

        return evaluate(self, dataset_id, model_id, name)

    def split_recording(self, recording_id):
        from .extensions import split_recording

        return split_recording(self, recording_id)

    def _validated_members(self, dataset):
        snapshot = {key: value for key, value in dataset.items() if key != "sha256"}
        if checksum(snapshot) != dataset["sha256"]:
            raise ValueError("Dataset snapshot integrity check failed")
        ids, hashes, participant_roles = set(), set(), {}
        intervals = {}
        for member in dataset["members"]:
            if member["recording_id"] in ids or member["sha256"] in hashes:
                raise ValueError(
                    "Duplicate recordings cannot occupy different data roles"
                )
            ids.add(member["recording_id"])
            hashes.add(member["sha256"])
            origin = member.get("original_sha256", member["sha256"])
            start, end = member["source_start_sample"], member["source_end_sample"]
            for previous_start, previous_end in intervals.setdefault(origin, []):
                if max(start, previous_start) < min(end, previous_end):
                    raise ValueError("Selected original recording intervals overlap")
            intervals[origin].append((start, end))
            participant_roles.setdefault(member["participant_key"], set()).add(
                member["role"]
            )
            row = self.store.require_saved(member["recording_id"])
            if (
                row["status"] != "completed"
                or row["sha256"] != member["sha256"]
                or row["gesture"] != member["gesture"]
                or row["participant_key"] != member["participant_key"]
            ):
                raise ValueError("Selected recording identity, status or label changed")
            if feature_contract(row["metadata"]) != dataset["feature_contract"]:
                raise ValueError(
                    "Dataset recordings have incompatible signal contracts"
                )
        if any(
            "source_train" in roles and len(roles) > 1
            for roles in participant_roles.values()
        ):
            raise ValueError(
                "Source participants cannot also supply target calibration or test data"
            )
        target_keys = {
            member["participant_key"]
            for member in dataset["members"]
            if member["role"] in {"calibration", "test"}
        }
        if target_keys != {dataset["participant_key"]}:
            raise ValueError(
                "A target dataset must contain exactly one target participant"
            )

    def _matrix(self, members, config):
        matrices, labels = [], []
        for member in members:
            row = self.store.require_saved(member["recording_id"])
            chunks = list(self.store.chunks(row["id"]))
            if signal_digest(row["metadata"], chunks) != row["sha256"]:
                raise ValueError("A selected recording failed its signal checksum")
            values = [sample for chunk in chunks for sample in chunk]
            matrix = windows(values, config)
            matrices.append(matrix)
            labels.extend([member["gesture"]] * len(matrix))
        if not matrices:
            raise ValueError("No eligible labelled recordings selected")
        return np.concatenate(matrices), labels

    def create_dataset(self, name, calibration_recording_ids, test_recording_ids):
        if not isinstance(name, str) or not 1 <= len(name.strip()) <= 160:
            raise ValueError("Enter a dataset name (1–160 characters)")
        if not isinstance(calibration_recording_ids, list) or not isinstance(
            test_recording_ids, list
        ):
            raise ValueError("Select calibration and independent test recordings")
        if (
            not 1 <= len(calibration_recording_ids) <= 60
            or not 1 <= len(test_recording_ids) <= 60
        ):
            raise ValueError("Select 1–60 recordings for each role")
        all_ids = calibration_recording_ids + test_recording_ids
        if len(set(all_ids)) != len(all_ids):
            raise ValueError("Calibration and test recordings must not overlap")
        rows = [self.store.require_saved(identifier) for identifier in all_ids]
        first = rows[0]
        if any(
            row["participant_key"] != first["participant_key"]
            or row["metadata"] != first["metadata"]
            for row in rows
        ):
            raise ValueError(
                "Select one participant and identical source/channel settings"
            )
        if any(
            row["status"] != "completed" or row["gesture"] not in CLASSES
            for row in rows
        ):
            raise ValueError(
                "Select completed labelled rest, fist and finger-spread repetitions"
            )
        sessions = set()
        annotations = {}
        for row in rows:
            try:
                annotations[row["id"]] = self.registry.get("annotations", row["id"])
                sessions.add(annotations[row["id"]].get("session_id"))
            except ValueError:
                sessions.add(None)
        role_sessions = [
            {annotations.get(identifier, {}).get("session_id") for identifier in ids}
            for ids in (calibration_recording_ids, test_recording_ids)
        ]
        if any(len(values) != 1 for values in role_sessions) or (
            len(sessions) > 1 and None in sessions
        ):
            raise ValueError(
                "Each role must use one known electrode-placement session; do not mix known and unknown sessions"
            )
        independent = len(sessions) == 2
        members = []
        for role, ids in (
            ("calibration", calibration_recording_ids),
            ("test", test_recording_ids),
        ):
            for code in CLASSES:
                matching = sorted(
                    [
                        row
                        for row in rows
                        if row["id"] in ids and row["gesture"] == code
                    ],
                    key=lambda row: (row["created_at"], row["id"]),
                )
                if not matching:
                    raise ValueError(f"Missing {role} recordings for {code}")
                for repetition, row in enumerate(matching, 1):
                    members.append(
                        {
                            "recording_id": row["id"],
                            "participant_key": row["participant_key"],
                            "gesture": code,
                            "role": role,
                            "repetition": repetition,
                            "sha256": row["sha256"],
                            "source_start_sample": 0,
                            "source_end_sample": row["sample_count"],
                            **(
                                {
                                    "original_signal_key": annotations[row["id"]][
                                        "original_recording_id"
                                    ],
                                    "original_sha256": annotations[row["id"]][
                                        "original_sha256"
                                    ],
                                    "source_start_sample": annotations[row["id"]][
                                        "original_start_sample"
                                    ],
                                    "source_end_sample": annotations[row["id"]][
                                        "original_end_sample"
                                    ],
                                }
                                if annotations.get(row["id"], {}).get(
                                    "original_recording_id"
                                )
                                and "original_start_sample" in annotations[row["id"]]
                                else {}
                            ),
                        }
                    )
        body = {
            "id": str(uuid.uuid4()),
            "name": name.strip(),
            "source_kind": first["metadata"]["source_kind"],
            "participant_key": first["participant_key"],
            "target_participant_key": first["participant_key"],
            "session_id": next(iter(sessions)) if len(sessions) == 1 else None,
            "calibration_session_id": next(iter(role_sessions[0])),
            "test_session_id": next(iter(role_sessions[1])),
            "validation_scope": (
                "independent_session" if independent else "within_session"
            ),
            "target_participant_id": stable_id(
                "participant:" + first["participant_key"]
            ),
            "classes": CLASSES,
            "channels": len(first["metadata"]["channel_map"]),
            "sample_rate_hz": first["metadata"]["sample_rate_hz"],
            "feature_contract": feature_contract(first["metadata"]),
            "source_participants": 0,
            "calibration_repetitions": min(
                sum(
                    member["role"] == "calibration" and member["gesture"] == code
                    for member in members
                )
                for code in CLASSES
            ),
            "test_repetitions": min(
                sum(
                    member["role"] == "test" and member["gesture"] == code
                    for member in members
                )
                for code in CLASSES
            ),
            "source_recording_ids": [],
            "calibration_recording_ids": calibration_recording_ids,
            "test_recording_ids": test_recording_ids,
            "test_recording_id": test_recording_ids[0],
            "recording_ids": all_ids,
            "members": members,
            "created_at": now(),
            "protocol_version": (
                "independent-session-split-v1"
                if independent
                else "labelled-recording-split-v1"
            ),
        }
        dataset = {**body, "sha256": checksum(body)}
        self._validated_members(dataset)
        self.registry.put("datasets", dataset)
        return dataset

    def _run_record(self, dataset, condition, budget, name, kind, model=None):
        timestamp = now()
        subset = (
            stable_id(dataset["id"] + ":budget:" + str(budget))
            if condition != "source_only"
            else None
        )
        return {
            "id": str(uuid.uuid4()),
            "name": name,
            "kind": kind,
            "family": "lda",
            "condition": condition,
            "execution_location": "desktop",
            "dataset_id": dataset["id"],
            "manifest_id": dataset["id"],
            "manifest_sha256": dataset["sha256"],
            "target_participant_id": dataset["target_participant_id"],
            "target_participant_key": dataset["participant_key"],
            "calibration_subset_id": subset,
            "parent_model_id": model["id"] if kind == "personalise" else None,
            "evaluated_model_id": model["id"] if kind == "evaluate" else None,
            "feature_contract": dataset["feature_contract"],
            "parameters": {"budget": budget, "shrinkage": 0.1, "trim_seconds": 0.5},
            "budget": budget,
            "seed": 7,
            "software_version": SOFTWARE_VERSION,
            "status": "running",
            "created_at": timestamp,
            "started_at": timestamp,
            "completed_at": None,
            "error": None,
            "model_id": None,
            "result_id": None,
            "source_kind": dataset["source_kind"],
        }

    def run(
        self,
        dataset_id,
        condition="target_only",
        budget=1,
        name=None,
        family="lda",
        source_model_id=None,
    ):
        from .methods import fit_method, adapt_method, predict_method

        if family not in {"lda", "svm", "mlp"}:
            raise ValueError("Choose LDA, SVM or MLP")
        if condition not in {"source_only", "personalised", "target_only"}:
            raise ValueError("Choose source-only, personalised or target-only")
        if type(budget) is not int or budget not in {1, 2, 3}:
            raise ValueError(
                "Choose a calibration budget of 1, 2 or 3 repetitions per gesture"
            )
        if name is not None and (
            not isinstance(name, str) or not 1 <= len(name.strip()) <= 160
        ):
            raise ValueError("Experiment name must be 1–160 characters")
        dataset = self.registry.get("datasets", dataset_id)
        self._validated_members(dataset)
        config = dataset["feature_contract"]
        source_model = (
            self.registry.get("models", source_model_id)
            if source_model_id
            else self.registry.find(
                "models", dataset_id=dataset_id, condition="source_only", family=family
            )
        )
        if condition in {"source_only", "personalised"} and source_model is None:
            raise ValueError(
                "Select a compatible source model package or prepare the demo"
            )
        if condition in {"source_only", "personalised"}:
            if not self.source_eligible(source_model):
                raise ValueError(
                    "Select a source-only package with known source-training provenance and adaptation material"
                )
            if (
                source_model["family"] != family
                or source_model["feature_contract"] != config
                or source_model["classes"] != CLASSES
            ):
                raise ValueError(
                    "Source model signal, feature and class contracts must match the dataset"
                )
            if condition == "personalised" and not self.source_eligible(source_model):
                raise ValueError(
                    "The model does not contain validated adaptation material; import a source package"
                )
            if source_model.get("dataset_id"):
                source_dataset = self.registry.get(
                    "datasets", source_model["dataset_id"]
                )
                source_members = [
                    member
                    for member in source_dataset["members"]
                    if member["role"] == "source_train"
                ]
                if any(
                    member["participant_key"] == dataset["participant_key"]
                    for member in source_members
                ):
                    raise ValueError(
                        "Source participants cannot include the target participant"
                    )
                if {member["sha256"] for member in source_members} & {
                    member["sha256"]
                    for member in dataset["members"]
                    if member["role"] != "source_train"
                }:
                    raise ValueError(
                        "Source data overlap target calibration or test recordings"
                    )
        selected = sorted(
            [
                member
                for member in dataset["members"]
                if member["role"] == "calibration" and member["repetition"] <= budget
            ],
            key=lambda member: (member["gesture"], member["repetition"]),
        )
        tests = [member for member in dataset["members"] if member["role"] == "test"]
        if condition != "source_only" and any(
            sum(member["gesture"] == code for member in selected) != budget
            for code in CLASSES
        ):
            raise ValueError(
                "The dataset does not contain the requested calibration budget for every gesture"
            )
        effective_budget = 0 if condition == "source_only" else budget
        title = (
            name.strip()
            if name
            else f"{family.upper()} · {condition.replace('_', ' ')} · {effective_budget} repetitions"
        )
        fitting = self._run_record(
            dataset,
            condition,
            effective_budget,
            title,
            (
                "evaluate"
                if condition == "source_only"
                else "personalise" if condition == "personalised" else "target_train"
            ),
            source_model,
        )
        fitting["family"] = family
        if family != "lda":
            fitting["parameters"].pop("shrinkage", None)
        fitting["parameters"].update(
            numpy_version=np.__version__,
            calibration_recording_ids=(
                [member["recording_id"] for member in selected]
                if effective_budget
                else []
            ),
            target_weight=(
                (budget / (budget + 3)) if condition == "personalised" else None
            ),
        )
        self.registry.put("runs", fitting)
        started = time.perf_counter()
        owns_trace = not tracemalloc.is_tracing()
        if owns_trace:
            tracemalloc.start()
        try:
            if condition == "source_only":
                model = source_model
            else:
                train_x, train_y = self._matrix(selected, config)
                target_weight = budget / (budget + 3)
                artifact = (
                    adapt_method(
                        source_model["artifact"],
                        train_x,
                        train_y,
                        budget=budget,
                        seed=7,
                    )
                    if condition == "personalised"
                    else fit_method(family, train_x, train_y, config, seed=7)
                )
                fitting["parameters"]["optimizer"] = dict(artifact.get("training", {}))
                artifact["training"] = {
                    **artifact.get("training", {}),
                    "kind": "research-calibration-v1",
                    "condition": condition,
                    "manifest_id": dataset_id,
                    "manifest_sha256": dataset["sha256"],
                    "seed": 7,
                    "fit_recording_ids": [
                        member["recording_id"] for member in selected
                    ],
                    "parent_model_id": (
                        source_model["id"] if condition == "personalised" else None
                    ),
                    "target_weight": (
                        target_weight if condition == "personalised" else 1.0
                    ),
                    "software_version": SOFTWARE_VERSION,
                }
                model = {
                    "id": str(uuid.uuid4()),
                    "name": title,
                    "run_id": fitting["id"],
                    "family": family,
                    "condition": condition,
                    "parent_model_id": fitting["parent_model_id"],
                    "calibration_subset_id": fitting["calibration_subset_id"],
                    "dataset_id": dataset_id,
                    "feature_contract": config,
                    "classes": CLASSES,
                    "adaptation_method": (
                        {
                            "lda": "lda_statistics",
                            "svm": "svm_weighted",
                            "mlp": "mlp_replay",
                        }[family]
                        if condition == "personalised"
                        else "none"
                    ),
                    "source_kind": dataset["source_kind"],
                    "created_at": now(),
                    "artifact": artifact,
                    "sha256": checksum(artifact),
                }
                self._save_model(model)
                fitting.update(
                    status="succeeded", completed_at=now(), model_id=model["id"]
                )
                self.registry.put("runs", fitting, replace=True)
            evaluation = (
                fitting
                if condition == "source_only"
                else self._run_record(
                    dataset,
                    condition,
                    effective_budget,
                    title + " · evaluation",
                    "evaluate",
                    model,
                )
            )
            evaluation["family"] = family
            evaluation["parameters"].update(
                numpy_version=np.__version__,
                calibration_recording_ids=(
                    [member["recording_id"] for member in selected]
                    if effective_budget
                    else []
                ),
                test_recording_ids=[member["recording_id"] for member in tests],
            )
            self.registry.put(
                "runs", evaluation, replace=evaluation["id"] == fitting["id"]
            )
            test_x, test_y = self._matrix(tests, config)
            metrics = classification_metrics(
                test_y, predict_method(model["artifact"], test_x), CLASSES
            )
            result = {
                "id": str(uuid.uuid4()),
                "run_id": evaluation["id"],
                "model_id": model["id"],
                "dataset_id": dataset_id,
                "manifest_sha256": dataset["sha256"],
                "target_participant_key": dataset["participant_key"],
                "target_participant_id": dataset["target_participant_id"],
                "budget": effective_budget,
                "source_kind": dataset["source_kind"],
                "family": family,
                "condition": condition,
                "calibration_recording_ids": (
                    [member["recording_id"] for member in selected]
                    if effective_budget
                    else []
                ),
                "test_recording_ids": [member["recording_id"] for member in tests],
                "metrics": metrics,
                "created_at": now(),
                "scope": (
                    "Synthetic engineering demo"
                    if dataset["source_kind"] == "synthetic"
                    else (
                        "Independent held-out electrode-placement session"
                        if dataset.get("validation_scope") == "independent_session"
                        else "Held-out labelled recordings; not independent-session validation"
                    )
                ),
                "execution_measurements": {
                    "elapsed_seconds": time.perf_counter() - started,
                    "peak_python_allocated_bytes": tracemalloc.get_traced_memory()[1],
                    "memory_boundary": "Python allocations during fitting and evaluation; excludes native allocations and process RSS",
                },
            }
            self.registry.put("results", result)
            evaluation.update(
                status="succeeded",
                completed_at=now(),
                model_id=model["id"],
                result_id=result["id"],
            )
            self.registry.put("runs", evaluation, replace=True)
            if fitting["id"] != evaluation["id"]:
                fitting["result_id"] = result["id"]
                self.registry.put("runs", fitting, replace=True)
            return {"run": fitting, "model": model, "result": result}
        except Exception as error:
            unfinished = evaluation if "evaluation" in locals() else fitting
            if unfinished["status"] == "running":
                unfinished.update(
                    status="failed", completed_at=now(), error=str(error)[:300]
                )
                self.registry.put("runs", unfinished, replace=True)
            raise
        finally:
            if owns_trace:
                tracemalloc.stop()

    def recording_detail(self, recording_id, max_points=1000):
        if type(max_points) is not int or not 100 <= max_points <= 5000:
            raise ValueError("Choose 100–5000 display points")
        row = self.store.get(recording_id)
        step = max(1, math.ceil(row["sample_count"] / max_points))
        samples, position = [], 0
        for chunk in self.store.chunks(recording_id):
            for sample in chunk:
                if position % step == 0:
                    samples.append(sample)
                position += 1
        session = None
        try:
            annotation = self.registry.get("annotations", recording_id)
            segments = annotation["segments"]
            if annotation.get("session_id"):
                row["session_id"] = annotation["session_id"]
                try:
                    session = self.registry.get("sessions", annotation["session_id"])
                except ValueError:
                    pass
        except ValueError:
            segments = (
                [
                    {
                        "gesture": row["gesture"],
                        "start_sample": 0,
                        "end_sample": row["sample_count"],
                        "repetition": 1,
                        "role": row["purpose"],
                    }
                ]
                if row["gesture"]
                else []
            )
        return {
            "recording": row,
            "session": session,
            "signal": {
                **row["metadata"],
                "samples": samples,
                "sample_count": row["sample_count"],
            },
            "segments": segments,
            "downsample_step": step,
            "display_note": "Decimated preview only; experiment features use original samples",
        }

    def export_bundle(self, identifier):
        result, terminal = None, None
        try:
            result = self.registry.get("results", identifier)
        except ValueError:
            run = self.registry.get("runs", identifier)
            if not run.get("result_id"):
                if run["status"] not in {"failed", "interrupted"} and not (
                    run["status"] == "succeeded"
                    and run["kind"] in {"source_train", "import_model"}
                ):
                    raise ValueError(
                        "Only completed evaluations or failed/interrupted runs can be published"
                    )
                terminal = run
            else:
                result = self.registry.get("results", run["result_id"])
        dataset = self.registry.get("datasets", (result or terminal)["dataset_id"])
        if terminal is None and any(
            member["role"] in {"calibration", "test"} for member in dataset["members"]
        ):
            self._validated_members(dataset)
        elif (
            checksum({key: value for key, value in dataset.items() if key != "sha256"})
            != dataset["sha256"]
        ):
            raise ValueError("Dataset snapshot integrity check failed")
        models, runs, datasets = {}, {}, {dataset["id"]: dataset}
        visiting = set()

        def include_model(model_id):
            if model_id in visiting:
                raise ValueError("Model lineage contains a cycle")
            if model_id in models:
                return
            visiting.add(model_id)
            model = self.registry.get("models", model_id)
            if checksum(model["artifact"]) != model["sha256"]:
                raise ValueError("Model package integrity check failed")
            if model.get("parent_model_id"):
                include_model(model["parent_model_id"])
            models[model_id] = model
            runs[model["run_id"]] = self.registry.get("runs", model["run_id"])
            origin = self.registry.get("datasets", model["dataset_id"])
            if (
                checksum(
                    {key: value for key, value in origin.items() if key != "sha256"}
                )
                != origin["sha256"]
            ):
                raise ValueError("Model provenance dataset checksum mismatch")
            datasets[origin["id"]] = origin
            visiting.remove(model_id)

        if terminal:
            if terminal.get("model_id"):
                include_model(terminal["model_id"])
            for key in ("parent_model_id", "evaluated_model_id"):
                if terminal.get(key):
                    include_model(terminal[key])
            runs[terminal["id"]] = terminal
        else:
            include_model(result["model_id"])
            runs[result["run_id"]] = self.registry.get("runs", result["run_id"])
        return {
            "format": "myocontrol-research-v1",
            "publication_id": (result or terminal)["id"],
            "datasets": list(datasets.values()),
            "runs": list(runs.values()),
            "models": list(models.values()),
            "results": [result] if result else [],
        }

    def session_detail(self, session_id, max_points_per_recording=250):
        if (
            type(max_points_per_recording) is not int
            or not 100 <= max_points_per_recording <= 1000
        ):
            raise ValueError("Choose 100–1000 display points per recording")
        session = self.registry.get("sessions", session_id)
        identifiers = session["recording_ids"]
        if len(identifiers) > 100:
            raise ValueError("Session is too large for the bounded local preview")
        return {
            "session": session,
            "recordings": [
                self.recording_detail(identifier, max_points_per_recording)
                for identifier in identifiers
            ],
            "display_note": "Each recording uses its own sample clock; gaps between recordings are not fabricated as continuous signal",
        }
