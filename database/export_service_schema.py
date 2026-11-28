"""Export portable service DDL and migration bookkeeping, never research rows."""

import argparse
import os
from pathlib import Path
import subprocess

import psycopg
from psycopg import sql
from psycopg.conninfo import conninfo_to_dict

ROOT = Path(__file__).resolve().parents[1]
SCHEMAS = ("identity", "data_protocol", "ml_experiments", "recognition")


def export(dsn, pg_dump):
    # Pass connection credentials through libpq environment, not command arguments.
    options = conninfo_to_dict(dsn)
    environment = os.environ.copy()
    for key, variable in (
        ("host", "PGHOST"), ("port", "PGPORT"), ("user", "PGUSER"),
        ("password", "PGPASSWORD"), ("dbname", "PGDATABASE"),
        ("sslmode", "PGSSLMODE"),
    ):
        if key in options:
            environment[variable] = options[key]
    flags = [pg_dump, "--schema-only", "--no-owner", "--no-privileges",
             "--restrict-key=MyoControlServiceSchemaV1"]
    service = subprocess.run(
        flags + ["--schema=" + schema for schema in SCHEMAS],
        env=environment, capture_output=True, text=True, check=True,
    ).stdout
    ledger = subprocess.run(
        flags + ["--table=public.service_schema_migrations"],
        env=environment, capture_output=True, text=True, check=True,
    ).stdout
    with psycopg.connect(dsn) as connection:
        rows = connection.execute(
            "SELECT service, name, checksum FROM public.service_schema_migrations "
            "ORDER BY service, name"
        ).fetchall()
        inserts = [sql.SQL(
            "INSERT INTO public.service_schema_migrations "
            "(service,name,checksum,applied_at) VALUES ({},{},{},'1970-01-01T00:00:00Z');"
        ).format(*(sql.Literal(value) for value in row)).as_string(connection)
                   for row in rows]
    return (
        "-- Portable service DDL; ownership and grants are provisioned by service_roles.sql.\n"
        "-- No account/research rows. Ledger timestamps are normalized snapshot metadata.\n"
        + service + "\n" + ledger + "\n" + "\n".join(inserts) + "\n"
    )


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--pg-dump", default="pg_dump", help="PostgreSQL 18+ pg_dump executable")
    parser.add_argument("--output", type=Path, default=ROOT / "database/service_schema.sql")
    args = parser.parse_args()
    dsn = os.environ.get("TEST_DATABASE_URL")
    if not dsn:
        parser.error("Set TEST_DATABASE_URL to the migrated review database")
    args.output.write_text(export(dsn, args.pg_dump), encoding="utf-8", newline="\n")
    print("Exported portable DDL and migration ledger; no account/research rows")


if __name__ == "__main__":
    main()
