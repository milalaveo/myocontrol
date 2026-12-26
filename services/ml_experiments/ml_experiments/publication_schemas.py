"""Bounded JSON publication contracts. No executable serialization is accepted."""

from datetime import datetime
import hashlib
import json
import math
import re
from typing import Any, Literal
from uuid import UUID

from pydantic import BaseModel, ConfigDict, Field, model_validator


def canonical(value: Any) -> bytes:
    return json.dumps(
        value, sort_keys=True, separators=(",", ":"), allow_nan=False
    ).encode()


def checksum(value: Any) -> str:
    return hashlib.sha256(canonical(value)).hexdigest()


def checked_json(value: Any, depth: int = 0) -> None:
    if depth > 30:
        raise ValueError("Research JSON exceeds the nesting limit")
    if isinstance(value, dict):
        if len(value) > 5000:
            raise ValueError("Research JSON object exceeds the field limit")
        for key, item in value.items():
            if not isinstance(key, str) or len(key) > 200:
                raise ValueError("Invalid JSON field name")
            checked_json(item, depth + 1)
    elif isinstance(value, list):
        if len(value) > 10000:
            raise ValueError("Research JSON array exceeds the item limit")
        for item in value:
            checked_json(item, depth + 1)
    elif isinstance(value, float) and not math.isfinite(value):
        raise ValueError("Research JSON must contain finite numbers")
    elif type(value) is int and not -(2**63) <= value <= 2**63 - 1:
        raise ValueError("Research JSON integer exceeds the signed 64-bit limit")
    elif isinstance(value, str) and len(value) > 10000:
        raise ValueError("Research JSON string exceeds the length limit")


class Document(BaseModel):
    model_config = ConfigDict(extra="allow", allow_inf_nan=False)
    id: UUID


class DatasetDocument(Document):
    name: str = Field(min_length=1, max_length=160)
    source_kind: Literal["synthetic", "dataset", "device", "imported"]
    classes: list[str] = Field(min_length=2, max_length=50)
    members: list[dict[str, Any]] = Field(max_length=2000)
    sha256: str = Field(pattern="^[0-9a-f]{64}$")


class RunDocument(Document):
    name: str = Field(min_length=1, max_length=160)
    kind: Literal[
        "source_train", "personalise", "target_train", "evaluate", "import_model"
    ]
    family: Literal["lda", "svm", "mlp"]
    condition: Literal["source_only", "personalised", "target_only"]
    execution_location: Literal["desktop", "local_workstation"]
    dataset_id: UUID
    manifest_id: UUID
    manifest_sha256: str = Field(pattern="^[0-9a-f]{64}$")
    target_participant_id: UUID | None = None
    calibration_subset_id: UUID | None = None
    parent_model_id: UUID | None = None
    evaluated_model_id: UUID | None = None
    parameters: dict[str, Any]
    seed: int = Field(ge=-(2**63), le=2**63 - 1)
    software_version: str = Field(min_length=1, max_length=160)
    status: Literal["succeeded", "failed", "interrupted"]
    created_at: datetime
    started_at: datetime
    completed_at: datetime
    error: str | None = Field(default=None, max_length=1000)

    @model_validator(mode="after")
    def valid_lifecycle(self):
        budget = self.parameters.get("budget")
        if budget is not None and (type(budget) is not int or not 0 <= budget <= 10000):
            raise ValueError("Calibration budget must be a bounded integer")
        times = (self.created_at, self.started_at, self.completed_at)
        if any(value.tzinfo is None for value in times):
            raise ValueError("Run timestamps require an explicit timezone")
        if not self.created_at <= self.started_at <= self.completed_at:
            raise ValueError("Run timestamps are not chronological")
        if (self.status == "succeeded") != (self.error is None):
            raise ValueError(
                "Terminal failure requires an error; success must not have one"
            )
        return self


