"""Owner-scoped remote coordination; this service never fits source models."""

from datetime import datetime
import hashlib
import hmac
import os
from typing import Literal
from uuid import UUID, uuid4

from fastapi import APIRouter, Depends, Header, HTTPException, Query, Request
from pydantic import BaseModel, ConfigDict, Field, model_validator
from sqlalchemy import text
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session

from .db import get_session
from .publication_schemas import (
    ResearchPublication,
    ResearchPublicationReceipt,
    canonical,
    checksum,
    checked_json,
)
from .publications import publish_bundle
from .registry import operator

router = APIRouter(prefix="/v1/research-jobs", tags=["workstation jobs"])
LEASE_SECONDS = 60


class SourceJobSpecification(BaseModel):
    model_config = ConfigDict(extra="forbid")
    format: Literal["myocontrol-source-job-v1"]
    family: Literal["lda", "svm", "mlp"]
    name: str = Field(min_length=1, max_length=160)
    recording_ids: list[str] = Field(min_length=2, max_length=2000)
    parameters: dict = Field(default_factory=dict)
    seed: int = Field(default=7, ge=0, le=2147483647)

    @model_validator(mode="after")
    def valid_inputs(self):
        if len(set(self.recording_ids)) != len(self.recording_ids) or any(
            not 1 <= len(x) <= 120 or "/" in x for x in self.recording_ids
        ):
            raise ValueError("Recording identities must be unique bounded library keys")
        bounds = (
            {
                "regularization": (1e-5, 100),
                "penalty": (1e-4, 100),
                "max_iterations": (10, 20000),
                "tolerance": (1e-10, 0.01),
                "pool_per_class": (2, 1000),
            }
            if self.family == "svm"
            else (
                {
                    "hidden_units": (1, 64),
                    "max_epochs": (10, 10000),
                    "learning_rate": (1e-5, 0.1),
                    "regularization": (0, 1),
                    "tolerance": (1e-10, 0.01),
                    "pool_per_class": (2, 1000),
                }
                if self.family == "mlp"
                else {}
            )
        )
        checked_json(self.parameters)
        for key, value in self.parameters.items():
            if (
                key not in bounds
                or type(value) not in (int, float)
                or not bounds[key][0] <= value <= bounds[key][1]
            ):
                raise ValueError(
                    "Unsupported or out-of-range source training parameter"
                )
            if (
                key
                in {"max_epochs", "hidden_units", "pool_per_class", "max_iterations"}
                and type(value) is not int
            ):
                raise ValueError("Training counts must be integers")
        return self


class SourceJobCreate(BaseModel):
    model_config = ConfigDict(extra="forbid")
    submission_key: str = Field(min_length=1, max_length=120)
    retry_of_id: UUID | None = None
    specification: SourceJobSpecification


class WorkstationJob(BaseModel):
    id: UUID
    submission_key: str
    retry_of_id: UUID | None
    specification: SourceJobSpecification
    status: Literal["queued", "running", "succeeded", "failed", "interrupted"]
    worker_client_id: UUID | None
    created_at: datetime
    started_at: datetime | None
    heartbeat_at: datetime | None
    lease_expires_at: datetime | None
    completed_at: datetime | None
    error: str | None
    receipt: ResearchPublicationReceipt | None
    phase: Literal["downloading", "fitting", "publishing"] | None


class WorkstationJobPage(BaseModel):
    items: list[WorkstationJob]
    next_offset: int | None


class WorkstationClaim(BaseModel):
    model_config = ConfigDict(extra="forbid")
    claim_id: UUID


class WorkstationClaimResponse(BaseModel):
    job: WorkstationJob | None
    lease_token: str | None = None
    lease_expires_at: datetime | None = None


class WorkstationLease(BaseModel):
    model_config = ConfigDict(extra="forbid")
    lease_token: str = Field(min_length=64, max_length=64, pattern="^[0-9a-f]{64}$")


class WorkstationComplete(WorkstationLease):
    publication: ResearchPublication


