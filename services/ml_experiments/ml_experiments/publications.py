"""Atomic publication of locally computed research. Never fits a model or scores signals."""

from datetime import datetime, timezone
import json
import secrets
from uuid import UUID, uuid5

from fastapi import APIRouter, Depends, Header, HTTPException, Request
from fastapi.responses import Response
from sqlalchemy import text
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session
from starlette.concurrency import run_in_threadpool

from .db import get_session
from .publication_schemas import (
    ModelSourcePackage,
    PublishedDataset,
    PublishedModelArtifact,
    PublishedResearchReport,
    ResearchPublicationReceipt,
    ResearchPublication,
    canonical,
    checksum,
)
from .registry import operator

router = APIRouter(prefix="/v1/research-publications", tags=["research publication"])
artifact_router = APIRouter(prefix="/v1/registry/models", tags=["research packages"])
document_router = APIRouter(
    prefix="/v1/research-documents", tags=["research provenance"]
)
MAX_PUBLICATION_BYTES = 2_000_000


def remote_id(owner: UUID, local: UUID | str | None):
    return uuid5(owner, str(local)) if local is not None else None


def document(session, owner, kind, local):
    return session.execute(
        text("""SELECT document FROM ml_experiments.research_documents
        WHERE operator_id=:owner AND object_kind=:kind AND local_id=:local"""),
        {"owner": owner, "kind": kind, "local": local},
    ).scalar_one_or_none()


def remember(session, owner, kind, item):
    body = item.model_dump(mode="json")
    previous = document(session, owner, kind, item.id)
    if previous is not None:
        if checksum(previous) != checksum(body):
            raise HTTPException(
                409, "Research identity conflicts with an existing immutable document"
            )
        return False
    session.execute(
        text("""INSERT INTO ml_experiments.research_documents
        (operator_id,object_kind,local_id,remote_id,sha256,document)
        VALUES (:owner,:kind,:local,:remote,:sha,CAST(:body AS jsonb))"""),
        {
            "owner": owner,
            "kind": kind,
            "local": item.id,
            "remote": remote_id(owner, item.id),
            "sha": checksum(body),
            "body": canonical(body).decode(),
        },
    )
    return True


def require_model(session, owner, local):
    result = session.execute(
        text("""SELECT m.id FROM ml_experiments.model_versions m
        JOIN ml_experiments.experiment_runs r ON r.id=m.run_id
        WHERE m.id=:id AND r.operator_id=:owner AND m.state='published'"""),
        {"id": remote_id(owner, local), "owner": owner},
    ).scalar_one_or_none()
    if result is None:
        raise HTTPException(
            422, "A required published model is missing from this account or bundle"
        )


def add_artifact(session, owner, identifier, body, suffix="model"):
    artifact_id = uuid5(remote_id(owner, identifier), suffix)
    encoded = canonical(body)
    session.execute(
        text(
            """INSERT INTO ml_experiments.artifacts
        (id,operator_id,storage_key,sha256,size_bytes,media_type,state,verified_at)
        VALUES (:id,:owner,:key,:sha,:size,'application/json','verified',clock_timestamp())"""
        ),
        {
            "id": artifact_id,
            "owner": owner,
            "key": f"research-json/{owner}/{identifier}/{suffix}",
            "sha": checksum(body),
            "size": len(encoded),
        },
    )
    return artifact_id


