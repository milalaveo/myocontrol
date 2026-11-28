"""Authenticated publication and retrieval of locally computed research packages."""

import os
from uuid import UUID

import httpx
from fastapi import APIRouter, Depends, HTTPException, Request
from fastapi.responses import Response

from .identity import principal

router = APIRouter(prefix="/cloud/v1", tags=["research publication"])


async def forward(request: Request, actor: dict, path: str):
    if request.method == "POST" and (
        actor["scope"]
        not in (
            {"web", "desktop", "training_worker"}
            if path == "/v1/research-jobs"
            else {"desktop", "training_worker"}
        )
        or (not actor["client_id"] and actor["scope"] != "web")
        or actor["role"] == "reviewer"
    ):
        raise HTTPException(
            403, "A desktop or training-worker client is required for publication"
        )
    secret = os.environ.get("CLOUD_INTERNAL_KEY", "")
    address = os.environ.get("ML_SERVICE_URL", "")
    if len(secret) < 32 or not address:
        raise HTTPException(503, "Research publication is not configured")
    payload = bytearray()
    async for chunk in request.stream():
        payload.extend(chunk)
        if len(payload) > 2_000_000:
            raise HTTPException(413, "Research publication exceeds the size limit")
    headers = {
        "X-Cloud-Key": secret,
        "X-Operator-ID": str(actor["operator_id"]),
        "X-Correlation-ID": request.state.correlation_id,
        "Content-Type": "application/json",
        "X-Client-Scope": actor["scope"],
    }
    if actor["client_id"]:
        headers["X-Client-ID"] = str(actor["client_id"])
    try:
        async with httpx.AsyncClient(
            timeout=httpx.Timeout(30, connect=2), follow_redirects=False
        ) as client:
            upstream = await client.request(
                request.method,
                address.rstrip("/") + path,
                content=bytes(payload),
                headers=headers,
                params=request.query_params,
            )
    except httpx.TimeoutException:
        raise HTTPException(504, "Research service timed out") from None
    except httpx.HTTPError:
        raise HTTPException(502, "Research service unavailable") from None
    outgoing = {"Cache-Control": "no-store"}
    for name in ("ETag", "Content-Disposition"):
        if name in upstream.headers:
            outgoing[name] = upstream.headers[name]
    return Response(
        upstream.content,
        status_code=upstream.status_code,
        media_type="application/json",
        headers=outgoing,
    )


@router.post("/research-publications", status_code=201)
async def publish(request: Request, actor=Depends(principal)):
    return await forward(request, actor, "/v1/research-publications")


@router.get("/research-publications/{publication_id}")
async def receipt(publication_id: UUID, request: Request, actor=Depends(principal)):
    return await forward(request, actor, f"/v1/research-publications/{publication_id}")


@router.get("/models/{model_id}/artifact")
async def artifact(model_id: UUID, request: Request, actor=Depends(principal)):
    return await forward(request, actor, f"/v1/registry/models/{model_id}/artifact")


@router.get("/models/{model_id}/report")
async def model_report(model_id: UUID, request: Request, actor=Depends(principal)):
    return await forward(request, actor, f"/v1/registry/models/{model_id}/report")


@router.get("/models/{model_id}/package")
async def model_source_package(
    model_id: UUID, request: Request, actor=Depends(principal)
):
    return await forward(request, actor, f"/v1/registry/models/{model_id}/package")


@router.get("/datasets/{dataset_id}")
async def dataset_detail(dataset_id: UUID, request: Request, actor=Depends(principal)):
    return await forward(
        request, actor, f"/v1/research-documents/datasets/{dataset_id}"
    )


def check_worker(actor):
    if (
        actor["scope"] != "training_worker"
        or not actor["client_id"]
        or actor["role"] == "reviewer"
    ):
        raise HTTPException(403, "A scoped training-worker client is required")


@router.post("/research-jobs", status_code=201)
async def source_job_submit(request: Request, actor=Depends(principal)):
    return await forward(request, actor, "/v1/research-jobs")


@router.get("/research-jobs")
async def source_job_list(request: Request, actor=Depends(principal)):
    return await forward(request, actor, "/v1/research-jobs")


@router.post("/research-jobs/claim")
async def source_job_claim(request: Request, actor=Depends(principal)):
    check_worker(actor)
    return await forward(request, actor, "/v1/research-jobs/claim")


@router.get("/research-jobs/{job_id}")
async def source_job_detail(job_id: UUID, request: Request, actor=Depends(principal)):
    return await forward(request, actor, f"/v1/research-jobs/{job_id}")


@router.post("/research-jobs/{job_id}/heartbeat")
async def source_job_heartbeat(
    job_id: UUID, request: Request, actor=Depends(principal)
):
    check_worker(actor)
    return await forward(request, actor, f"/v1/research-jobs/{job_id}/heartbeat")


@router.post("/research-jobs/{job_id}/complete")
async def source_job_complete(job_id: UUID, request: Request, actor=Depends(principal)):
    check_worker(actor)
    return await forward(request, actor, f"/v1/research-jobs/{job_id}/complete")


@router.post("/research-jobs/{job_id}/fail")
async def source_job_fail(job_id: UUID, request: Request, actor=Depends(principal)):
    check_worker(actor)
    return await forward(request, actor, f"/v1/research-jobs/{job_id}/fail")
