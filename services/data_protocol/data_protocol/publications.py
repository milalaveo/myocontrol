import hashlib
import hmac
import json
import os
from datetime import datetime
from typing import Literal
from uuid import UUID, uuid4

from fastapi import APIRouter, Depends, Header, HTTPException, Query
from fastapi.security import APIKeyHeader
from pydantic import BaseModel, ConfigDict, Field, FiniteFloat, model_validator
from sqlalchemy import text
from sqlalchemy.orm import Session

from .annotations import OriginalAnnotations, validate_annotations
from .db import get_session
from .storage import read_signal, save_signal

router = APIRouter(prefix="/v1/client-recordings", tags=["desktop publications"])
key = APIKeyHeader(name="X-Cloud-Key", scheme_name="GatewayKey", auto_error=False)


def actor(
    x_cloud_key: str | None = Depends(key),
    x_operator_id: UUID | None = Header(default=None),
    x_client_id: UUID | None = Header(default=None),
):
    secret = os.environ.get("CLOUD_INTERNAL_KEY", "")
    if len(secret) < 32:
        raise HTTPException(503, "Desktop publication is not configured")
    if (
        not hmac.compare_digest(secret.encode(), (x_cloud_key or "").encode())
        or x_operator_id is None
    ):
        raise HTTPException(401, "Trusted desktop gateway context required")
    return {"operator": x_operator_id, "client": x_client_id}


class ClientRecordingCreate(BaseModel):
    model_config = ConfigDict(extra="forbid")
    local_recording_id: UUID
    participant_key: str = Field(min_length=1, max_length=100)
    sample_rate_hz: FiniteFloat = Field(ge=1, le=100000)
    channel_map: list[int] = Field(min_length=4, max_length=4)
    samples: list[list[FiniteFloat]] = Field(min_length=1, max_length=10000)
    source_kind: Literal["synthetic", "dataset", "device"]
    source_name: str = Field(min_length=1, max_length=120)
    source_version: str = Field(min_length=1, max_length=120)
    units: str = Field(min_length=1, max_length=120)
    original_signal_key: str = Field(min_length=1, max_length=120)
    original_sha256: str = Field(pattern="^[0-9a-f]{64}$")
    original_start_sample: int = Field(ge=0)
    original_sample_count: int | None = Field(default=None, ge=1, le=100000000)
    original_recording_status: Literal["completed", "stopped"] | None = None
    original_annotations: OriginalAnnotations | None = None
    purpose: Literal["research", "calibration"] = "research"
    gesture_code: str | None = Field(default=None, pattern="^[A-Za-z0-9_-]{1,100}$")

    @model_validator(mode="after")
    def validate_recording(self):
        if self.channel_map != [0, 1, 2, 3] or self.sample_rate_hz != 1000:
            raise ValueError("New recordings require A1?A4 in order at 1000 Hz")
        if self.units not in (
            {"ADC counts"}
            if self.source_kind == "device"
            else {"ADC counts", "dataset-native"}
        ):
            raise ValueError("Unsupported units for new four-channel recordings")
        if (
            self.original_recording_status is not None
            and self.original_sample_count is None
        ):
            raise ValueError(
                "Original recording status requires its total sample count"
            )
        if (
            self.original_sample_count is not None
            and self.original_start_sample + len(self.samples)
            > self.original_sample_count
        ):
            raise ValueError("Uploaded samples exceed the original recording length")
        if self.original_annotations is not None:
            if self.original_sample_count is None:
                raise ValueError("Original annotations require total sample count")
            validate_annotations(
                self.original_annotations.model_dump(exclude_none=True),
                self.original_sample_count,
                self.original_signal_key,
                self.participant_key,
            )
            if self.gesture_code is not None and any(
                segment.gesture != self.gesture_code
                for segment in self.original_annotations.segments
            ):
                raise ValueError("Whole-record gesture conflicts with original labels")
        if len(set(self.channel_map)) != len(self.channel_map) or any(
            c < 0 or c > 11 for c in self.channel_map
        ):
            raise ValueError(
                "Channel mapping must contain unique source channel indices"
            )
        if any(len(row) != len(self.channel_map) for row in self.samples):
            raise ValueError("Sample width must match channel mapping")
        if self.purpose == "calibration" and self.gesture_code is None:
            raise ValueError("Calibration recordings require a gesture label")
        if any(
            not value.strip()
            for value in (
                self.participant_key,
                self.source_name,
                self.source_version,
                self.units,
                self.original_signal_key,
            )
        ):
            raise ValueError("Source identity fields must not be blank")
        return self


