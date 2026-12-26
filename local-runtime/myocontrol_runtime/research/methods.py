"""Deterministic NumPy classifiers and bounded, non-executable adaptation packages.

Source fitting is invoked by workstation tooling. Desktop adaptation consumes only
the fixed, checksummed statistics/pools carried by an explicitly selected model.
"""

from contextlib import contextmanager
import copy
import hashlib
import json
import math
import re
import threading
import time
import tracemalloc

import numpy as np

from ..processing.features import NORMALIZED_PREPROCESSING

from .lda import (
    CLASSES,
    combine_statistics,
    model_from_statistics,
    sufficient_statistics,
)

MAX_TRAINING_WINDOWS = 100000
MAX_POOL_WINDOWS = 3000
MAX_HIDDEN_UNITS = 64
_MEASUREMENT_LOCK = threading.Lock()


def feature_dimension(config):
    return (
        4
        if config.get("version") == "relative-log-rms-4ch-v1"
        else config["channels"] * 5
    )


def _checksum(value):
    return hashlib.sha256(
        json.dumps(
            value, sort_keys=True, separators=(",", ":"), allow_nan=False
        ).encode()
    ).hexdigest()


def _array(value, shape=None, name="parameters"):
    try:
        values = np.asarray(value)
        if values.dtype.kind not in {"i", "u", "f"}:
            raise ValueError()
        values = values.astype(np.float64)
    except (ValueError, TypeError, OverflowError):
        raise ValueError(f"Model {name} must contain finite numeric arrays") from None
    if not np.isfinite(values).all() or (shape is not None and values.shape != shape):
        raise ValueError(f"Model {name} has invalid dimensions or nonfinite values")
    return values


def _classes(classes):
    if (
        not isinstance(classes, list)
        or not 2 <= len(classes) <= 50
        or "rest" not in classes
        or any(
            not isinstance(code, str)
            or re.fullmatch(r"[A-Za-z0-9_-]{1,100}", code) is None
            for code in classes
        )
        or len(set(classes)) != len(classes)
    ):
        raise ValueError(
            "Classifier classes must be unique gesture codes including rest"
        )
    return classes


def _training_data(features, labels, classes=None, dimension=None):
    values = _array(features, name="training features")
    if (
        values.ndim != 2
        or not 2 <= len(values) <= MAX_TRAINING_WINDOWS
        or values.shape[1] not in {4, 20}
    ):
        raise ValueError(
            "Training requires 2–100000 finite windows with 10 or 20 features"
        )
    if dimension is not None and values.shape[1] != dimension:
        raise ValueError("Training feature dimensions do not match the model")
    if (
        not isinstance(labels, (list, tuple, np.ndarray))
        or len(labels) != len(values)
        or any(not isinstance(code, str) for code in labels)
    ):
        raise ValueError("Supply one string gesture label per training window")
    if classes is None:
        unique = set(labels)
        classes = (
            list(CLASSES)
            if unique == set(CLASSES)
            else list(CLASSES[:3]) if unique == set(CLASSES[:3]) else sorted(unique)
        )
    _classes(classes)
    if set(labels) != set(classes):
        raise ValueError("Training must contain every class and no unknown labels")
    return values, np.asarray(labels), list(classes)


def _balanced_weights(labels, classes, total=1.0):
    weights = np.zeros(len(labels), dtype=np.float64)
    for code in classes:
        indices = np.flatnonzero(labels == code)
        if not len(indices):
            raise ValueError(f"Missing training class {code}")
        weights[indices] = total / (len(classes) * len(indices))
    return weights


def _scaler(features, weights):
    weights = weights / weights.sum()
    center = weights @ features
    scale = np.sqrt(weights @ (features - center) ** 2)
    scale[scale < 1e-12] = 1.0
    return center, scale


def _bounded_int(parameters, key, default, lower, upper):
    value = parameters.get(key, default)
    if type(value) is not int or not lower <= value <= upper:
        raise ValueError(f"{key} must be an integer between {lower} and {upper}")
    return value


def _bounded_float(parameters, key, default, lower, upper):
    value = parameters.get(key, default)
    if (
        type(value) not in {float, int}
        or not math.isfinite(value)
        or not lower <= value <= upper
    ):
        raise ValueError(f"{key} must be between {lower} and {upper}")
    return float(value)