class ModelDocument(Document):
    name: str = Field(min_length=1, max_length=160)
    run_id: UUID
    family: Literal["lda", "svm", "mlp"]
    condition: Literal["source_only", "personalised", "target_only"]
    dataset_id: UUID
    feature_contract: dict[str, Any]
    sha256: str = Field(pattern="^[0-9a-f]{64}$")
    artifact: dict[str, Any]
    adaptation_method: Literal[
        "none", "lda_statistics", "svm_weighted", "mlp_replay"
    ] = "none"

    @model_validator(mode="after")
    def valid_artifact(self):
        if checksum(self.artifact) != self.sha256:
            raise ValueError("Model artifact checksum does not match")
        classes = self.artifact.get("classes", [])
        coefficients = self.artifact.get("coefficients", [])
        intercepts = self.artifact.get("intercepts", [])
        config = self.artifact.get("feature_config", {})
        if (
            self.artifact.get("family") != self.family
            or not isinstance(classes, list)
            or not 2 <= len(classes) <= 50
        ):
            raise ValueError("Only bounded JSON classifier packages can be published")
        if any(
            not isinstance(code, str)
            or re.fullmatch(r"[A-Za-z0-9_-]{1,100}", code) is None
            for code in classes
        ):
            raise ValueError("Invalid model class code")
        if len(set(classes)) != len(classes) or "rest" not in classes:
            raise ValueError("Model requires unique class codes including rest")
        if (
            not isinstance(config, dict)
            or config.get("channels") != 4
            or config.get("channel_map") != [0, 1, 2, 3]
            or config.get("sample_rate_hz") != 1000
            or self.feature_contract != config
        ):
            raise ValueError("Model feature contract does not match artifact")
        if self.adaptation_method not in (
            "none",
            {"lda": "lda_statistics", "svm": "svm_weighted", "mlp": "mlp_replay"}[
                self.family
            ],
        ):
            raise ValueError("Adaptation method differs from model family")
        pool_key = "source_pool" if self.family == "svm" else "replay_pool"
        if self.family in ("svm", "mlp") and (
            pool_key in self.artifact or self.adaptation_method != "none"
        ):
            validate_feature_pool(self.artifact.get(pool_key), config, classes)
        if self.family == "mlp":
            validate_mlp(self.artifact, config["channels"] * 5, len(classes))
            return self
        if self.family == "svm" and (
            self.artifact.get("kernel") != "linear"
            or self.artifact.get("decision_function") != "ovr"
        ):
            raise ValueError("Only explicit linear OVR SVM packages are supported")
        if (
            not isinstance(coefficients, list)
            or not isinstance(intercepts, list)
            or len(coefficients)
            not in (
                {1, 2} if self.family == "lda" and len(classes) == 2 else {len(classes)}
            )
            or len(intercepts) != len(coefficients)
        ):
            raise ValueError("Model coefficient and class counts differ")
        if not isinstance(config, dict):
            raise ValueError("A model requires a JSON feature contract")
        channels = config.get("channels")
        if channels not in (2, 4) or self.feature_contract != config:
            raise ValueError("Model feature contract does not match artifact")
        for row in coefficients:
            if not isinstance(row, list) or len(row) != channels * 5:
                raise ValueError("Invalid LDA coefficient shape")
            if any(
                type(value) not in (int, float) or not math.isfinite(value)
                for value in row
            ):
                raise ValueError("LDA coefficients must be finite numbers")
        if any(
            type(value) not in (int, float) or not math.isfinite(value)
            for value in intercepts
        ):
            raise ValueError("LDA intercepts must be finite numbers")
        statistics = self.artifact.get("source_statistics")
        if self.adaptation_method == "lda_statistics" and not statistics:
            raise ValueError("LDA adaptation requires source statistics")
        if statistics is not None:
            width = channels * 5
            if not isinstance(statistics, dict) or statistics.get("classes") != classes:
                raise ValueError("Source statistic classes differ from model")
            counts, means, covariances = (
                statistics.get(key, []) for key in ("counts", "means", "covariances")
            )
            if any(
                not isinstance(value, list) or len(value) != len(classes)
                for value in (counts, means, covariances)
            ):
                raise ValueError("Source statistic class dimensions differ")
            if any(
                type(count) is not int or not 2 <= count <= 1000000000
                for count in counts
            ):
                raise ValueError("Source statistics require bounded sample counts")
            if any(not isinstance(mean, list) or len(mean) != width for mean in means):
                raise ValueError("Source mean dimensions differ from feature contract")
            if any(
                not isinstance(matrix, list)
                or len(matrix) != width
                or any(not isinstance(row, list) or len(row) != width for row in matrix)
                for matrix in covariances
            ):
                raise ValueError(
                    "Source covariance dimensions differ from feature contract"
                )
            if any(
                type(value) not in (int, float) or not math.isfinite(value)
                for mean in means
                for value in mean
            ):
                raise ValueError("Source means require finite numbers")
            if any(
                type(value) not in (int, float) or not math.isfinite(value)
                for matrix in covariances
                for row in matrix
                for value in row
            ):
                raise ValueError("Source covariances require finite numbers")
        return self


