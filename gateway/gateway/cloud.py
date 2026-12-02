"""Authenticated cloud read API; identity context is supplied only by this gateway."""

import os
from uuid import UUID
from typing import Literal

import httpx
from fastapi import APIRouter, Depends, HTTPException, Query, Request
from fastapi.responses import Response

from .identity import principal

router = APIRouter(prefix="/cloud/v1", tags=["cloud registry"])


async def forward_registry(
    collection: str,
    request: Request,
    item_id: UUID | None,
    actor: dict,
    params: dict[str, int | str] | None = None,
):
    if collection not in {"runs", "models", "results"}:
        raise HTTPException(404, "Collection not found")
    secret = os.environ.get("CLOUD_INTERNAL_KEY", "")
    address = os.environ.get("ML_SERVICE_URL", "")
    if len(secret) < 32 or not address:
        raise HTTPException(503, "Cloud registry is not configured")
    path = f"/v1/registry/{collection}" + (f"/{item_id}" if item_id else "")
    try:
        async with httpx.AsyncClient(
            timeout=httpx.Timeout(15, connect=2), follow_redirects=False
        ) as client:
            result = await client.get(
                address.rstrip("/") + path,
                params=params,
                headers={
                    "X-Cloud-Key": secret,
                    "X-Operator-ID": str(actor["operator_id"]),
                    "X-Correlation-ID": request.state.correlation_id,
                },
            )
    except httpx.TimeoutException:
        raise HTTPException(504, "Registry request timed out") from None
    except httpx.HTTPError:
        raise HTTPException(502, "Registry unavailable") from None
    return Response(
        result.content,
        status_code=result.status_code,
        media_type="application/json",
        headers={"Cache-Control": "no-store"},
    )


@router.get("/{collection}")
async def registry_list(
    collection: str,
    request: Request,
    limit: int = Query(default=50, ge=1, le=100),
    offset: int = Query(default=0, ge=0),
    status: (
        Literal["queued", "running", "succeeded", "failed", "interrupted"] | None
    ) = Query(
        default=None,
        description="Filter experiments by status before pagination; runs only.",
    ),
    q: str | None = Query(default=None, max_length=200, description="Search the entire registry by name, ID, dataset or participant."),
    sort_by: Literal["name", "family", "condition", "status", "execution_location", "created_at", "published_at", "accuracy", "macro_f1", "rest_false_activation_rate"] | None = Query(default=None),
    sort_dir: Literal["asc", "desc"] = Query(default="asc"),
    actor=Depends(principal),
):
    if status is not None and collection in {"models", "results"}:
        raise HTTPException(422, "Status filtering is only available for experiments")
    params = {"limit": limit, "offset": offset}
    if status is not None:
        params["status"] = status
    if q is not None:
        params["q"] = q
    if sort_by is not None:
        params["sort_by"] = sort_by
        params["sort_dir"] = sort_dir
    return await forward_registry(collection, request, None, actor, params)


@router.get("/{collection}/{item_id}")
async def registry_detail(
    collection: str, item_id: UUID, request: Request, actor=Depends(principal)
):
    return await forward_registry(collection, request, item_id, actor)