def insert_run(session, owner, client, run, dataset, contract):
    if run.parent_model_id:
        require_model(session, owner, run.parent_model_id)
        parent = document(session, owner, "model", run.parent_model_id)
        parent_dataset = (
            document(session, owner, "dataset", parent["dataset_id"])
            if parent
            else None
        )
        source_members = [
            member
            for member in (parent_dataset or {}).get("members", [])
            if member.get("role") == "source_train"
        ]
        target_members = [
            member
            for member in dataset.members
            if member["role"] in ("calibration", "test")
        ]
        if {m["participant_key"] for m in source_members} & {
            m["participant_key"] for m in target_members
        } or {m["sha256"] for m in source_members} & {
            m["sha256"] for m in target_members
        }:
            raise HTTPException(
                422,
                "Parent source membership overlaps target calibration/test provenance",
            )
    if run.evaluated_model_id:
        require_model(session, owner, run.evaluated_model_id)
    parameters = {
        **run.parameters,
        "name": run.name,
        "source_kind": dataset.source_kind,
        "publication_origin": "local-report-v1",
    }
    values = {
        "id": remote_id(owner, run.id),
        "owner": owner,
        "client": client,
        "submission": f"local-report:{run.id}",
        "kind": run.kind,
        "family": run.family,
        "condition": run.condition,
        "location": run.execution_location,
        "manifest": remote_id(owner, run.manifest_id),
        "sha": run.manifest_sha256,
        "target": remote_id(owner, run.target_participant_id),
        "subset": remote_id(owner, run.calibration_subset_id),
        "parent": remote_id(owner, run.parent_model_id),
        "evaluated": remote_id(owner, run.evaluated_model_id),
        "contract": canonical(contract).decode(),
        "snapshot": canonical(dataset.model_dump(mode="json")).decode(),
        "parameters": canonical(parameters).decode(),
        "seed": run.seed,
        "software": run.software_version,
        "created": run.created_at,
        "started": run.started_at,
        "completed": run.completed_at,
        "lease": checksum(secrets.token_hex(32)),
    }
    session.execute(
        text("""INSERT INTO ml_experiments.experiment_runs
        (id,operator_id,submission_key,kind,family,condition,execution_location,manifest_id,manifest_sha256,
         target_participant_id,calibration_subset_id,parent_model_id,evaluated_model_id,feature_contract,
         input_snapshot,parameters,seed,software_version,created_at)
        VALUES (:id,:owner,:submission,:kind,:family,:condition,:location,:manifest,:sha,:target,:subset,
         :parent,:evaluated,CAST(:contract AS jsonb),CAST(:snapshot AS jsonb),CAST(:parameters AS jsonb),
         :seed,:software,:created)"""),
        values,
    )
    session.execute(
        text(
            """UPDATE ml_experiments.experiment_runs SET status='running',
        worker_client_id=:client,lease_sha256=:lease,started_at=:started,heartbeat_at=:completed,
        lease_expires_at=greatest(clock_timestamp(),:completed)+interval '120 seconds' WHERE id=:id"""
        ),
        values,
    )
    return values


def finish_run(session, values, status, error):
    session.execute(
        text("""UPDATE ml_experiments.experiment_runs
        SET status=:status,completed_at=:completed,error=:error WHERE id=:id"""),
        {**values, "status": status, "error": error},
    )


