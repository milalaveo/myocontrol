# MyoControl Desktop

Start in **Control** to use a ready-made or saved model. **Train a model** offers both target-only training and personalisation. The hand and four channels share the live workspace; the selected model and start/stop action remain visible in a sticky toolbar. See the [guided user workflow](USER_WORKFLOW.md).

The active protocol is A1–A4 at 1000 Hz with five classes: rest, fist, finger spread, wrist flexion and wrist extension. The [DB2 guide](../scripts/DB2_FOUR_CHANNEL.md) describes the current trained packages, separate rest capture, five-class personalization and local build. Its protocol supersedes historical demo examples below. See [measured results and outstanding hardware validation](../experiments/db2_four_channel/REPORT.md).

Electron, React and Carbon White for acquisition, local recordings and replay. Electron starts a Python child process over private JSON-lines stdio; it opens no localhost HTTP server. Cloud access runs outside the renderer. General model training belongs to the separate local workstation, not this runtime or the cloud.

## Develop

Requirements: Node.js 22.12+ and Python 3.12. From `desktop/`:

```sh
npm ci
npm run setup:runtime
npm run dev
```

`npm run dev` runs Vite HMR for React/CSS and watches Electron main/preload and Python source. Successful main/preload builds and Python changes restart Electron only after capture/replay is idle; paused work also defers restart. TypeScript errors keep the last working process alive. Close the application to stop the dev server and compiler. Development uses a separate `MyoControl Development` profile unless `MYOCONTROL_PROFILE` is explicitly supplied. No installer is needed for this development loop.

Or build with `npm run build`, then `npm start`. Development Python is in `local-runtime/.venv`. `MYOCONTROL_BOOTSTRAP_PYTHON` selects the interpreter used to create it; `MYOCONTROL_PYTHON` overrides the development runtime executable. Packaged builds always use the bundled executable.

## User flow

Choose a model under **Acquisition → Choose model** or **Models → Choose a model**. **Ready-made** lists bundled synthetic LDA/SVM/MLP and optional pretrained assets included at build time; this workstation also includes the exploratory five-gesture DB2 LDA. **Saved models** reuses models already selected or trained in this profile. **Import a file** explains and opens an external MyoControl model JSON; signal recordings belong under Recordings. Selection persists after restart and does not create demo recordings or run source training. Inspect channel order, units, classes and the model's scope before choosing an input.

1. Turn on BITalino and select **Scan sensors**. Windows discovers Classic Bluetooth sensor candidates and serial endpoints; **Bluetooth settings** opens system pairing, then **Rescan sensors** refreshes the list. Choose the outgoing serial port (Windows `COM…`, macOS `/dev/…`). The explicit selection is remembered in this OS user profile. Incoming ports are not selectable; manual entry remains available. The default is **four analog channels A1–A4 at 1000 Hz**, ten seconds. More/fewer channels can be explicitly selected. The bundled Windows path requires paired Bluetooth serial/SPP; unsupported direct MAC input gives an actionable error. BLE-only sensors are not supported. Discovery does not open the port or prove the sensor responds; capture validates the actual connection. Other operating systems enumerate serial ports after OS pairing.
2. In **Acquisition ? Record signals**, enter a participant pseudonym and start recording. Stop to review the durable draft, then explicitly **Save recording** or **Discard**. Drafts survive restart and are excluded from Recordings until saved. In **Live recognition**, choose a compatible model and start recognition without creating a recording. **Record session** and **Stop recording** independently capture a draft while recognition continues. A connection or sequence error stops the session and returns the hand to neutral. Reconnect explicitly.
3. Open Recordings to replay, export JSON, or queue a completed/stopped recording for synchronization. Replay has its own screen with transport controls, the signal chart and an optional model/hand preview; it contains no device setup. Imported signals retain their actual channel mapping; two channels are never padded to four.
4. For a device-free check, import the bundled **synthetic** demo and replay it from Recordings. It is not measured EMG and includes no trained model.
5. Import an exported `time-domain-4ch-v1` LDA JSON for compatible replay/live inference. Device inference additionally requires an explicitly matching ordered `channel_map` and `units` in the model contract. Legacy models without these declarations are limited to engineering replay. Models are parsed as JSON, never unpickled.
6. Sign in under Cloud sync with an operator account and the API base URL supplied by your administrator. The Cloud URL field starts empty; enter it manually (for example, `https://your-server.example/api`, or `http://localhost:8000` for local Compose). Include `/api` if your deployment uses that prefix. Select Sync on a recording. Upload parts contain at most 10,000 samples and retain original coordinates. Retries reuse the same operator-owned identity, including after signing in again. Conflicts remain visible and are not overwritten.