class WorkstationHeartbeat(WorkstationLease):
    phase: Literal["downloading", "fitting", "publishing"] | None = None


class WorkstationFailure(WorkstationLease):
    error: str = Field(min_length=1, max_length=1000)


PUBLIC_COLUMNS = "id,submission_key,retry_of_id,specification,status,worker_client_id,created_at,started_at,heartbeat_at,lease_expires_at,completed_at,error,receipt,phase"


def worker_context(
    x_client_id: UUID | None = Header(default=None),
    x_client_scope: str | None = Header(default=None),
):
    if x_client_scope != "training_worker" or x_client_id is None:
        raise HTTPException(403, "A scoped training-worker client is required")
    return x_client_id


def read_job(session, owner, job_id, lock=False):
    row = (
        session.execute(
            text(
                "SELECT * FROM ml_experiments.workstation_jobs WHERE operator_id=:owner AND id=:id"
                + (" FOR UPDATE" if lock else "")
            ),
            {"owner": owner, "id": job_id},
        )
        .mappings()
        .one_or_none()
    )
    if row is None:
        raise HTTPException(404, "Workstation job not found")
    return dict(row)


def public(row):
    return {key: row[key] for key in PUBLIC_COLUMNS.split(",")}


def expire_jobs(session, owner):
    session.execute(
        text(
            """UPDATE ml_experiments.workstation_jobs SET status='interrupted',completed_at=clock_timestamp(),error='Worker lease expired; submit a new retry job'
    WHERE operator_id=:owner AND status='running' AND lease_expires_at<=clock_timestamp()"""
        ),
        {"owner": owner},
    )


@router.post("", status_code=201, response_model=WorkstationJob)
def submit(
    body: SourceJobCreate,
    owner: UUID = Depends(operator),
    session: Session = Depends(get_session),
    x_client_id: UUID | None = Header(default=None),
    x_client_scope: str | None = Header(default=None),
):
    if x_client_id is None and x_client_scope != "web":
        raise HTTPException(403, "A registered desktop or worker client is required")
    digest = checksum(body.model_dump(mode="json"))
    session.execute(
        text("SELECT pg_advisory_xact_lock(hashtextextended(:key,0))"),
        {"key": str(owner) + ":source-submit:" + body.submission_key},
    )
    old = (
        session.execute(
            text(
                "SELECT * FROM ml_experiments.workstation_jobs WHERE operator_id=:owner AND submission_key=:key"
            ),
            {"owner": owner, "key": body.submission_key},
        )
        .mappings()
        .one_or_none()
    )
    if old:
        if old["payload_sha256"] != digest:
            raise HTTPException(
                409, "Submission key conflicts with previous job inputs"
            )
        return public(old)
    if body.retry_of_id:
        prior = read_job(session, owner, body.retry_of_id)
        if prior["status"] not in {"failed", "interrupted"}:
            raise HTTPException(409, "Only failed or interrupted jobs may be retried")
    identifier = uuid4()
    row = (
        session.execute(
            text(
                """INSERT INTO ml_experiments.workstation_jobs(id,operator_id,submission_key,retry_of_id,specification,payload_sha256)
    VALUES (:id,:owner,:key,:retry,CAST(:spec AS jsonb),:sha) RETURNING *"""
            ),
            {
                "id": identifier,
                "owner": owner,
                "key": body.submission_key,
                "retry": body.retry_of_id,
                "spec": canonical(body.specification.model_dump(mode="json")).decode(),
                "sha": digest,
            },
        )
        .mappings()
        .one()
    )
    output = public(row)
    session.commit()
    return output


@router.get("", response_model=WorkstationJobPage)
def listing(
    limit: int = Query(25, ge=1, le=100),
    offset: int = Query(0, ge=0),
    owner: UUID = Depends(operator),
    session: Session = Depends(get_session),
):
    expire_jobs(session, owner)
    rows = (
        session.execute(
            text(
                "SELECT "
                + PUBLIC_COLUMNS
                + " FROM ml_experiments.workstation_jobs WHERE operator_id=:owner ORDER BY created_at DESC,id LIMIT :limit OFFSET :offset"
            ),
            {"owner": owner, "limit": limit + 1, "offset": offset},
        )
        .mappings()
        .all()
    )
    output = {
        "items": [dict(row) for row in rows[:limit]],
        "next_offset": offset + limit if len(rows) > limit else None,
    }
    session.commit()
    return output