def publish_bundle(session, owner, client, body, payload_sha, commit=True):
    # Serialize publications per owner, including overlapping dependency bundles.
    session.execute(
        text("SELECT pg_advisory_xact_lock(hashtextextended(:key,0))"),
        {"key": f"research-publication:{owner}"},
    )
    previous = (
        session.execute(
            text(
                """SELECT payload_sha256,receipt FROM ml_experiments.research_publications
        WHERE operator_id=:owner AND publication_id=:id"""
            ),
            {"owner": owner, "id": body.publication_id},
        )
        .mappings()
        .one_or_none()
    )
    if previous:
        if previous["payload_sha256"] != payload_sha:
            raise HTTPException(
                409, "Publication identity conflicts with a previous report"
            )
        return previous["receipt"]

    datasets = {item.id: item for item in body.datasets}
    models = {item.run_id: item for item in body.models}
    results = {item.run_id: item for item in body.results}
    for dataset in body.datasets:
        remember(session, owner, "dataset", dataset)
    for kind, items in (("model", body.models), ("result", body.results)):
        for item in items:
            existing = document(session, owner, kind, item.id)
            if existing is not None and checksum(existing) != checksum(
                item.model_dump(mode="json")
            ):
                raise HTTPException(
                    409,
                    "Research output identity conflicts with an existing immutable document",
                )

    # Dependency sort: source models before personal fitting, models before evaluation.
    pending = list(body.runs)
    while pending:
        progress = False
        for run in list(pending):
            dependency = run.parent_model_id or run.evaluated_model_id
            if dependency:
                dependency_run = next(
                    (model.run_id for model in body.models if model.id == dependency),
                    None,
                )
                if dependency_run and any(
                    item.id == dependency_run for item in pending
                ):
                    continue
            pending.remove(run)
            progress = True
            if not remember(session, owner, "run", run):
                continue
            model = models.get(run.id)
            result = results.get(run.id)
            if run.status == "succeeded" and (
                (run.kind == "evaluate" and not result)
                or (run.kind != "evaluate" and not model)
            ):
                raise HTTPException(
                    422,
                    "A successful run requires its complete output in the publication",
                )
            contract = (
                model.feature_contract
                if model
                else datasets[run.dataset_id].model_extra.get("feature_contract")
            )
            if run.kind == "evaluate":
                model_document = next(
                    (item for item in body.models if item.id == run.evaluated_model_id),
                    None,
                )
                if model_document:
                    contract = model_document.feature_contract
                else:
                    old = document(session, owner, "model", run.evaluated_model_id)
                    if old:
                        contract = old["feature_contract"]
            if not isinstance(contract, dict) or not contract.get("version"):
                raise HTTPException(422, "A versioned feature contract is required")
            values = insert_run(
                session, owner, client, run, datasets[run.dataset_id], contract
            )
            if run.kind == "evaluate" and result:
                model_doc = next(
                    (
                        item.model_dump(mode="json")
                        for item in body.models
                        if item.id == result.model_id
                    ),
                    None,
                )
                if model_doc is None:
                    model_doc = document(session, owner, "model", result.model_id)
                if (
                    not model_doc
                    or result.metrics["class_order"] != model_doc["artifact"]["classes"]
                ):
                    raise HTTPException(
                        422, "Evaluation class order differs from model"
                    )
                metrics = result.metrics
                session.execute(
                    text("""INSERT INTO ml_experiments.evaluations
                    (id,run_id,model_id,accuracy,macro_f1,rest_false_activation_rate,rest_missing_reason)
                    VALUES (:id,:run,:model,:accuracy,:f1,:rest,:reason)"""),
                    {
                        "id": remote_id(owner, result.id),
                        "run": values["id"],
                        "model": remote_id(owner, result.model_id),
                        "accuracy": metrics["accuracy"],
                        "f1": metrics["macro_f1"],
                        "rest": metrics.get("rest_false_activation_rate"),
                        "reason": metrics.get("rest_missing_reason"),
                    },
                )
                for i, actual in enumerate(metrics["class_order"]):
                    for j, predicted in enumerate(metrics["class_order"]):
                        session.execute(
                            text("""INSERT INTO ml_experiments.confusion_counts
                            (evaluation_id,model_id,actual_class,predicted_class,count)
                            VALUES (:evaluation,:model,:actual,:predicted,:count)"""),
                            {
                                "evaluation": remote_id(owner, result.id),
                                "model": remote_id(owner, result.model_id),
                                "actual": actual,
                                "predicted": predicted,
                                "count": metrics["confusion_matrix"][i][j],
                            },
                        )
                remember(session, owner, "result", result)
            elif model:
                if remember(session, owner, "model", model) is False:
                    raise HTTPException(
                        409, "Model identity is already associated with another run"
                    )
                artifact_id = add_artifact(session, owner, model.id, model.artifact)
                model_id = remote_id(owner, model.id)
                session.execute(
                    text(
                        """INSERT INTO ml_experiments.model_versions
                    (id,run_id,artifact_id,name,adaptation_method) VALUES (:id,:run,:artifact,:name,:method)"""
                    ),
                    {
                        "id": model_id,
                        "run": values["id"],
                        "artifact": artifact_id,
                        "name": model.name,
                        "method": model.adaptation_method,
                    },
                )
                for position, code in enumerate(model.artifact["classes"]):
                    session.execute(
                        text(
                            "INSERT INTO ml_experiments.model_classes(model_id,code,position) VALUES (:id,:code,:position)"
                        ),
                        {"id": model_id, "code": code, "position": position},
                    )
                for purpose in ("source_statistics", "source_pool", "replay_pool"):
                    statistics = model.artifact.get(purpose)
                    if not statistics:
                        continue
                    stat_id = add_artifact(
                        session, owner, model.id, statistics, purpose
                    )
                    session.execute(
                        text(
                            """INSERT INTO ml_experiments.model_package_items(model_id,purpose,artifact_id)
                        VALUES (:id,:purpose,:artifact)"""
                        ),
                        {"id": model_id, "artifact": stat_id, "purpose": purpose},
                    )
                finish_run(session, values, run.status, run.error)
                session.execute(
                    text("""UPDATE ml_experiments.model_versions SET state='published',
                    published_at=clock_timestamp() WHERE id=:id"""),
                    {"id": model_id},
                )
                continue
            finish_run(session, values, run.status, run.error)
        if not progress:
            raise HTTPException(422, "Model dependencies contain a cycle")

    maps = {
        kind: {str(item.id): str(remote_id(owner, item.id)) for item in items}
        for kind, items in (
            ("runs", body.runs),
            ("models", body.models),
            ("results", body.results),
        )
    }
    receipt = {
        "publication_id": str(body.publication_id),
        "payload_sha256": payload_sha,
        "received_at": datetime.now(timezone.utc).isoformat(),
        "maps": maps,
        "run_ids": list(maps["runs"].values()),
        "model_ids": list(maps["models"].values()),
        "result_ids": list(maps["results"].values()),
    }
    session.execute(
        text("""INSERT INTO ml_experiments.research_publications
        (operator_id,publication_id,client_id,payload_sha256,receipt)
        VALUES (:owner,:id,:client,:sha,CAST(:receipt AS jsonb))"""),
        {
            "owner": owner,
            "id": body.publication_id,
            "client": client,
            "sha": payload_sha,
            "receipt": canonical(receipt).decode(),
        },
    )
    if commit:
        session.commit()
    return receipt