Credentials stay in Electron main/Python memory, encrypted with Electron safeStorage where a secure OS backend is available. There is no plaintext fallback. On systems without a secure backend, sign-in lasts for the session. A local application profile is a workspace shared by its OS user; use separate OS profiles when local recordings must be isolated.

## Build and verify

```sh
npm run build
npm run test:e2e
npm run build:runtime
npm exec electron-builder -- --win nsis --publish never
```

`npm run dist` rebuilds everything and produces the current platform's installer in `release/`. It bundles Python, NumPy, pyserial and BITalino SDK; end users do not install Python, Node or Docker. Native builds are required per OS/CPU. Windows installers are unsigned unless a signing certificate is configured. For macOS build on Apple Silicon using `npm exec electron-builder -- --mac --arm64 --publish never`; distribution signing/notarization requires the corresponding Apple credentials.

The Electron e2e tests use the real Python runtime: ready-made/saved/file model selection, all-family batches, frozen-model evaluation, native package/model exports, continuous-label segmentation with original coordinates, demo research and explicit dataset creation, four-channel defaults, offline import/replay/pause/stop, sensor selection, updater behavior, legacy calibration, restart persistence and renderer isolation. No physical sensor is required; these tests establish code and synthetic-demo behavior, not acquisition accuracy. Set `MYOCONTROL_TEST_EXECUTABLE` to a packaged executable to run the same check against bundled Python. Test profiles are created in the OS temporary directory.

From the repository root, run runtime tests with Python 3.12:

```sh
# Windows: set PYTHONPATH=local-runtime, then use local-runtime/.venv/Scripts/python.exe
PYTHONPATH=local-runtime local-runtime/.venv/bin/python -m unittest discover -s local-runtime/tests -v
```

## Implementation boundaries

This build adds a durable local research library, explicit calibration/test datasets, LDA/SVM/MLP training and compatible source-model personalisation. Bundled source models are reproducibly fitted by separate workstation tooling, not by the Electron process. Research publication requires the matching upgraded cloud API; recordings retain their existing independent upload queue.

The SDK adapter has simulated-device tests, and Classic Bluetooth acquisition was checked on Windows with a physical BITalino. M1 Pro compatibility has not been verified with hardware. Electron portability alone does not establish SDK/OS compatibility. The SDK is pinned to `bitalino==1.2.6` and installed without its optional PyBluez dependency for the paired-serial path; retain upstream license information when distributing its bundled code.

## GitHub Actions builds and release notes

`Desktop builds` runs on pushes to `main`, pull requests and manual dispatch. Its native matrix targets Windows x64, macOS Apple Silicon arm64 and macOS Intel x64, including the matching Python runtime. Each platform runs runtime tests, formatting, the Electron e2e test and the same test against the packaged application. macOS builds must pass their native CI jobs before those packages are considered verified.

Builds are identified by the first 12 characters of the commit SHA; no manual version bump or version tag is required. The internal `package.json` version remains a technical Electron requirement. Successful push/manual build packages are downloadable from the run's **Artifacts** section for 14 days:

- Windows: `MyoControl-<SHA>-windows-x64-setup.exe` and an install-free ZIP. Extract the entire ZIP and run `MyoControl.exe`; user data belongs to the Windows user profile.
- macOS: `MyoControl-<SHA>-macos-<arm64|x64>.dmg` and `.zip`.

After all desktop matrix jobs succeed, a push to `main` automatically publishes a **GitHub Release** named `build-<SHA>` with the packages and GitHub-generated release notes. No manual publication is required. If a rerun finds a draft for that commit, it refreshes the assets and publishes it; already-published releases and their assets are preserved. PRs validate packages without uploading installers or creating releases. The workflow does not deploy the server.

