"""Owner-scoped original recordings, hiding transport chunks from the product UI."""

import json
import math
from datetime import datetime
from typing import Annotated, Literal

from fastapi import APIRouter, Depends, HTTPException, Path, Query
from pydantic import BaseModel, Field
from sqlalchemy import text
from sqlalchemy.orm import Session

from .annotations import OriginalAnnotations
from .db import get_session
from .publications import actor
from .storage import read_signal

router = APIRouter(prefix="/v1/client-recordings/library", tags=["recording library"])
RecordingKey = Annotated[str, Path(min_length=1, max_length=120)]


class OriginalRecording(BaseModel):
    id: str
    source_participant_key: str
    source_kind: Literal["synthetic", "dataset", "device"]
    source_name: str
    source_version: str
    sample_rate_hz: float
    channel_count: int
    channel_map: list[int]
    units: str
    original_sha256: str
    received_samples: int
    available_end_sample: int
    part_count: int
    received_at: datetime
    original_sample_count: int | None
    original_recording_status: Literal["completed", "stopped"] | None
    completeness: Literal["complete", "partial", "unknown"]
    gesture_codes: list[str] = Field(default_factory=list)


class OriginalRecordingPage(BaseModel):
    items: list[OriginalRecording]
    next_offset: int | None


class RecordingLabel(BaseModel):
    gesture_code: str
    role: Literal["research", "source_train", "calibration", "test"] | None = None
    repetition: int | None = None
    repetition_key: str
    start_sample: int
    end_sample: int


class OriginalRecordingDetail(OriginalRecording):
    original_annotations: OriginalAnnotations | None = None
    segments: list[RecordingLabel]


class PreviewPoint(BaseModel):
    sample: int
    values: list[float]


class OriginalRecordingPreview(BaseModel):
    recording: OriginalRecording
    points: list[PreviewPoint]
    stride: int
    scope: str


class OriginalSignalWindow(BaseModel):
    format: Literal["myocontrol-signal-window-v1"]
    recording_id: str
    start_sample: int
    end_sample: int
    next_start_sample: int | None
    sample_rate_hz: float
    channel_map: list[int]
    units: str
    source_kind: Literal["synthetic", "dataset", "device"]
    source_name: str
    source_version: str
    samples: list[list[float]]


GROUPS = """WITH parts AS (
 SELECT p.*,r.sample_rate_hz,r.channel_count,r.sample_count,c.received_at,
 lag(p.original_end_sample) OVER (PARTITION BY p.original_signal_key ORDER BY p.original_start_sample) previous_end
 FROM data_protocol.recording_provenance p
 JOIN data_protocol.recordings r ON r.id=p.recording_id
 JOIN data_protocol.client_publications c ON c.recording_id=r.id AND c.operator_id=p.operator_id
 WHERE p.operator_id=:operator
), grouped AS (
 SELECT p.original_signal_key id,min(p.source_participant_key) source_participant_key,
 min(p.source_kind) source_kind,min(p.source_name) source_name,min(p.source_version) source_version,
 min(p.sample_rate_hz) sample_rate_hz,min(p.channel_count) channel_count,
 (array_agg(p.channel_map ORDER BY p.original_start_sample))[1] channel_map,min(p.units) units,
 min(p.original_sha256) original_sha256,sum(p.sample_count)::bigint received_samples,
 max(p.original_end_sample)::bigint available_end_sample,count(*)::integer part_count,
 min(p.received_at) received_at,
 bool_and(CASE WHEN p.previous_end IS NULL THEN p.original_start_sample=0
     ELSE p.original_start_sample=p.previous_end END) contiguous
 FROM parts p GROUP BY p.original_signal_key
), legacy_labels AS (
 SELECT p.original_signal_key,array_agg(DISTINCT s.gesture_code ORDER BY s.gesture_code) gesture_codes
 FROM parts p JOIN data_protocol.labelled_segments s ON s.recording_id=p.recording_id
 GROUP BY p.original_signal_key
)
SELECT g.*,m.original_sample_count,m.original_recording_status,m.original_annotations,
 CASE WHEN m.original_annotations IS NOT NULL THEN
     ARRAY(SELECT DISTINCT label->>'gesture' FROM jsonb_array_elements(m.original_annotations->'segments') label ORDER BY 1)
     ELSE coalesce(l.gesture_codes,ARRAY[]::text[]) END gesture_codes,
 CASE WHEN NOT g.contiguous THEN 'partial'
      WHEN m.original_sample_count IS NULL THEN 'unknown'
      WHEN g.received_samples=m.original_sample_count AND g.available_end_sample=m.original_sample_count THEN 'complete'
      ELSE 'partial' END completeness
FROM grouped g LEFT JOIN data_protocol.client_recording_metadata m
 ON m.operator_id=:operator AND m.original_signal_key=g.id
LEFT JOIN legacy_labels l ON l.original_signal_key=g.id"""


def original(session, owner, identifier):
    row = (
        session.execute(
            text(GROUPS + " WHERE g.id=:identifier"),
            {**owner, "identifier": identifier},
        )
        .mappings()
        .one_or_none()
    )
    if row is None:
        raise HTTPException(404, "Recording not found")
    return dict(row)


