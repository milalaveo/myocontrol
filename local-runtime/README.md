# Local runtime

Python 3.12 child process owned by Electron. Acquisition, four-channel feature extraction and inference, labelled calibration capture, durable SQLite recording chunks, bounded replay and an operator-bound cloud upload outbox live here. See [desktop usage and limitations](../desktop/README.md).

The active protocol has five classes: rest, fist, finger spread, wrist flexion and wrist extension. Use the [DB2 training and evaluation guide](../scripts/DB2_FOUR_CHANNEL.md) for the current model pipeline and [results](../experiments/db2_four_channel/REPORT.md). Legacy two-channel demos are archived test fixtures and are not runtime sources.

Default acquisition: **A1–A4**, 1000 Hz, ten seconds. The signal contract preserves actual channel widths and ordered source mappings. No padding or silent channel transformation is applied.

Packages:

- `acquisition/`: BITalino SDK adapter, timeout and sequence checks.
- `processing/`, `recognition/`: versioned feature contract, safe JSON LDA parser and incremental windows.
- `calibration/`: legacy labelled repetition summary and local target-only personal LDA training.
- `research/`: durable datasets/runs/models/results, explicit calibration/test splits, guided collection, shared metrics and LDA sufficient-statistics adaptation.
- `storage/`: SQLite WAL chunks, interrupted-session recovery, streaming JSON export and durable outbox.
- `sync/`: authenticated publication, capped exponential retry, explicit auth/conflict/rejection states.

`python -m myocontrol_runtime --data-dir PATH` uses private JSON-lines stdio. Electron main restricts the renderer's callable commands and owns file dialogs. This protocol is not a remote API and must not be exposed as a network service. EOF or shutdown stops acquisition and synchronization. A forced process termination preserves committed chunks, which are marked interrupted at the next startup.

The original `fixtures/synthetic-demo.json` replay remains available. The research demo adds 39 deterministic synthetic labelled repetitions, two source participants, one target participant and a bundled source LDA package prepared by the workstation CLI. It contains no participant recordings. Desktop never invokes source fitting: it evaluates the supplied source model, fits target-only models or combines source/target sufficient statistics. Hardware adapter tests inject a simulated SDK and do not establish real Bluetooth compatibility.

## LDA channel contracts

The runtime accepts `time-domain-2ch-v1` (`channels: 2`, 10 features) and the existing `time-domain-4ch-v1` (`channels: 4`, 20 features). Both retain the same five features per channel in channel-major order, 200 ms windows and 100 ms steps, with no filtering. A1/A2 use `channel_map: [0, 1]`. Live inference also requires declared units matching acquisition (`ADC counts`) and matching sample rate. The shared reference electrode is not a measured channel.

Import a model actually trained for the selected channels and preprocessing. Relabelling a four-channel model, truncating its coefficients, padding signals or duplicating channels does not produce a validated two-channel model. This change adds runtime compatibility only; it neither trains a model nor establishes prediction accuracy. Evaluate on held-out recordings before treating predictions as reliable.


Experimental DB2 transfer uses `time-domain-2ch-dc-common-rms-v1`, explicitly distinct from the raw-amplitude contracts. Each 200 ms window is centered per channel and divided by one common RMS across both channels (floor `1e-12`, otherwise zero features for a constant window). It preserves relative channel energy but loses absolute energy, including a useful rest cue. Both training and runtime call the same extractor. The model declares raw accepted input units separately from `window-normalized` feature units and is marked experimental. DB2 Delsys channel 9/10 to BITalino A1/A2 is an unvalidated anatomical approximation, not a sensor calibration or a promise of accuracy.

## Personal calibration training

