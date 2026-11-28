"""Reproducible, fresh-process synthetic engineering measurements (no hardware)."""

import argparse
from datetime import datetime, timezone
import json
import os
from pathlib import Path
import platform
import subprocess
import sys
import tempfile
import time

FAMILIES = ("lda", "svm", "mlp")
SEED = 7
THREAD_LIMITS = {
    key: "1"
    for key in (
        "OMP_NUM_THREADS",
        "OPENBLAS_NUM_THREADS",
        "MKL_NUM_THREADS",
        "NUMEXPR_NUM_THREADS",
    )
}


def process_memory():
    """Return the operating system's actual lifetime process high-water mark."""
    if sys.platform == "win32":
        import ctypes
        from ctypes import wintypes

        class Counters(ctypes.Structure):
            _fields_ = [("cb", wintypes.DWORD), ("PageFaultCount", wintypes.DWORD)] + [
                (key, ctypes.c_size_t)
                for key in (
                    "PeakWorkingSetSize",
                    "WorkingSetSize",
                    "QuotaPeakPagedPoolUsage",
                    "QuotaPagedPoolUsage",
                    "QuotaPeakNonPagedPoolUsage",
                    "QuotaNonPagedPoolUsage",
                    "PagefileUsage",
                    "PeakPagefileUsage",
                )
            ]

        counters = Counters()
        counters.cb = ctypes.sizeof(counters)
        kernel = ctypes.WinDLL("kernel32", use_last_error=True)
        kernel.GetCurrentProcess.restype = wintypes.HANDLE
        psapi = ctypes.WinDLL("psapi", use_last_error=True)
        psapi.GetProcessMemoryInfo.argtypes = [
            wintypes.HANDLE,
            ctypes.POINTER(Counters),
            wintypes.DWORD,
        ]
        psapi.GetProcessMemoryInfo.restype = wintypes.BOOL
        if not psapi.GetProcessMemoryInfo(
            kernel.GetCurrentProcess(), ctypes.byref(counters), counters.cb
        ):
            raise ctypes.WinError(ctypes.get_last_error())
        return {
            "peak_rss_bytes": int(counters.PeakWorkingSetSize),
            "current_rss_bytes": int(counters.WorkingSetSize),
            "source": "Windows GetProcessMemoryInfo.PeakWorkingSetSize (bytes)",
        }
    import resource

    native = resource.getrusage(resource.RUSAGE_SELF).ru_maxrss
    multiplier = 1 if sys.platform == "darwin" else 1024
    return {
        "peak_rss_bytes": int(native * multiplier),
        "current_rss_bytes": None,
        "source": "resource.getrusage(RUSAGE_SELF).ru_maxrss; native bytes on macOS, KiB on other supported Unix converted to bytes",
    }


def _latencies(operation, inputs, iterations, np):
    # Warm caches separately; report measured calls without discarding slow observations.
    for index in range(min(32, iterations)):
        operation(inputs[index % len(inputs)])
    durations = []
    for index in range(iterations):
        started = time.perf_counter_ns()
        operation(inputs[index % len(inputs)])
        durations.append(time.perf_counter_ns() - started)
    values = np.asarray(durations, dtype=np.float64) / 1_000_000
    return {
        "unit": "milliseconds",
        "measured_calls": iterations,
        "warmup_calls": min(32, iterations),
        "minimum": float(values.min()),
        "median": float(np.median(values)),
        "p95": float(np.percentile(values, 95)),
        "p99": float(np.percentile(values, 99)),
        "maximum": float(values.max()),
        "mean": float(values.mean()),
    }