def parts(session, owner, identifier):
    return session.execute(
        text("""SELECT p.*,r.artifact_sha256,r.sample_count
        FROM data_protocol.recording_provenance p JOIN data_protocol.recordings r ON r.id=p.recording_id
        WHERE p.operator_id=:operator AND p.original_signal_key=:identifier
        ORDER BY p.original_start_sample"""),
        {**owner, "identifier": identifier},
    ).mappings()


def samples(part):
    try:
        payload = json.loads(read_signal(part["artifact_sha256"]))
        value = payload["samples"]
        if len(value) != part["sample_count"]:
            raise ValueError("Length mismatch")
        return value
    except (OSError, ValueError, KeyError, TypeError):
        raise HTTPException(503, "Signal artifact missing or invalid") from None


@router.get("", response_model=OriginalRecordingPage)
def listing(
    limit: int = Query(25, ge=1, le=100),
    offset: int = Query(0, ge=0),
    owner=Depends(actor),
    session: Session = Depends(get_session),
):
    rows = list(
        session.execute(
            text(
                GROUPS + " ORDER BY g.received_at DESC,g.id LIMIT :limit OFFSET :offset"
            ),
            {**owner, "limit": limit + 1, "offset": offset},
        ).mappings()
    )
    return {
        "items": [dict(row) for row in rows[:limit]],
        "next_offset": offset + limit if len(rows) > limit else None,
    }


@router.get("/{identifier}", response_model=OriginalRecordingDetail)
def detail(
    identifier: RecordingKey,
    owner=Depends(actor),
    session: Session = Depends(get_session),
):
    row = original(session, owner, identifier)
    if row.get("original_annotations") is not None:
        row["segments"] = [
            {
                "gesture_code": item["gesture"],
                "repetition_key": "original:" + str(item["repetition"]),
                "start_sample": item["start_sample"],
                "end_sample": item["end_sample"],
                "role": item["role"],
                "repetition": item["repetition"],
            }
            for item in row["original_annotations"]["segments"]
        ]
        return row
    row["segments"] = [
        dict(segment)
        for segment in session.execute(
            text("""SELECT s.gesture_code,
        s.repetition_key,p.original_start_sample+s.start_sample start_sample,
        p.original_start_sample+s.end_sample end_sample
        FROM data_protocol.labelled_segments s JOIN data_protocol.recording_provenance p ON p.recording_id=s.recording_id
        WHERE p.operator_id=:operator AND p.original_signal_key=:identifier
        ORDER BY p.original_start_sample,s.start_sample LIMIT 10001"""),
            {**owner, "identifier": identifier},
        ).mappings()
    ]
    if len(row["segments"]) > 10000:
        raise HTTPException(
            413, "Recording has too many labelled intervals for this view"
        )
    return row


@router.get("/{identifier}/preview", response_model=OriginalRecordingPreview)
def preview(
    identifier: RecordingKey,
    max_points: int = Query(1500, ge=100, le=3000),
    owner=Depends(actor),
    session: Session = Depends(get_session),
):
    row = original(session, owner, identifier)
    stride = max(1, math.ceil(row["available_end_sample"] / max_points))
    points = []
    for part in parts(session, owner, identifier):
        start = part["original_start_sample"]
        first = (-start) % stride
        if first >= part["sample_count"]:
            continue
        values = samples(part)
        points.extend(
            {"sample": start + index, "values": values[index]}
            for index in range(first, len(values), stride)
        )
    return {
        "recording": row,
        "points": points,
        "stride": stride,
        "scope": "Display projection only; use original samples for training and evaluation",
    }


@router.get("/{identifier}/signal", response_model=OriginalSignalWindow)
def signal(
    identifier: RecordingKey,
    start_sample: int = Query(0, ge=0),
    limit: int = Query(10000, ge=1, le=10000),
    owner=Depends(actor),
    session: Session = Depends(get_session),
):
    row = original(session, owner, identifier)
    if row["completeness"] != "complete":
        raise HTTPException(409, "Original recording is not confirmed complete")
    end = min(start_sample + limit, row["original_sample_count"])
    if start_sample >= end:
        raise HTTPException(416, "Requested sample range is outside the recording")
    output = []
    for part in parts(session, owner, identifier):
        start, stop = part["original_start_sample"], part["original_end_sample"]
        if stop <= start_sample:
            continue
        if start >= end:
            break
        output.extend(samples(part)[max(0, start_sample - start) : end - start])
    if len(output) != end - start_sample:
        raise HTTPException(503, "Recording samples do not match the declared range")
    return {
        "format": "myocontrol-signal-window-v1",
        "recording_id": identifier,
        "start_sample": start_sample,
        "end_sample": end,
        "next_start_sample": end if end < row["original_sample_count"] else None,
        "sample_rate_hz": row["sample_rate_hz"],
        "channel_map": row["channel_map"],
        "units": row["units"],
        "source_kind": row["source_kind"],
        "source_name": row["source_name"],
        "source_version": row["source_version"],
        "samples": output,
    }
