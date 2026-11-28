"""Operation semantics and application errors added to generated type schemas."""

DATA = {
    "POST /v1/participants": (
        "Create a pseudonymous research participant",
        "Operator accounts and research participants are different identities.",
        {409: "Pseudonym already exists"},
    ),
    "GET /v1/participants": (
        "List participants",
        "Offset pagination; limit 1–100 (default 50).",
        {},
    ),
    "GET /v1/participants/{participant_id}": (
        "Read a participant",
        "Returns its pseudonym, not operator credentials.",
        {404: "Participant not found"},
    ),
    "POST /v1/recordings": (
        "Store a four-channel recording",
        "1–10,000 finite four-value samples. SHA-256 identifies the stored JSON artifact; this engineering upload does not establish measured-data provenance.",
        {404: "Participant not found"},
    ),
    "GET /v1/recordings": (
        "List recordings",
        "Optional participant filter with limit/offset pagination.",
        {},
    ),
    "GET /v1/recordings/{recording_id}": (
        "Read recording metadata",
        "Returns metadata and the stored artifact digest.",
        {404: "Recording not found"},
    ),
    "GET /v1/recordings/{recording_id}/signal": (
        "Read a recording signal",
        "Returns original stored samples; no display downsampling is applied.",
        {404: "Recording not found", 503: "Signal artifact missing or invalid"},
    ),
    "POST /v1/synthetic-splits": (
        "Create an immutable synthetic split",
        "Distinct full-recording source/test inputs. This is an engineering check, not a complete research leakage policy.",
        {404: "Recording not found", 409: "Source and test recordings overlap"},
    ),
    "GET /v1/synthetic-splits/{split_id}": (
        "Read a synthetic split",
        "Returns the immutable recording IDs and checksum.",
        {404: "Split not found"},
    ),
    "POST /v1/protocols": (
        "Create a protocol version",
        "Gesture codes are unique and must include rest.",
        {
            404: "Referenced record not found",
            409: "Operation conflicts with split constraints",
        },
    ),
    "POST /v1/segments": (
        "Create a labelled segment",
        "Sample coordinates are half-open [start_sample, end_sample); recording and bounds are checked transactionally.",
        {
            404: "Referenced record not found",
            409: "Operation conflicts with split constraints",
        },
    ),
    "POST /v1/research-manifests": (
        "Create a draft research manifest",
        "A manifest references one protocol version. Membership can be edited only while draft.",
        {
            404: "Referenced record not found",
            409: "Operation conflicts with split constraints",
        },
    ),
    "POST /v1/research-manifests/{manifest_id}/participants": (
        "Assign a participant to a manifest",
        "Source, development and target membership must obey the database split constraints.",
        {
            404: "Referenced record not found",
            409: "Operation conflicts with split constraints",
        },
    ),
    "POST /v1/research-manifests/{manifest_id}/units": (
        "Add a labelled unit to a manifest",
        "A unit binds a segment, participant category and fit/evaluation role. Test data must not be used for fitting.",
        {
            404: "Referenced record not found",
            409: "Operation conflicts with split constraints",
        },
    ),
    "POST /v1/research-manifests/{manifest_id}/freeze": (
        "Freeze a research manifest",
        "Validates membership, computes the checksum and makes its research inputs immutable.",
        {
            404: "Draft manifest not found",
            409: "Operation conflicts with split constraints",
        },
    ),
    "GET /v1/research-manifests/{manifest_id}": (
        "Read a research manifest",
        "Returns draft or frozen metadata; draft checksum is null.",
        {404: "Manifest not found"},
    ),
    "GET /v1/research-manifests/{manifest_id}/snapshot": (
        "Read frozen experiment inputs",
        "Returns protocol and ordered labelled units with recording digests. It does not contain signal arrays; fetch the referenced recording signals separately.",
        {404: "Frozen manifest not found"},
    ),
    "POST /v1/calibration-subsets": (
        "Create a calibration subset",
        "Declares a target participant, selection version and per-gesture budget against a manifest. No model adaptation is executed here.",
        {
            404: "Referenced record not found",
            409: "Operation conflicts with split constraints",
        },
    ),
    "POST /v1/calibration-subsets/{subset_id}/items": (
        "Add a calibration unit",
        "Only compatible target-calibration membership can be selected; target-test units cannot enter calibration.",
        {
            404: "Referenced record not found",
            409: "Operation conflicts with split constraints",
        },
    ),
    "POST /v1/calibration-subsets/{subset_id}/freeze": (
        "Freeze calibration membership",
        "Validates the per-gesture selection and makes it immutable; this endpoint does not fit classifier weights.",
        {
            404: "Draft calibration subset not found",
            409: "Operation conflicts with split constraints",
        },
    ),
    "GET /v1/calibration-subsets/{subset_id}": (
        "Read calibration membership and duration",
        "Returns selected unit IDs and unique seconds by gesture. Null or missing observations must not be interpreted as zero error.",
        {404: "Calibration subset not found"},
    ),
}