@router.post("/claim", response_model=WorkstationClaimResponse)
def claim(
    body: WorkstationClaim,
    owner: UUID = Depends(operator),
    worker: UUID = Depends(worker_context),
    session: Session = Depends(get_session),
):
    session.execute(
        text("SELECT pg_advisory_xact_lock(hashtextextended(:key,0))"),
        {"key": str(owner) + ":claim:" + str(body.claim_id)},
    )
    expire_jobs(session, owner)
    existing = (
        session.execute(
            text(
                "SELECT * FROM ml_experiments.workstation_jobs WHERE operator_id=:owner AND claim_id=:claim FOR UPDATE"
            ),
            {"owner": owner, "claim": body.claim_id},
        )
        .mappings()
        .one_or_none()
    )
    token = hmac.new(
        os.environ["CLOUD_INTERNAL_KEY"].encode(),
        f"{owner}:{worker}:{body.claim_id}".encode(),
        hashlib.sha256,
    ).hexdigest()
    if existing:
        if existing["worker_client_id"] != worker or existing["status"] != "running":
            session.commit()
            raise HTTPException(409, "Claim is already used or expired")
        job = public(existing)
    else:
        row = session.execute(
            text(
                "SELECT id FROM ml_experiments.workstation_jobs WHERE operator_id=:owner AND status='queued' ORDER BY created_at,id FOR UPDATE SKIP LOCKED LIMIT 1"
            ),
            {"owner": owner},
        ).first()
        if row is None:
            session.commit()
            return {"job": None}
        result = (
            session.execute(
                text(
                    """UPDATE ml_experiments.workstation_jobs SET status='running',worker_client_id=:worker,claim_id=:claim,lease_sha256=:sha,
        started_at=clock_timestamp(),heartbeat_at=clock_timestamp(),lease_expires_at=clock_timestamp()+interval '60 seconds',phase='downloading'
        WHERE id=:id RETURNING *"""
                ),
                {
                    "id": row.id,
                    "worker": worker,
                    "claim": body.claim_id,
                    "sha": checksum(token),
                },
            )
            .mappings()
            .one()
        )
        job = public(result)
    session.commit()
    return {
        "job": job,
        "lease_token": token,
        "lease_expires_at": job["lease_expires_at"],
    }


@router.get("/{job_id}", response_model=WorkstationJob)
def detail(
    job_id: UUID,
    owner: UUID = Depends(operator),
    session: Session = Depends(get_session),
):
    expire_jobs(session, owner)
    row = public(read_job(session, owner, job_id))
    session.commit()
    return row


def leased(session, owner, worker, job_id, token, terminal=False):
    row = read_job(session, owner, job_id, True)
    if row["worker_client_id"] != worker or not hmac.compare_digest(
        row["lease_sha256"] or "", checksum(token)
    ):
        raise HTTPException(409, "The worker does not own this lease")
    now = session.execute(text("SELECT clock_timestamp()")).scalar_one()
    if row["status"] == "running" and row["lease_expires_at"] <= now:
        expire_jobs(session, owner)
        session.commit()
        raise HTTPException(409, "Worker lease expired")
    if row["status"] != "running" and not terminal:
        raise HTTPException(409, "Workstation job is terminal")
    return row