Generated notes list merged pull requests, contributors and a comparison link, grouped using `.github/release.yml`. Use descriptive PR titles and labels (`enhancement`, `bug`, `dependencies`, etc.). Only the release job receives `contents: write`; other jobs use read access. No additional API secret or AI service is required.

Windows packages are unsigned; macOS packages are unsigned and not notarized, with Hardened Runtime disabled for these test distributions. Signing/notarization and real BITalino hardware testing remain separate work. Intel packages require a macOS version supported by the bundled Electron release; they do not target the original OS of a 2010 Mac mini.

Cloud URL is the API base, which may include `/api`, rather than the static website root. No deployment domain is built into the application. The update subsystem writes a bounded diagnostic log; general runtime/cloud file logging remains unimplemented.

## Windows application updates

The current application version is always visible in the navigation footer, including unpacked and development builds. Download/install controls appear only when an update is available.

The installed Windows NSIS application checks the public GitHub release feed after startup and every 30 minutes. When a newer version is available, a notification at the bottom left of the sidebar shows its version and background download progress, then offers **Install update** with an explicit app-restart notice. The notification stays hidden when no update is available. Installation is explicit and requires the real runtime to be idle/failed; capture, calibration recording, paused/running replay and new actions cannot race the installation. The runtime is shut down before the installer runs. Closing the app normally does not silently install an update. Local recordings, encrypted credentials and the selected sensor remain in the existing user profile, outside the replaced application directory.

This feature is enabled only after an NSIS installation creates its installation marker. ZIP/unpacked, development, test and macOS builds do not attempt NSIS updates. The first updater-enabled release must be installed manually; earlier versions cannot update themselves. macOS auto-update/signing and a ZIP replacement launcher are not implemented.

CI assigns technical version `0.2.<GITHUB_RUN_NUMBER>` automatically before packaging, while filenames and release tags still use commit SHA. Windows publishes `latest.yml` and installer `.blockmap` alongside the setup executable. The generic feed uses the public GitHub release URL, not the deployment server or operator credentials. `latest.yml` is shared only by Windows x64; no conflicting macOS architecture metadata is published. The release is marked latest after the complete platform matrix succeeds. Manual and PR builds do not publish a release.

Updater errors leave the current app installed; no downgrade is allowed. Update events and sanitized error codes are written to `logs/updates.log` under the app's user-data directory (1 MiB rotation plus one previous file). Passwords, tokens, arbitrary exception bodies and research signals are not logged. Current Windows packages remain unsigned; download checksums come from the HTTPS update manifest, and no Authenticode publisher identity is configured. Distribution signing remains separate work.

Run `npm run test:updates` for restart/download/error regression checks. Sensor discovery and SDK tests are in `local-runtime/tests`; automated UI tests use controlled discovery results and do not pair or acquire from hardware. Successful simulated tests do not establish a real device connection.

Imported models are copied into the runtime profile and validated again on each launch. The original filename and model checksum are retained; moving or deleting the source file does not affect the saved model. **Clear model** removes the persistent selection. A failed import keeps the previous model, and an unreadable saved copy leaves acquisition available with an explanatory recognition status.

Local LDA inference supports two-channel (`time-domain-2ch-v1`) and four-channel (`time-domain-4ch-v1`) models. The loaded model shows its channel count and sample rate. Use a separately trained two-channel model for A1/A2; a four-channel model remains incompatible with two-channel recordings. Imported-model compatibility alone does not establish recognition accuracy; evaluate on separate labelled recordings under Experiments.

## Local research workflow

Open **Experiments > Prepare demo dataset** to install labelled synthetic source/calibration/test repetitions and pre-fitted source models for LDA, SVM and MLP. Choose **New experiment**, a saved dataset, target-only training, source-model evaluation or compatible personalisation, then a budget of one, two or three calibration repetitions per gesture. Test membership stays separate and unchanged. Every supported action works without a sensor; all synthetic outputs remain labelled as engineering demonstrations, not measured-EMG performance.