class ResultDocument(Document):
    run_id: UUID
    model_id: UUID
    dataset_id: UUID
    metrics: dict[str, Any]

    @model_validator(mode="after")
    def consistent_metrics(self):
        metrics = self.metrics
        classes, counts = metrics.get("class_order", []), metrics.get(
            "confusion_matrix", []
        )
        if (
            not isinstance(classes, list)
            or any(not isinstance(code, str) for code in classes)
            or not isinstance(counts, list)
        ):
            raise ValueError("Invalid confusion matrix class mapping")
        n = len(classes)
        if not 2 <= n <= 50 or len(set(classes)) != n or len(counts) != n:
            raise ValueError("Invalid confusion matrix class mapping")
        if any(
            not isinstance(row, list)
            or len(row) != n
            or any(type(x) is not int or not 0 <= x <= 1000000000 for x in row)
            for row in counts
        ):
            raise ValueError("Confusion matrix must contain nonnegative integer counts")
        total = sum(map(sum, counts))
        if total <= 0:
            raise ValueError("Evaluation requires test windows")
        support = [sum(row) for row in counts]
        predicted = [sum(row[i] for row in counts) for i in range(n)]
        accuracy = sum(counts[i][i] for i in range(n)) / total
        f1 = (
            sum(
                (
                    2 * counts[i][i] / (support[i] + predicted[i])
                    if support[i] + predicted[i]
                    else 0
                )
                for i in range(n)
            )
            / n
        )
        for key, calculated in (("accuracy", accuracy), ("macro_f1", f1)):
            actual = metrics.get(key)
            if (
                type(actual) not in (int, float)
                or not math.isfinite(actual)
                or abs(actual - calculated) > 1e-9
            ):
                raise ValueError(f"{key} disagrees with supplied confusion counts")
        if "balanced_accuracy" in metrics:
            expected = sum(
                counts[i][i] / support[i] for i in range(n) if support[i]
            ) / sum(bool(value) for value in support)
            value = metrics["balanced_accuracy"]
            if type(value) not in (int, float) or abs(value - expected) > 1e-9:
                raise ValueError(
                    "Balanced accuracy disagrees with supplied confusion counts"
                )
        if "test_windows" in metrics and (
            type(metrics["test_windows"]) is not int or metrics["test_windows"] != total
        ):
            raise ValueError(
                "Test window count disagrees with supplied confusion counts"
            )
        if "per_class" in metrics:
            rows = metrics["per_class"]
            if not isinstance(rows, list) or len(rows) != n:
                raise ValueError("Per-class metrics require the fixed class order")
            for i, row in enumerate(rows):
                if not isinstance(row, dict) or row.get("class_code") != classes[i]:
                    raise ValueError("Per-class metrics require the fixed class order")
                if type(row.get("support")) is not int or row["support"] != support[i]:
                    raise ValueError(
                        "Per-class support disagrees with confusion counts"
                    )
                expected = {
                    "precision": counts[i][i] / predicted[i] if predicted[i] else 0,
                    "recall": counts[i][i] / support[i] if support[i] else 0,
                    "f1": (
                        2 * counts[i][i] / (support[i] + predicted[i])
                        if support[i] + predicted[i]
                        else 0
                    ),
                }
                if any(
                    type(row.get(key)) not in (int, float)
                    or abs(row[key] - value) > 1e-9
                    for key, value in expected.items()
                ):
                    raise ValueError("Per-class metrics disagree with confusion counts")
        rest = classes.index("rest") if "rest" in classes else None
        rest_total = support[rest] if rest is not None else 0
        value = metrics.get("rest_false_activation_rate")
        if rest_total:
            expected = 1 - counts[rest][rest] / rest_total
            if (
                type(value) not in (int, float)
                or not math.isfinite(value)
                or abs(value - expected) > 1e-9
            ):
                raise ValueError(
                    "Rest false activation disagrees with supplied confusion counts"
                )
            if metrics.get("rest_missing_reason") is not None:
                raise ValueError(
                    "A measured rest metric must not have a missing reason"
                )
        elif value is not None or not metrics.get("rest_missing_reason"):
            raise ValueError("Missing rest windows require null and an explanation")
        return self