@router.post("/{job_id}/heartbeat", response_model=WorkstationJob)
def heartbeat(
    job_id: UUID,
    body: WorkstationHeartbeat,
    owner: UUID = Depends(operator),
    worker: UUID = Depends(worker_context),
    session: Session = Depends(get_session),
):
    leased(session, owner, worker, job_id, body.lease_token)
    row = (
        session.execute(
            text(
                """UPDATE ml_experiments.workstation_jobs SET heartbeat_at=clock_timestamp(),lease_expires_at=clock_timestamp()+interval '60 seconds',phase=coalesce(:phase,phase)
    WHERE id=:id RETURNING *"""
            ),
            {"id": job_id, "phase": body.phase},
        )
        .mappings()
        .one()
    )
    output = public(row)
    session.commit()
    return output


@router.post("/{job_id}/fail", response_model=WorkstationJob)
def fail(
    job_id: UUID,
    body: WorkstationFailure,
    owner: UUID = Depends(operator),
    worker: UUID = Depends(worker_context),
    session: Session = Depends(get_session),
):
    row = leased(session, owner, worker, job_id, body.lease_token, True)
    if row["status"] == "failed" and row["error"] == body.error:
        return public(row)
    if row["status"] != "running" or not body.error.strip():
        raise HTTPException(409, "A terminal job cannot change its failure report")
    row = (
        session.execute(
            text(
                "UPDATE ml_experiments.workstation_jobs SET status='failed',error=:error,completed_at=clock_timestamp() WHERE id=:id RETURNING *"
            ),
            {"id": job_id, "error": body.error},
        )
        .mappings()
        .one()
    )
    output = public(row)
    session.commit()
    return output


@router.post("/{job_id}/complete", response_model=WorkstationJob)
async def complete(
    job_id: UUID,
    body: WorkstationComplete,
    request: Request,
    owner: UUID = Depends(operator),
    worker: UUID = Depends(worker_context),
    session: Session = Depends(get_session),
):
    row = leased(session, owner, worker, job_id, body.lease_token, True)
    raw = (await request.json())["publication"]
    if len(canonical(raw)) > 2_000_000:
        raise HTTPException(413, "Publication exceeds the size limit")
    digest = checksum(raw)
    if row["status"] == "succeeded":
        if (
            row["receipt"]["publication_id"] != str(body.publication.publication_id)
            or row["receipt"]["payload_sha256"] != digest
        ):
            raise HTTPException(
                409, "Completion differs from the immutable saved report"
            )
        return public(row)
    if row["status"] != "running":
        raise HTTPException(409, "A terminal job cannot change its report")
    bundle = body.publication
    if len(bundle.runs) != 1 or len(bundle.models) != 1 or bundle.results:
        raise HTTPException(
            422,
            "A source job requires one fitting run and one model without evaluation",
        )
    run, model = bundle.runs[0], bundle.models[0]
    if (
        run.kind != "source_train"
        or run.status != "succeeded"
        or run.family != row["specification"]["family"]
        or model.family != run.family
        or run.execution_location != "local_workstation"
    ):
        raise HTTPException(422, "The report does not match this source training job")
    if run.seed != row["specification"]["seed"] or any(
        run.parameters.get(k) != v
        for k, v in row["specification"]["parameters"].items()
    ):
        raise HTTPException(
            422, "The report training parameters differ from the submitted job"
        )
    members = next(
        dataset.members for dataset in bundle.datasets if dataset.id == run.dataset_id
    )
    if any(member["role"] != "source_train" for member in members) or {
        member.get("original_signal_key") for member in members
    } != set(row["specification"]["recording_ids"]):
        raise HTTPException(
            422,
            "Source membership differs from the submitted recording library selection",
        )
    try:
        receipt = publish_bundle(session, owner, worker, bundle, digest, commit=False)
        updated = (
            session.execute(
                text(
                    """UPDATE ml_experiments.workstation_jobs SET status='succeeded',completed_at=clock_timestamp(),receipt=CAST(:receipt AS jsonb)
            WHERE id=:id RETURNING *"""
                ),
                {"id": job_id, "receipt": canonical(receipt).decode()},
            )
            .mappings()
            .one()
        )
        output = public(updated)
        session.commit()
        return output
    except IntegrityError:
        session.rollback()
        raise HTTPException(
            422, "Publication violates immutable research registry integrity"
        ) from None
