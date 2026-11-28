"""Additive SQLite research persistence, separate from acquisition storage."""

import json
import time
import uuid

from ..signals import canonical
from ..storage.store import now

COLLECTIONS = {"datasets", "runs", "models", "results", "annotations", "sessions"}


class ResearchStore:
    def __init__(self, store):
        self.store = store
        with store.connect() as connection:
            connection.executescript("""
                CREATE TABLE IF NOT EXISTS research_entities (
                    collection TEXT NOT NULL, id TEXT NOT NULL, body TEXT NOT NULL,
                    created_at TEXT NOT NULL, PRIMARY KEY(collection,id)
                );
                CREATE TABLE IF NOT EXISTS research_publications (
                    id TEXT PRIMARY KEY, run_id TEXT NOT NULL UNIQUE,
                    operator_id TEXT NOT NULL, state TEXT NOT NULL DEFAULT 'pending',
                    attempts INTEGER NOT NULL DEFAULT 0, next_attempt REAL NOT NULL DEFAULT 0,
                    error TEXT, receipt TEXT
                );
            """)

    def recover_interrupted(self):
        with self.store.connect() as connection:
            connection.execute(
                "UPDATE research_publications SET state='pending' WHERE state='sending'"
            )
            rows = connection.execute(
                "SELECT id,body FROM research_entities WHERE collection='runs'"
            ).fetchall()
            for row in rows:
                body = json.loads(row["body"])
                if body["status"] in {"queued", "running"}:
                    body.update(
                        status="interrupted",
                        completed_at=now(),
                        error="Runtime stopped during execution",
                    )
                    connection.execute(
                        "UPDATE research_entities SET body=? WHERE collection='runs' AND id=?",
                        (canonical(body), row["id"]),
                    )
            sessions = connection.execute(
                "SELECT id,body FROM research_entities WHERE collection='sessions'"
            ).fetchall()
            for row in sessions:
                body = json.loads(row["body"])
                if body["status"] == "running":
                    body.update(
                        status="interrupted",
                        phase="interrupted",
                        completed_at=now(),
                        message="Runtime stopped during guided recording",
                    )
                    connection.execute(
                        "UPDATE research_entities SET body=? WHERE collection='sessions' AND id=?",
                        (canonical(body), row["id"]),
                    )

    def retry_publications(self, operator_id):
        with self.store.connect() as connection:
            connection.execute(
                "UPDATE research_publications SET state='pending',next_attempt=0 WHERE operator_id=? AND state IN ('auth_required','pending')",
                (operator_id,),
            )

    def put(self, collection, body, *, replace=False):
        if collection not in COLLECTIONS:
            raise ValueError("Unknown research collection")
        uuid.UUID(body["id"])
        with self.store.connect() as connection:
            existing = connection.execute(
                "SELECT body FROM research_entities WHERE collection=? AND id=?",
                (collection, body["id"]),
            ).fetchone()
            if existing and not replace:
                if json.loads(existing["body"]) != body:
                    raise ValueError("Saved research identity cannot be overwritten")
                return
            connection.execute(
                "INSERT INTO research_entities VALUES (?,?,?,?) ON CONFLICT(collection,id) DO UPDATE SET body=excluded.body",
                (
                    collection,
                    body["id"],
                    canonical(body),
                    body.get("created_at", now()),
                ),
            )

    def get(self, collection, identifier):
        if collection not in COLLECTIONS:
            raise ValueError("Unknown research collection")
        with self.store.connect() as connection:
            row = connection.execute(
                "SELECT body FROM research_entities WHERE collection=? AND id=?",
                (collection, identifier),
            ).fetchone()
        if row is None:
            raise ValueError("Research item not found")
        return json.loads(row["body"])

    def list(self, collection):
        if collection not in COLLECTIONS:
            raise ValueError("Unknown research collection")
        with self.store.connect() as connection:
            return [
                json.loads(row[0])
                for row in connection.execute(
                    "SELECT body FROM research_entities WHERE collection=? ORDER BY created_at DESC,id LIMIT 200",
                    (collection,),
                )
            ]

    def find(self, collection, **fields):
        if collection not in COLLECTIONS:
            raise ValueError("Unknown research collection")
        with self.store.connect() as connection:
            for row in connection.execute(
                "SELECT body FROM research_entities WHERE collection=? ORDER BY created_at DESC,id",
                (collection,),
            ):
                body = json.loads(row[0])
                if all(body.get(key) == value for key, value in fields.items()):
                    return body
        return None

    def page(self, collection, limit=50, offset=0, search=""):
        if collection not in {"datasets", "runs", "models", "results"}:
            raise ValueError("Unknown research collection")
        if (
            type(limit) is not int
            or not 1 <= limit <= 200
            or type(offset) is not int
            or not 0 <= offset <= 1000000
        ):
            raise ValueError("Invalid page range")
        if not isinstance(search, str) or len(search) > 160:
            raise ValueError("Search must contain at most 160 characters")
        where = "collection=? AND instr(lower(body),lower(?))>0"
        with self.store.connect() as connection:
            total = connection.execute(
                f"SELECT count(*) FROM research_entities WHERE {where}",
                (collection, search),
            ).fetchone()[0]
            rows = connection.execute(
                f"SELECT body FROM research_entities WHERE {where} ORDER BY created_at DESC,id LIMIT ? OFFSET ?",
                (collection, search, limit, offset),
            ).fetchall()
        return {
            "items": [json.loads(row[0]) for row in rows],
            "total": total,
            "next_offset": offset + limit if offset + limit < total else None,
        }

    def queue_publication(self, run_id, operator_id):
        self.get("runs", run_id)
        uuid.UUID(operator_id)
        with self.store.connect() as connection:
            row = connection.execute(
                "SELECT * FROM research_publications WHERE run_id=?", (run_id,)
            ).fetchone()
            if row and row["operator_id"] != operator_id:
                raise ValueError(
                    "This research publication belongs to another operator"
                )
            connection.execute(
                "INSERT INTO research_publications(id,run_id,operator_id) VALUES (?,?,?) ON CONFLICT(run_id) DO NOTHING",
                (run_id, run_id, operator_id),
            )
        return self.publication_entries(operator_id)

    def pending_publication(self, operator_id, timestamp=None):
        with self.store.connect() as connection:
            row = connection.execute(
                "SELECT * FROM research_publications WHERE operator_id=? AND state='pending' AND next_attempt<=? ORDER BY rowid LIMIT 1",
                (operator_id, time.time() if timestamp is None else timestamp),
            ).fetchone()
        return dict(row) if row else None

    def update_publication(
        self, identifier, state, attempts, next_attempt=0, error=None, receipt=None
    ):
        if state not in {
            "pending",
            "sending",
            "synced",
            "auth_required",
            "conflict",
            "rejected",
        }:
            raise ValueError("Invalid publication state")
        with self.store.connect() as connection:
            connection.execute(
                "UPDATE research_publications SET state=?,attempts=?,next_attempt=?,error=?,receipt=? WHERE id=?",
                (
                    state,
                    attempts,
                    next_attempt,
                    error,
                    canonical(receipt) if receipt else None,
                    identifier,
                ),
            )

    def publication_entries(self, operator_id):
        with self.store.connect() as connection:
            rows = connection.execute(
                "SELECT * FROM research_publications WHERE operator_id=? ORDER BY rowid DESC LIMIT 200",
                (operator_id,),
            ).fetchall()
        return [
            {
                **dict(row),
                "receipt": json.loads(row["receipt"]) if row["receipt"] else None,
            }
            for row in rows
        ]