class ResearchPublication(BaseModel):
    model_config = ConfigDict(extra="forbid", allow_inf_nan=False)
    format: Literal["myocontrol-research-v1"]
    publication_id: UUID
    datasets: list[DatasetDocument] = Field(min_length=1, max_length=10)
    runs: list[RunDocument] = Field(min_length=1, max_length=50)
    models: list[ModelDocument] = Field(max_length=25)
    results: list[ResultDocument] = Field(max_length=25)

    @model_validator(mode="before")
    @classmethod
    def finite_input(cls, value):
        checked_json(value)
        return value

    @model_validator(mode="after")
    def valid_bundle(self):
        checked_json(self.model_dump(mode="json"))
        for collection in (self.datasets, self.runs, self.models, self.results):
            if len({item.id for item in collection}) != len(collection):
                raise ValueError("Duplicate object identity in research publication")
        if len({item.run_id for item in self.models}) != len(self.models) or len(
            {item.run_id for item in self.results}
        ) != len(self.results):
            raise ValueError("Each run can publish only one model or one evaluation")
        datasets = {item.id: item for item in self.datasets}
        runs = {item.id: item for item in self.runs}
        for dataset in self.datasets:
            document = dataset.model_dump(mode="json", exclude={"sha256"})
            if checksum(document) != dataset.sha256:
                raise ValueError("Dataset snapshot checksum does not match")
            validate_members(dataset.members)
            if not dataset.members and any(
                run.dataset_id == dataset.id
                and (
                    run.kind != "import_model"
                    or run.parameters.get("training_provenance") != "unknown"
                )
                for run in self.runs
            ):
                raise ValueError(
                    "Empty membership is permitted only for explicitly unknown imported training provenance"
                )
            if (
                len(set(dataset.classes)) != len(dataset.classes)
                or "rest" not in dataset.classes
            ):
                raise ValueError(
                    "Dataset requires a fixed unique class vocabulary including rest"
                )
            if any(
                member.get("gesture") not in dataset.classes
                for member in dataset.members
            ):
                raise ValueError(
                    "Dataset member gesture is outside the declared vocabulary"
                )
        for run in self.runs:
            dataset = datasets.get(run.dataset_id)
            if (
                dataset is None
                or run.manifest_id != dataset.id
                or run.manifest_sha256 != dataset.sha256
            ):
                raise ValueError("Run requires the exact frozen dataset snapshot")
        for model in self.models:
            run = runs.get(model.run_id)
            if (
                run is None
                or run.kind == "evaluate"
                or run.status != "succeeded"
                or model.family != run.family
                or model.condition != run.condition
                or model.dataset_id != run.dataset_id
            ):
                raise ValueError("Model does not match its successful fitting run")
            if model.feature_contract != datasets[model.dataset_id].model_extra.get(
                "feature_contract"
            ):
                raise ValueError("Model and dataset feature contracts differ")
            if run.kind == "import_model":
                if (
                    run.parameters.get("training_provenance") != "unknown"
                    or run.condition != "source_only"
                    or datasets[model.dataset_id].members
                ):
                    raise ValueError(
                        "Imported models require an empty provenance snapshot and explicitly unknown training"
                    )
            else:
                if (
                    model.family in ("svm", "mlp")
                    and ("source_pool" if model.family == "svm" else "replay_pool")
                    not in model.artifact
                ):
                    raise ValueError(
                        "Fitted SVM/MLP model requires its immutable source adaptation pool"
                    )
                validate_fitting_members(model, run, datasets[model.dataset_id])
        for result in self.results:
            run = runs.get(result.run_id)
            if (
                run is None
                or run.kind != "evaluate"
                or run.status != "succeeded"
                or run.evaluated_model_id != result.model_id
                or run.dataset_id != result.dataset_id
            ):
                raise ValueError("Result does not match its successful evaluation run")
            if result.metrics["class_order"] != datasets[result.dataset_id].classes:
                raise ValueError("Evaluation and dataset class orders differ")
            declared = result.model_extra.get("test_recording_ids")
            expected = {
                member["recording_id"]
                for member in datasets[result.dataset_id].members
                if member["role"] == "test"
            }
            if declared is not None and (
                not isinstance(declared, list)
                or any(not isinstance(identifier, str) for identifier in declared)
                or len(set(declared)) != len(declared)
                or set(declared) != expected
            ):
                raise ValueError(
                    "Evaluation must use the frozen dataset test membership"
                )
        return self