ML = {
    "POST /v1/synthetic-signal-summary-jobs": (
        "Compute a synthetic signal summary",
        "Development integration check, completed synchronously. HTTP 201 persists either a succeeded or failed job; inspect status/error.",
        {},
    ),
    "GET /v1/synthetic-signal-summary-jobs/{job_id}": (
        "Read a signal-summary job",
        "Job failure is represented by status/error in the response, not a successful scientific result.",
        {404: "Job not found"},
    ),
    "POST /v1/source-lda-experiments": (
        "Queue a development source-only LDA experiment",
        "HTTP 202 means accepted, not trained. The separate single-host development worker consumes this legacy queue. Optional Idempotency-Key reuses an identical submission; a changed input is a conflict. This is not the remote workstation API.",
        {
            409: "Idempotency key belongs to a different request",
            422: "Invalid idempotency key",
        },
    ),
    "GET /v1/source-lda-experiments/{run_id}": (
        "Read an LDA experiment",
        "Poll queued/running until succeeded, failed or interrupted. Models/metrics remain null until successful processing. Synthetic scores do not measure real EMG quality.",
        {404: "Experiment not found"},
    ),
    "GET /v1/source-lda-experiments/{run_id}/model": (
        "Download a published LDA artifact",
        "Exact stored JSON bytes. Verify SHA-256 against model_checksum from the run (or X-Artifact-SHA256); do not reserialize before hashing. Coefficients in documentation examples are illustrative.",
        {404: "Published model not found"},
    ),
    "GET /v1/registry/{collection}": (
        "List an operator-owned registry collection",
        "Internal gateway-only API; collection is runs, models or results. Response is RunPage, ModelPage or ResultPage respectively. Queued metadata do not execute training.",
        {
            401: "Trusted gateway context required",
            404: "Collection not found",
            503: "Cloud registry is not configured",
        },
    ),
    "GET /v1/registry/{collection}/{item_id}": (
        "Read an operator-owned registry record",
        "Internal gateway-only API; run/model/result detail matches the selected collection. Foreign records return 404. Result detail includes actual/predicted confusion counts.",
        {
            401: "Trusted gateway context required",
            404: "Registry item not found",
            503: "Cloud registry is not configured",
        },
    ),
}

RECOGNITION = {
    "POST /v1/replay-sessions": (
        "Compute a development recording replay",
        "Synchronous legacy replay, not live SDK acquisition. HTTP 201 persists either succeeded predictions or a failed session with neutral command; inspect status/error. Processing p95 excludes buffering and rendering.",
        {},
    ),
    "GET /v1/replay-sessions/{session_id}": (
        "Read a replay session",
        "Returns persisted predictions or the explicit neutral failure result.",
        {404: "Replay session not found"},
    ),
    "GET /v1/available-models/{model_run_id}": (
        "Read model-event receipt",
        "Confirms that Recognition consumed ModelPublished. It is not an artifact download or model-quality approval.",
        {404: "Model event not received"},
    ),
}

