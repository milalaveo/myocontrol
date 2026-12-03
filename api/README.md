# MyoControl API documentation

This is the entry point for the API-documentation assessment. It covers operator/cloud APIs and private development Data, ML and Recognition APIs. Cloud workflows include owned recording libraries, original annotation/session roundtrips, bounded previews/ranges, safe LDA/SVM/MLP publications, package downloads, immutable provenance and authenticated workstation job coordination. Terminal live/replay report synchronization remains outside this contract.

## Start here

1. Follow [Getting Started](GETTING_STARTED.md) to generate private settings, start Docker Compose and create an operator.
2. Open **[Swagger UI](http://127.0.0.1:8000/docs)** or **[ReDoc](http://127.0.0.1:8000/redoc)**. No deployment on an external server is required to review the saved files below.
3. Follow [operator and client integration](tutorials/CLOUD_ACCESS.md), then [desktop recording synchronization](tutorials/DESKTOP_RECORDINGS.md) or optionally [synthetic research integration](tutorials/SYNTHETIC_RESEARCH.md).
4. Use [error handling and access boundaries](ERRORS.md) when implementing a client.

## Versioned OpenAPI specifications

The gateway documentation uses document-relative schema and server URLs. When a reverse proxy publishes the gateway under `/api`, use `/api/docs`, `/api/redoc` and `/api/openapi.json`; Swagger requests retain the `/api` prefix. Direct local access continues to use `/docs` and `/openapi.json`.

All files use **OpenAPI 3.1.0 JSON** and contain typed models, operation descriptions, sample requests/responses, status/error responses, security schemes and response headers.

| Contract | Stored file | Coverage |
| --- | --- | --- |
| Public gateway | [gateway/openapi.json](../gateway/gateway/openapi.json) | 69 operations, including concrete bearer-authenticated cloud routes, Basic-authenticated development proxy routes, health and metrics. |
| Data & Protocol | [data/openapi.json](../services/data_protocol/data_protocol/openapi.json) | 31 private service operations. |
| ML Experiments | [ml/openapi.json](../services/ml_experiments/ml_experiments/openapi.json) | 23 private service operations, including workstation coordination, publications, packages and provenance. |
| Recognition | [recognition/openapi.json](../services/recognition/recognition/openapi.json) | 6 private service operations for development recording replay and operations. |

The gateway document is the primary client specification. It expands proxy routes into their real operations and omits the internal ML registry routes that the Basic proxy blocks. Domain specifications describe the service-network interfaces and must not be interpreted as permission to expose their ports publicly. Cloud and private service operations overlap; the operation counts are not additive.

## Local research publication

Download a portable known source model through `GET /cloud/v1/models/{model_id}/package`. The server verifies the saved model/dataset hashes and returns canonical JSON attachment bytes with the full artifact, source-training run and original frozen dataset. Preserve the downloaded bytes (`Response.blob()` in a browser); parsing and re-encoding JSON in JavaScript can change `30.0` to `30` and invalidate artifact/pool hashes. Imported models and target-only/personalised models return `409`; their bare inference artifacts remain available from `/artifact`.

The opt-in [real network acceptance](../services/ml_experiments/tests/network_acceptance.py) boots temporary Data/ML/gateway processes on unused loopback ports against an already migrated `TEST_DATABASE_URL`. It refuses non-loopback hosts or databases outside `myocontrol_review_*`. Run `python services/ml_experiments/tests/network_acceptance.py` with the local runtime/dependencies available. It verifies actual cookie/scoped-client authentication, Engine demo synchronization, original recording/annotation upload, browser registry reads, workstation source-job download/fitting/publication and revocation. It prints no credentials, stops its servers and disables its synthetic operator in `finally`. No device is required.

Source jobs use `POST /cloud/v1/research-jobs` with a stable `submission_key`, source recording library keys, a classifier family, bounded family-specific parameters and a seed. Web operators and registered local clients may submit; only a registered `training_worker` may claim/renew/complete/fail. Claims are exclusive per job and renewable for 60 seconds. Expired leases produce immutable interrupted history; retries use a new submission key and `retry_of_id`. Completion validates one source-training run/model and atomically stores its publication receipt with the terminal job. The cloud never performs fitting. See the [workstation command](../services/ml_experiments/README.md).

Recording upload completeness and session outcome are independent. The library exposes nullable `original_recording_status` (`completed` or `stopped`), declared once with the original total length and immutable across parts. Legacy missing status remains unknown; downloading every sample must not convert a stopped or unknown trial into a successfully completed calibration.

The executor computes scores once. `POST /cloud/v1/research-publications` accepts a dependency-complete `myocontrol-research-v1` envelope containing frozen datasets, terminal runs, safe JSON LDA/SVM/MLP packages and supplied evaluation reports. The gateway requires a scoped desktop/training-worker client owned by a non-reviewer operator and supplies trusted identity headers internally. Model fitting and signal scoring never execute in this endpoint. The service verifies declared hashes, membership/feature compatibility and metric arithmetic against supplied confusion counts; those checks do not independently establish how the executor fitted a model or whether physical gesture labels are correct.

Membership checks reject repeated member signal checksums, overlapping source intervals under the same recording or supplied original signal identity, source/target participant overlap, and fitting membership outside its permitted role. Raw recordings need not be uploaded with a research report; the server therefore validates the declared provenance without claiming independent verification of the underlying signals. Optional balanced accuracy, test-window counts and per-class scores must agree with the supplied confusion matrix as well.

Publication is atomic and idempotent by operator/publication UUID and exact canonical payload digest. Dependencies such as a shared source model can be included again unchanged. Changed content under an existing identity returns `409`; interrupted uploads remain local and can retry. Server registry IDs are UUID5 namespaced by operator so bundled demo identities cannot collide between accounts. The receipt maps local IDs to their remote IDs. Failed/interrupted histories can publish without inventing a model or scores.

Read the original receipt at `GET /cloud/v1/research-publications/{publication_id}`. Download canonical model JSON from `/cloud/v1/models/{model_id}/artifact`, its saved report from `/cloud/v1/models/{model_id}/report`, and the frozen membership snapshot from `/cloud/v1/datasets/{dataset_id}`. All reads check owner identity. Dataset responses retain the original snapshot separately from the remote ID so the declared checksum remains verifiable. Packages and reports do not contain credentials, arbitrary file paths or executable pickle/joblib objects.

Requests are capped at 2,000,000 bytes; source/replay pools and real-dataset source fitting are not accepted through this initial JSON-LDA publication contract. SVM/MLP publication, general remote worker submission/claim/heartbeat, and live latency reports remain separate work.

`/docs`, `/redoc` and `/openapi.json` are documentation infrastructure. `/metrics/` is operational text, not a research endpoint. Examples use synthetic UUIDs, digests and visibly non-live tokens/passwords. An empty operator registry is a valid response, not a failed installation.

## Validation and regeneration

With Python 3.12, install the application dependencies plus the documentation validators:

The schema-generating FastAPI and Pydantic versions are pinned in
`api/requirements.txt` as well as the service requirements. Generated JSON uses
UTF-8 and LF on every platform. CI also checks generation from an unrelated
working directory with unreachable database URLs and different Python hash seeds.

```powershell
python -m pip install -r gateway/requirements.txt -r services/recognition/requirements.txt -r api/requirements.txt
python api/build_specs.py --check
python -m unittest discover -s api/tests -p "test_*.py" -v
```

No database, Docker or secrets are required for these checks. `build_specs.py` generates models from the FastAPI routes, adds explicit examples/semantics from `api/examples.py` and `api/catalog.py`, and composes the public gateway contract. It validates OpenAPI structure and validates every body example against its JSON Schema, including UUID/date-time formats. `--check` fails if a saved file differs from the generated contract or a new operation lacks documentation. Live Swagger/ReDoc serve these same versioned files.

After an intentional contract change, run `python api/build_specs.py` to regenerate, review the diff and commit the JSON files with the code. The `api-documentation` GitHub Actions job repeats validation and contract tests independently of PostgreSQL.

## Assessment evidence

| Requirement | Evidence |
| --- | --- |
| Complete, validated specification saved as YAML/JSON | The four versioned OpenAPI JSON files above, checked by `api/build_specs.py --check`. |
| Requests, responses, status codes, errors and models for every operation | Swagger/ReDoc generated from those files; explicit operation metadata and examples, checked by schema validation. |
| Getting Started and a step-by-step integration tutorial | [Setup guide](GETTING_STARTED.md), [cloud tutorial](tutorials/CLOUD_ACCESS.md), [research tutorial](tutorials/SYNTHETIC_RESEARCH.md), executable `api/tutorial.py`. |
| Developer-accessible publication | Structured Markdown in this directory, stored JSON, gateway Swagger UI and ReDoc. |

Backend behaviour is also checked by the existing service and [cloud gateway tests](../gateway/tests/test_cloud_access.py). Documentation validation does not substitute for database integration, scientific model validation or production deployment.
