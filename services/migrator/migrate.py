"""Apply immutable service migrations and provision isolated database roles."""

import argparse
import hashlib
import os
from pathlib import Path

import psycopg
from psycopg import sql


def required(name):
    value = os.environ.get(name)
    if not value:
        raise RuntimeError(f"{name} is required")
    return value


SERVICES = ("identity", "data_protocol", "ml_experiments", "recognition")
SERVICE_LOGINS = (
    ("identity_service_login", "myocontrol_identity", "IDENTITY_DB_PASSWORD"),
    ("data_service_login", "myocontrol_data", "DATA_DB_PASSWORD"),
    ("ml_service_login", "myocontrol_ml", "ML_DB_PASSWORD"),
    ("recognition_service_login", "myocontrol_recognition", "RECOGNITION_DB_PASSWORD"),
)


def verify_existing_logins(host, port, database):
    """Verify deployed credentials without requiring ADMIN on existing roles."""
    for login, _group, variable in SERVICE_LOGINS:
        if variable == "IDENTITY_DB_PASSWORD" and not os.environ.get(variable):
            continue
        with psycopg.connect(host=host, port=port, dbname=database,
                             user=login, password=required(variable)) as connection:
            with connection.cursor() as cursor:
                cursor.execute("SELECT 1")
                if cursor.fetchone() != (1,):
                    raise RuntimeError("Existing service login verification failed")
        print(f"Verified existing service login: {login}", flush=True)


def apply_migrations(connection, directories, roles_path):
    """One locked transaction; existing files are checksum-checked, never replayed."""
    with connection.transaction():
        with connection.cursor() as cursor:
            cursor.execute("SELECT pg_advisory_xact_lock(546942018234)")
            cursor.execute("""CREATE TABLE IF NOT EXISTS public.service_schema_migrations (
                service text NOT NULL, name text NOT NULL, checksum char(64) NOT NULL,
                applied_at timestamptz NOT NULL DEFAULT CURRENT_TIMESTAMP, PRIMARY KEY (service, name))""")
            for service in SERVICES:
                paths = sorted(Path(directories[service]).glob("*.sql"))
                if not paths:
                    raise RuntimeError(f"No migration files for {service}")
                for path in paths:
                    source = path.read_text(encoding="utf-8").replace("\r\n", "\n")
                    digest = hashlib.sha256(source.encode("utf-8")).hexdigest()
                    cursor.execute("SELECT checksum FROM public.service_schema_migrations WHERE service = %s AND name = %s", (service, path.name))
                    existing = cursor.fetchone()
                    if existing:
                        if existing[0] != digest:
                            raise RuntimeError(f"Applied migration changed: {service}/{path.name}")
                        continue
                    cursor.execute(source, prepare=False)
                    cursor.execute("INSERT INTO public.service_schema_migrations(service, name, checksum) VALUES (%s, %s, %s)", (service, path.name, digest))
                    print(f"Applied {service}/{path.name}", flush=True)
            cursor.execute(Path(roles_path).read_text(encoding="utf-8"), prepare=False)


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--schema-only", action="store_true", help="Apply schema and verify existing service logins without creating logins or changing their passwords")
    args = parser.parse_args(argv)
    migrations = Path("/migrations")
    with psycopg.connect(host=required("DB_HOST"), port=int(os.environ.get("DB_PORT", "5432")),
                         dbname=required("DB_NAME"), user=required("DB_ADMIN_USER"),
                         password=required("DB_ADMIN_PASSWORD")) as connection:
        apply_migrations(connection, {service: migrations / service for service in SERVICES}, migrations / "service_roles.sql")
        if args.schema_only:
            verify_existing_logins(required("DB_HOST"), int(os.environ.get("DB_PORT", "5432")), required("DB_NAME"))
        else:
            provision_logins(connection)
    artifact_root = Path("/signal-data")
    artifact_root.mkdir(parents=True, exist_ok=True)
    os.chown(artifact_root, 65532, 65532)


def provision_logins(connection):
    """Initial deployment only; password rotation is an explicit operation."""
    with connection.transaction():
        with connection.cursor() as cursor:
            for login, group, variable in SERVICE_LOGINS:
                # Identity credentials remain optional for legacy development.
                if variable == "IDENTITY_DB_PASSWORD" and not os.environ.get(variable):
                    continue
                password = required(variable)
                cursor.execute("SELECT rolsuper OR rolcreatedb OR rolcreaterole OR rolreplication FROM pg_roles WHERE rolname = %s", (login,))
                existing = cursor.fetchone()
                if existing and existing[0]:
                    raise RuntimeError(f"Existing login {login} has unexpected privileges")
                if not existing:
                    cursor.execute(sql.SQL("CREATE ROLE {} LOGIN NOSUPERUSER NOCREATEDB NOCREATEROLE NOREPLICATION").format(sql.Identifier(login)))
                cursor.execute(sql.SQL("ALTER ROLE {} LOGIN INHERIT PASSWORD {}").format(sql.Identifier(login), sql.Literal(password)))
                cursor.execute(sql.SQL("GRANT {} TO {}").format(sql.Identifier(group), sql.Identifier(login)))


if __name__ == "__main__":
    main()