GATEWAY = {
    "POST /auth/v1/sessions": (
        "Sign in an operator",
        "Returns an opaque web bearer session valid for eight hours and sets an HttpOnly SameSite=Strict browser cookie. Accounts are created with the administrative CLI, not public registration. Incorrect, unknown and disabled accounts receive the same error. Requests carrying Origin must include X-MyoControl-Web: 1. Cookie-authenticated mutations require the same custom header; cross-origin CORS access is not enabled.",
        {
            401: "Invalid email or password",
            403: "Browser request header required",
            503: "Operator access is not configured",
        },
    ),
    "GET /auth/v1/me": (
        "Read the authenticated operator",
        "Validates session expiry/revocation, operator state and client state on every request.",
        {401: "Session expired or revoked", 503: "Operator access unavailable"},
    ),
    "DELETE /auth/v1/sessions/current": (
        "Revoke the current session",
        "HTTP 204 has no body. Revokes the session and expires the browser cookie. Cookie authentication requires X-MyoControl-Web: 1. A second request with the revoked token receives 401.",
        {
            401: "Session expired or revoked",
            403: "Browser request header required",
            503: "Operator access unavailable",
        },
    ),
    "POST /auth/v1/clients": (
        "Register a local client and issue its scoped token",
        "Requires a web session and operator/administrator role. Kind is desktop or training_worker. Token expires after thirty days and is returned only once. This provisions access; remote job execution/synchronization is not implemented.",
        {
            401: "Session expired or revoked",
            403: "Reviewer access is read-only",
            422: "Name and platform must not be blank",
            503: "Operator access unavailable",
        },
    ),
    "GET /auth/v1/clients": (
        "List your registered clients",
        "Requires a web session; credential digests and raw tokens are excluded.",
        {
            401: "Session expired or revoked",
            403: "Web session required",
            503: "Operator access unavailable",
        },
    ),
    "DELETE /auth/v1/clients/{client_id}": (
        "Revoke your registered client",
        "Requires a web session. Revocation immediately invalidates that client's sessions and is irreversible; a foreign client returns 404.",
        {
            401: "Session expired or revoked",
            403: "Web session required",
            404: "Client not found",
            503: "Operator access unavailable",
        },
    ),
    "GET /cloud/v1/{collection}": (
        "List your cloud registry",
        "Bearer-authenticated owner-filtered collection: runs, models or results. limit 1–100, offset >= 0. Empty collections return items=[] and next_offset=null. Legacy synthetic LDA runs are not automatically backfilled.",
        {
            401: "Session expired or revoked",
            404: "Collection not found",
            502: "Registry unavailable",
            503: "Cloud registry is not configured",
            504: "Registry request timed out",
        },
    ),
    "GET /cloud/v1/{collection}/{item_id}": (
        "Read your cloud registry record",
        "Bearer-authenticated detail. No lease digests, raw storage paths or foreign records are exposed. Result details include confusion counts.",
        {
            401: "Session expired or revoked",
            404: "Registry item not found",
            502: "Registry unavailable",
            503: "Cloud registry is not configured",
            504: "Registry request timed out",
        },
    ),
}

DATA.update(
    {
        "POST /v1/client-recordings": (
            "Publish a desktop recording part",
            "Private gateway-only operation. Canonical payload hash and operator/local UUID make retries idempotent, including after desktop client rotation. Parts contain at most 10,000 samples; channel widths are preserved. Source checksum is a client attestation, not independent proof of measurement.",
            {
                401: "Trusted desktop gateway context required",
                403: "Desktop client context required for publication",
                409: "Local recording identity conflicts with a previous publication",
            },
        ),
        "GET /v1/client-recordings": (
            "List an operator's desktop recording parts",
            "Private gateway-only operation. Ownership is selected exclusively from the trusted gateway context. Paginated by receipt time and UUID.",
            {401: "Trusted desktop gateway context required"},
        ),
        "GET /v1/client-recordings/{recording_id}/signal": (
            "Download owned samples",
            "Private gateway-only operation. Returns the exact stored samples and ordered channel mapping after verifying the artifact digest.",
            {
                401: "Trusted desktop gateway context required",
                404: "Recording not found",
                503: "Signal artifact missing or invalid",
            },
        ),
    }
)
DATA["GET /v1/recordings/{recording_id}/signal"][2][
    409
] = "Legacy signal endpoint requires four channels; use the owned cloud signal endpoint"
for method, suffix, summary in (
    ("POST", "", "Publish a local recording part"),
    ("GET", "", "List your published recording parts"),
    ("GET", "/{recording_id}/signal", "Download your published signal"),
):
    errors = {
        401: "Session expired or revoked",
        502: "Recording service unavailable",
        503: "Desktop publication is not configured",
        504: "Recording service timed out",
    }
    if method == "POST":
        errors.update(
            {
                403: "Desktop client session required for recording publication",
                409: "Local recording identity conflicts with a previous publication",
                413: "Request body is too large",
            }
        )
    if suffix:
        errors[404] = "Recording not found"
    GATEWAY[method + " /cloud/v1/recordings" + suffix] = (
        summary,
        "Bearer-authenticated desktop synchronization. The gateway derives operator and client identity from the access session and replaces incoming identity headers. Publishing requires a desktop session and a non-reviewer operator. Samples retain their actual channel count and original half-open coordinates; same identity with different content returns 409.",
        errors,
    )

CATALOG = {"data": DATA, "ml": ML, "recognition": RECOGNITION, "gateway": GATEWAY}

for method, suffix, summary in (
    ("POST", "", "Publish completed local research"),
    ("GET", "/{publication_id}", "Read an immutable publication receipt"),
):
    errors = {
        401: "Trusted gateway context required",
        404: "Research publication not found",
        409: "Research identity conflicts with an existing immutable publication",
        413: "Research publication exceeds the size limit",
        422: "Research publication violates integrity constraints",
    }
    description = "Publishes only precomputed JSON LDA models and evaluation reports. No fitting or signal scoring runs in the cloud. Dataset membership, package digests, complete confusion counts and registry lifecycle are validated. Publication and all outputs commit atomically. Retries return the original receipt. Remote IDs are namespaced by operator; local IDs remain in provenance."
    ML[method + " /v1/research-publications" + suffix] = (summary, description, errors)
    GATEWAY[method + " /cloud/v1/research-publications" + suffix] = (
        summary,
        "Operator-authenticated research synchronization. Publication requires a desktop or training-worker client and a non-reviewer account. "
        + description,
        {
            **errors,
            403: "A desktop or training-worker client is required",
            502: "Research service unavailable",
            504: "Research service timed out",
        },
    )