class PublicationReceipt(BaseModel):
    id: UUID
    recording_id: UUID
    local_recording_id: UUID
    payload_sha256: str
    received_at: datetime


class OwnedRecording(BaseModel):
    id: UUID
    local_recording_id: UUID
    sample_rate_hz: float
    sample_count: int
    channel_count: int
    artifact_sha256: str
    source_kind: str
    source_name: str
    source_version: str
    source_participant_key: str
    original_signal_key: str
    original_sha256: str
    original_start_sample: int
    original_end_sample: int
    channel_map: list[int]
    units: str
    received_at: datetime


class OwnedRecordingPage(BaseModel):
    items: list[OwnedRecording]
    next_offset: int | None


class OwnedSignal(BaseModel):
    sample_rate_hz: float
    channel_map: list[int]
    units: str
    source_kind: str
    source_name: str
    source_version: str
    samples: list[list[float]]


RECEIPT = "SELECT id,recording_id,local_recording_id,payload_sha256,received_at FROM data_protocol.client_publications WHERE operator_id=:operator AND local_recording_id=:local"
OWNED = """SELECT r.id,c.local_recording_id,r.sample_rate_hz,r.sample_count,r.channel_count,r.artifact_sha256,
    p.source_kind,p.source_name,p.source_version,p.source_participant_key,p.original_signal_key,p.original_sha256,
    p.original_start_sample,p.original_end_sample,p.channel_map,p.units,c.received_at
    FROM data_protocol.client_publications c JOIN data_protocol.recordings r ON r.id=c.recording_id
    JOIN data_protocol.recording_provenance p ON p.recording_id=r.id WHERE c.operator_id=:operator"""