@router.post("", status_code=201, response_model=ResearchPublicationReceipt)
async def publish(
    body: ResearchPublication,
    request: Request,
    owner: UUID = Depends(operator),
    x_client_id: UUID | None = Header(default=None),
    session: Session = Depends(get_session),
):
    if x_client_id is None:
        raise HTTPException(
            403, "Authenticated client context is required for research publication"
        )
    raw = await request.json()
    if len(canonical(raw)) > MAX_PUBLICATION_BYTES:
        raise HTTPException(413, "Research publication exceeds the size limit")
    try:
        return await run_in_threadpool(
            publish_bundle, session, owner, x_client_id, body, checksum(raw)
        )
    except IntegrityError:
        session.rollback()
        raise HTTPException(
            422,
            "Research publication violates registry integrity or ownership constraints",
        ) from None
    except HTTPException:
        session.rollback()
        raise


@router.get("/{publication_id}", response_model=ResearchPublicationReceipt)
def receipt(
    publication_id: UUID,
    owner: UUID = Depends(operator),
    session: Session = Depends(get_session),
):
    value = session.execute(
        text("""SELECT receipt FROM ml_experiments.research_publications
        WHERE operator_id=:owner AND publication_id=:id"""),
        {"owner": owner, "id": publication_id},
    ).scalar_one_or_none()
    if value is None:
        raise HTTPException(404, "Research publication not found")
    return value


@artifact_router.get("/{model_id}/artifact", response_model=PublishedModelArtifact)
def model_artifact(
    model_id: UUID,
    owner: UUID = Depends(operator),
    session: Session = Depends(get_session),
):
    row = (
        session.execute(
            text("""SELECT d.document,a.sha256 FROM ml_experiments.research_documents d
        JOIN ml_experiments.model_versions m ON m.id=d.remote_id AND m.state='published'
        JOIN ml_experiments.artifacts a ON a.id=m.artifact_id
        WHERE d.operator_id=:owner AND d.object_kind='model' AND d.remote_id=:id"""),
            {"owner": owner, "id": model_id},
        )
        .mappings()
        .one_or_none()
    )
    if row is None:
        raise HTTPException(404, "Model package not found")
    content = canonical(row["document"]["artifact"])
    if checksum(row["document"]["artifact"]) != row["sha256"]:
        raise HTTPException(503, "Model package integrity check failed")
    return Response(
        content,
        media_type="application/json",
        headers={
            "Cache-Control": "no-store",
            "ETag": '"' + row["sha256"] + '"',
            "Content-Disposition": f'attachment; filename="model-{model_id}.json"',
        },
    )


