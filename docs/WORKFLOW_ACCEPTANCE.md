# Research workflow implementation and acceptance

Scope confirmed on 28 November 2026: implement and verify the complete recording-to-result workflow in code and hardware-free demo mode. The author confirmed no BITalino is connected for this acceptance. Measured EMG study results, physical Bluetooth acceptance, macOS native acceptance and deployment to an external server are separate operational evidence, not claims established by synthetic tests.

## Implemented workflow

| Step | Implemented behaviour | Verification |
| --- | --- | --- |
| Recordings | Import signal JSON, choose saved records, browse workspace downloads; search and pagination reach older records. | Runtime import/identity/page tests; desktop pagination tests. |
| Capture decisions | Signal capture stops into a recoverable local draft; Save adds it to Recordings and Discard deletes only that draft. | Store migration/recovery/use-guard tests and Electron save/discard/restart scenario. |
| Live recognition | Recognition starts without persisting samples; recording snippets can be started/stopped independently while recognition continues. | Simulated-source lifecycle, separate snippet clocks and save-while-live checks. |
| Personalisation UI | Dedicated source/target/budget workflow separates data collection from explicit adaptation and held-out evaluation. | Electron source immutability, target identity and saved result checks. |
| Replay UI | Dedicated saved-recording playback, optional hand preview and repeat playback; acquisition setup is absent. | Electron replay/pause/stop scenarios. |
| Signal and labels | Original sample coordinates, channel selection, bounded preview and real supplied intervals; session recordings retain separate clocks. | Web recording-library and Electron research scenarios. |
| Derived repetitions | Split continuous labelled imports into eligible whole repetitions; preserve original coordinates/hash and reject overlapping source intervals across roles. | Runtime derived-origin regression and Electron continuous-label scenario. |
| Calibration | Guided new session with 1/2/3 repetitions per gesture, explicit preview/accept/retry per repetition; held-out test repetitions are never deducted from the budget. Rejected attempts are retained outside the frozen dataset. | Guided lifecycle/review/recovery tests; nested-membership tests. |
| Frozen datasets | Explicit calibration/test selection, one known session per role, separate known sessions identified as independent-session validation; unknown sessions remain unknown. | Runtime split, overlap, session and corruption tests. |
| Source models | General source fitting occurs only in the workstation CLI/HTTP worker. Packages include the fixed feature contract, source membership and adaptation material. | Actual worker-to-API/PostgreSQL tests for all families. |
| Methods | LDA statistics mixing, weighted linear SVM retraining and MLP source replay. Strict bounded JSON, no executable model serialization. | Independent mathematical references, streaming/export parity, deterministic fitting and malformed-model tests. |
| Own data | Target-only and compatible-source adaptation on saved/imported/guided datasets. | Workstation source package applied to a different frozen target dataset. |
| Demo | Bundled workstation-trained source packages for all three families; all three conditions; nested budgets and unchanged test. | Runtime complete-workflow and Electron batch scenarios. |
| Saved model evaluation | Evaluate a compatible saved/imported model without refitting; unknown imported training provenance is explicitly retained. | Model-identity and no-refit regressions; API import/evaluation tests. |
| Experiments/models/results | Durable fitting and evaluation runs, immutable model lineage, participant/dataset links, complete metrics and failed/interrupted history. | Runtime persistence, restart, server publication and browser comparison tests. |
| Metrics | Calculated by the executor. Cloud validates consistency and stores them; web/desktop display saved values. | Confusion/per-class consistency and report identity tests. |
| Cloud roundtrip | Stable identities/checksums, owner isolation, v1/v2 request compatibility, frozen v3 labels/session metadata, partial membership and stopped outcomes. | Real source→PostgreSQL→new local-profile tests and lost-response retries. |
| Workstation coordination | Idempotent submission, scoped worker claims, exclusive renewable leases, actual execution phases, atomic completion and durable exact-body retries. | Competing-worker, expiry, owner/scope, failure and lost-ack tests. |
| Delivery | Bundled Windows Python runtime, restricted IPC/file dialogs, local recovery, offline results and updater installation guard. | Development and packaged Electron scenarios; updater tests. |

## Running the complete demo

From `desktop/`, run `npm run dev`, or launch the built `release/win-unpacked/MyoControl.exe`.

1. Open **Experiments → Prepare demo dataset**.
2. Select LDA, SVM or MLP, the condition and calibration budget. Use the batch action to run all selected combinations.
3. Inspect **Results** and the frozen test membership; open the producing run and saved model.
4. Select **Use model** and replay a compatible saved demo recording.
5. Restart the application and verify the saved history and selected model.
6. For own data, import labelled JSON or collect a guided session, review/split intervals, then freeze explicit calibration and test selections. Import a compatible source package for source-based conditions.

The web reads published work. Configure and start the matching services using the root Compose instructions, authenticate Desktop, and explicitly sync the desired recording/report. Browser source fitting is queued under **Experiments → Train source models on a workstation**; computation waits for the separately provisioned scoped worker described in the runtime/API guides.

## Acquisition and personalisation navigation

