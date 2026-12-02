"""Owner-scoped cloud reads. This module never executes training or inference."""

import hmac
import os
from typing import Literal
from uuid import UUID

from fastapi import APIRouter, Depends, Header, HTTPException, Query
from fastapi.security import APIKeyHeader
from sqlalchemy import text
from sqlalchemy.orm import Session

from .db import get_session
from .schemas import (
    RegistryRun,
    PublishedModel,
    EvaluationDetail,
    RunPage,
    ModelPage,
    ResultPage,
)

router = APIRouter(prefix="/v1/registry", tags=["cloud registry"])


gateway_key = APIKeyHeader(
    name="X-Cloud-Key", scheme_name="GatewayKey", auto_error=False
)


def operator(
    x_cloud_key: str | None = Depends(gateway_key),
    x_operator_id: UUID | None = Header(default=None),
):
    secret = os.environ.get("CLOUD_INTERNAL_KEY", "")
    if len(secret) < 32:
        raise HTTPException(503, "Cloud registry is not configured")
    if (
        not hmac.compare_digest(secret.encode(), (x_cloud_key or "").encode())
        or x_operator_id is None
    ):
        raise HTTPException(401, "Trusted gateway context required")
    return x_operator_id


# Explicit projections exclude lease hashes, raw storage paths and credentials.
RUNS = """SELECT id,kind,family,condition,execution_location,manifest_id,manifest_sha256,
    target_participant_id,calibration_subset_id,parent_model_id,evaluated_model_id,feature_contract,
    parameters,seed,software_version,status,created_at,started_at,heartbeat_at,lease_expires_at,completed_at,error,
    parameters->>'name' name, parameters->>'source_kind' source_kind,input_snapshot->>'name' dataset_name,
    input_snapshot->>'target_participant_key' target_participant_key,(parameters->>'budget')::integer budget
    FROM ml_experiments.experiment_runs WHERE operator_id=:operator"""
MODELS = """SELECT p.*,r.parameters->>'source_kind' source_kind,r.input_snapshot->>'name' dataset_name,
    d.document->'artifact'->'classes' classes FROM ml_experiments.published_models p
    JOIN ml_experiments.experiment_runs r ON r.id=p.run_id
    LEFT JOIN ml_experiments.research_documents d ON d.remote_id=p.id AND d.object_kind='model'
    WHERE p.operator_id=:operator"""
RESULTS = """SELECT e.*,r.parameters->>'name' name,m.name model_name,
    r.parameters->>'source_kind' source_kind,r.input_snapshot->>'name' dataset_name,
    r.input_snapshot->>'target_participant_key' target_participant_key,
    (r.parameters->>'budget')::integer budget,d.document->'metrics' metrics
    FROM ml_experiments.reviewer_results e JOIN ml_experiments.experiment_runs r ON r.id=e.run_id
    JOIN ml_experiments.model_versions m ON m.id=e.model_id
    LEFT JOIN ml_experiments.research_documents d ON d.remote_id=e.id AND d.object_kind='result'
    WHERE r.operator_id=:operator"""
QUERIES = {
    "runs": (RUNS, "created_at DESC,id DESC", "id"),
    "models": (MODELS, "p.published_at DESC,p.id DESC", "p.id"),
    "results": (RESULTS, "e.id DESC", "e.id"),
}


SortField = Literal[
    "name", "family", "condition", "status", "execution_location", "created_at",
    "published_at", "accuracy", "macro_f1", "rest_false_activation_rate",
]
# Only these expressions may enter ORDER BY; user input is never interpolated.
SORT_FIELDS = {
    "runs": {
        "name": "lower(coalesce(parameters->>'name', ''))",
        "family": "family", "condition": "condition", "status": "status",
        "execution_location": "execution_location", "created_at": "created_at",
    },
    "models": {
        "name": "lower(p.name)", "family": "p.family", "condition": "p.condition",
        "published_at": "p.published_at",
    },
    "results": {
        "name": "lower(coalesce(r.parameters->>'name', m.name))",
        "family": "e.family", "condition": "e.condition", "accuracy": "e.accuracy",
        "macro_f1": "e.macro_f1", "rest_false_activation_rate": "e.rest_false_activation_rate",
    },
}
SEARCH_FIELDS = {
    "runs": ["id::text", "parameters->>'name'", "input_snapshot->>'name'", "input_snapshot->>'target_participant_key'"],
    "models": ["p.id::text", "p.name", "r.input_snapshot->>'name'", "r.input_snapshot->>'target_participant_key'"],
    "results": ["e.id::text", "r.parameters->>'name'", "m.name", "r.input_snapshot->>'name'", "r.input_snapshot->>'target_participant_key'"],
}