@artifact_router.get("/{model_id}/report", response_model=PublishedResearchReport)
def model_report(
    model_id: UUID,
    owner: UUID = Depends(operator),
    session: Session = Depends(get_session),
):
    model = session.execute(
        text("""SELECT d.document FROM ml_experiments.research_documents d
        JOIN ml_experiments.model_versions m ON m.id=d.remote_id AND m.state='published'
        WHERE d.operator_id=:owner AND d.object_kind='model' AND d.remote_id=:id"""),
        {"owner": owner, "id": model_id},
    ).scalar_one_or_none()
    if model is None:
        raise HTTPException(404, "Model report not found")
    run = document(session, owner, "run", UUID(model["run_id"]))
    dataset = document(session, owner, "dataset", UUID(model["dataset_id"]))
    results = list(
        session.execute(
            text("""SELECT document FROM ml_experiments.research_documents
        WHERE operator_id=:owner AND object_kind='result' AND document->>'model_id'=:model
        ORDER BY created_at,local_id LIMIT 100"""),
            {"owner": owner, "model": model["id"]},
        ).scalars()
    )
    return {
        "format": "myocontrol-model-report-v1",
        "model": {key: value for key, value in model.items() if key != "artifact"},
        "run": run,
        "dataset": dataset,
        "results": results,
        "links": {
            "model_id": str(model_id),
            "run_id": str(remote_id(owner, model["run_id"])),
            "dataset_id": str(remote_id(owner, model["dataset_id"])),
            "result_ids": [str(remote_id(owner, item["id"])) for item in results],
        },
    }


@artifact_router.get("/{model_id}/package", response_model=ModelSourcePackage)
def model_source_package(
    model_id: UUID,
    owner: UUID = Depends(operator),
    session: Session = Depends(get_session),
):
    row = (
        session.execute(
            text("""SELECT d.document,a.sha256,r.kind,r.condition,r.parent_model_id
        FROM ml_experiments.research_documents d
        JOIN ml_experiments.model_versions m ON m.id=d.remote_id AND m.state='published'
        JOIN ml_experiments.experiment_runs r ON r.id=m.run_id AND r.operator_id=d.operator_id
        JOIN ml_experiments.artifacts a ON a.id=m.artifact_id
        WHERE d.operator_id=:owner AND d.object_kind='model' AND d.remote_id=:id"""),
            {"owner": owner, "id": model_id},
        )
        .mappings()
        .one_or_none()
    )
    if row is None:
        raise HTTPException(404, "Model source package not found")
    if (
        row["kind"] != "source_train"
        or row["condition"] != "source_only"
        or row["parent_model_id"] is not None
        or row["document"].get("parent_model_id") is not None
    ):
        raise HTTPException(
            409, "A source package requires known source-only training provenance"
        )
    model = row["document"]
    run = document(session, owner, "run", model["run_id"])
    dataset = document(session, owner, "dataset", model["dataset_id"])
    if (
        not run
        or not dataset
        or checksum(model["artifact"]) != model["sha256"]
        or model["sha256"] != row["sha256"]
    ):
        raise HTTPException(503, "Model source package integrity check failed")
    snapshot_sha = checksum(
        {key: value for key, value in dataset.items() if key != "sha256"}
    )
    if (
        dataset["sha256"] != snapshot_sha
        or run["manifest_sha256"] != snapshot_sha
        or run["dataset_id"] != dataset["id"]
        or run["manifest_id"] != dataset["id"]
        or model["run_id"] != run["id"]
    ):
        raise HTTPException(503, "Source package provenance integrity check failed")
    package = {
        "format": "myocontrol-source-package-v1",
        "model": model,
        "run": run,
        "dataset": dataset,
    }
    return Response(
        canonical(package),
        media_type="application/json",
        headers={
            "Cache-Control": "no-store",
            "ETag": '"' + checksum(package) + '"',
            "Content-Disposition": f'attachment; filename="source-package-{model_id}.json"',
        },
    )


@document_router.get("/datasets/{dataset_id}", response_model=PublishedDataset)
def dataset_detail(
    dataset_id: UUID,
    owner: UUID = Depends(operator),
    session: Session = Depends(get_session),
):
    row = (
        session.execute(
            text("""SELECT local_id,document FROM ml_experiments.research_documents
        WHERE operator_id=:owner AND object_kind='dataset' AND remote_id=:id"""),
            {"owner": owner, "id": dataset_id},
        )
        .mappings()
        .one_or_none()
    )
    if row is None:
        raise HTTPException(404, "Dataset snapshot not found")
    return {
        "id": dataset_id,
        "local_id": row["local_id"],
        "sha256": row["document"]["sha256"],
        "snapshot": row["document"],
    }
