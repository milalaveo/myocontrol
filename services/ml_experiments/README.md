# ML Experiments Service

## Publication integration tests

`ML_DATABASE_URL` supplies a local PostgreSQL connection with `CREATEDB` permission.
The publication suite creates a uniquely named `myocontrol_review_publications_*`
database, applies every ML migration and overrides the API database dependency.
It never migrates or writes into the database named in the connection URL. Cleanup
disposes its connections and drops only the database created by that suite, including
after a test failure. Remote hosts are rejected. Other ML integration suites still
require their configured disposable database to be migrated before running.

API reference: [versioned OpenAPI JSON](ml_experiments/openapi.json), [Getting Started and integration tutorials](../../api/README.md). The gateway serves the complete client contract at `/docs`, `/redoc` and `/openapi.json`. CI validates stored specifications and all body examples.


## Database extension available

The additive SQL migrations and [database acceptance tests](../../database/README_TEACHER.md) now provide identity persistence (separate schema), source/publication metadata, generic ML registry/leases/packages/evaluations and terminal desktop reports in their owning schemas. Existing endpoints still use their original tables; this does not automatically implement new cloud or Electron contracts.

## Accepted execution boundary

Per [ADR-001](../../docs/ARCHITECTURE_DECISIONS.md), cloud ML APIs own job/model/result metadata and publication, while **general training and batch evaluation execute on a powerful local workstation**. Interactive calibration/adaptation executes in Electron. External workers retrieve inputs/jobs and publish outputs through authenticated APIs, not direct cloud database access.

The legacy worker below polls PostgreSQL in a single-host development Compose. The separate authenticated workstation coordinator uses `/cloud/v1/research-jobs` submission/list/detail, exclusive `/claim`, renewable `/heartbeat`, atomic `/complete` and immutable `/fail`. Its worker receives a scoped HTTP token and no database credentials. General training stays on the workstation.

Cloud reads use `GET /v1/registry/{runs|models|results}` and `/{id}`. Requests require a private `CLOUD_INTERNAL_KEY` and a gateway-verified `X-Operator-ID`; every query is owner-filtered. Lists use `limit` (1–100) and `offset`, returning `items` and nullable `next_offset`. Results include the original precomputed report metrics and confusion counts. Raw lease digests and artifact storage paths are excluded. Public clients use `/cloud/v1/...` with an operator bearer session, never internal headers. Browsing does not fit models. Legacy `source_lda_runs` are not relabelled as generic registry runs.

`POST /v1/research-publications` atomically publishes local LDA, linear OVR SVM and one-hidden-layer tanh MLP models and evaluations. The public route requires a scoped desktop/training-worker client. Safe JSON includes bounded numerical coefficients/layers and immutable hashed source/replay feature pools. Source parents, frozen snapshots and full confusion counts are validated before commit; local UUIDs map to owner-namespaced remote IDs. Identical retries acknowledge the original receipt; conflicting identity content returns `409`. Imported inference artifacts use an honest `import_model` run and empty training snapshot with `training_provenance=unknown`; they do not claim fitted provenance. Explicit `evaluation_only` runs can evaluate an existing model on a new fixed test snapshot without rewriting model provenance.

The local runtime's research workflow provides source-only evaluation of a bundled source LDA, source-statistics adaptation and target-only LDA on fixed tests with budgets 1/2/3. This is separate from the legacy development worker described below. Reproduce the **synthetic source package** on a workstation, after setting up the pinned runtime environment:

```powershell
$env:PYTHONPATH = Join-Path (Get-Location) 'local-runtime'
& .\local-runtime\.venv\Scripts\python.exe -m myocontrol_runtime.research.workstation --output data/artifacts/demo-source-v1.json
```

Run from the repository root and choose a new output path if it already exists. Electron loads source packages and never invokes source fitting. It can adapt, fit target-only models and evaluate without a device. Synthetic engineering scores do not establish real-EMG performance.

For owner-submitted jobs, create a private credentials JSON with `base`, `token`, `operator_id`, and `expires_at` from a registered `training_worker` session, then run:

```powershell
& .\local-runtime\.venv\Scripts\python.exe -m myocontrol_runtime.research.worker --data-dir data/workstation --credentials path/to/private-worker-session.json --once
```

Omit `--once` to poll. The worker downloads complete labelled originals through owner-scoped HTTP, reports downloading/fitting/publishing phases, renews its 60-second lease every 15 seconds and persists the exact publication before upload. Lost responses recover without fitting again. Expired jobs become interrupted and require a new submission key with `retry_of_id`. Never commit session files.

## Legacy single-host development worker

The legacy service retrieves frozen manifests and signals from the Data and Protocol API. It implements a synthetic signal-summary job and an initial source-only shrinkage LDA experiment. The experiment extracts versioned four-channel time-domain features, fits only source data and evaluates on the selected target test. Models and metrics are stored in its own PostgreSQL schema. Results on synthetic signals are infrastructure checks, not evidence of performance on measured EMG.

Set `ML_DATABASE_URL` to a SQLAlchemy PostgreSQL URL, set `DATA_SERVICE_URL` to the Data and Protocol service address and apply `migrations/0001_summary_jobs.sql` to a disposable database. Install `requirements.txt`, then run from this directory:

```powershell
python -m uvicorn ml_experiments.main:app --host 127.0.0.1 --port 8002
```

The API documentation is at `http://127.0.0.1:8002/docs`. Legacy source-only LDA experiments are queued and processed by `ml_experiments.experiment_worker`. Jobs whose heartbeat expires are marked `interrupted`; an optional `Idempotency-Key` prevents duplicate submission. These legacy endpoints remain private development interfaces. Current personalisation, target-only training and SVM/MLP execution use the separate authenticated runtime/publication workflow described above.

Create a synthetic split in the Data and Protocol API first, then submit its ID to `POST /v1/synthetic-signal-summary-jobs`. A successful response includes the split checksum, sample count and four computed channel means; retrieve the same job by its ID. Dependency errors produce a persisted `failed` job. Calls use a two-second connection timeout and five-second read/write/pool timeouts, with no automatic retries or overall request deadline.

`POST /v1/source-lda-experiments` accepts a frozen research manifest and target participant and returns `202 Accepted` with a job ID. Poll `GET /v1/source-lda-experiments/{id}` for its status. A successful run stores the frozen manifest snapshot, feature configuration, model coefficients, checksum, accuracy, macro-F1, confusion matrix and rest false-activation rate. It emits `ModelPublished` through a transactional outbox. The separate outbox process uses RabbitMQ publisher confirms; consumers must be idempotent because a crash can cause redelivery.
