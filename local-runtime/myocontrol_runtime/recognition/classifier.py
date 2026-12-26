from ..four_channel import require_four_channel
from ..signals import canonical
from ..processing.four_channel import (
    H_VERSION,
    G_VERSION,
    C_VARIANT,
    features as four_features,
)
from collections import deque
import hashlib
import json
import re
from pathlib import Path
import time

import numpy as np

from ..processing.features import (
    FEATURES,
    CENTERED_PREPROCESSING,
    NORMALIZED_PREPROCESSING,
    NORMALIZATION_FLOOR,
    extract_features,
)
from ..research.methods import decision_scores, validate_method_artifact


class Classifier:
    def __init__(self, path):
        path = Path(path)
        if path.stat().st_size > 8_000_000:
            raise ValueError("Model JSON must be smaller than 8 MiB")
        self._load(path.read_bytes(), path.name)

    @classmethod
    def from_bytes(cls, payload, name):
        model = cls.__new__(cls)
        model._load(payload, name)
        return model

    def _load(self, payload, name):
        if len(payload) > 8_000_000:
            raise ValueError("Model JSON must be smaller than 8 MiB")
        body = json.loads(payload)
        if not isinstance(body, dict) or not isinstance(
            body.get("feature_config"), dict
        ):
            raise ValueError(
                "Model JSON must contain an object and a feature configuration"
            )
        self.body = body
        config = body.get("feature_config", {})
        channels = config.get("channels")
        if type(channels) is not int or channels != 4:
            raise ValueError("Models must declare four measured channels")
        preprocessing = config.get("preprocessing", "none")
        normalized = preprocessing == NORMALIZED_PREPROCESSING
        if preprocessing not in {
            "none",
            CENTERED_PREPROCESSING,
            NORMALIZED_PREPROCESSING,
        }:
            raise ValueError("Unsupported model preprocessing")
        relative = config.get("version") == G_VERSION
        expected = {
            "version": (
                "time-domain-4ch-dc-common-rms-v1"
                if normalized
                else (
                    f"time-domain-{channels}ch-dc-v1"
                    if preprocessing == CENTERED_PREPROCESSING
                    else f"time-domain-{channels}ch-v1"
                )
            ),
            "channels": channels,
            "order": "channel-major",
            "features": FEATURES,
            "window_ms": 200,
            "step_ms": 100,
            "zc_threshold": 0,
            "ssc_threshold": 0,
            "filter": "none",
        }
        if relative:
            from ..processing.four_channel import config as branch_config

            if config != branch_config("G") or body.get("family") != "lda":
                raise ValueError("Invalid relative RMS feature contract")
            expected = config
        if normalized and (
            channels != 4
            or body.get("experimental") is not True
            or config.get("normalization_floor") != NORMALIZATION_FLOOR
            or config.get("units") != "window-normalized"
            or config.get("input_units") != ["ADC counts", "dataset-native"]
        ):
            raise ValueError("Invalid experimental normalized model contract")
        self.experimental = body.get("experimental") is True
        self.family = body.get("family")
        if self.family not in {"lda", "svm", "mlp"} or any(
            config.get(key) != value for key, value in expected.items()
        ):
            raise ValueError(
                "Unsupported model feature contract for declared channels/preprocessing"
            )
        mapping = config.get("channel_map")
        if mapping is not None and (
            not isinstance(mapping, list)
            or len(mapping) != channels
            or any(
                type(channel) is not int
                or channel
                not in range(6 if config.get("units") == "ADC counts" else 12)
                for channel in mapping
            )
            or len(set(mapping)) != channels
        ):
            raise ValueError(
                "Model channel mapping must declare unique supported source inputs"
            )
        if mapping != [0, 1, 2, 3] or config.get("sample_rate_hz") != 1000:
            raise ValueError("Model requires ordered A1?A4 at 1000 Hz")
        self.classes = body.get("classes", [])
        if not isinstance(self.classes, list) or any(
            not isinstance(code, str)
            or re.fullmatch(r"[A-Za-z0-9_-]{1,100}", code) is None
            for code in self.classes
        ):
            raise ValueError("Model classes must be unique nonempty gesture codes")
        if config.get("version") in {H_VERSION, G_VERSION}:
            from ..gestures import CLASSES, LEGACY_CLASSES

            if self.classes not in (CLASSES, LEGACY_CLASSES):
                raise ValueError(
                    "DB2 classes must preserve the declared three- or five-class order"
                )
        self.rest_baseline = None
        self.components = None
        if body.get("variant") in {C_VARIANT, "rest-gated-lda-4ch-v1"}:
            if (
                body.get("family") != "lda"
                or set(body.get("components", {})) != {"H", "G"}
                or set(body.get("component_sha256", {})) != {"H", "G"}
            ):
                raise ValueError("Cascade requires exactly H and G")
            self.components = {}
            for key, version in [("H", H_VERSION), ("G", G_VERSION)]:
                part = body["components"][key]
                if (
                    "components" in part
                    or part.get("variant")
                    or part.get("classes") != self.classes
                    or part.get("feature_config", {}).get("version") != version
                    or part.get("family") != "lda"
                ):
                    raise ValueError("Invalid cascade component contract")
                if (
                    hashlib.sha256(canonical(part).encode()).hexdigest()
                    != body["component_sha256"][key]
                ):
                    raise ValueError("Cascade component checksum mismatch")
                self.components[key] = Classifier.from_bytes(
                    canonical(part).encode(), key
                )
            if "coefficients" in body or "intercepts" in body:
                raise ValueError(
                    "Cascade must not contain a fictitious combined matrix"
                )
            self.parameters = {}
        else:
            if body.get("variant"):
                raise ValueError("Unsupported classifier variant")
            self.parameters = validate_method_artifact(body, channels)
        self.coefficients = self.parameters.get("coefficients")
        self.intercepts = self.parameters.get("intercepts")
        self.training = body.get("training", {})
        if not isinstance(self.training, dict):
            self.training = {}
        self.config = config
        rate = config.get("sample_rate_hz")
        if (
            type(rate) not in {int, float}
            or not np.isfinite(rate)
            or not 15 <= rate <= 100000
        ):
            raise ValueError(
                "Model sample rate must produce a window of at least three samples"
            )
        self.sha256 = hashlib.sha256(payload).hexdigest()
        self.name = name
        self.buffer = deque()
        self.position = 0

    def prepare(self, metadata):
        if len(metadata["channel_map"]) != self.config["channels"] or metadata[
            "sample_rate_hz"
        ] != self.config.get("sample_rate_hz"):
            raise ValueError(
                f"Model requires {self.config['channels']} channels at "
                f"{self.config['sample_rate_hz']} Hz; recording has "
                f"{len(metadata['channel_map'])} channels at {metadata['sample_rate_hz']} Hz"
            )
        if self.config.get("channel_map") is not None and (
            self.config["channel_map"] != metadata["channel_map"]
        ):
            raise ValueError("Recording channel mapping/order does not match the model")
        normalized = (
            self.config.get("preprocessing") == NORMALIZED_PREPROCESSING
            or self.config.get("version") == G_VERSION
        )
        if (
            not normalized
            and self.config.get("units") is not None
            and self.config["units"] != metadata["units"]
        ):
            raise ValueError(
                "Recording units do not match the model's declared input units"
            )
        if normalized and metadata["units"] not in self.config["input_units"]:
            raise ValueError(
                "Input units are not supported by the experimental normalized model"
            )
        if metadata["source_kind"] == "device" and (
            self.config.get("channel_map") != metadata["channel_map"]
            or (
                metadata["units"] != "ADC counts"
                if normalized
                else self.config.get("units") != metadata["units"]
            )
        ):
            raise ValueError(
                "Device inference requires a model with matching declared channel mapping and units"
            )
        require_four_channel(metadata)
        if self.requires_rest and self.rest_baseline is None:
            raise ValueError(
                "Record 10 s of separate rest for this participant and electrode setup"
            )
        self.input_units = metadata["units"]
        self.size = round(metadata["sample_rate_hz"] * 0.2)
        self.step = round(metadata["sample_rate_hz"] * 0.1)
        self.buffer.clear()
        self.position = 0

    def feed(self, samples):
        self.buffer.extend(samples)
        predictions = []
        while len(self.buffer) >= self.size:
            window = [self.buffer[i] for i in range(self.size)]
            started = time.perf_counter_ns()
            gesture, diagnostics = self.predict_window(window)
            predictions.append(
                {
                    "start_sample": self.position,
                    **diagnostics,
                    "gesture": gesture,
                    "command": "neutral" if gesture == "rest" else gesture,
                    "processing_ms": (time.perf_counter_ns() - started) / 1_000_000,
                }
            )
            for _ in range(self.step):
                self.buffer.popleft()
            self.position += self.step
        return predictions

    @property
    def requires_rest(self):
        return self.components is not None or self.config.get("version") == G_VERSION

    def set_rest(self, baseline):
        values = np.asarray(baseline, dtype=float)
        if (
            values.shape != (4,)
            or not np.isfinite(values).all()
            or np.any(values <= 1e-12)
        ):
            raise ValueError("Invalid four-channel rest reference")
        self.rest_baseline = values.copy()

    def predict_window(self, window):
        if self.config.get("version") in {H_VERSION, G_VERSION}:
            from ..four_channel import signal_qc

            signal_qc(window, adc=getattr(self, "input_units", None) == "ADC counts")
        if self.components is not None:
            h = decision_scores(
                self.body["components"]["H"], four_features(window, "H")
            )[0]
            g = decision_scores(
                self.body["components"]["G"],
                four_features(window, "G", self.rest_baseline),
            )[0]
            hi, gi = int(np.argmax(h)), int(np.argmax(g))
            result = 0 if gi == 0 else 1 + int(np.argmax(h[1:]))
            return self.classes[result], {
                "branch_h": self.classes[hi],
                "branch_g": self.classes[gi],
            }
        if self.config.get("version") in {H_VERSION, G_VERSION}:
            values = four_features(
                window, "G" if self.requires_rest else "H", self.rest_baseline
            )
        else:
            values = extract_features(
                window, 4, self.config.get("preprocessing", "none")
            )
        scores = decision_scores(self.body, values, validated=self.parameters)[0]
        return self.classes[int(np.argmax(scores))], {}

    def summary(self):
        return {
            "condition": self.training.get("condition") or (
                "source_only" if self.training.get("kind") == "source-only-research-v1"
                else "target_only" if self.training.get("kind") == "personal-calibration-v1"
                else ("personalised" if self.training.get("parent_model_id") else "target_only")
                if self.training.get("kind") == "research-calibration-v1" else None
            ),
            "requires_rest": self.requires_rest,
            "rest_ready": self.rest_baseline is not None,
            "family": self.family,
            "name": self.name,
            "sha256": self.sha256,
            "classes": self.classes,
            "feature_version": self.config["version"],
            "channels": self.config["channels"],
            "experimental": self.experimental,
            "preprocessing": self.config.get("preprocessing", "none"),
            "sample_rate_hz": self.config["sample_rate_hz"],
            "calibration": (
                self.training.get("assessment")
                if self.training.get("kind") == "personal-calibration-v1"
                else None
            ),
        }
