# Simulated Myoelectric Prosthesis

The active desktop protocol uses **four physical BITalino channels (A1–A4, 1000 Hz)** and five classes: rest, fist, finger spread, wrist flexion and wrist extension. NinaPro DB2 training and personalization evaluation are reproducible inside this repository. See the [run guide](scripts/DB2_FOUR_CHANNEL.md) and [measured results and limitations](experiments/db2_four_channel/REPORT.md). The current local packages were trained from S1–S10; labelled BITalino validation remains outstanding.

## Accepted deployment and delivery

The accepted target has three boundaries: **cloud storage/research APIs and adaptive web UI**, **general training on a powerful local workstation**, and **Electron for local calibration/adaptation and live recognition**. Operator accounts, models and experiment results are centrally stored. The desktop bundles Python/PLUX SDK and manages local processes; the training worker is separately reproducible.

See [accepted decisions](docs/ARCHITECTURE_DECISIONS.md), [deployment diagram](docs/DEPLOYMENT_ARCHITECTURE.md) and [design PRD](docs/DESIGN_PRD.md). Provider/sizing remain open. The Mac mini is an infrastructure option, not an architectural dependency. The commands below describe the existing single-host development environment; they do not deploy the complete accepted target.

A research prototype for recognising hand gestures from surface electromyography (sEMG), studying calibration with limited labelled data, and controlling a simulated hand.

## API documentation and expert review

Start with the [API documentation index](api/README.md): [Getting Started](api/GETTING_STARTED.md), stored and validated [gateway OpenAPI JSON](gateway/gateway/openapi.json), two step-by-step integration tutorials and an error/access guide. After startup, the complete public reference is at **http://127.0.0.1:8000/docs** (Swagger UI) or **http://127.0.0.1:8000/redoc**. CI validates all four versioned specifications and every request/response body example; no secrets or database are needed for documentation checks.

The repository is public/readable for review. Operator access is separate from development HTTP Basic; [the setup guide](api/GETTING_STARTED.md) explains how to create local credentials without sharing passwords. Frontend assessment evidence is in the [frontend README](frontend/README.md).

Backend review: [deployment, CI/CD and demonstration guide](deploy/README.md), [Telegram alerts and monitoring](observability/README.md). Backend CI enforces 80% coverage overall and per component and exports HTML/XML/JSON reports. The release workflow publishes checked commit-tagged images and supports automatic deployment on the configured production runner.

## Project structure

- `api/` — validated OpenAPI specifications, developer guides and integration tutorials.
- `backend/` — Python application, artifact storage and tests.
- `database/` — PostgreSQL schema, migrations, roles and database documentation.
- `frontend/` — operator interface.
- `desktop/` — Electron main/preload and local Carbon UI.
- `local-runtime/` — Python acquisition, inference, persistence and recording sync.
- `experiments/` — experiment protocols and configurations.
- `data/` — local data and artifact storage guidance.
- `architecture/` — proposed service boundaries, deployment and migration plan.
- `services/` — independently packaged business services under development.
- `gateway/` — authenticated local entry point for the service APIs.
- `observability/` — optional local metrics, logs and tracing configuration.

## Current status

The research workflow connects recordings, frozen datasets, experiment history, LDA/SVM/MLP models and evaluation results. Electron prepares a labelled synthetic multi-participant demo without hardware, compares source-only/personalised/target-only conditions at nested calibration budgets with a fixed test, and persists models/reports across restarts. Compatible source packages support adaptation of saved/JSON/guided datasets; frozen saved/imported models can be evaluated separately without fitting. General source fitting runs on a separately provisioned workstation CLI or lease-based HTTP worker. The web coordinates jobs and displays executor-computed reports, model artifacts and immutable input membership. Cloud recording downloads preserve original labels, calibration/test roles and explicit partial/complete session membership. Synthetic metrics are engineering checks, not evidence of recognition performance on measured EMG. See the [workflow acceptance checklist](docs/WORKFLOW_ACCEPTANCE.md).