`train_personal_model(recording_ids)` fits a target-only LDA from explicitly selected completed BITalino calibration recordings for one participant/configuration. The supported initial classes are `rest`, `fist`, `finger_spread`; select 5–20 repetitions per class, preferably 10, 6 seconds each, at 1000 Hz with 2 or 4 measured channels. Research, failed/stopped, duplicate, mixed-configuration, constant-channel, integrity-failed and >1% clipped recordings are rejected. Each recording must last 4–30 seconds. Labels describe the held pose for the entire repetition; one second is removed at each edge.

The latest ceil(20%) whole repetitions per class are held out before feature extraction/fitting, with no refit on test recordings. The exported `time-domain-2ch-dc-v1` or `time-domain-4ch-dc-v1` contract subtracts each window's per-channel mean while retaining amplitude. Training-only standardization is folded into the exported weights. The NumPy LDA uses equal priors, balanced training windows, seed 7 and fixed 0.1 pooled-covariance shrinkage toward a scaled identity; it is not the DB2 auto-shrinkage estimator. No SciPy/scikit-learn runtime dependency is added.

A successful command archives the model and full split/recording-digest report under the runtime profile's `models/` directory and selects a validated persistent copy. Failure retains the previous selected model. The UI shows window accuracy, balanced accuracy, rest false activations and a confusion matrix. These are correlated windows from a small repetition holdout, not new-session performance or proof of scientific/clinical validity. This legacy command retains its historical split; use the research workflow below for explicit calibration budgets and independent test recordings.

## Research workflow and command contract

The private stdio protocol retains version 1 and adds these allowlisted methods. Data remain in the existing profile with additive `research_entities` and `research_publications` tables; acquisition tables and existing records are preserved.

| Method | Parameters | Result |
| --- | --- | --- |
| `prepare_demo` | None | Research library with deterministic labelled demo and source package |
| `research_library` | None | `{datasets,runs,models,results}`; latest 200 per collection |
| `create_research_dataset` | `name`, `calibration_recording_ids`, `test_recording_ids` | Immutable named dataset snapshot and SHA-256 |
| `run_research` | `dataset_id`, `condition`, `budget` (1/2/3), optional `name` | `{run,model,result}`; fitting and evaluation have separate durable run identities |
| `research_detail` | `collection` (`datasets/runs/models/results`), `id` | Complete saved entity |
| `use_research_model` | `model_id` | Validated model selected persistently for compatible replay/live |
| `recording_detail` | `recording_id`, optional `max_points` (100–5000) | Bounded decimated preview, original sample coordinates and supplied labels |
| `session_detail` | `session_id`, optional `max_points_per_recording` (100–1000) | Session membership plus separate bounded recording previews; no invented continuous clock |
| `start_guided_calibration` | `address`, `participant_key`, `budget`, `test_repetitions`, optional `channels`, `duration_seconds`, `rest_seconds`, `prepare_seconds`, `placement_note` | Guided session status |
| `guided_calibration_status` | None | Latest persisted session or null |
| `export_research_bundle` | `identifier` (run/result UUID) | Dependency-complete `myocontrol-research-v1` publication body |
| `queue_research_upload` | `identifier` | Operator-bound publication queued; sync status returned |
| `list_cloud_recordings` | Optional `offset` | Owner-scoped complete workspace recordings |
| `download_cloud_recording` | `recording_id` | Verified local recording, preserving source identity through the download cache |

Research datasets require completed labelled whole repetitions for `rest`, `fist` and `finger_spread`, one target participant and one signal configuration. Registered electrode-placement sessions cannot be silently combined. Calibration and test identities/digests must be disjoint. Roles are frozen before feature extraction; all budgets select the first 1/2/3 per-class calibration repetitions while test membership stays unchanged. Tests do not fit feature scaling, LDA or adaptation statistics. Labels are operator/dataset supplied, never inferred from live predictions.

Research LDA uses 200 ms windows, 100 ms steps and per-channel DC removal, with 0.5 seconds excluded at each edge of each 2–30 second labelled repetition. Raw per-class means and covariance statistics define an equal-prior estimator; train-only variance scaling and fixed 0.1 covariance shrinkage are folded into safe JSON coefficients. Personalisation mixes source and target class distributions using fixed target weight `budget/(budget+3)`, including the between-distribution covariance term. This is an explicit engineering protocol, not a tuned or validated optimal adaptation rule.