def _pool(features, labels, classes, feature_version, seed, per_class):
    rng = np.random.default_rng(seed)
    selected = np.concatenate(
        [
            np.sort(
                rng.choice(
                    np.flatnonzero(labels == code),
                    min(per_class, int(np.sum(labels == code))),
                    replace=False,
                )
            )
            for code in classes
        ]
    )
    if len(selected) > MAX_POOL_WINDOWS:
        raise ValueError("Source adaptation pool exceeds its permitted size")
    body = {
        "format": "myocontrol-feature-pool-v1",
        "feature_version": feature_version,
        "classes": list(classes),
        "features": features[selected].tolist(),
        "labels": labels[selected].tolist(),
        "training_indices": selected.tolist(),
    }
    return {**body, "sha256": _checksum(body)}


def validate_pool(pool, classes, dimension, feature_version):
    if not isinstance(pool, dict) or pool.get("format") != "myocontrol-feature-pool-v1":
        raise ValueError("A versioned source adaptation pool is required")
    if pool.get("classes") != classes or pool.get("feature_version") != feature_version:
        raise ValueError(
            "Source adaptation pool uses a different class/feature contract"
        )
    if _checksum(
        {key: value for key, value in pool.items() if key != "sha256"}
    ) != pool.get("sha256"):
        raise ValueError("Source adaptation pool checksum does not match its content")
    features, labels, _ = _training_data(
        pool.get("features"), pool.get("labels"), classes, dimension
    )
    indices = pool.get("training_indices")
    if (
        len(features) > MAX_POOL_WINDOWS
        or not isinstance(indices, list)
        or len(indices) != len(features)
        or any(type(index) is not int or index < 0 for index in indices)
        or len(set(indices)) != len(indices)
    ):
        raise ValueError("Source adaptation pool has invalid source membership")
    return features, labels


def validate_method_artifact(artifact, channels, *, validate_pools=True):
    if not isinstance(artifact, dict) or channels != 4:
        raise ValueError("Unsupported JSON classifier artifact")
    family, dimension = artifact.get("family"), feature_dimension(
        artifact["feature_config"]
    )
    classes = _classes(artifact.get("classes"))
    count = len(classes)
    if family in {"lda", "svm"}:
        if family == "svm" and (
            artifact.get("kernel") != "linear"
            or artifact.get("decision_function") != "ovr"
        ):
            raise ValueError(
                "Only safe linear one-versus-rest SVM artifacts are supported"
            )
        coefficients = _array(artifact.get("coefficients"), name="coefficients")
        if coefficients.ndim != 2 or coefficients.shape[1] != dimension:
            raise ValueError(
                f"Model coefficients must contain {dimension} features per class"
            )
        rows = (
            1
            if family == "lda" and count == 2 and coefficients.shape == (1, dimension)
            else count
        )
        parameters = {
            "family": family,
            "coefficients": _array(
                artifact.get("coefficients"), (rows, dimension), "coefficients"
            ),
            "intercepts": _array(artifact.get("intercepts"), (rows,), "intercepts"),
        }
    elif family == "mlp":
        if (
            artifact.get("activation") != "tanh"
            or not isinstance(artifact.get("layers"), list)
            or len(artifact["layers"]) != 2
        ):
            raise ValueError(
                "MLP requires exactly one tanh hidden layer and a linear output layer"
            )
        first, second = artifact["layers"]
        if not isinstance(first, dict) or not isinstance(second, dict):
            raise ValueError("Invalid MLP layer objects")
        weights_1 = _array(first.get("weights"), name="hidden weights")
        if (
            weights_1.ndim != 2
            or weights_1.shape[0] != dimension
            or not 1 <= weights_1.shape[1] <= MAX_HIDDEN_UNITS
        ):
            raise ValueError("MLP hidden layer exceeds the supported dimensions")
        hidden = weights_1.shape[1]
        transform = artifact.get("feature_transform")
        if not isinstance(transform, dict):
            raise ValueError("MLP requires its training-only feature transform")
        parameters = {
            "family": family,
            "weights_1": weights_1,
            "bias_1": _array(first.get("bias"), (hidden,), "hidden bias"),
            "weights_2": _array(
                second.get("weights"), (hidden, count), "output weights"
            ),
            "bias_2": _array(second.get("bias"), (count,), "output bias"),
            "mean": _array(transform.get("mean"), (dimension,), "feature mean"),
            "scale": _array(transform.get("scale"), (dimension,), "feature scale"),
        }
        if np.any(parameters["scale"] <= 0):
            raise ValueError("MLP feature scales must be positive")
    else:
        raise ValueError("Unsupported classifier family")
    if family == "lda" and "source_statistics" in artifact:
        statistics = artifact["source_statistics"]
        if not isinstance(statistics, dict) or statistics.get("classes") != classes:
            raise ValueError("LDA source statistics must match classifier classes")
        counts = statistics.get("counts")
        if (
            not isinstance(counts, list)
            or len(counts) != count
            or any(
                type(value) is not int or not 1 <= value <= MAX_TRAINING_WINDOWS
                for value in counts
            )
        ):
            raise ValueError(
                "LDA source statistics require positive bounded class counts"
            )
        _array(statistics.get("means"), (count, dimension), "source means")
        covariance = _array(
            statistics.get("covariances"),
            (count, dimension, dimension),
            "source covariances",
        )
        if not np.allclose(
            covariance, np.swapaxes(covariance, -1, -2), rtol=1e-8, atol=1e-10
        ):
            raise ValueError("LDA source covariance must be symmetric")
        tolerance = np.maximum(np.max(np.abs(covariance), axis=(-2, -1)), 1.0) * 1e-8
        if np.any(np.linalg.eigvalsh(covariance)[:, 0] < -tolerance):
            raise ValueError("LDA source covariance must be positive semidefinite")
    pool_key = (
        "source_pool" if family == "svm" else "replay_pool" if family == "mlp" else None
    )
    # Inference-only imported models may omit adaptation material. Adaptation itself requires it.
    if validate_pools and pool_key and pool_key in artifact:
        validate_pool(
            artifact[pool_key],
            classes,
            dimension,
            artifact["feature_config"]["version"],
        )
    return parameters