For your own data, collect labelled repetitions and choose **Experiments > Choose saved recordings**. Explicitly assign rest, fist and finger-spread recordings to Calibration or Test, name the frozen dataset and save it. A record cannot have both roles; every class is required in each role. Use one registered capture session per role; calibration and test may use different sessions for an independent-session evaluation. Choose a model family and a compatible source package for adaptation. Registered and unknown-session recordings cannot be mixed. The runtime checks hashes and original sample intervals to reject overlap.

**Acquisition > Guided calibration session** uses the selected sensor/participant, two or four channels at 1000 Hz, a placement note and the chosen calibration budget. Timed preparation, six-second held poses and rest prompts collect separate calibration and two held-out test repetitions per gesture. Stop cancels the whole session and preserves captured data. Completed sessions create a frozen dataset. Hardware acquisition must still be validated with the actual BITalino; automated tests use controlled acquisition.

**Models** lists saved research/imported models and declared compatibility; **Use model** selects the persistent local copy. **Results** shows computed accuracy, balanced accuracy, macro F1, rest false activations, per-class metrics and confusion counts. Advanced reproducibility details preserve IDs, hashes and exact memberships. **Sync research to workspace** queues the linked run/model/report after sign-in; raw samples are a separate recording upload. Saved local work survives cloud loss, and duplicate retries retain publication identity.

Under **Recordings**, choose **On this computer** or **In workspace**. Complete workspace recordings of at most one million samples can be downloaded as a local copy. Missing-length legacy uploads remain explicitly unknown; partial recordings are not offered for training. **Visualize** opens the original recording's decimated waveform, channel toggles, time zoom and stored label intervals. Display decimation never changes training samples or ground-truth labels.

## Personalisation

The **Personalisation** page separates participant-specific adaptation from acquisition and comparison experiments. Choose the target participant and sensor, then collect a guided calibration/test session or choose a saved frozen dataset. The page identifies the source model, target participant, calibration budget and output. Collection only creates data; **Run personalisation** explicitly performs adaptation and saves a new version. The source model remains immutable. Compatible source packages must contain known training provenance and matching signal/features/classes; a demo source is not silently usable for physical sensor data. Test membership remains separate from calibration membership.

Guided collection currently prompts rest, fist and finger spread on two or four channels at 1000 Hz. The selected budget applies per gesture; two additional test repetitions per gesture are held out. Each repetition pauses for a signal preview and **Accept recording** / **Record again**. Rejected attempts remain in the collection history and are excluded from the frozen calibration/test dataset. Stop preserves partial session history. Review the collected data before fitting; collecting a session does not establish recognition quality. Saved datasets and advanced comparisons remain available in Experiments. The earlier automatic-holdout training API remains for compatibility, but its former UI is removed to keep one explicit dataset workflow.

### Research packages, evaluation and batches

**Import model package** opens a native file picker for validated source packages. The Models table exports either a source package (source model plus frozen provenance and adaptation material) or a safe model JSON. Ordinary model JSON can also be loaded under Acquisition; unknown training provenance is explicitly labelled, and does not qualify that model for adaptation. Paths are chosen by Electron dialogs and are never passed freely from the renderer.

In **New experiment**, choose **Evaluate a saved model on the frozen test** to create a new evaluation without fitting or changing the model. The report records a zero calibration budget and keeps the model identity. **Run a comparison batch** selects model families, tasks and budgets; runs execute sequentially with progress. A failure stops the batch while preserving finished runs. Source-dependent tasks without a compatible source package are omitted from the displayed run count.

The local libraries read all persisted pages before filtering; Carbon pagination controls the visible rows, and dataset selection can search records beyond the former 200-record limit. For a continuous annotated recording, open **Visualize > Create labelled repetitions** to derive 2?30-second whole repetitions. The runtime preserves original recording identity, checksum and sample coordinates; derived intervals can then receive explicit calibration/test roles.

Pagination regression checks:

```powershell
node --test --test-isolation=none tests/library-pages.test.mjs
```

E2E screenshot artifacts are optional (`MYOCONTROL_E2E_SCREENSHOTS=1`); behavioral assertions run independently because hidden Windows compositor capture can stall.