def child_measurement(family, budget, iterations):
    import numpy as np
    from ..processing.features import extract_features
    from ..storage.store import Store
    from ..signals import canonical
    from .demo import checksum
    from .methods import (
        adapt_method,
        decision_scores,
        predict_method,
        validate_method_artifact,
    )
    from .metrics import classification_metrics
    from .service import ResearchService

    child_started = time.perf_counter()
    initial_memory = process_memory()
    with tempfile.TemporaryDirectory(prefix="myocontrol-benchmark-") as directory:
        service = ResearchService(Store(directory))
        prepared = time.perf_counter()
        library = service.prepare_demo()
        preparation_duration = time.perf_counter() - prepared
        dataset = library["datasets"][0]
        source = next(
            model
            for model in library["models"]
            if model["family"] == family and model["condition"] == "source_only"
        )
        config = dataset["feature_contract"]
        selected = sorted(
            [
                member
                for member in dataset["members"]
                if member["role"] == "calibration" and member["repetition"] <= budget
            ],
            key=lambda member: (member["gesture"], member["repetition"]),
        )
        tests = [member for member in dataset["members"] if member["role"] == "test"]
        matrix_started = time.perf_counter()
        train_x, train_y = service._matrix(selected, config)
        test_x, test_y = service._matrix(tests, config)
        matrix_duration = time.perf_counter() - matrix_started
        after_preparation = process_memory()
        adaptation_started = time.perf_counter()
        artifact = adapt_method(
            source["artifact"], train_x, train_y, budget=budget, seed=SEED
        )
        adaptation_duration = time.perf_counter() - adaptation_started
        evaluation_started = time.perf_counter()
        predictions = predict_method(artifact, test_x)
        metrics = classification_metrics(test_y, predictions, artifact["classes"])
        evaluation_duration = time.perf_counter() - evaluation_started
        workflow_started = time.perf_counter()
        execution = service.run(
            dataset["id"],
            condition="personalised",
            budget=budget,
            family=family,
            source_model_id=source["id"],
        )
        workflow_duration = time.perf_counter() - workflow_started
        if (
            execution["result"]["metrics"] != metrics
            or predict_method(execution["model"]["artifact"], test_x) != predictions
        ):
            raise ValueError(
                "Direct measured algorithm and persisted application execution disagree"
            )
        parameters = validate_method_artifact(artifact, config["channels"])

        def classify(features):
            scores = decision_scores(artifact, features, validated=parameters)
            return artifact["classes"][int(np.argmax(scores[0]))]

        raw_windows = []
        for member in tests:
            samples = np.asarray(
                [
                    sample
                    for chunk in service.store.chunks(member["recording_id"])
                    for sample in chunk
                ],
                dtype=np.float64,
            )
            raw_windows.extend(
                samples[start : start + 200]
                for start in range(500, len(samples) - 500 - 200 + 1, 100)
            )
        if len(raw_windows) != len(test_x):
            raise ValueError("Latency windows do not match frozen evaluation windows")

        def classify_signal(window):
            return classify(
                extract_features(window, config["channels"], config["preprocessing"])
            )

        feature_latency = _latencies(classify, test_x, iterations, np)
        signal_latency = _latencies(classify_signal, raw_windows, iterations, np)
        pool = execution["model"]["artifact"].get(
            "source_pool", execution["model"]["artifact"].get("replay_pool")
        )
        test_identity = [
            {
                key: member[key]
                for key in ("recording_id", "sha256", "gesture", "repetition")
            }
            for member in tests
        ]
        return {
            "status": "succeeded",
            "family": family,
            "condition": "personalised",
            "budget_per_gesture": budget,
            "seed": SEED,
            "process_id": os.getpid(),
            "source_kind": "synthetic",
            "dataset_id": dataset["id"],
            "dataset_sha256": dataset["sha256"],
            "test_snapshot_sha256": checksum(test_identity),
            "test_recordings": test_identity,
            "calibration_recording_ids": [
                member["recording_id"] for member in selected
            ],
            "calibration_windows": len(train_x),
            "test_windows": len(test_x),
            "source_model_sha256": source["sha256"],
            "model_sha256": execution["model"]["sha256"],
            "timings_seconds": {
                "prepare_demo": preparation_duration,
                "load_verify_extract_calibration_and_test_features": matrix_duration,
                "algorithm_adaptation": adaptation_duration,
                "algorithm_batch_evaluation_and_metrics": evaluation_duration,
                "application_personalise_and_evaluate": workflow_duration,
                "child_measurement_total": time.perf_counter() - child_started,
            },
            "python_execution_measurements": execution["result"][
                "execution_measurements"
            ],
            "process_memory": {
                "at_measurement_start": initial_memory,
                "after_demo_and_feature_preparation": after_preparation,
                "after_all_probes": process_memory(),
                "boundary": "Fresh child process lifetime high-water RSS, including Python/NumPy imports, SQLite/demo preparation, feature arrays, standalone probes, application execution and latency probes. Not isolated adaptation allocation, not Electron/parent RSS, and not device memory.",
            },
            "model_package": {
                "canonical_json_bytes": len(
                    canonical(execution["model"]["artifact"]).encode()
                ),
                "saved_json_file_bytes": (
                    service.store.directory
                    / "models"
                    / ("research-" + execution["model"]["id"] + ".json")
                )
                .stat()
                .st_size,
                "adaptation_pool_windows": len(pool["features"]) if pool else 0,
                "adaptation_pool_canonical_json_bytes": (
                    len(canonical(pool).encode()) if pool else 0
                ),
            },
            "latency": {
                "cached_classifier_from_precomputed_features": feature_latency,
                "window_dc_features_and_cached_classifier": signal_latency,
                "boundary": "Sequential CPU calls on fixed 200 ms synthetic windows; 100 ms protocol step. Includes Python call/array checks and class selection; excludes acquisition/window accumulation, debounce, transport, Electron rendering and physical actuation. Artifact validation and up to 32 warmup calls occur outside the timed calls.",
            },
            "metrics": metrics,
            "environment": {
                "python": platform.python_version(),
                "numpy": np.__version__,
                "platform": platform.platform(),
                "machine": platform.machine(),
                "processor": platform.processor(),
                "blas_thread_environment": {
                    key: os.environ.get(key) for key in THREAD_LIMITS
                },
            },
        }


