"""LDA fitting and adaptation from explicit per-class sufficient statistics."""

import numpy as np

from ..processing.features import CENTERED_PREPROCESSING, FEATURES, extract_features

CLASSES = ["rest", "fist", "finger_spread"]
SOFTWARE_VERSION = "myocontrol-research-v1"
TRIM_SECONDS = 0.5


def feature_contract(metadata):
    channels = len(metadata["channel_map"])
    if channels not in {2, 4} or metadata["sample_rate_hz"] != 1000:
        raise ValueError("Research LDA requires 2 or 4 measured channels at 1000 Hz")
    return {
        "version": f"time-domain-{channels}ch-dc-v1",
        "channels": channels,
        "channel_map": metadata["channel_map"],
        "sample_rate_hz": 1000,
        "units": metadata["units"],
        "preprocessing": CENTERED_PREPROCESSING,
        "order": "channel-major",
        "features": FEATURES,
        "window_ms": 200,
        "step_ms": 100,
        "zc_threshold": 0,
        "ssc_threshold": 0,
        "filter": "none",
    }


def windows(samples, config):
    values = np.asarray(samples, dtype=np.float64)
    if (
        values.ndim != 2
        or values.shape[1] != config["channels"]
        or not np.isfinite(values).all()
    ):
        raise ValueError("Recording samples are incompatible with the feature contract")
    trim, size, step = int(TRIM_SECONDS * 1000), 200, 100
    if len(values) < 2000 or len(values) > 30000:
        raise ValueError("Labelled research repetitions must last 2–30 seconds")
    if np.any(values.std(axis=0) < 1e-9):
        raise ValueError("A selected recording has a constant channel")
    if config["units"] == "ADC counts" and (
        np.any(values < 0)
        or np.any(values > 1023)
        or np.any(np.mean((values <= 0) | (values >= 1023), axis=0) > 0.01)
    ):
        raise ValueError("Recording has invalid ADC values or more than 1% clipping")
    return np.asarray(
        [
            extract_features(
                values[start : start + size], config["channels"], CENTERED_PREPROCESSING
            )
            for start in range(trim, len(values) - trim - size + 1, step)
        ]
    )


def sufficient_statistics(features, labels, classes=CLASSES):
    values, labels = np.asarray(features, dtype=np.float64), np.asarray(labels)
    means, covariance, counts = [], [], []
    for code in classes:
        group = values[labels == code]
        if len(group) < 2:
            raise ValueError(f"At least two training windows are required for {code}")
        mean = group.mean(axis=0)
        residual = group - mean
        means.append(mean.tolist())
        covariance.append((residual.T @ residual / len(group)).tolist())
        counts.append(len(group))
    return {
        "classes": list(classes),
        "counts": counts,
        "means": means,
        "covariances": covariance,
    }


def combine_statistics(source, target, target_weight):
    if source["classes"] != target["classes"] or not 0 < target_weight < 1:
        raise ValueError("Source and target statistics are incompatible")
    source_mean, target_mean = np.asarray(source["means"]), np.asarray(target["means"])
    source_cov, target_cov = np.asarray(source["covariances"]), np.asarray(
        target["covariances"]
    )
    if source_mean.shape != target_mean.shape or source_cov.shape != target_cov.shape:
        raise ValueError("Source and target feature dimensions do not match")
    delta = target_mean - source_mean
    covariance = (
        (1 - target_weight) * source_cov
        + target_weight * target_cov
        + target_weight * (1 - target_weight) * np.einsum("ki,kj->kij", delta, delta)
    )
    return {
        "classes": source["classes"],
        "counts": target["counts"],
        "means": (
            (1 - target_weight) * source_mean + target_weight * target_mean
        ).tolist(),
        "covariances": covariance.tolist(),
    }


def model_from_statistics(statistics, config):
    means = np.asarray(statistics["means"], dtype=np.float64)
    covariance = np.asarray(statistics["covariances"], dtype=np.float64).mean(axis=0)
    if not np.isfinite(means).all() or not np.isfinite(covariance).all():
        raise ValueError("Model statistics must contain finite values")
    # Train-only feature scaling; source/test windows never enter this estimator implicitly.
    global_mean = means.mean(axis=0)
    scale = np.sqrt(
        np.maximum(
            np.diag(covariance) + ((means - global_mean) ** 2).mean(axis=0), 1e-12
        )
    )
    standardized_covariance = covariance / np.outer(scale, scale)
    shrinkage = 0.1
    target = max(float(np.trace(standardized_covariance) / len(scale)), 1e-8)
    regularized = (
        1 - shrinkage
    ) * standardized_covariance + shrinkage * target * np.eye(len(scale))
    scaled_means = (means - global_mean) / scale
    scaled_weights = np.linalg.solve(regularized, scaled_means.T).T
    weights = scaled_weights / scale
    intercepts = (
        -0.5 * np.sum(scaled_means * scaled_weights, axis=1)
        - np.log(len(statistics["classes"]))
        - weights @ global_mean
    )
    return {
        "family": "lda",
        "classes": list(statistics["classes"]),
        "coefficients": weights.tolist(),
        "intercepts": intercepts.tolist(),
        "feature_config": config,
        "source_statistics": statistics,
    }


def predict(model, features):
    indices = np.argmax(
        np.asarray(features) @ np.asarray(model["coefficients"]).T
        + np.asarray(model["intercepts"]),
        axis=1,
    )
    return [model["classes"][int(index)] for index in indices]