def validate_members(members: list[dict[str, Any]]) -> None:
    roles: dict[str, set[str]] = {
        "source_train": set(),
        "calibration": set(),
        "test": set(),
    }
    intervals: dict[tuple[str, str], list[tuple[int, int]]] = {}
    hashes: set[str] = set()
    for member in members:
        role = member.get("role")
        participant = member.get("participant_key")
        recording = member.get("recording_id")
        start, end = member.get("source_start_sample"), member.get("source_end_sample")
        if (
            not isinstance(role, str)
            or role not in roles
            or not isinstance(participant, str)
            or not participant
            or not isinstance(recording, str)
        ):
            raise ValueError(
                "Dataset members require participant, recording and valid role"
            )
        if type(start) is not int or type(end) is not int or start < 0 or end <= start:
            raise ValueError("Dataset member has invalid source coordinates")
        if (
            not isinstance(member.get("sha256"), str)
            or re.fullmatch(r"[0-9a-f]{64}", member["sha256"]) is None
        ):
            raise ValueError("Dataset member requires a signal checksum")
        if member["sha256"] in hashes:
            raise ValueError("Dataset repeats the same signal under multiple members")
        hashes.add(member["sha256"])
        roles[role].add(participant)
        identities = [("recording_id", recording)]
        for key in ("original_signal_key", "source_signal_key", "original_sha256"):
            identity = member.get(key)
            if identity is not None:
                if not isinstance(identity, str) or not 1 <= len(identity) <= 200:
                    raise ValueError("Invalid original signal identity")
                identities.append((key, identity))
        for identity in identities:
            for old_start, old_end in intervals.setdefault(identity, []):
                if max(start, old_start) < min(end, old_end):
                    raise ValueError("Dataset source intervals overlap")
            intervals[identity].append((start, end))
    if roles["source_train"] & (roles["calibration"] | roles["test"]):
        raise ValueError(
            "Source participants must be disjoint from target participants"
        )


def validate_fitting_members(
    model: ModelDocument, run: RunDocument, dataset: DatasetDocument
) -> None:
    if model.artifact["classes"] != dataset.classes:
        raise ValueError("Model and dataset class orders differ")
    training = model.artifact.get("training")
    key = "source_recording_ids" if run.kind == "source_train" else "fit_recording_ids"
    if not isinstance(training, dict) or not isinstance(training.get(key), list):
        raise ValueError("Model requires explicit fitted recording membership")
    selected = training[key]
    if (
        not selected
        or any(not isinstance(identifier, str) for identifier in selected)
        or len(set(selected)) != len(selected)
    ):
        raise ValueError("Fitted recording membership must be nonempty and unique")
    role = "source_train" if run.kind == "source_train" else "calibration"
    allowed = {
        member["recording_id"]: member
        for member in dataset.members
        if member["role"] == role
    }
    if not set(selected).issubset(allowed):
        raise ValueError(
            "Fitted membership contains test or incompatible source recordings"
        )
    if role == "calibration":
        budget = run.parameters.get("budget")
        if type(budget) is not int or budget <= 0:
            raise ValueError("Target fitting requires a positive calibration budget")
        if any(
            sum(allowed[identifier]["gesture"] == code for identifier in selected)
            != budget
            for code in dataset.classes
        ):
            raise ValueError(
                "Fitted calibration membership differs from the declared per-gesture budget"
            )