Evaluators compute accuracy, balanced accuracy, fixed-vocabulary macro-F1, per-class precision/recall/F1/support, confusion counts and rest false-activation rate. No-rest input produces null with a reason. The server stores these executor-computed metrics; no metric is manufactured for an unmeasured live session. Synthetic demo metrics are infrastructure evidence only.

Guided recording prompts calibration repetitions first, then independently labelled test repetitions. Each repetition is a separate recording linked to the session; completed sessions create a frozen dataset. Defaults are six-second holds, three-second preparation and rest. Pause is not supported during guided collection. `stop` cancels preparation/rest/acquisition, preserves acquired samples and marks the session stopped. Runtime failure is recorded as interrupted on next startup. Guided labels describe the requested pose; no claim of physiological label verification is made. Prompt/rest phases remain busy for update installation and model replacement guards.

JSON recording exports include original UUID, participant, completion status, purpose, gesture and ordered disjoint annotation intervals. Reimporting the identical exported identity is idempotent; changed identity content is rejected. Imported model files appear in Models with unregistered provenance and no fabricated training run or evaluation. Source packages/models/results are immutable local snapshots; selecting a model does not refit it.

Reproduce the bundled synthetic source estimator on a workstation with the pinned runtime NumPy environment:

```powershell
$env:PYTHONPATH='local-runtime'
local-runtime/.venv/Scripts/python.exe -m myocontrol_runtime.research.workstation --output data/artifacts/fresh-demo-source.json
```

The output directory must be writable and the output file must not already exist. Add `--family svm` or `--family mlp` for the corresponding demo package. `research/bundled_source.py` and `research/bundled_methods.py` contain the workstation-prepared synthetic packages collected during packaging. For general source fitting, pass `--data-dir PROFILE --recording-id UUID` repeatedly to declare the source membership, plus `--family`, `--name`, `--seed` and optional `--parameters optimizer.json`. Only source-training recordings are fitted; no target test is silently selected.

The separately provisioned HTTP worker runs `python -m myocontrol_runtime.research.worker --data-dir WORKER_PROFILE --credentials PRIVATE_WORKER_JSON` (or `--once`). The private JSON contains `base`, a scoped `training_worker` token, `operator_id` and `expires_at`; provision it through the authenticated client API described in the ML service guide. The worker verifies its actual identity, claims permitted jobs, renews the lease, downloads only the selected source recordings, fits locally and completes the job with an atomic report. Its durable lease and exact publication body recover lost responses. No database credentials, arbitrary executable jobs or cloud fitting are involved.

Research supports LDA, linear one-vs-rest squared-hinge SVM and a bounded one-hidden-layer tanh MLP. LDA mixes source/target statistics; SVM performs weighted source/target retraining; MLP fine-tunes with a bounded immutable source replay pool and frozen source scaler. Train-only transforms, seeds, optimizer configuration/termination, source-pool checksums and lineage are stored in safe JSON. The bundled demo contains workstation-fitted source packages for every method; Electron never fits a general source model. Own recorded datasets support target-only and compatible imported-source adaptation. Fixed-model evaluation never refits the model. Known separate calibration/test sessions create an explicitly independent-session split; unknown sessions are not promoted to independent validation. Run `python -m unittest discover -s local-runtime/tests` with `PYTHONPATH=local-runtime` for leakage, persistence, metrics, guided lifecycle, import/export and acquisition regression checks.