@router.post("", status_code=201, response_model=PublicationReceipt)
def publish(
    body: ClientRecordingCreate,
    owner=Depends(actor),
    session: Session = Depends(get_session),
):
    if owner["client"] is None:
        raise HTTPException(403, "Desktop client context required for publication")
    # Keep the v1/v2 top-level default/null policy stable for existing receipts.
    # New annotation optionals must preserve their actual wire presence: adding
    # session:null would change the digest of a frozen v3 desktop outbox entry.
    payload_body = body.model_dump(
        mode="json",
        exclude_none=False,
        exclude={
            key
            for key in (
                "original_sample_count",
                "original_recording_status",
                "original_annotations",
            )
            if getattr(body, key) is None
        },
    )
    if body.original_annotations is not None:
        payload_body["original_annotations"] = body.original_annotations.model_dump(
            mode="json", exclude_unset=True
        )
    payload = json.dumps(
        payload_body, sort_keys=True, separators=(",", ":"), allow_nan=False
    )
    digest = hashlib.sha256(payload.encode()).hexdigest()
    values = {**owner, "local": body.local_recording_id}
    session.execute(
        text("SELECT pg_advisory_xact_lock(hashtextextended(:key,0))"),
        {"key": str(owner["operator"]) + ":original:" + body.original_signal_key},
    )
    session.execute(
        text("SELECT pg_advisory_xact_lock(hashtextextended(:key,0))"),
        {"key": str(owner["operator"]) + ":" + str(body.local_recording_id)},
    )
    existing = session.execute(text(RECEIPT), values).mappings().one_or_none()
    if existing:
        if existing["payload_sha256"] != digest:
            raise HTTPException(
                409, "Local recording identity conflicts with a previous publication"
            )
        return dict(existing)
    previous = (
        session.execute(
            text(
                """SELECT p.*,r.sample_rate_hz FROM data_protocol.recording_provenance p
        JOIN data_protocol.recordings r ON r.id=p.recording_id
        WHERE p.operator_id=:operator AND p.original_signal_key=:signal LIMIT 1"""
            ),
            {**owner, "signal": body.original_signal_key},
        )
        .mappings()
        .one_or_none()
    )
    if previous and any(
        previous[key] != value
        for key, value in {
            "original_sha256": body.original_sha256,
            "source_participant_key": body.participant_key,
            "source_kind": body.source_kind,
            "source_name": body.source_name,
            "source_version": body.source_version,
            "units": body.units,
            "channel_map": body.channel_map,
            "sample_rate_hz": body.sample_rate_hz,
        }.items()
    ):
        raise HTTPException(
            409, "Original recording identity conflicts with uploaded parts"
        )
    overlap = session.execute(
        text("""SELECT 1 FROM data_protocol.recording_provenance
        WHERE operator_id=:operator AND original_signal_key=:signal
        AND original_start_sample < :end AND original_end_sample > :start LIMIT 1"""),
        {
            **owner,
            "signal": body.original_signal_key,
            "start": body.original_start_sample,
            "end": body.original_start_sample + len(body.samples),
        },
    ).first()
    if overlap:
        raise HTTPException(409, "Recording part overlaps a previously uploaded part")
    frozen_metadata = (
        session.execute(
            text(
                """SELECT original_recording_status,original_annotations FROM data_protocol.client_recording_metadata
        WHERE operator_id=:operator AND original_signal_key=:signal"""
            ),
            {**owner, "signal": body.original_signal_key},
        )
        .mappings()
        .one_or_none()
    )
    annotations = (
        body.original_annotations.model_dump(exclude_none=True)
        if body.original_annotations is not None
        else None
    )
    if (
        frozen_metadata is not None
        and frozen_metadata["original_annotations"] != annotations
    ) or (previous is not None and frozen_metadata is None and annotations is not None):
        raise HTTPException(409, "Original annotations conflict with a previous upload")
    if (
        frozen_metadata is not None
        and frozen_metadata["original_recording_status"]
        != body.original_recording_status
    ) or (
        previous is not None
        and frozen_metadata is None
        and body.original_recording_status is not None
    ):
        raise HTTPException(
            409, "Original recording status conflicts with a previous upload"
        )
    if body.original_sample_count is not None:
        metadata_values = {
            **owner,
            "signal": body.original_signal_key,
            "count": body.original_sample_count,
            "status": body.original_recording_status,
            "annotations": (
                json.dumps(annotations, sort_keys=True, separators=(",", ":"))
                if annotations is not None
                else None
            ),
        }
        session.execute(
            text("""INSERT INTO data_protocol.client_recording_metadata
            (operator_id,original_signal_key,original_sample_count,original_recording_status,original_annotations)
            VALUES (:operator,:signal,:count,:status,CAST(:annotations AS jsonb))
            ON CONFLICT DO NOTHING"""),
            metadata_values,
        )
        metadata = (
            session.execute(
                text(
                    """SELECT original_sample_count,original_recording_status,original_annotations FROM data_protocol.client_recording_metadata
            WHERE operator_id=:operator AND original_signal_key=:signal"""
                ),
                metadata_values,
            )
            .mappings()
            .one()
        )
        if (
            metadata["original_annotations"] != annotations
            or metadata["original_sample_count"] != body.original_sample_count
            or metadata["original_recording_status"] != body.original_recording_status
        ):
            raise HTTPException(
                409,
                "Original recording length or status conflicts with a previous upload",
            )
    participant_name = (
        "desktop_"
        + hashlib.sha256(
            (str(owner["operator"]) + ":" + body.participant_key).encode()
        ).hexdigest()
    )
    participant = session.execute(
        text(
            "INSERT INTO data_protocol.participants(id,pseudonym) VALUES (:id,:name) ON CONFLICT(pseudonym) DO NOTHING RETURNING id"
        ),
        {"id": uuid4(), "name": participant_name},
    ).scalar_one_or_none()
    if participant is None:
        participant = session.execute(
            text("SELECT id FROM data_protocol.participants WHERE pseudonym=:name"),
            {"name": participant_name},
        ).scalar_one()
    artifact = json.dumps(
        {
            "format": "desktop-signal-v1",
            "sample_rate_hz": body.sample_rate_hz,
            "samples": body.samples,
        },
        sort_keys=True,
        separators=(",", ":"),
        allow_nan=False,
    ).encode()
    checksum = save_signal(artifact)
    recording = uuid4()
    session.execute(
        text(
            """INSERT INTO data_protocol.recordings(id,participant_id,sample_rate_hz,sample_count,artifact_sha256,channel_count)
        VALUES (:id,:participant,:rate,:count,:sha,:channels)"""
        ),
        {
            "id": recording,
            "participant": participant,
            "rate": body.sample_rate_hz,
            "count": len(body.samples),
            "sha": checksum,
            "channels": len(body.channel_map),
        },
    )
    session.execute(
        text(
            """INSERT INTO data_protocol.recording_provenance(recording_id,operator_id,source_kind,source_name,source_version,
        source_participant_key,original_signal_key,original_sha256,original_start_sample,original_end_sample,channel_map,units,identity_method_version)
        VALUES (:recording,:operator,:kind,:name,:version,:participant,:signal,:sha,:start,:end,CAST(:map AS jsonb),:units,'local-samples-v1')"""
        ),
        {
            "recording": recording,
            "operator": owner["operator"],
            "kind": body.source_kind,
            "name": body.source_name,
            "version": body.source_version,
            "participant": body.participant_key,
            "signal": body.original_signal_key,
            "sha": body.original_sha256,
            "start": body.original_start_sample,
            "end": body.original_start_sample + len(body.samples),
            "map": json.dumps(body.channel_map),
            "units": body.units,
        },
    )
    if body.gesture_code:
        session.execute(
            text(
                """INSERT INTO data_protocol.labelled_segments(id,recording_id,gesture_code,repetition_key,start_sample,end_sample)
            VALUES (:id,:recording,:gesture,:repetition,0,:end)"""
            ),
            {
                "id": uuid4(),
                "recording": recording,
                "gesture": body.gesture_code,
                "repetition": body.original_signal_key,
                "end": len(body.samples),
            },
        )
    session.execute(
        text(
            """INSERT INTO data_protocol.client_publications(operator_id,client_id,local_recording_id,recording_id,payload_sha256)
        VALUES (:operator,:client,:local,:recording,:sha)"""
        ),
        {**values, "recording": recording, "sha": digest},
    )
    receipt = dict(session.execute(text(RECEIPT), values).mappings().one())
    session.commit()
    return receipt