def _write_report(path, report):
    encoded = json.dumps(report, sort_keys=True, indent=2, allow_nan=False) + "\n"
    with path.open("x", encoding="utf-8", newline="\n") as output:
        output.write(encoded)
        output.flush()
        os.fsync(output.fileno())


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument(
        "--output",
        type=Path,
        help="New standalone JSON report; existing files are never overwritten",
    )
    parser.add_argument(
        "--families", nargs="+", choices=FAMILIES, default=list(FAMILIES)
    )
    parser.add_argument(
        "--budgets", nargs="+", type=int, choices=(1, 2, 3), default=[1, 2, 3]
    )
    parser.add_argument("--latency-windows", type=int, default=1000)
    parser.add_argument("--timeout-seconds", type=int, default=180)
    parser.add_argument("--child", action="store_true", help=argparse.SUPPRESS)
    arguments = parser.parse_args(argv)
    if (
        not 10 <= arguments.latency_windows <= 100000
        or not 10 <= arguments.timeout_seconds <= 600
    ):
        parser.error("Choose 10-100000 latency calls and 10-600 seconds child timeout")
    if arguments.child:
        if len(arguments.families) != 1 or len(arguments.budgets) != 1:
            parser.error("A child measures exactly one family and budget")
        print(
            json.dumps(
                child_measurement(
                    arguments.families[0],
                    arguments.budgets[0],
                    arguments.latency_windows,
                ),
                allow_nan=False,
            )
        )
        return 0
    if arguments.output is None:
        parser.error("--output is required")
    destination = arguments.output.resolve()
    if destination.exists() or not destination.parent.is_dir():
        parser.error("Output must be a new file inside an existing directory")
    started = time.perf_counter()
    measurements = []
    environment = {**os.environ, **THREAD_LIMITS}
    for family in dict.fromkeys(arguments.families):
        for budget in dict.fromkeys(arguments.budgets):
            command = [
                sys.executable,
                "-m",
                __spec__.name,
                "--child",
                "--families",
                family,
                "--budgets",
                str(budget),
                "--latency-windows",
                str(arguments.latency_windows),
            ]
            try:
                completed = subprocess.run(
                    command,
                    env=environment,
                    capture_output=True,
                    text=True,
                    encoding="utf-8",
                    timeout=arguments.timeout_seconds,
                    check=False,
                )
                if completed.returncode:
                    raise ValueError("Child failed: " + completed.stderr[-2000:])
                result = json.loads(completed.stdout)
                if (
                    result.get("status") != "succeeded"
                    or result.get("family") != family
                    or result.get("budget_per_gesture") != budget
                ):
                    raise ValueError("Child returned mismatched measurement identity")
            except (OSError, ValueError, subprocess.TimeoutExpired) as error:
                result = {
                    "status": "failed",
                    "family": family,
                    "budget_per_gesture": budget,
                    "error": str(error)[:2500],
                }
            measurements.append(result)
            print(
                f"{family} budget {budget}: {result['status']}",
                file=sys.stderr,
                flush=True,
            )
    succeeded = [item for item in measurements if item["status"] == "succeeded"]
    consistent_tests = (
        len(
            {
                (item["dataset_sha256"], item["test_snapshot_sha256"])
                for item in succeeded
            }
        )
        <= 1
    )
    report = {
        "format": "myocontrol-engineering-benchmark-v1",
        "created_at": datetime.now(timezone.utc).isoformat(),
        "seed": SEED,
        "status": (
            "succeeded"
            if len(succeeded) == len(measurements) and consistent_tests
            else "failed"
        ),
        "fixed_test_snapshot_verified": consistent_tests and bool(succeeded),
        "scope": "Synthetic demo engineering benchmark on this host; not measured EMG recognition quality or physical hardware end-to-end latency. No network, acquisition device or Electron process is invoked.",
        "measurement_protocol": "One fresh sequential child process and temporary profile per family/budget. Import bundled compatible source packages without fitting source data. Measure separate algorithm probes and the actual persisted personalised application workflow on the same frozen test recordings. BLAS thread environment is fixed to 1; wall time reflects observed host load, not a guaranteed service level.",
        "parent_duration_seconds": time.perf_counter() - started,
        "measurements": measurements,
    }
    _write_report(destination, report)
    print(str(destination))
    return 0 if report["status"] == "succeeded" else 1


if __name__ == "__main__":
    raise SystemExit(main())