Workspace downloads preserve checked samples, original gesture intervals, calibration/test roles and guided-session descriptors. Membership is explicitly partial until all referenced recordings are downloaded; gaps between recording clocks remain unknown. Continuous multi-label imports can be split into derived whole repetitions with immutable original coordinates/checksums, and overlapping original intervals cannot cross data roles. Unknown original capture completion is research-only, and stopped captures remain stopped. Re-syncing a cached recording under its original owner is a no-op. Ordinary model inference requires matching declared units for every input source, including replay; normalized experimental models retain their explicit allowed-input-unit policy.


### Recording annotation transport

New outbox entries freeze payload version 3 at queue time. `original_annotations`
contains up to 1000 ordered, disjoint intervals (`gesture`, `start_sample`,
`end_sample`, `role`, `repetition`) in the original recording's sample clock.
A terminal guided-session descriptor preserves participant, budget, separate
calibration/test member UUIDs and electrode placement note. Metadata is bounded
to 256 KiB and immutable across upload parts. Existing version 1/2 entries retain
the exact earlier request shape for idempotent retries; absent legacy metadata
remains unknown.

Workspace downloads retain actual interval roles and reconstruct an
operator-specific local session UUID. Its `membership_status` remains `partial`
until all declared recordings have been downloaded, with missing original member
IDs listed explicitly. Each repetition retains its own clock; gaps between
recordings are never synthesized. Stopped recordings keep their stopped outcome
and remain unavailable as completed calibration data.


### Fresh-process engineering benchmark

From the runtime environment, run:

```powershell
python -m myocontrol_runtime.research.benchmark --output benchmark-new.json
```

The CLI runs nine fresh sequential child processes: LDA, SVM and MLP personalised
at budgets 1/2/3, each with a new temporary profile and the same frozen synthetic
test recordings. It imports bundled source packages; source fitting, Electron,
network access and acquisition devices are not invoked. Existing reports are
never overwritten. `--families svm --budgets 1 3 --latency-windows 1000` narrows
the experiment; the deterministic protocol seed is 7.

Each JSON measurement records algorithm-only adaptation and evaluation time,
the actual persisted application workflow time, Python tracked execution peak,
model JSON/file size, pool size and 1000 CPU latency calls after cache warmup.
Latency percentiles cover both cached prediction from precomputed features and
DC removal + feature extraction + prediction from a 200 ms window. They exclude
waiting for samples, transport, debounce, desktop rendering and actuation.
Algorithm probes run before the application workflow in each child; source
training and feature preparation are excluded from the algorithm-only timings.
The actual application timing includes validation, recording reads, extraction,
fitting, evaluation, persistence and its allocation instrumentation.

Process peak RSS is the child's lifetime high-water mark, including imports,
synthetic-profile preparation, native NumPy allocations and all probes. It is
measured using Windows `GetProcessMemoryInfo.PeakWorkingSetSize` in bytes, or
Unix `resource.ru_maxrss` (macOS bytes; Linux/other supported Unix KiB converted to
bytes). It is separate from Python tracked allocations and excludes the parent
and Electron. BLAS thread limits, Python/NumPy/platform versions, source hashes,
model hashes, calibration IDs and the fixed test snapshot digest are included.

A run on Windows 11, Python 3.12.6 and NumPy 2.2.6 completed all nine cases with
174 identical held-out synthetic windows. Across budgets 1/2/3, observed
application workflow time was 0.497-0.829 s for LDA, 0.580-1.063 s for SVM and
0.608-0.960 s for MLP. Full-child peak RSS was 58.0-58.5 MiB; DC/features/prediction
p95 was 0.032-0.078 ms. These host observations describe this synthetic CPU
workload; they do not establish physical-device latency or measured EMG accuracy.
The standalone report is `data/artifacts/research-benchmark-2026-11-28.json` from
the repository root.


### Pretrained model catalog

`list_pretrained_models` returns `{items, warnings}` with three always-available
synthetic source choices: `builtin-lda`, `builtin-svm` and `builtin-mlp`.
`use_pretrained_model(catalog_id)` selects one and returns the normal model
summary. Selection persists the human-readable catalog name and registers the
existing source metadata; it neither fits a source model nor imports the 39 demo
recordings. Signal compatibility is still checked when capture/replay starts.

