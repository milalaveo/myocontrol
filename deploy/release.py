"""Promote checked images on the existing server, preserving its DB and volumes.

Run only on the production runner after the CI gate. Resolved Compose snapshots
contain environment secrets and stay on the server with mode 0600. Exported
deployment evidence contains only revision, service names, timing and outcome.
Database migrations are additive; an application rollback does not undo them.
"""

import argparse
import copy
from datetime import datetime, timezone
import json
import os
from pathlib import Path
import re
import subprocess
import sys
import urllib.error
import urllib.request


IMAGES = {
    "data-protocol": "myocontrol-data", "ml-experiments": "myocontrol-experiments",
    "gateway": "myocontrol-gateway", "frontend": "myocontrol-frontend",
    "recognition": "myocontrol-recognition", "model-events": "myocontrol-recognition",
    "outbox-publisher": "myocontrol-experiments",
}


def run(command, **kwargs):
    return subprocess.run(command, check=True, **kwargs)


def private_json(path, value):
    # Create securely before writing, including on an existing umask of 0022.
    descriptor = os.open(path, os.O_WRONLY | os.O_CREAT | os.O_EXCL, 0o600)
    with os.fdopen(descriptor, "w", encoding="utf-8") as output:
        json.dump(value, output, indent=2)
        output.write("\n")


def release_config(current, prefix, revision, nginx):
    if not re.fullmatch(r"[0-9a-f]{40}", revision):
        raise ValueError("A full checked commit SHA is required")
    if not re.fullmatch(r"ghcr\.io/[a-z0-9][a-z0-9_.-]*", prefix):
        raise ValueError("Use a GHCR owner prefix")
    result = copy.deepcopy(current)
    services = result["services"]
    for required in ("data-protocol", "ml-experiments", "gateway", "frontend"):
        if required not in services:
            raise ValueError(f"Existing deployment is missing {required}")
    if "experiment-worker" in services:
        raise ValueError("Move general fitting off the cloud host before adopting this deployment")
    changed = []
    for name, image in IMAGES.items():
        if name not in services:
            continue
        service = services[name]
        service.pop("build", None)
        service["image"] = f"{prefix}/{image}:{revision}"
        service.setdefault("labels", {})["org.opencontainers.image.revision"] = revision
        changed.append(name)
    services["gateway"].setdefault("environment", {})["WEB_SESSION_SECURE"] = "true"
    for name in ("gateway", "data-protocol", "ml-experiments"):
        # Older server snapshots override CMD with bare uvicorn, bypassing the
        # image's opentelemetry-instrument launcher even when OTEL is enabled.
        services[name].pop("command", None)
        services[name].pop("entrypoint", None)
        services[name].setdefault("environment", {}).update({
            "OTEL_SDK_DISABLED": "false", "OTEL_LOGS_EXPORTER": "otlp",
            "OTEL_TRACES_EXPORTER": "otlp", "OTEL_METRICS_EXPORTER": "none",
            "OTEL_SERVICE_NAME": name,
            "OTEL_EXPORTER_OTLP_TRACES_PROTOCOL": "grpc",
            "OTEL_EXPORTER_OTLP_TRACES_ENDPOINT": "http://jaeger:4317",
            "OTEL_EXPORTER_OTLP_LOGS_PROTOCOL": "http/protobuf",
            "OTEL_EXPORTER_OTLP_LOGS_ENDPOINT": "http://loki:3100/otlp/v1/logs",
            "OTEL_PYTHON_LOGGING_AUTO_INSTRUMENTATION_ENABLED": "true",
        })
    mounts = services["frontend"].setdefault("volumes", [])
    mounts[:] = [mount for mount in mounts if mount.get("target") != "/etc/nginx/conf.d/default.conf"]
    mounts.append({"type": "bind", "source": str(nginx), "target": "/etc/nginx/conf.d/default.conf", "read_only": True})
    return result, changed


def smoke(public_url):
    if not public_url.startswith("https://"):
        raise ValueError("An externally reachable HTTPS URL is required")
    for path, expected in (("/", 200), ("/api/health/live", 200), ("/api/cloud/v1/models", 401)):
        request = urllib.request.Request(public_url.rstrip("/") + path)
        try:
            with urllib.request.urlopen(request, timeout=20) as response:
                actual = response.status
        except urllib.error.HTTPError as error:
            actual = error.code
        if actual != expected:
            raise RuntimeError(f"External smoke check {path}: expected {expected}, got {actual}")


