"""The active physical acquisition contract. Archive readers remain independent."""

import numpy as np

CHANNEL_MAP = [0, 1, 2, 3]


def require_four_channel(metadata, *, units=None):
    mapping = metadata.get("channel_map")
    if (
        not isinstance(mapping, list)
        or mapping != CHANNEL_MAP
        or any(type(v) is not int for v in mapping)
        or isinstance(metadata.get("sample_rate_hz"), bool)
        or metadata.get("sample_rate_hz") != 1000
    ):
        raise ValueError(
            "Requires 4 physical channels A1–A4 in order [0,1,2,3] at 1000 Hz; incompatible records remain archived"
        )
    allowed = units or (
        {"ADC counts"}
        if metadata.get("source_kind") == "device"
        else {"ADC counts", "dataset-native"}
    )
    if metadata.get("units") not in allowed:
        raise ValueError("Unsupported signal units for four-channel operation")


def signal_qc(samples, *, adc=False):
    values = np.asarray(samples, dtype=np.float64)
    if (
        values.ndim != 2
        or values.shape[1] != 4
        or len(values) < 200
        or not np.isfinite(values).all()
    ):
        raise ValueError("Expected finite samples from four measured channels")
    if np.any(np.std(values, axis=0) <= 1e-12):
        raise ValueError("Flat or missing channel; repeat the recording")
    if adc and (
        np.any(values != np.floor(values))
        or np.any(values < 0)
        or np.any(values > 1023)
        or np.any(np.mean((values == 0) | (values == 1023), axis=0) > 0.01)
    ):
        raise ValueError("Invalid ADC counts or more than 1% clipping")
    return values