The native launcher supplies `--pretrained-dir`; renderer requests select a
catalog ID and cannot supply model paths. Optional external catalogs use
`myocontrol-pretrained-catalog-v1`, SHA-256 of exact model bytes and restricted
`<id>.json` filenames. Catalogs are bounded to 256 KiB/64 entries, individual
models to 8 MiB. Bad optional catalogs do not hide the built-ins. External models
are copied from validated bytes into the local profile and carry unknown source
training provenance, with adaptation unavailable through the catalog.

`desktop/scripts/prepare-pretrained.mjs` always creates the generated packaging
catalog. If present locally, the existing ignored
`data/artifacts/db2-s1-lda-baseline/model.json` becomes `local-db2-lda`: five
classes, four DB2 channels `[0,2,4,6]`, 1000 Hz and unspecified input units. It is an
offline DB2 pilot, not a research source package or a validated BITalino model.
Its weights stay in ignored generated assets. Clean CI builds work without it.
For other local assets, pass `--config <path>` or set
`MYOCONTROL_PRETRAINED_CONFIG` to JSON with format
`myocontrol-pretrained-config-v1` and `models` entries containing `id`, `name`,
`path`, `source_kind`, `description`, `scope` and optional `optional:true`.
Relative source paths resolve against that configuration file. `npm run dev` and
`npm run build:runtime` prepare assets; packaging copies them into
`resources/pretrained`.


### Acquisition drafts and live recognition

Interactive `start_capture` records signals without classifier inference and
creates a durable draft by default. Natural completion, Stop, a connection
failure or process interruption leaves its actual terminal outcome intact.
Drafts are absent from the saved recording library and cannot be uploaded,
exported, replayed or used for training/evaluation before an explicit decision.
`list_recording_drafts(limit=50, offset=0)` returns `{items,total,next_offset}`;
`recording_detail` can preview a draft. `save_recording_draft(recording_id,
name=None)` preserves its capture status and optionally stores a 1-160 character
`display_name`. `discard_recording_draft(recording_id)` removes only a finalized
draft and its samples. Active drafts cannot be saved/discarded; empty failed
drafts can be discarded. On restart, interrupted drafts retain all committed
chunks and can be reviewed/saved without pretending acquisition completed.
The SQLite profile schema is version 3, preventing older runtime binaries from
exposing drafts as saved recordings.

`start_live_recognition(address, participant_key, sample_rate_hz=1000,
channels=None, duration_seconds=None)` requires a compatible selected model and
runs until Stop by default. It previews signals and emits predictions without
creating recording rows or chunks. During a running live session,
`start_live_recording()` begins an explicitly requested durable draft;
`stop_live_recording()` finishes that snippet while recognition continues.
Finalized snippets may be saved/discarded while live recognition continues.
Global Stop also finalizes an active snippet. Status exposes `mode: live`,
`recording_active` and nullable `recording_draft_id`. Live signal/prediction
events carry a null recording ID and the continuous acquisition-stream sample
clock; each stored snippet has its own independent sample clock starting at
zero. No between-snippet gaps are invented. Guided calibration deliberately
uses automatic saved repetitions (`draft=False`) and retains its existing
separate calibration/test protocol.


Guided collection accepts `review_each_repetition=True` for the interactive desktop
workflow (the default remains `False` for existing callers). At phase `review`,
`review_guided_repetition(recording_id, action)` accepts `accept` or `retry` for
that exact current recording. Incomplete attempts cannot be accepted. Accepted
recordings alone enter frozen calibration/test membership. All attempts and
rejections remain in local session history; rejected annotations retain the
capture-session audit reference and a research role without claiming accepted
guided-session membership. Existing upload descriptor schemas remain unchanged.
Stop/restart during review preserves samples without accepting the recording.
