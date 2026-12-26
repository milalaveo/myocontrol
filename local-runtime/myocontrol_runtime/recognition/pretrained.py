"""App-owned pretrained model choices, independent of raw demo recordings."""

import hashlib
import json
import os
import tempfile
from pathlib import Path
import re

from .classifier import Classifier
from ..signals import canonical
from ..research.demo import checksum

MAX_MODEL_BYTES = 8_000_000
MAX_CATALOG_BYTES = 256 * 1024


def _read_bounded(path, limit):
    with path.open("rb") as source:
        payload = source.read(limit + 1)
    if len(payload) > limit:
        raise ValueError("Pretrained asset exceeds its permitted size")
    return payload


def builtin_packages():
    return {}


def _metadata(
    identifier, name, classifier, source_kind, description, scope, adaptation_supported
):
    config = classifier.config
    return {
        "id": identifier,
        "name": name,
        "family": classifier.family,
        "source_kind": source_kind,
        "description": description,
        "scope": scope,
        "channels": config["channels"],
        "channel_map": config.get("channel_map"),
        "sample_rate_hz": config["sample_rate_hz"],
        "classes": classifier.classes,
        "units": config.get("units"),
        "adaptation_supported": adaptation_supported,
        "requires_rest": classifier.requires_rest,
        "validation_status": "Experimental; independent BITalino validation pending",
    }