@router.get("/{collection}", response_model=RunPage | ModelPage | ResultPage)
def listing(
    collection: str,
    limit: int = Query(default=50, ge=1, le=100),
    offset: int = Query(default=0, ge=0),
    status: (
        Literal["queued", "running", "succeeded", "failed", "interrupted"] | None
    ) = Query(
        default=None,
        description="Filter experiments by status before pagination; runs only.",
    ),
    q: str | None = Query(default=None, max_length=200, description="Case-insensitive literal search by name, ID, dataset or participant; before pagination."),
    sort_by: SortField | None = Query(default=None, description="Sort column; available fields depend on the registry."),
    sort_dir: Literal["asc", "desc"] = Query(default="asc"),
    actor: UUID = Depends(operator),
    session: Session = Depends(get_session),
):
    if collection not in QUERIES:
        raise HTTPException(404, "Collection not found")
    if status is not None and collection != "runs":
        raise HTTPException(422, "Status filtering is only available for experiments")
    sql, order, _ = QUERIES[collection]
    parameters = {"operator": actor, "limit": limit + 1, "offset": offset}
    if status is not None:
        sql += " AND status=:status"
        parameters["status"] = status
    if q and q.strip():
        # Escape LIKE metacharacters so %, _ and ! are searched literally.
        parameters["query"] = "%" + q.strip().lower().replace("!", "!!").replace("%", "!%").replace("_", "!_") + "%"
        sql += " AND (" + " OR ".join(
            f"lower(coalesce({field}, '')) LIKE :query ESCAPE '!'"
            for field in SEARCH_FIELDS[collection]
        ) + ")"
    if sort_by is not None:
        expression = SORT_FIELDS[collection].get(sort_by)
        if expression is None:
            raise HTTPException(422, "Sort column is not available for this registry")
        direction = "ASC" if sort_dir == "asc" else "DESC"
        # A unique tie-breaker keeps page boundaries stable; missing metrics stay last.
        order = f"{expression} {direction} NULLS LAST, {QUERIES[collection][2]} {direction}"
    rows = list(
        session.execute(
            text(f"{sql} ORDER BY {order} LIMIT :limit OFFSET :offset"),
            parameters,
        ).mappings()
    )
    return {
        "items": [dict(row) for row in rows[:limit]],
        "next_offset": offset + limit if len(rows) > limit else None,
    }


@router.get(
    "/{collection}/{item_id}",
    response_model=RegistryRun | PublishedModel | EvaluationDetail,
)
def detail(
    collection: str,
    item_id: UUID,
    actor: UUID = Depends(operator),
    session: Session = Depends(get_session),
):
    if collection not in QUERIES:
        raise HTTPException(404, "Collection not found")
    sql, _, key = QUERIES[collection]
    row = (
        session.execute(
            text(f"{sql} AND {key}=:id"), {"operator": actor, "id": item_id}
        )
        .mappings()
        .one_or_none()
    )
    if row is None:
        raise HTTPException(404, "Registry item not found")
    result = dict(row)
    if collection == "results":
        result["confusion_counts"] = [
            dict(item)
            for item in session.execute(
                text(
                    """SELECT actual_class,predicted_class,count
            FROM ml_experiments.confusion_counts WHERE evaluation_id=:id ORDER BY actual_class,predicted_class"""
                ),
                {"id": item_id},
            ).mappings()
        ]
    return result