**Acquisition** has **Record signals** and **Live recognition** modes. Device/participant setup collapses while a session is active. Record mode shows one signal graph, then a draft review with a name and explicit Save/Discard. Recognition shows the graph alongside a hand preview; the hand itself is approximately 50% larger than the previous camera framing, with a narrow-container fit. Recording live recognition is independent of recognition itself. Live recognition continues until Stop; maximum-duration settings belong to standalone capture.

**Recordings ? Replay** opens a separate playback page with pause/resume/stop/repeat controls and an optional model preview. **Personalisation** identifies the target participant, compatible source and resulting new model. Saved datasets retain their own participant identity. Source packages are imported separately from inference-only model JSON. Collection and adaptation are distinct actions; guided data and a compatible source are reviewed before explicitly running adaptation. Interactive repetitions require an explicit accept/retry decision, reject stale recording IDs and preserve rejected attempts separately from accepted dataset/session membership. Stopping or restarting during review never silently accepts a pending recording.

Local recording schema version 3 adds draft membership and display names without rewriting existing recordings or upload payloads. Older binaries reject newer profiles rather than displaying unsaved drafts as library recordings.

## Offline and retention policy

Local acquisition, replay, calibration, adaptation and already downloaded artifacts belong to the OS user's local workspace and continue without cloud connectivity. Cloud identity is required for remote reads, jobs and publication; expired/revoked credentials do not grant cloud access. Offline work does not extend a cloud token's lifetime. Switching cloud operators cannot rebind another operator's queued publication.

Raw data are uploaded only by an explicit operator action. The application performs no automatic retention purge; immutable published research and local records remain retained until an explicit administrative/user storage operation. Use participant pseudonyms and the approved dataset usage policy. Export and backup precede any deliberate profile/database removal.

## Validation boundaries

Synthetic measurements establish executable workflows, deterministic numerics and engineering timing/memory on the reported host. They do not establish recognition accuracy on a person, real sensor latency or cross-device generalisation. JSON source packages must have matching ordered channels, units, sample rate, features and classes; the application does not silently convert ADC counts into mV or invent electrode equivalence.

The benchmark CLI records fresh-process peak RSS, Python-tracked allocations, actual adaptation/evaluation time and per-window prediction latency with explicit boundaries. Process RSS includes imports and demo preparation; Python-tracked memory excludes untracked native allocations. Physical sensor/render end-to-end latency remains unmeasured in this hardware-free acceptance.

## Verified local evidence, 28 November 2026

- Full runtime suite: 97 passed, including draft recovery and live recording clocks, guided accept/retry/restart and transport compatibility, pretrained catalog integrity and DB2 replay parity.
- Frontend: production build, 17 unit tests, 24 browser executions across desktop/tablet/mobile and formatting passed.
- Packaged Windows: all 9 Electron scenarios passed, including recoverable draft save/discard/restart, source/target personalisation with immutable parent identity, dedicated replay with a hand preview, interactive repetition review rendering, and ready-made/saved/file model selection without importing demo recordings. The model scenario additionally covers navigation after importing an inference-only model and restarting. Library checks (4) cover imported provenance without recording IDs and valid target splits; existing updater checks (7) remain applicable.
- Data publications: 15 passed, including real v1/v2/v3 receipt acknowledgements, role/session roundtrip and readable gesture summaries through isolated PostgreSQL.
- ML service: 26 passed, including all method families, source jobs, immutable publication, unknown-training imports and durable worker retries.
- Gateway research boundaries: 5 passed. API specification tests: 5 passed. Generated specifications and the 27-migration schema snapshot were checked.
- Actual network acceptance passed through three temporary loopback gateway/Data/ML processes and real isolated PostgreSQL: cookie authentication, scoped clients, recording/report synchronization, SVM source fitting by the HTTP worker, browser reads, token revocation and logout. Temporary servers were stopped and synthetic accounts disabled. Reproduce using `services/ml_experiments/tests/network_acceptance.py` with an explicitly isolated loopback `myocontrol_review_*` database.
- Nine fresh-process benchmark combinations passed. The [recorded benchmark](evidence/research-benchmark-2026-11-28.json) includes complete measurement boundaries and host versions. Observed application adaptation/evaluation was 0.50–1.06 seconds, process lifetime peak RSS 58.0–58.5 MiB, and p95 CPU handling of a ready 200 ms window 0.032–0.078 ms. These are host-specific synthetic observations.

Windows artifact: `desktop/release/win-unpacked/MyoControl.exe`; runtime SHA-256 `39d87c334c9ba1f8a4e47a4c2e9e0a9d93c425b8dc3c4317fbfe3307fa3ad98d`, application `app.asar` SHA-256 `9bdf00a16710cae3f4c916358365bc5a267e1509b6aad34870683b8cb4946bde`. The footer keeps the current application version visible in every updater state. The model chooser exposes bundled synthetic models, optional local DB2 assets, saved versions and external JSON import as separate choices. Imported provenance snapshots are displayed without treating them as target datasets or inventing missing recording membership. This is a local unsigned unpacked build; publication, installer signing and clean-machine/other-OS acceptance are separate delivery operations.