def decision_scores(artifact, features, *, validated=None):
    config = artifact["feature_config"]
    parameters = (
        validated
        if validated is not None
        else validate_method_artifact(
            artifact, config["channels"], validate_pools=False
        )
    )
    values = _array(features, name="inference features")
    if values.ndim == 1:
        values = values.reshape(1, -1)
    if values.ndim != 2 or values.shape[1] != feature_dimension(config):
        raise ValueError("Inference feature shape does not match the model")
    if parameters["family"] == "mlp":
        hidden = np.tanh(
            ((values - parameters["mean"]) / parameters["scale"])
            @ parameters["weights_1"]
            + parameters["bias_1"]
        )
        scores = hidden @ parameters["weights_2"] + parameters["bias_2"]
    else:
        scores = values @ parameters["coefficients"].T + parameters["intercepts"]
        if parameters["family"] == "lda" and parameters["coefficients"].shape[0] == 1:
            scores = np.column_stack([-scores[:, 0], scores[:, 0]])
    if not np.isfinite(scores).all():
        raise ValueError("Classifier produced nonfinite decision scores")
    return scores


def predict_method(artifact, features):
    return [
        artifact["classes"][int(index)]
        for index in np.argmax(decision_scores(artifact, features), axis=1)
    ]


def _fit_svm(features, labels, classes, config, weights, parameters):
    regularization = _bounded_float(parameters, "regularization", 1.0, 1e-5, 100)
    penalty = _bounded_float(parameters, "penalty", 1.0, 1e-4, 100)
    iterations = _bounded_int(parameters, "max_iterations", 4000, 10, 20000)
    tolerance = _bounded_float(parameters, "tolerance", 1e-6, 1e-10, 0.01)
    center, scale = _scaler(features, weights)
    design = np.column_stack([(features - center) / scale, np.ones(len(features))])
    truth = np.column_stack([np.where(labels == code, 1.0, -1.0) for code in classes])
    lipschitz = (
        regularization
        + 2 * penalty * np.linalg.norm(design * np.sqrt(weights[:, None]), ord=2) ** 2
    )
    step = 1 / max(float(lipschitz), 1e-12)
    fitted = np.zeros((design.shape[1], len(classes)))
    momentum, accelerated = 1.0, fitted.copy()
    converged, gradient_norm = False, float("inf")
    for iteration in range(1, iterations + 1):
        margin = np.maximum(0, 1 - truth * (design @ accelerated))
        gradient = -2 * penalty * design.T @ (weights[:, None] * truth * margin)
        gradient[:-1] += regularization * accelerated[:-1]
        updated = accelerated - step * gradient
        if not np.isfinite(updated).all():
            raise ValueError("SVM optimizer produced nonfinite parameters")
        # Check the actual gradient at the returned iterate, not the accelerated point.
        actual_margin = np.maximum(0, 1 - truth * (design @ updated))
        actual_gradient = (
            -2 * penalty * design.T @ (weights[:, None] * truth * actual_margin)
        )
        actual_gradient[:-1] += regularization * updated[:-1]
        gradient_norm = float(np.linalg.norm(actual_gradient))
        if gradient_norm <= tolerance * max(1.0, float(np.linalg.norm(updated))):
            fitted, converged = updated, True
            break
        next_momentum = (1 + math.sqrt(1 + 4 * momentum * momentum)) / 2
        accelerated = updated + ((momentum - 1) / next_momentum) * (updated - fitted)
        fitted, momentum = updated, next_momentum
    if not converged:
        raise ValueError(
            "SVM optimizer did not converge within its declared iteration limit"
        )
    coefficients = fitted[:-1].T / scale
    intercepts = fitted[-1] - coefficients @ center
    objective = float(
        0.5 * regularization * np.sum(fitted[:-1] ** 2)
        + penalty * np.sum(weights[:, None] * actual_margin**2)
    )
    return {
        "family": "svm",
        "kernel": "linear",
        "decision_function": "ovr",
        "classes": classes,
        "coefficients": coefficients.tolist(),
        "intercepts": intercepts.tolist(),
        "feature_config": copy.deepcopy(config),
        "training": {
            "optimizer": "weighted-squared-hinge-fista-v1",
            "iterations": iteration,
            "converged": converged,
            "gradient_norm": gradient_norm,
            "objective": objective,
            "regularization": regularization,
            "penalty": penalty,
            "tolerance": tolerance,
            "scaling": "Weighted training-only feature scaling folded into linear coefficients",
        },
    }


