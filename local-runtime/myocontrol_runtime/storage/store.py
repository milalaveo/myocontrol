from contextlib import contextmanager
from datetime import datetime, timezone
import json
import os
from pathlib import Path
import sqlite3
import tempfile
import uuid

from ..signals import canonical, signal_digest
from ..research.annotations import SESSION_FIELDS, validate_annotations


def now():
    return datetime.now(timezone.utc).isoformat()


class Store:
    def __init__(self, directory):
        self.directory = Path(directory).resolve()
        self.directory.mkdir(parents=True, exist_ok=True)
        self.path = self.directory / "recordings.sqlite3"
        with self.connect() as connection:
            if connection.execute("PRAGMA user_version").fetchone()[0] > 3:
                raise ValueError("This profile requires a newer version of MyoControl")
            connection.executescript("""
                PRAGMA journal_mode=WAL;
                CREATE TABLE IF NOT EXISTS recordings (
                    id TEXT PRIMARY KEY, metadata TEXT NOT NULL, participant_key TEXT NOT NULL,
                    purpose TEXT NOT NULL, gesture TEXT, created_at TEXT NOT NULL, ended_at TEXT,
                    status TEXT NOT NULL, sample_count INTEGER NOT NULL DEFAULT 0,
                    sha256 TEXT, reason TEXT, operator_id TEXT
                );
                CREATE TABLE IF NOT EXISTS recording_drafts (
                    recording_id TEXT PRIMARY KEY REFERENCES recordings(id),
                    created_at TEXT NOT NULL
                );
                CREATE TABLE IF NOT EXISTS chunks (
                    recording_id TEXT NOT NULL REFERENCES recordings(id), start_sample INTEGER NOT NULL,
                    samples TEXT NOT NULL, PRIMARY KEY(recording_id,start_sample)
                );
                CREATE TABLE IF NOT EXISTS outbox (
                    id TEXT PRIMARY KEY, recording_id TEXT NOT NULL REFERENCES recordings(id),
                    operator_id TEXT NOT NULL, offset INTEGER NOT NULL, state TEXT NOT NULL DEFAULT 'pending',
                    attempts INTEGER NOT NULL DEFAULT 0, next_attempt REAL NOT NULL DEFAULT 0,
                    error TEXT, receipt TEXT, UNIQUE(recording_id,offset)
                );
            """)
            columns = {
                row["name"] for row in connection.execute("PRAGMA table_info(outbox)")
            }
            if "payload_version" not in columns:
                connection.execute(
                    "ALTER TABLE outbox ADD COLUMN payload_version INTEGER NOT NULL DEFAULT 1"
                )
            if "original_annotations" not in columns:
                connection.execute(
                    "ALTER TABLE outbox ADD COLUMN original_annotations TEXT"
                )
            recording_columns = {
                row["name"]
                for row in connection.execute("PRAGMA table_info(recordings)")
            }
            if "display_name" not in recording_columns:
                connection.execute(
                    "ALTER TABLE recordings ADD COLUMN display_name TEXT"
                )
            connection.execute("PRAGMA user_version=3")
            connection.execute(
                "UPDATE recordings SET status='interrupted', ended_at=?, reason='Runtime stopped before recording completed' WHERE status='recording'",
                (now(),),
            )
            connection.execute(
                "UPDATE outbox SET state='pending' WHERE state='sending'"
            )

    @contextmanager
    def connect(self):
        connection = sqlite3.connect(self.path, timeout=5)
        connection.row_factory = sqlite3.Row
        connection.execute("PRAGMA foreign_keys=ON")
        try:
            with connection:
                yield connection
        finally:
            connection.close()

    def create(
        self,
        metadata,
        participant_key,
        purpose="research",
        gesture=None,
        recording_id=None,
        draft=False,
    ):
        if type(draft) is not bool:
            raise ValueError("Draft flag must be boolean")
        if (
            not isinstance(participant_key, str)
            or not 1 <= len(participant_key.strip()) <= 100
        ):
            raise ValueError("Enter a participant pseudonym (1–100 characters)")
        if purpose not in {"research", "calibration"}:
            raise ValueError("Invalid recording purpose")
        if purpose == "calibration" and gesture not in {
            "rest",
            "fist",
            "finger_spread",
            "wrist_flexion",
            "wrist_extension",
        }:
            raise ValueError("Choose the gesture for this calibration repetition")
        identifier = (
            str(uuid.uuid4()) if recording_id is None else str(uuid.UUID(recording_id))
        )
        with self.connect() as connection:
            connection.execute(
                "INSERT INTO recordings(id,metadata,participant_key,purpose,gesture,created_at,status) VALUES (?,?,?,?,?,?,'recording')",
                (
                    identifier,
                    canonical(metadata),
                    participant_key.strip(),
                    purpose,
                    gesture,
                    now(),
                ),
            )
            if draft:
                connection.execute(
                    "INSERT INTO recording_drafts VALUES (?,?)", (identifier, now())
                )
        return identifier

    def append(self, identifier, start, samples):
        with self.connect() as connection:
            row = connection.execute(
                "SELECT sample_count,status FROM recordings WHERE id=?", (identifier,)
            ).fetchone()
            if (
                row is None
                or row["status"] != "recording"
                or row["sample_count"] != start
            ):
                raise ValueError("Recording continuity check failed")
            connection.execute(
                "INSERT INTO chunks VALUES (?,?,?)",
                (identifier, start, canonical(samples)),
            )
            connection.execute(
                "UPDATE recordings SET sample_count=sample_count+? WHERE id=?",
                (len(samples), identifier),
            )

    def get(self, identifier):
        with self.connect() as connection:
            row = connection.execute(
                "SELECT r.*,EXISTS(SELECT 1 FROM recording_drafts d WHERE d.recording_id=r.id) AS is_draft FROM recordings r WHERE r.id=?",
                (identifier,),
            ).fetchone()
        if row is None:
            raise ValueError("Local recording not found")
        return {
            **dict(row),
            "is_draft": bool(row["is_draft"]),
            "metadata": json.loads(row["metadata"]),
        }

    def list(self):
        with self.connect() as connection:
            ids = [
                row[0]
                for row in connection.execute(
                    "SELECT id FROM recordings WHERE NOT EXISTS(SELECT 1 FROM recording_drafts d WHERE d.recording_id=recordings.id) ORDER BY created_at DESC LIMIT 200"
                )
            ]
        return [self.get(identifier) for identifier in ids]

    def require_saved(self, identifier):
        row = self.get(identifier)
        if row["is_draft"]:
            raise ValueError("Save or discard this recording draft first")
        return row

    def drafts(self, limit=50, offset=0):
        if (
            type(limit) is not int
            or not 1 <= limit <= 200
            or type(offset) is not int
            or not 0 <= offset <= 1000000
        ):
            raise ValueError("Invalid draft page range")
        with self.connect() as connection:
            total = connection.execute(
                "SELECT count(*) FROM recording_drafts"
            ).fetchone()[0]
            ids = connection.execute(
                "SELECT recording_id FROM recording_drafts ORDER BY created_at DESC,recording_id LIMIT ? OFFSET ?",
                (limit, offset),
            ).fetchall()
        return {
            "items": [self.get(row[0]) for row in ids],
            "total": total,
            "next_offset": offset + limit if offset + limit < total else None,
        }

    def save_draft(self, identifier, name=None):
        if name is not None and (
            not isinstance(name, str) or not 1 <= len(name.strip()) <= 160
        ):
            raise ValueError("Recording name must contain 1-160 characters")
        row = self.get(identifier)
        if not row["is_draft"]:
            raise ValueError("Recording draft not found")
        if row["status"] == "recording":
            raise ValueError("Stop recording before saving its draft")
        if row["sample_count"] == 0:
            raise ValueError("This draft contains no samples; discard it")
        digest = signal_digest(row["metadata"], self.chunks(identifier))
        if row["sha256"] is not None and row["sha256"] != digest:
            raise ValueError("Draft signal checksum mismatch; retained for recovery")
        with self.connect() as connection:
            connection.execute(
                "UPDATE recordings SET sha256=?,display_name=? WHERE id=? AND status!='recording' AND EXISTS(SELECT 1 FROM recording_drafts d WHERE d.recording_id=recordings.id)",
                (
                    digest,
                    name.strip() if name is not None else row.get("display_name"),
                    identifier,
                ),
            )
            removed = connection.execute(
                "DELETE FROM recording_drafts WHERE recording_id=?", (identifier,)
            )
            if removed.rowcount != 1:
                raise ValueError("Recording draft changed while saving")
        return self.get(identifier)

    def discard_draft(self, identifier):
        with self.connect() as connection:
            row = connection.execute(
                "SELECT r.status FROM recordings r JOIN recording_drafts d ON d.recording_id=r.id WHERE r.id=?",
                (identifier,),
            ).fetchone()
            if row is None:
                raise ValueError("Recording draft not found")
            if row["status"] == "recording":
                raise ValueError("Stop recording before discarding its draft")
            if connection.execute(
                "SELECT 1 FROM outbox WHERE recording_id=?", (identifier,)
            ).fetchone():
                raise ValueError("A queued recording cannot be discarded as a draft")
            connection.execute("DELETE FROM chunks WHERE recording_id=?", (identifier,))
            connection.execute(
                "DELETE FROM recording_drafts WHERE recording_id=?", (identifier,)
            )
            connection.execute("DELETE FROM recordings WHERE id=?", (identifier,))
        return {"id": identifier, "discarded": True}

    def chunks(self, identifier):
        with self.connect() as connection:
            cursor = connection.execute(
                "SELECT samples FROM chunks WHERE recording_id=? ORDER BY start_sample",
                (identifier,),
            )
            for row in cursor:
                yield json.loads(row[0])

    def page(self, limit=50, offset=0, search=""):
        if (
            type(limit) is not int
            or not 1 <= limit <= 200
            or type(offset) is not int
            or not 0 <= offset <= 1000000
        ):
            raise ValueError("Invalid page range")
        if not isinstance(search, str) or len(search) > 160:
            raise ValueError("Search must contain at most 160 characters")
        where = "NOT EXISTS(SELECT 1 FROM recording_drafts d WHERE d.recording_id=recordings.id) AND instr(lower(id || ' ' || participant_key || ' ' || coalesce(display_name,'') || ' ' || coalesce(gesture,'') || ' ' || metadata),lower(?))>0"
        with self.connect() as connection:
            total = connection.execute(
                f"SELECT count(*) FROM recordings WHERE {where}", (search,)
            ).fetchone()[0]
            ids = connection.execute(
                f"SELECT id FROM recordings WHERE {where} ORDER BY created_at DESC,id LIMIT ? OFFSET ?",
                (search, limit, offset),
            ).fetchall()
        return {
            "items": [self.get(row[0]) for row in ids],
            "total": total,
            "next_offset": offset + limit if offset + limit < total else None,
        }

    def finish(self, identifier, status, reason):
        if status not in {"completed", "stopped", "failed", "interrupted"}:
            raise ValueError("Invalid terminal recording status")
        row = self.get(identifier)
        digest = signal_digest(row["metadata"], self.chunks(identifier))
        with self.connect() as connection:
            connection.execute(
                "UPDATE recordings SET status=?, ended_at=?, reason=?, sha256=? WHERE id=? AND status='recording'",
                (status, now(), reason, digest, identifier),
            )
        return self.get(identifier)

    def export(self, identifier, destination):
        row = self.get(identifier)
        if row["is_draft"]:
            raise ValueError("Save this recording draft before exporting")
        if row["status"] == "recording":
            raise ValueError("Stop recording before exporting")
        path = Path(destination)
        descriptor, temporary_name = tempfile.mkstemp(
            prefix=".myocontrol-", suffix=".partial", dir=path.parent
        )
        os.close(descriptor)
        temporary = Path(temporary_name)
        header = {
            "format": "myocontrol-signal-v1",
            **row["metadata"],
            "recording_id": identifier,
            "participant_key": row["participant_key"],
            "purpose": row["purpose"],
            "gesture": row["gesture"],
            "status": row["status"],
            "original_sha256": row["sha256"],
        }
        with self.connect() as connection:
            has_annotations = connection.execute(
                "SELECT 1 FROM sqlite_master WHERE type='table' AND name='research_entities'"
            ).fetchone()
            annotation = (
                connection.execute(
                    "SELECT body FROM research_entities WHERE collection='annotations' AND id=?",
                    (identifier,),
                ).fetchone()
                if has_annotations
                else None
            )
        if annotation:
            details = json.loads(annotation["body"])
            header["segments"] = details.get("segments", [])
            for field in (
                "session_id",
                "original_recording_id",
                "original_participant_key",
            ):
                if field in details:
                    header[field] = details[field]
        try:
            with temporary.open("w", encoding="utf-8") as output:
                output.write(canonical(header)[:-1] + ',"samples":[')
                first = True
                for chunk in self.chunks(identifier):
                    for sample in chunk:
                        if not first:
                            output.write(",")
                        output.write(canonical(sample))
                        first = False
                output.write("]}")
                output.flush()
                os.fsync(output.fileno())
            os.replace(temporary, path)
        finally:
            temporary.unlink(missing_ok=True)
        return {"id": identifier, "sample_count": row["sample_count"]}

    def queue(self, identifier, operator_id):
        row = self.require_saved(identifier)
        if row["status"] not in {"completed", "stopped"} or row["sample_count"] == 0:
            raise ValueError(
                "Only completed or stopped nonempty recordings can be synchronized"
            )
        if row["operator_id"] and row["operator_id"] != operator_id:
            raise ValueError("This recording belongs to a different operator")
        with self.connect() as connection:
            connection.execute(
                "UPDATE recordings SET operator_id=? WHERE id=?",
                (operator_id, identifier),
            )
            annotations = None
            if connection.execute(
                "SELECT 1 FROM sqlite_master WHERE type='table' AND name='research_entities'"
            ).fetchone():
                value = connection.execute(
                    "SELECT body FROM research_entities WHERE collection='annotations' AND id=?",
                    (identifier,),
                ).fetchone()
                if value:
                    annotation = json.loads(value["body"])
                    annotations = {"segments": annotation.get("segments", [])}
                    if annotation.get("session_id"):
                        session = connection.execute(
                            "SELECT body FROM research_entities WHERE collection='sessions' AND id=?",
                            (annotation["session_id"],),
                        ).fetchone()
                        if session:
                            descriptor = json.loads(session["body"])
                            # Imported partial sessions retain original membership independently of local cache IDs.
                            descriptor = descriptor.get(
                                "original_descriptor", descriptor
                            )
                            if set(SESSION_FIELDS) <= set(descriptor):
                                annotations["session"] = {
                                    key: descriptor[key] for key in SESSION_FIELDS
                                }
                    annotations = validate_annotations(
                        annotations,
                        row["sample_count"],
                        identifier,
                        row["participant_key"],
                    )
            for offset in range(0, row["sample_count"], 10000):
                local_id = str(uuid.uuid5(uuid.UUID(identifier), f"samples:{offset}"))
                connection.execute(
                    "INSERT INTO outbox(id,recording_id,operator_id,offset,payload_version,original_annotations) VALUES (?,?,?,?,3,?) ON CONFLICT(recording_id,offset) DO NOTHING",
                    (
                        local_id,
                        identifier,
                        operator_id,
                        offset,
                        canonical(annotations) if annotations is not None else None,
                    ),
                )

    def upload_body(self, entry):
        row = self.get(entry["recording_id"])
        samples, position = [], 0
        for chunk in self.chunks(row["id"]):
            end = position + len(chunk)
            if end > entry["offset"] and position < entry["offset"] + 10000:
                samples.extend(
                    chunk[
                        max(0, entry["offset"] - position) : entry["offset"]
                        + 10000
                        - position
                    ]
                )
            position = end
            if position >= entry["offset"] + 10000:
                break
        return {
            "local_recording_id": entry["id"],
            "participant_key": row["participant_key"],
            **row["metadata"],
            "original_signal_key": row["id"],
            "original_sha256": row["sha256"],
            "original_start_sample": entry["offset"],
            **(
                {
                    "original_sample_count": row["sample_count"],
                    "original_recording_status": row["status"],
                }
                if entry.get("payload_version", 1) >= 2
                else {}
            ),
            **(
                {"original_annotations": json.loads(entry["original_annotations"])}
                if entry.get("payload_version", 1) >= 3
                and entry.get("original_annotations") is not None
                else {}
            ),
            "samples": samples,
            "purpose": row["purpose"],
            "gesture_code": row["gesture"],
        }

    def pending(self, operator_id, timestamp):
        with self.connect() as connection:
            row = connection.execute(
                "SELECT * FROM outbox WHERE operator_id=? AND state='pending' AND next_attempt<=? ORDER BY rowid LIMIT 1",
                (operator_id, timestamp),
            ).fetchone()
        return dict(row) if row else None

    def update_outbox(
        self, identifier, state, attempts, next_attempt=0, error=None, receipt=None
    ):
        with self.connect() as connection:
            connection.execute(
                "UPDATE outbox SET state=?,attempts=?,next_attempt=?,error=?,receipt=? WHERE id=?",
                (
                    state,
                    attempts,
                    next_attempt,
                    error,
                    canonical(receipt) if receipt else None,
                    identifier,
                ),
            )

    def outbox(self, operator_id=None):
        with self.connect() as connection:
            rows = (
                connection.execute(
                    "SELECT * FROM outbox WHERE operator_id=? ORDER BY rowid DESC LIMIT 200",
                    (operator_id,),
                ).fetchall()
                if operator_id
                else []
            )
        return [
            {
                **dict(row),
                "receipt": json.loads(row["receipt"]) if row["receipt"] else None,
            }
            for row in rows
        ]

    def retry(self, operator_id):
        with self.connect() as connection:
            connection.execute(
                "UPDATE outbox SET state='pending',next_attempt=0,error=NULL WHERE operator_id=? AND state IN ('pending','auth_required')",
                (operator_id,),
            )