class PretrainedCatalog:
    def __init__(self, directory=None):
        # This directory comes from the native launcher, never from renderer requests.
        self.directory = Path(directory).resolve() if directory is not None else None
        self.warnings = []

    def _builtins(self):
        entries = []
        for identifier, package in builtin_packages().items():
            model = package["model"]
            if checksum(model["artifact"]) != model["sha256"]:
                raise ValueError("Built-in source model checksum mismatch")
            classifier = Classifier.from_bytes(
                canonical(model["artifact"]).encode(), model["name"]
            )
            entries.append(
                _metadata(
                    identifier,
                    model["name"],
                    classifier,
                    "synthetic",
                    "Pretrained on labelled synthetic source participants. No recordings are imported when selected.",
                    "Synthetic engineering demo; not validated for physical EMG hardware or measured participant accuracy.",
                    True,
                )
            )
        return entries

    def _external(self):
        if self.directory is None or not (self.directory / "catalog.json").exists():
            return []
        catalog_path = self.directory / "catalog.json"
        if (
            catalog_path.resolve().parent != self.directory
            or catalog_path.stat().st_size > MAX_CATALOG_BYTES
        ):
            raise ValueError("Optional pretrained catalog path or size is invalid")
        catalog = json.loads(_read_bounded(catalog_path, MAX_CATALOG_BYTES))
        if (
            not isinstance(catalog, dict)
            or set(catalog) != {"format", "models"}
            or catalog["format"] != "myocontrol-pretrained-catalog-v1"
            or not isinstance(catalog["models"], list)
            or len(catalog["models"]) > 64
        ):
            raise ValueError("Unsupported optional pretrained catalog")
        entries, seen = [], set()
        for entry in catalog["models"]:
            try:
                expected = {
                    "id",
                    "name",
                    "file",
                    "sha256",
                    "source_kind",
                    "description",
                    "scope",
                }
                if not isinstance(entry, dict) or set(entry) != expected:
                    raise ValueError("Invalid optional pretrained entry")
                identifier = entry["id"]
                if (
                    not isinstance(identifier, str)
                    or re.fullmatch(r"[a-z][a-z0-9-]{0,79}", identifier) is None
                    or identifier.startswith("builtin-")
                    or identifier == "catalog"
                    or identifier in seen
                ):
                    raise ValueError("Invalid or reserved pretrained model identity")
                seen.add(identifier)
                if (
                    entry["file"] != identifier + ".json"
                    or not isinstance(entry["sha256"], str)
                    or re.fullmatch(r"[0-9a-f]{64}", entry["sha256"]) is None
                ):
                    raise ValueError("Invalid pretrained filename or checksum")
                for key, limit in (
                    ("name", 255),
                    ("description", 1000),
                    ("scope", 1000),
                ):
                    if (
                        not isinstance(entry[key], str)
                        or not 1 <= len(entry[key]) <= limit
                    ):
                        raise ValueError("Invalid pretrained catalog description")
                if entry["source_kind"] not in {"dataset", "synthetic", "device"}:
                    raise ValueError("Invalid pretrained source kind")
                path = self.directory / entry["file"]
                if (
                    path.resolve().parent != self.directory
                    or not path.is_file()
                    or path.stat().st_size > MAX_MODEL_BYTES
                ):
                    raise ValueError(
                        "Optional pretrained model path or size is invalid"
                    )
                payload = _read_bounded(path, MAX_MODEL_BYTES)
                if hashlib.sha256(payload).hexdigest() != entry["sha256"]:
                    raise ValueError("Optional pretrained model checksum mismatch")
                document = json.loads(payload)
                package = document.get("format") == "myocontrol-source-package-v1"
                if not package:
                    raise ValueError(
                        "Ready-made requires a complete trained source package"
                    )
                from ..research.extensions import register_package_bytes

                register_package_bytes(None, payload)
                artifact = document["model"]["artifact"]
                classifier = Classifier.from_bytes(
                    canonical(artifact).encode(), entry["name"]
                )
                entries.append(
                    (
                        _metadata(
                            identifier,
                            entry["name"],
                            classifier,
                            entry["source_kind"],
                            entry["description"],
                            entry["scope"],
                            package,
                        ),
                        path,
                        payload,
                    )
                )
            except (OSError, ValueError, TypeError, KeyError) as error:
                self.warnings.append("Optional model unavailable: " + str(error)[:200])
        return entries

    def list(self):
        self.warnings = []
        items = self._builtins()
        warnings = []
        try:
            items.extend(metadata for metadata, _, _ in self._external())
        except (OSError, ValueError, TypeError, KeyError) as error:
            # An optional asset failure must not hide other valid packages.
            warnings.append(
                "Optional pretrained models unavailable: " + str(error)[:200]
            )
        return {"items": items, "warnings": warnings + self.warnings}

    def select(self, service, identifier):
        if not isinstance(identifier, str) or len(identifier) > 80:
            raise ValueError("Choose a listed pretrained model")
        packages = builtin_packages()
        if identifier in packages:
            package = packages[identifier]
            model, run, dataset = (package[key] for key in ("model", "run", "dataset"))
            if (
                checksum(model["artifact"]) != model["sha256"]
                or checksum(
                    {key: value for key, value in dataset.items() if key != "sha256"}
                )
                != dataset["sha256"]
            ):
                raise ValueError("Built-in source package checksum mismatch")
            Classifier.from_bytes(canonical(model["artifact"]).encode(), model["name"])
            for collection, item in (
                ("datasets", dataset),
                ("runs", run),
                ("models", model),
            ):
                try:
                    existing = service.registry.get(collection, item["id"])
                except ValueError:
                    existing = None
                if existing is not None and existing != item:
                    raise ValueError(
                        "Built-in model conflicts with immutable local research history"
                    )
            service.registry.put("datasets", dataset)
            service.registry.put("runs", run)
            service._save_model(model)
            return service.model_path(model["id"]), model["name"]
        for metadata, _, payload in self._external():
            if metadata["id"] == identifier:
                document = json.loads(payload)
                if document.get("format") == "myocontrol-source-package-v1":
                    from ..research.extensions import register_package_bytes

                    model = register_package_bytes(service, payload)
                    return service.model_path(model["id"]), model["name"]
                raise ValueError(
                    "Ready-made models require a complete trained source package"
                )
        raise ValueError("Choose a listed pretrained model")