def _fit_mlp(
    features, labels, classes, config, weights, parameters, seed, initial=None
):
    hidden_count = _bounded_int(parameters, "hidden_units", 12, 1, MAX_HIDDEN_UNITS)
    epochs = _bounded_int(
        parameters, "max_epochs", 1200 if initial is None else 600, 10, 10000
    )
    learning_rate = _bounded_float(parameters, "learning_rate", 0.01, 1e-5, 0.1)
    regularization = _bounded_float(parameters, "regularization", 0.001, 0, 1)
    tolerance = _bounded_float(parameters, "tolerance", 1e-5, 1e-10, 0.01)
    if initial is None:
        center, scale = _scaler(features, weights)
        rng = np.random.default_rng(seed)
        first = rng.normal(
            0,
            math.sqrt(2 / (features.shape[1] + hidden_count)),
            (features.shape[1], hidden_count),
        )
        second = rng.normal(
            0,
            math.sqrt(2 / (hidden_count + len(classes))),
            (hidden_count, len(classes)),
        )
        tensors = [first, np.zeros(hidden_count), second, np.zeros(len(classes))]
    else:
        saved = validate_method_artifact(initial, config["channels"])
        center, scale = saved["mean"].copy(), saved["scale"].copy()
        tensors = [
            saved[key].copy() for key in ("weights_1", "bias_1", "weights_2", "bias_2")
        ]
        hidden_count = tensors[0].shape[1]
    design = (features - center) / scale
    targets = np.asarray([classes.index(code) for code in labels])
    first_moment, second_moment = [np.zeros_like(tensor) for tensor in tensors], [
        np.zeros_like(tensor) for tensor in tensors
    ]
    best_loss, best, stable, previous, converged = float("inf"), None, 0, None, False
    for epoch in range(1, epochs + 1):
        w1, b1, w2, b2 = tensors
        hidden = np.tanh(design @ w1 + b1)
        logits = hidden @ w2 + b2
        logits -= logits.max(axis=1, keepdims=True)
        probabilities = np.exp(logits)
        probabilities /= probabilities.sum(axis=1, keepdims=True)
        loss = float(
            -np.sum(
                weights
                * np.log(
                    np.maximum(probabilities[np.arange(len(targets)), targets], 1e-300)
                )
            )
            + 0.5 * regularization * (np.sum(w1**2) + np.sum(w2**2))
        )
        if not math.isfinite(loss):
            raise ValueError("MLP optimizer produced a nonfinite objective")
        if loss < best_loss:
            best_loss, best = loss, [tensor.copy() for tensor in tensors]
        if previous is not None and abs(previous - loss) <= tolerance * max(
            1.0, abs(previous)
        ):
            stable += 1
        else:
            stable = 0
        if stable >= 30:
            converged = True
            break
        previous = loss
        delta = probabilities.copy()
        delta[np.arange(len(targets)), targets] -= 1
        delta *= weights[:, None]
        hidden_delta = (delta @ w2.T) * (1 - hidden**2)
        gradients = [
            design.T @ hidden_delta + regularization * w1,
            hidden_delta.sum(axis=0),
            hidden.T @ delta + regularization * w2,
            delta.sum(axis=0),
        ]
        gradient_norm = math.sqrt(
            sum(float(np.sum(gradient**2)) for gradient in gradients)
        )
        if gradient_norm > 10:
            gradients = [gradient * (10 / gradient_norm) for gradient in gradients]
        for index, gradient in enumerate(gradients):
            first_moment[index] = 0.9 * first_moment[index] + 0.1 * gradient
            second_moment[index] = 0.999 * second_moment[index] + 0.001 * gradient**2
            correction = (first_moment[index] / (1 - 0.9**epoch)) / (
                np.sqrt(second_moment[index] / (1 - 0.999**epoch)) + 1e-8
            )
            tensors[index] -= learning_rate * correction
            if not np.isfinite(tensors[index]).all():
                raise ValueError("MLP optimizer produced nonfinite parameters")
    if best is None:
        raise ValueError("MLP fitting produced no finite model")
    # A nonconvex optimizer has a bounded budget, not a claim of global convergence.
    w1, b1, w2, b2 = best
    return {
        "family": "mlp",
        "activation": "tanh",
        "classes": classes,
        "feature_config": copy.deepcopy(config),
        "feature_transform": {"mean": center.tolist(), "scale": scale.tolist()},
        "layers": [
            {"weights": w1.tolist(), "bias": b1.tolist()},
            {"weights": w2.tolist(), "bias": b2.tolist()},
        ],
        "training": {
            "optimizer": "weighted-softmax-adam-v1",
            "iterations": epoch,
            "converged": converged,
            "termination": (
                "training_objective_stable" if converged else "declared_epoch_budget"
            ),
            "objective": best_loss,
            "hidden_units": hidden_count,
            "learning_rate": learning_rate,
            "regularization": regularization,
            "tolerance": tolerance,
            "scaling": (
                "Source-frozen transform during adaptation"
                if initial is not None
                else "Weighted training-only transform"
            ),
        },
    }