class ResearchPublicationReceipt(BaseModel):
    publication_id: UUID
    payload_sha256: str
    received_at: datetime
    run_ids: list[UUID]
    model_ids: list[UUID]
    result_ids: list[UUID]
    maps: dict[str, dict[str, str]]


class PublishedModelArtifact(BaseModel):
    model_config = ConfigDict(extra="allow")
    family: Literal["lda", "svm", "mlp"]
    classes: list[str]
    coefficients: list[list[float]] | None = None
    intercepts: list[float] | None = None
    feature_config: dict[str, Any]


class PublishedDataset(BaseModel):
    id: UUID
    local_id: UUID
    sha256: str
    snapshot: dict[str, Any]


class PublishedResearchReport(BaseModel):
    format: Literal["myocontrol-model-report-v1"]
    model: dict[str, Any]
    run: dict[str, Any]
    dataset: dict[str, Any]
    results: list[dict[str, Any]]
    links: dict[str, Any]


class ModelSourcePackage(BaseModel):
    format: Literal["myocontrol-source-package-v1"]
    model: ModelDocument
    run: RunDocument
    dataset: DatasetDocument


def numeric_vector(value, width):
    return (
        isinstance(value, list)
        and len(value) == width
        and all(type(x) in (int, float) and math.isfinite(x) for x in value)
    )


def validate_feature_pool(pool, config, classes):
    if (
        not isinstance(pool, dict)
        or pool.get("format") != "myocontrol-feature-pool-v1"
        or pool.get("feature_version") != config.get("version")
        or pool.get("classes") != classes
    ):
        raise ValueError("Model adaptation pool contract differs from features/classes")
    if checksum({k: v for k, v in pool.items() if k != "sha256"}) != pool.get("sha256"):
        raise ValueError("Adaptation pool checksum differs")
    features, labels, indices = (
        pool.get(k) for k in ("features", "labels", "training_indices")
    )
    if (
        not isinstance(features, list)
        or not 2 <= len(features) <= 3000
        or not isinstance(labels, list)
        or not isinstance(indices, list)
        or len(labels) != len(features)
        or len(indices) != len(features)
    ):
        raise ValueError("Adaptation pool exceeds its sample bounds")
    if any(not numeric_vector(row, config["channels"] * 5) for row in features) or any(
        not isinstance(label, str) or label not in classes for label in labels
    ):
        raise ValueError("Adaptation pool has incompatible features or classes")
    if any(type(i) is not int or not 0 <= i <= 1000000000 for i in indices) or len(
        set(indices)
    ) != len(indices):
        raise ValueError("Adaptation pool requires unique bounded source indices")
    if any(labels.count(code) < 2 for code in classes):
        raise ValueError("Adaptation pool requires at least two examples of each class")


def validate_mlp(artifact, width, class_count):
    transform = artifact.get("feature_transform")
    layers = artifact.get("layers")
    if (
        artifact.get("activation") != "tanh"
        or not isinstance(transform, dict)
        or not numeric_vector(transform.get("mean"), width)
        or not numeric_vector(transform.get("scale"), width)
        or any(x <= 0 for x in transform["scale"])
    ):
        raise ValueError("MLP requires a finite positive train-only feature scaler")
    if (
        not isinstance(layers, list)
        or len(layers) != 2
        or any(not isinstance(layer, dict) for layer in layers)
    ):
        raise ValueError("MLP requires exactly two explicit numeric layers")
    hidden = layers[0].get("bias")
    if (
        not isinstance(hidden, list)
        or not 1 <= len(hidden) <= 64
        or not numeric_vector(hidden, len(hidden))
        or not numeric_vector(layers[1].get("bias"), class_count)
    ):
        raise ValueError("MLP layer dimensions exceed supported bounds")
    for layer, outputs, inputs in (
        (layers[0], width, len(hidden)),
        (layers[1], len(hidden), class_count),
    ):
        weights = layer.get("weights")
        if (
            not isinstance(weights, list)
            or len(weights) != outputs
            or any(not numeric_vector(row, inputs) for row in weights)
        ):
            raise ValueError("MLP weight matrix differs from the declared layer shape")