The following work remains **TBD**:

- A broader real-recording study beyond the existing exploratory Ninapro DB2 S1 LDA pilot.
- Validation of processing and LDA adaptation on independent measured sessions; generalisation and final study results remain unverified.
- Further authorization of legacy development-only domain routes; real Bluetooth/M1 acceptance. The research workflow uses owner-scoped cloud endpoints; legacy domain APIs retain their separate development credentials. Production releases and monitoring follow the [deployment guide](deploy/README.md).
- Final experimental protocol, deployment configuration and data retention policy.

Participant data, restricted datasets, credentials and generated artifacts must remain outside version control.

## Local services

Database review starts with the [teacher README](database/README_TEACHER.md): isolated setup, migration/upgrade checks and acceptance tests. Also see [current ER diagrams](database/SERVICE_MODEL.md), [generated service dictionary](database/SERVICE_DATA_DICTIONARY.md), [service DDL](database/service_schema.sql), [setup instructions](database/README.md) and the [historical/combined model](database/LOGICAL_MODEL.md). These documents distinguish the original schema from the schemas currently used by the local services.

For a fresh checkout, generate private settings without printing or committing credentials:

```powershell
python scripts/setup_local.py
```

The helper refuses to overwrite an existing `.env`. Existing volumes keep their initialized database/broker credentials; use the existing configuration for an established checkout. Follow [Getting Started](api/GETTING_STARTED.md) for the complete startup and operator-account steps.

```powershell
docker compose up -d --build
```

The gateway is available on `http://127.0.0.1:8000`; service documentation is available at `/data/docs`, `/experiments/docs` and `/recognition/docs` after signing in with the gateway credentials. The development gateway uses HTTP Basic on loopback; a remote deployment requires TLS and a production access design. Use only synthetic data. The optional [observability profile](observability/README.md) starts monitoring and tracing locally.

Run `docker compose --profile observability stop` to stop the local services without deleting their volumes. Rebuild after changes using `docker compose --profile observability up -d --build`.

## Operator interface

Start the React interface with `docker compose --profile ui up -d --build` and open **http://127.0.0.1:3000**. The cloud portal signs in individual operators and reads their experiments, published models and completed evaluations from the new registry. Create an account using the [gateway setup](gateway/README.md); the shared development gateway password is not a portal account. Interactive signal/hand components remain in source for Electron reuse. See the [frontend guide](frontend/README.md) for implemented flows and remaining scope.

## Local desktop

See [desktop setup and delivery](desktop/README.md). The local Carbon application defaults to **A1–A4 at 1000 Hz**, supports capture, guided calibration and separate test recordings, replay, safe JSON LDA/SVM/MLP inference/hand display, SQLite persistence and recording/research publication queues. Start it from `desktop/` with `npm ci`, `npm run setup:runtime`, then `npm run dev`. The bundled research demo needs no connected device. Adaptation requires a compatible source package with explicit statistics or bounded source/replay material. Physical hardware and M1 acceptance require the corresponding device/OS.


Registry search and sorting: Experiments, Models and Results use Carbon's table toolbar search and sortable column headers. Search matches names, IDs, datasets and participants without case sensitivity. Click a column header to cycle ascending, descending and default order. Search, status filters and sorting are applied on the server before pagination and preserved in the URL when paging, refreshing or returning from details. Changing a query or sort resets to page one. Search text is literal (including `%` and `_`); missing metrics sort last.

The registry toolbar follows the official [Carbon filtering story](https://react.carbondesignsystem.com/?path=/story/components-datatable-filtering--default): search starts as a magnifier and expands on focus; filters open a tab-tip popover with draft values, Apply filter and Reset filters. Dismissing the popover discards unapplied changes. On narrow screens Compare uses Carbon's icon button to leave room for search.