def _optimizer_parameters(family, parameters):
    if parameters is not None and not isinstance(parameters, dict):
        raise ValueError("Optimizer parameters must be an object")
    values = {} if parameters is None else dict(parameters)
    allowed = {
        "lda": set(),
        "svm": {
            "regularization",
            "penalty",
            "max_iterations",
            "tolerance",
            "pool_per_class",
        },
        "mlp": {
            "hidden_units",
            "max_epochs",
            "learning_rate",
            "regularization",
            "tolerance",
            "pool_per_class",
        },
    }.get(family, set())
    if set(values) - allowed:
        raise ValueError(
            "Unknown optimizer parameters: "
            + ", ".join(sorted(str(key) for key in set(values) - allowed))
        )
    return values


def fit_method(family, features, labels, feature_config, *, seed=7, parameters=None):
    parameters = _optimizer_parameters(family, parameters)
    if (
        family not in {"lda", "svm", "mlp"}
        or type(seed) is not int
        or not 0 <= seed <= 2**32 - 1
    ):
        raise ValueError("Choose a supported family and bounded nonnegative seed")
    values, targets, classes = _training_data(
        features, labels, dimension=feature_dimension(feature_config)
    )
    weights = _balanced_weights(targets, classes)
    if family == "lda":
        artifact = model_from_statistics(
            sufficient_statistics(values, targets, classes), feature_config
        )
    elif family == "svm":
        artifact = _fit_svm(
            values, targets, classes, feature_config, weights, parameters
        )
    else:
        artifact = _fit_mlp(
            values, targets, classes, feature_config, weights, parameters, seed
        )
    if family in {"svm", "mlp"}:
        per_class = _bounded_int(
            parameters,
            "pool_per_class",
            min(128, MAX_POOL_WINDOWS // len(classes)),
            2,
            MAX_POOL_WINDOWS // len(classes),
        )
        artifact["source_pool" if family == "svm" else "replay_pool"] = _pool(
            values, targets, classes, feature_config["version"], seed, per_class
        )
    artifact.setdefault("training", {}).update(
        seed=seed,
        numpy_version=np.__version__,
        fit_roles=["supplied_training_data_only"],
    )
    if feature_config.get("preprocessing") == NORMALIZED_PREPROCESSING:
        artifact["experimental"] = True
    validate_method_artifact(artifact, feature_config["channels"])
    return artifact


def adapt_method(
    source_artifact,
    target_features,
    target_labels,
    *,
    budget=1,
    seed=7,
    parameters=None,
):
    if type(budget) is not int or not 1 <= budget <= 10000:
        raise ValueError("Adaptation requires a positive calibration budget")
    if type(seed) is not int or not 0 <= seed <= 2**32 - 1:
        raise ValueError("Adaptation requires a bounded nonnegative seed")
    config = source_artifact["feature_config"]
    validate_method_artifact(source_artifact, config["channels"])
    target, labels, classes = _training_data(
        target_features,
        target_labels,
        source_artifact["classes"],
        feature_dimension(config),
    )
    family, target_weight = source_artifact["family"], budget / (budget + 3)
    parameters = _optimizer_parameters(family, parameters)
    if family == "lda":
        if "source_statistics" not in source_artifact:
            raise ValueError("LDA adaptation requires source sufficient statistics")
        statistics = combine_statistics(
            source_artifact["source_statistics"],
            sufficient_statistics(target, labels, classes),
            target_weight,
        )
        artifact = model_from_statistics(statistics, config)
    else:
        pool_key = "source_pool" if family == "svm" else "replay_pool"
        source, source_labels = validate_pool(
            source_artifact.get(pool_key),
            classes,
            feature_dimension(config),
            config["version"],
        )
        features, targets = np.concatenate([source, target]), np.concatenate(
            [source_labels, labels]
        )
        weights = np.concatenate(
            [
                _balanced_weights(source_labels, classes, 1 - target_weight),
                _balanced_weights(labels, classes, target_weight),
            ]
        )
        artifact = (
            _fit_svm(features, targets, classes, config, weights, parameters)
            if family == "svm"
            else _fit_mlp(
                features,
                targets,
                classes,
                config,
                weights,
                parameters,
                seed,
                initial=source_artifact,
            )
        )
        artifact[pool_key] = copy.deepcopy(source_artifact[pool_key])
    artifact.setdefault("training", {}).update(
        seed=seed,
        numpy_version=np.__version__,
        target_weight=target_weight,
        adaptation_method={
            "lda": "lda_statistics",
            "svm": "svm_weighted",
            "mlp": "mlp_replay",
        }[family],
        source_artifact_sha256=_checksum(source_artifact),
        fit_roles=["fixed_source_material", "target_calibration"],
    )
    validate_method_artifact(artifact, config["channels"])
    return artifact


@contextmanager
def measure_operation():
    """Measure one serial local operation; explicitly label Python-tracked memory."""
    with _MEASUREMENT_LOCK:
        owned_trace = not tracemalloc.is_tracing()
        if owned_trace:
            tracemalloc.start()
        started = time.perf_counter()
        measurement = {}
        try:
            yield measurement
        finally:
            measurement["duration_seconds"] = time.perf_counter() - started
            measurement["python_tracked_peak_bytes"] = (
                tracemalloc.get_traced_memory()[1] if owned_trace else None
            )
            measurement["memory_boundary"] = (
                "Python-tracked allocations during this operation; not process RSS or complete native peak memory"
            )
            if owned_trace:
                tracemalloc.stop()