@router.get("", response_model=OwnedRecordingPage)
def listing(
    limit: int = Query(default=50, ge=1, le=100),
    offset: int = Query(default=0, ge=0),
    owner=Depends(actor),
    session: Session = Depends(get_session),
):
    rows = list(
        session.execute(
            text(
                OWNED
                + " ORDER BY c.received_at DESC,r.id DESC LIMIT :limit OFFSET :offset"
            ),
            {**owner, "limit": limit + 1, "offset": offset},
        ).mappings()
    )
    return {
        "items": [dict(row) for row in rows[:limit]],
        "next_offset": offset + limit if len(rows) > limit else None,
    }


@router.get("/{recording_id}/signal", response_model=OwnedSignal)
def signal(
    recording_id: UUID, owner=Depends(actor), session: Session = Depends(get_session)
):
    row = (
        session.execute(text(OWNED + " AND r.id=:id"), {**owner, "id": recording_id})
        .mappings()
        .one_or_none()
    )
    if row is None:
        raise HTTPException(404, "Recording not found")
    try:
        payload = json.loads(read_signal(row["artifact_sha256"]))
    except (OSError, ValueError):
        raise HTTPException(503, "Signal artifact missing or invalid") from None
    return {
        "sample_rate_hz": row["sample_rate_hz"],
        "samples": payload["samples"],
        **{
            key: row[key]
            for key in (
                "channel_map",
                "units",
                "source_kind",
                "source_name",
                "source_version",
            )
        },
    }
