"""Shared DB2/replay/live feature recipes; no fitting or reference coefficients."""

import numpy as np
from .features import FEATURES, NORMALIZED_PREPROCESSING, extract_features
from ..four_channel import signal_qc

H_VERSION = "time-domain-4ch-dc-common-rms-v1"
G_VERSION = "relative-log-rms-4ch-v1"
C_VARIANT = "rest-gated-lda-4ch-v2-5class"


def config(branch="H"):
    return dict(
        version=H_VERSION if branch == "H" else G_VERSION,
        channels=4,
        channel_map=[0, 1, 2, 3],
        sample_rate_hz=1000,
        units="window-normalized" if branch == "H" else "relative-log-rms",
        input_units=["ADC counts", "dataset-native"],
        preprocessing=NORMALIZED_PREPROCESSING if branch == "H" else "window-dc-v1",
        normalization_floor=1e-12,
        order="channel-major",
        features=FEATURES if branch == "H" else ["relative_log_rms"],
        window_ms=200,
        step_ms=100,
        zc_threshold=0,
        ssc_threshold=0,
        filter="none",
    )


def prepared_windows(samples):
    values = signal_qc(samples)
    for start in range(0, len(values) - 199, 100):
        yield signal_qc(values[start : start + 200])


def rms(window):
    values = signal_qc(window)
    centered = values - values.mean(axis=0)
    return np.sqrt(np.mean(centered**2, axis=0))


def quiet_reference(prepared):
    baseline = np.median([rms(w) for w in prepared_windows(prepared)], axis=0)
    if (
        baseline.shape != (4,)
        or not np.isfinite(baseline).all()
        or np.any(baseline <= 1e-12)
    ):
        raise ValueError(
            "Rest reference must have four finite positive channel RMS values"
        )
    return baseline


def rest_reference(raw):
    values = signal_qc(raw, adc=True)
    if values.shape != (10000, 4):
        raise ValueError("Record exactly 10 seconds of separate rest (10000 × 4)")
    return quiet_reference(values[500:-500])


def features(window, branch="H", baseline=None):
    if branch == "H":
        signal_qc(window)
        return extract_features(window, 4, NORMALIZED_PREPROCESSING)
    baseline = np.asarray(baseline, dtype=float)
    if (
        baseline.shape != (4,)
        or not np.isfinite(baseline).all()
        or np.any(baseline <= 1e-12)
    ):
        raise ValueError("A compatible separate rest reference is required")
    return np.log(np.maximum(rms(window) / baseline, 1e-6))


def matrix(prepared, branch="H", baseline=None):
    return np.asarray(
        [features(w, branch, baseline) for w in prepared_windows(prepared)]
    )