def activate(config_path, candidate, services, check, runner=run):
    previous = config_path.read_bytes()
    temporary = config_path.with_name(config_path.name + ".next")
    descriptor = os.open(temporary, os.O_WRONLY | os.O_CREAT | os.O_TRUNC, 0o600)
    with os.fdopen(descriptor, "wb") as output:
        output.write(candidate.read_bytes())
    os.replace(temporary, config_path)
    command = ["docker", "compose", "--project-name", "myocontrol", "-f", str(config_path)]
    try:
        runner(command + ["up", "-d", "--no-build", "--pull", "never", "--wait", "--wait-timeout", "120", *services])
        check()
    except Exception:
        descriptor = os.open(temporary, os.O_WRONLY | os.O_CREAT | os.O_TRUNC, 0o600)
        with os.fdopen(descriptor, "wb") as output:
            output.write(previous)
        os.replace(temporary, config_path)
        runner(command + ["up", "-d", "--no-build", "--pull", "never", "--wait", "--wait-timeout", "120", *services])
        raise


def deploy(args, evidence):
    revision = subprocess.check_output(["git", "rev-parse", "HEAD"], text=True).strip()
    if revision != args.revision:
        raise ValueError("Checkout and requested deployment revision do not match")
    # Validate all inputs before creating a release directory or touching Docker.
    if not re.fullmatch(r"[0-9a-f]{40}", revision) or not args.public_url.startswith("https://"):
        raise ValueError("A full revision and an HTTPS public URL are required")
    config_path = args.config.resolve(strict=True)
    env_file = args.env_file.resolve(strict=True)
    current = json.loads(subprocess.check_output(["docker", "compose", "--env-file", str(env_file), "-f", str(config_path), "config", "--format", "json"], text=True))
    destination = args.state_directory.resolve() / (revision + "-" + datetime.now(timezone.utc).strftime("%Y%m%dT%H%M%S%f"))
    destination.mkdir(parents=True, mode=0o700)
    nginx = destination / "nginx.conf"
    nginx.write_bytes((Path(__file__).resolve().parents[1] / "frontend/nginx.conf").read_bytes())
    candidate, services = release_config(current, args.image_prefix, revision, nginx)
    evidence["services"] = services
    private_json(destination / "previous-compose.json", current)
    private_json(destination / "compose.json", candidate)
    command = ["docker", "compose", "--project-name", "myocontrol", "-f", str(destination / "compose.json")]
    run(command + ["config", "--quiet"])
    run(command + ["pull", *services])
    # Compose's dotenv parsing supplies admin settings without exposing secrets
    # in process arguments or relying on a custom dotenv implementation.
    interpolated = subprocess.check_output(["docker", "compose", "--env-file", str(env_file), "-f", str(config_path), "config", "--environment"], text=True)
    settings = dict(line.split("=", 1) for line in interpolated.splitlines() if "=" in line)
    database = current["services"]["data-protocol"]["environment"]
    migration_environment = {
        "DB_HOST": database["DB_HOST"], "DB_PORT": str(database.get("DB_PORT", "5432")),
        "DB_NAME": database["DB_NAME"], "DB_ADMIN_USER": settings.get("POSTGRES_USER", "thesis_admin"),
        "DB_ADMIN_PASSWORD": settings["POSTGRES_PASSWORD"],
        **{key: settings[key] for key in ("DATA_DB_PASSWORD", "ML_DB_PASSWORD", "RECOGNITION_DB_PASSWORD", "IDENTITY_DB_PASSWORD")},
    }
    migration = {"services": {"migrate": {
        "image": f"{args.image_prefix}/myocontrol-migrator:{revision}",
        "command": ["python", "migrate.py", "--schema-only"],
        "environment": migration_environment,
        "volumes": current["services"]["data-protocol"].get("volumes", []),
    }}, "volumes": current.get("volumes", {})}
    private_json(destination / "migration.json", migration)
    migrate_command = ["docker", "compose", "--project-name", "myocontrol", "-f", str(destination / "migration.json")]
    run(migrate_command + ["pull", "migrate"])
    run(migrate_command + ["run", "--rm", "--no-deps", "migrate"])
    activate(config_path, destination / "compose.json", services, lambda: smoke(args.public_url))
    marker = config_path.parent / "DEPLOYED_COMMIT.next"
    marker.write_text(revision + "\n")
    os.replace(marker, config_path.parent / "DEPLOYED_COMMIT")
    evidence["status"] = "succeeded"


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--revision", required=True)
    parser.add_argument("--image-prefix", required=True)
    parser.add_argument("--config", type=Path, required=True)
    parser.add_argument("--env-file", type=Path, required=True)
    parser.add_argument("--state-directory", type=Path, required=True)
    parser.add_argument("--public-url", required=True)
    args = parser.parse_args(argv)
    evidence = {"revision": args.revision, "started_at": datetime.now(timezone.utc).isoformat(), "status": "failed"}
    try:
        deploy(args, evidence)
    except Exception as error:
        # Commands and resolved Compose data may contain deployment credentials.
        evidence["error_type"] = type(error).__name__
        print("Deployment failed; inspect private server logs and rollback readiness", file=sys.stderr)
        return 1
    finally:
        evidence["finished_at"] = datetime.now(timezone.utc).isoformat()
        Path("deployment-evidence.json").write_text(json.dumps(evidence, indent=2) + "\n")
        print(json.dumps(evidence))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