for service, path in (
    (ML, "/v1/registry/models/{model_id}/artifact"),
    (GATEWAY, "/cloud/v1/models/{model_id}/artifact"),
):
    service["GET " + path] = (
        "Download an owned model package",
        "Returns canonical JSON model bytes after verifying their SHA-256 digest. Packages contain no executable pickle/joblib payloads. ETag identifies the exact content; ownership is selected from authenticated identity, never request-supplied operator IDs.",
        {
            401: "Authenticated context required",
            404: "Model package not found",
            503: "Model package integrity check failed",
        },
    )

for service, path in (
    (ML, "/v1/registry/models/{model_id}/package"),
    (GATEWAY, "/cloud/v1/models/{model_id}/package"),
):
    service["GET " + path] = (
        "Download a portable source training package",
        "Returns canonical Python JSON attachment bytes containing the original model/artifact, successful source-training run and frozen dataset. Model and dataset hashes are verified before download. Preserve these bytes without JavaScript JSON parse/stringify: number re-encoding can invalidate signed model and feature-pool hashes. Only owned source-only models with known source_train provenance qualify; imported, target-only and personalised models return 409.",
        {
            401: "Authenticated context required",
            404: "Source model package not found",
            409: "Model lacks source-only training provenance",
            503: "Source package integrity check failed",
        },
    )

for internal, public, summary in (
    (
        "/v1/registry/models/{model_id}/report",
        "/cloud/v1/models/{model_id}/report",
        "Read a saved model research report",
    ),
    (
        "/v1/research-documents/datasets/{dataset_id}",
        "/cloud/v1/datasets/{dataset_id}",
        "Read a frozen dataset snapshot",
    ),
):
    detail = (
        summary,
        "Owner-scoped immutable provenance. Contains only the saved client report, pseudonymous membership and precomputed metrics; no database paths, credentials or raw signal samples. IDs in the original snapshot retain their local identities for checksum verification.",
        {401: "Authenticated context required", 404: "Research document not found"},
    )
    ML["GET " + internal] = detail
    GATEWAY["GET " + public] = detail

for suffix, summary in (
    ("", "List original recordings"),
    ("/{identifier}", "Read a recording and its labels"),
    ("/{identifier}/preview", "Read a bounded display projection"),
    ("/{identifier}/signal", "Read an original signal range"),
):
    description = "Owner-scoped library grouped by original signal identity, hiding transport chunks. Completeness distinguishes complete, partial and unknown legacy uploads. Signal ranges require a complete recording and retain original samples; previews are explicitly decimated and must not be used for training. Labels use original half-open sample coordinates."
    errors = {
        401: "Authenticated context required",
        404: "Recording not found",
        409: "Recording upload is incomplete",
        503: "Signal artifact missing or invalid",
    }
    DATA["GET /v1/client-recordings/library" + suffix] = (summary, description, errors)
    GATEWAY["GET /cloud/v1/recordings/library" + suffix] = (
        summary,
        description,
        {
            **errors,
            502: "Recording service unavailable",
            504: "Recording service timed out",
        },
    )

for suffix, method, summary in (
    ("", "POST", "Submit source training to a workstation"),
    ("", "GET", "List owned workstation jobs"),
    ("/claim", "POST", "Claim one queued source job"),
    ("/{job_id}", "GET", "Read a workstation job"),
    ("/{job_id}/heartbeat", "POST", "Renew the current workstation lease"),
    (
        "/{job_id}/complete",
        "POST",
        "Publish source training and complete its job atomically",
    ),
    ("/{job_id}/fail", "POST", "Record an immutable workstation failure"),
):
    detail = (
        summary,
        "Owner-scoped coordination only; the cloud never fits a model. Submission keys are idempotent. Exclusive worker claims have renewable 60-second leases; expired leases become interrupted and require a new retry job. Worker mutations require a training_worker session and the exact lease token. Completion validates a bounded safe JSON research publication and commits its artifacts/receipt with the terminal job. Heartbeats may report actual downloading, fitting or publishing phase.",
        {
            401: "Authenticated context required",
            403: "Required client scope missing",
            404: "Job not found",
            409: "Immutable input, lease or terminal report conflict",
            413: "Publication too large",
            422: "Invalid job inputs or research report",
        },
    )
    ML[method + " /v1/research-jobs" + suffix] = detail
    GATEWAY[method + " /cloud/v1/research-jobs" + suffix] = detail
