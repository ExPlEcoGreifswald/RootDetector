# Root Detector Technical Guide

This document is for developers, maintainers, release builders, and researchers who need implementation details. The shorter [README](README.md) is the user-facing installation and operation guide.

## System Overview

Root Detector is a local Flask application and command-line tool for analyzing minirhizotron images. It extends the shared `DigIT-Base-UI` Git submodule with root-specific detection, exclusion-mask, tracking, training, and export behavior.

```mermaid
flowchart LR
    UI["Browser UI"] -->|"upload and JSON"| APP["Flask application"]
    APP --> PIPE["Pipeline manager"]
    PIPE --> DET["Detection"]
    PIPE --> TRACK["Tracking"]
    APP --> TRAIN["Training"]
    DET --> MODELS["PyTorch model packages"]
    TRACK --> MODELS
    APP <--> CACHE["Ephemeral cache"]
    APP --> EXPORTS["Persistent detection archives"]
    APP -->|"progress/status"| UI
```

`main.py` dispatches CLI operations or starts the browser application. At development startup, Jinja templates and frontend files are compiled into ignored `static/` output. Uploaded sources and intermediate results are written under the startup-cleared `cache/`. Completed Detection ZIPs are written atomically to persistent `exports/` under the instance path so a failed browser save can be retried after restart. Tracking ZIPs still use the temporary cache.

## Automated Analysis Pipeline

The primary browser workflow is now:

```text
select images -> validate and pair -> upload once -> detect each image
              -> track valid adjacent pairs -> review summary -> export
```

`backend/pipeline.py` owns in-process runs and exposes start, status, cancel, and retry operations. Inference remains sequential to protect memory, but workflow control is automatic. Each image or pair receives an explicit state such as `queued`, `detecting`, `tracking`, `completed`, `failed`, `skipped`, `review_required`, or `cancelled`.

A failed detection does not stop independent images. Pairs that depend on failed images are skipped with a structured reason and diagnostic ID. Retrying resets failed, skipped, or cancelled work while retaining successful results. Detection checks cancellation between inference patches. Tracking checks before and after each descriptor operation and after every 512-point matching batch; the status dialog exposes the current matching phase and progress. A single active PyTorch descriptor operation remains cooperative rather than forcibly pre-empted.

The browser controller in `frontend/roots/pipeline.js` uploads sources, creates a run, polls status, applies results to the existing Detection and Tracking interfaces, and presents a final summary. Run state is held in memory and is lost when the application restarts.

## Detection and Tracking Artifacts

Opt-in preparation uses `POST /api/preparation/inspect` and `POST /api/preparation/apply` before ordinary image import. It stages one source at a time, enforces 64 MiB encoded and 16 million decoded pixels, and accepts single-page 8-bit RGB/grayscale PNG, JPEG, or TIFF with default orientation. Crops must be at least 1280 × 1280 pixels for the released model's patch stitcher. Pillow loads the complete image: this is **not** region decoding for arbitrarily large TIFFs. The downscaled preview is display-only; lossless PNG crops retain original decoded pixels without resampling. Original files remain unchanged. The optional client-side batch operation serially uses the same original-pixel rectangle for sources with identical dimensions, skips failures, and retains per-image manifests; it never selects random coordinates or aligns dates. Crop bounds precede the filename date token to prevent pairing different numeric ROIs; identical coordinates still require visual confirmation of physical overlap.

`/api/preparation/import` restores a bounded prepared ZIP or loose PNG/manifest bundle after verifying hashes, dimensions, and names. Detection/tracking archives retain these manifests. `/api/preparation/companion` accepts a matching prepared-size annotation/exclusion mask, or crops an original-size mask only after explicit coordinate confirmation. Separate companion provenance records retain the source-mask hash, operation, and output hash; they never imply annotation review. `/api/preparation/validate` verifies restored records against cached bytes and can atomically reconnect exclusion masks to detection. Result archives include those companion files and records, allowing later-session reuse. Multi-page, higher-bit-depth, alignment, and region-capable large-TIFF decoding remain follow-ups.

Detection retains a soft root-probability array for tracking and separately creates the normal binary segmentation, skeleton, and statistics. Internal artifacts use the dependency-derived SHA-256 key:

```text
rootdetector-segmentation-<cache-key>.npy
rootdetector-segmentation-<cache-key>.png
rootdetector-segmentation-<cache-key>.json
rootdetector-exclusionmask-<cache-key>.*
```

The JSON manifest records the schema and operation versions, input name/hash/size, selected model or custom-mask hash, storage type, array shape, and hashes of the cached array and preview. A changed dependency or damaged artifact selects a new key or triggers recomputation. Detection and tracking therefore segment each compatible image once without silently reusing stale work.

Tracking groups filenames by sample and date, sorts each group chronologically, and constructs consecutive pairs. If no prefix occurs at two or more dates, the interface explicitly identifies the run as detection-only and shows the required naming pattern. `backend/tracking_matcher.py` uses the released model for descriptor extraction and owns a versioned, cancellable copy of the released 2022 brute-force algorithm. It matches points in 512-point batches, interpolates a deformation field, warps the first probability and exclusion masks into observation-2 coordinates, and creates RGB/RGBA turnover maps. The original `first` policy remains the default and uses only the warped exclusion mask from observation 1. This branch also exposes `second`, `union` (either observation), and `intersection` (both observations) for controlled scientific comparison. For union/intersection, either both masks must exist or neither can be used; one missing mask raises a descriptive error. Both missing means no exclusion masking. Selecting another policy can change turnover counts. A pair with fewer than 16 automatic matches is marked for review; a pair exceeding the configured skeleton threshold is skipped rather than returned as a server error.

Detection exports use `RootDetector-detection-results_<UTC timestamp>_<short ID>.zip`, stable across retries. App-managed recovery ZIPs live in `%LOCALAPPDATA%\RootDetector\exports` (installer) or `exports` beside a portable package. The latest prepared archive survives restarts; a superseded managed ZIP is removed only after its replacement is ready and active transfers of the old ZIP finish. Older-version ZIPs and files saved by the browser are never pruned by this rule. Combined tracking exports use `RootDetector-tracking-results.zip`. Only complete tracking results, including review-required pairs, are eligible for export; a failed rerun clears its prior result. Prepared-image exports carry their crop manifest.

Tracking exports include cached segmentations, a growth map, matched-point/model/matcher metadata in JSON, pair CSV statistics, and a combined tracking ZIP. Each run gets an immutable 32-hex result ID and SHA-256 profile of ordered input and segmentation hashes, segmentation-preview hashes, mask identities, model identities, sampling mode, exclusion policy, device, and matcher version/seed. Before exporting a run, the backend checks both cached probability arrays and previews against that profile; if either changed or disappeared, rerun tracking. Run-specific maps, CSV, and JSON do not overwrite earlier variants; pair-named CSV/JSON remain latest-result compatibility aliases. The browser passes result IDs to the ZIP endpoint. The ZIP manifest records each selected profile and maps every `statistics.csv` row to its result/profile ID through `statistics_rows`, including repeated runs of the same pair. CSV output retains the declared same/decay/growth/background/mask columns and Python's quoting.

Old pair-only export requests and imported results without a result ID remain supported. New result imports require matching input, segmentation, and model identities before manual corrections; if these differ on another machine, rerun tracking rather than reuse old points. Older imports without profile metadata retain weaker filename/model checks. The app displays only the latest result per pair, so download each variant for comparison.

The default **Original sampling** retains the stored `legacy` value and matcher version 1 for backward compatibility. Opt-in **Seeded sampling** retains the stored `deterministic` value and matcher version 2; it uses a local NumPy `RandomState` seeded from SHA-256 of ordered source images, soft segmentations, selected model identities, and sampling constants. This fixes sampling variability but does not guarantee cross-device numerical identity; compare packaged CPU/GPU results and visually review matches before changing the default.

## Repository Layout

| Path | Purpose |
| --- | --- |
| `backend/` | Flask extension, pipeline, detection, tracking, evaluation, training, settings, and CLI |
| `frontend/roots/` | RootDetector-owned browser overrides and pipeline controller |
| `templates/roots/` | Root-specific toolbar, tabs, settings, and progress dialogs |
| `base/` | Pinned shared UI/service submodule; it should remain clean |
| `models/` | Download manifest and ignored runtime model files |
| `models_src/` | Source packaged into the legacy segmentation models |
| `tests/testcases/` | Fast orchestration/API/cache/CSV tests and real-model smoke test |
| `docker/core/` | Reproducible Python 3.7 CPU test/application image |
| `build.py` | PyInstaller release builder |
| `.github/workflows/build.yml` | Manually dispatched Windows binary build |
| `.github/workflows/build-installer.yml` | Build and verify per-user online and offline installers |

Do not edit generated `static/`. Root-specific changes that must be committed atomically belong in this repository rather than as an uncommitted change inside `base/`.

## Runtime and Model Distribution

The reference stack is Python 3.7 with PyTorch 1.10.1 and TorchVision 0.11.2. This legacy environment is not compatible with the host's current Python 3.14 installation, so Docker is the recommended local baseline.

RC10 separates the application version, PyTorch runtime variant and reference model set. The build excludes development-only Torch `.lib` files, not runtime DLLs. Startup validates the installed library inventory before loading Torch. An unavailable requested GPU still raises an error rather than silently switching inference to CPU.

- **Offline Setup** bundles the CUDA 11.3 runtime (also supports CPU) and all five models. Each packaged Torch DLL is checked against the pinned wheel.
- **Online Setup** embeds the app, a standalone verifier and its build-time component catalog. Auto selection preserves the installed runtime, or checks for NVIDIA hardware on a fresh machine. Select CPU or CPU + NVIDIA explicitly in Setup to change it. Command-line options: `/RUNTIME=auto`, `/RUNTIME=cpu`, `/RUNTIME=cu113`. Only this package creates `ONLINE-MODE.txt`, allowing a CPU-only installation.
- **Portable ZIP** uses first-launch provisioning. Moving a CPU-initialized portable folder to a GPU machine requires fresh provisioning. Use a new folder for upgrades.

Online Setup hashes program files against its embedded catalog, not the user's model cache. It copies matching bytes to temporary staging. A missing or mismatched runtime library requires the entire pinned PyTorch wheel, not a binary patch. Models download individually from the approved release. Changes to a known reference set require explicit confirmation; silent Setup declines them. CPU-only or app-only updates need no separate component downloads if every required file matches. Temporary space must still cover staging, the installed copy and any downloaded wheel.

Failed downloads stop before program replacement. Setup moves the old Torch library folder aside during installation and attempts restoration on failure. If maintenance is interrupted and `main/torch/lib.previous` or `lib.incomplete` remains, preserve these folders and review the installer log before retrying. This is not a full application rollback. Keep the previous installer and back up your data.

The installer's `INSTALL-MODE.txt` marker activates `%LOCALAPPDATA%\RootDetector` for settings, reference and locally trained models, logs, and working cache before backend imports. A per-user lock prevents a second installed copy from clearing the first copy's working cache. Setup and uninstall hold exclusive access to that same lock file while changing program files, blocking active applications across Windows sessions (including SSH/RDP) and preventing application startup during maintenance. The older session-local application mutex remains an additional guard. Setup releases the file lock after installation changes finish and before its optional postinstall launch; failed/cancelled maintenance and process exits release the handle without deleting user data. Program files remain under `%LOCALAPPDATA%\Programs\RootDetector`; uninstall does not remove the user-data directory. Upgrades replace the packaged Torch DLL directory to avoid retaining obsolete libraries. The portable ZIP has no marker and retains its existing in-folder behavior. Windows CPU/GPU, installation, and upgrade acceptance must pass on the exact artifacts before release.

Model files contain executable code. `backend/model_trust.py` checks the loaded bytes against the official manifest or an explicit approval in the current instance's `trusted-models.json`. Earlier custom models remain on disk. An untrusted saved selection blocks processing instead of silently switching models. Verify the SHA-256 with the producer before approving any external model in **Settings → Review local models**. Browser training saves register their exact digest automatically. Changing the name, category or bytes requires fresh approval. Keep the trust registry separate from imported data.

Evaluation rejects masks with different shapes instead of broadcasting them. A metric with a zero denominator is `None` internally and `N/A` in CSV: IoU/F1 are undefined when both masks have no positive pixels, precision when there are no predicted positives, and recall when there are no annotated positives. One-sided empty masks have zero IoU/F1. Existing nonempty definitions and the treatment of red annotation pixels remain unchanged.

The [models-v1 release](https://github.com/ExPlEcoGreifswald/RootDetector/releases/tag/models-v1) preserves the five RC8 packages byte-for-byte; see [MODELS.md](MODELS.md). `backend/settings.py` pins the SHA-256 of the LF-normalized UTF-8 manifest independently of the files. A new approved set requires a new release, an updated manifest, release URL and digest, a provenance update and model regression tests.

Both installers leave all five approved packages in the program directory. First launch copies missing or invalid official models from there into the per-user model directory, verifies each staged file and atomically installs it. Installed apps do not fetch models at launch. If both copies are bad, rerun Setup. Portable builds and source checkouts fetch missing or invalid files; prefetch explicitly for CI. Do not copy entire workstation model directories into packages.

Older versions could save trained weights under an official filename. Before replacing a mismatched file, RC9 preserves it alongside the replacement with a unique `.unverified` suffix. The app does not load or bundle these backups. Repair stops if the copy fails. Recover only known, trusted files under a distinct model name and review them in Settings.

## Docker Development

```bash
git submodule update --init --recursive
docker compose -f compose.core.yml build
docker compose -f compose.core.yml run --rm model-fetch
docker compose -f compose.core.yml up app
```

Open `http://127.0.0.1:5000`. Run tests in another terminal:

```bash
docker compose -f compose.core.yml run --rm test-fast
docker compose -f compose.core.yml run --rm test-smoke
```

`test-fast` covers state transitions, retry, cancellation, training jobs, tracking matcher/provenance, request validation, download integrity, cache invalidation, and exports. `test-smoke` uses released models to check detection/tracking/export and matcher equivalence with the released package.

Run every `tests/testcases_js/test_*.js` file with Node. Rendered import/detection/model-switch/tracking/export acceptance uses a separate pinned Playwright runner; see [tests/browser/README.md](tests/browser/README.md) for the disposable-server command. The old Selenium modules were replaced rather than silently skipped. `python -m pytest --collect-only -q tests/testcases` must collect without missing browser dependencies. Windows packaging workflows run all Python and Node regressions; the core workflow also runs the real browser acceptance.

`node tests/testcases_js/test_upload_reliability_node.js` exercises browser-side error normalization and simulates a transport failure on image 71 of 86. It verifies the bounded retry and that the next attempt reuses the first 70 acknowledged uploads. `node tests/testcases_js/test_tracking_utils.js` verifies strict filename dates, consecutive temporal pairing, and rejection of same-day duplicates. The Windows build workflow also checks tracking export state, settings-load failure, pipeline upload isolation, and reviewed training labels before packaging.

The fast suite is suitable for every change; run the model-dependent smoke suite before proposing a release. Record test counts and timing with the relevant commit rather than relying on historical figures.

## Native Source Development

Where a compatible Python 3.7 environment is available:

```bash
git clone --recurse-submodules https://github.com/ExPlEcoGreifswald/RootDetector.git
cd RootDetector
python3.7 -m venv venv
source venv/bin/activate              # Linux/macOS
# venv\Scripts\activate             # Windows cmd.exe
python -m pip install 'pip<24.1'
pip install -r requirements.txt
python fetch_pretrained_models.py
python main.py
```

Missing models are also downloaded on startup, but explicit fetching gives clearer offline failures and verifies readiness before loading the UI.

The repository contains the `base/` UI as a Git submodule. A normal clone does not populate it unless `--recurse-submodules` is used (or `git submodule update --init --recursive` is run afterward). GitHub's automatically generated source ZIP therefore must not be presented to nontechnical users as a ready-to-run Windows application.

## Command-Line Workflows

Quote patterns so Python, not the shell, expands them.

```bash
# Detection
python main.py --process \
  --input 'images/sample_data/WM/*.tiff' \
  --output root-results.zip

# Evaluation
python main.py --evaluate \
  --predictions 'root-results.zip' \
  --annotations 'annotations/*.png' \
  --output evaluation.zip

# Segmentation-model training
python main.py --training \
  --input 'training/images/*.tiff' \
  --annotations 'training/annotations/*.png' \
  --model models/detection/2023-03-22_028a_WM.pt.zip \
  --epochs 10 --lr 0.0001 \
  --output retrained-model.pt.zip
```

CLI custom model overrides can supply an independently verified digest via `--model-sha256` for `--model` or `--exclusionmask-model-sha256` for `--exclusionmask_model`. An unmodified official package needs no extra flag.

Tracking runs in the desktop/browser UI. Browser/API training uses `training_type`, `epochs`, and `learning_rate`; the command-line option `--lr` and API field `lr` remain compatibility aliases. If both API names are supplied, their values must match. **Files → Restore Detection Results** loads prior prediction PNGs or ZIPs as detection results without registering training labels. **Training → Import Reviewed Labels** accepts matching PNG masks only; browser training selects these separately imported labels and requires an explicit per-run confirmation that all were independently reviewed. Both `/api/training/runs` and legacy `/training` reject requests without `label_review: {"source":"user_reviewed","confirmed":true}`. The browser also sends `label_filenames`, one separately named PNG per source image, avoiding collisions with cached detection outputs; older clients may omit this field and use conventional annotation names. The confirmation is an auditable user assertion, not proof of label quality; users must not relabel predictions as reviewed masks without independent review. CLI users remain responsible for supplying reviewed masks. Browser training starts an asynchronous run, polls progress, and can enter `queued`, `running`, `cancelling`, `completed`, `cancelled`, or `failed`. Only a completed run can be saved. Legacy released models are wrapped so swallowed runtime errors become failures, while newly built model sources return the state directly. A full released-model training run is still required on each supported CPU/GPU target before release.

CLI commands now return meaningful process exit codes: `0` for success, `1` for failure or invalid input, `2` when image processing produced partial results, and `130` for cancelled processing or training. Running `python main.py` without a CLI operation still starts the browser application.

Soft segmentation and exclusion-mask caches are content-addressed. Their sidecar manifests bind cached arrays to input hashes, model or custom-mask hashes, operation/schema versions, and artifact hashes. Modified or truncated artifacts are recomputed. Tracking ZIPs retain descriptive filenames and include `tracking-results-manifest.json`; schema 2 warns that older tracking CSVs may contain values under incorrect headers.

## HTTP Interface

| Endpoint | Purpose |
| --- | --- |
| `POST /api/models/trust` | Approve the reviewed local model by category, filename and SHA-256; requires explicit confirmation |
| `GET /api/session` | Return the random per-launch request token and upload limits |
| `POST /file_upload` | Store an uploaded file in the cache |
| `POST /api/preparation/inspect` | Stage one bounded source and return metadata plus a display-only thumbnail |
| `POST /api/preparation/apply` | Write a lossless PNG crop with its original-pixel ROI manifest |
| `POST /api/preparation/import` | Validate and restore prepared PNG/manifest bundles |
| `POST /api/preparation/companion` | Validate or explicitly crop a matching annotation/exclusion mask |
| `POST /api/preparation/validate` | Verify preparation and companion provenance against cached files |
| `POST /api/preparation/<id>/discard` | Remove temporary source, thumbnail, and crop |
| `POST /api/pipeline/runs` | Validate sources/pairs and start a run |
| `GET /api/pipeline/runs/<id>` | Return progress, item states, errors, and results |
| `POST /api/pipeline/runs/<id>/cancel` | Request cooperative cancellation at the next safe checkpoint |
| `POST /api/pipeline/runs/<id>/retry` | Retry failed, skipped, and cancelled items |
| `POST /api/training/runs` | Validate inputs and start an asynchronous training run |
| `GET /api/training/runs/<id>` | Return training state, progress, result, or diagnostic error |
| `POST /api/training/runs/<id>/cancel` | Request cooperative training cancellation |
| `POST /process_image/<name>` | Run the legacy single-image detection path |
| `POST /process_root_tracking` | Run or manually correct one tracking pair |
| `POST /postprocess_detection/<name>` | Rebuild detection artifacts after threshold editing |
| `POST /compile_tracking_results` | Create the combined tracking ZIP |
| `POST /training` | Legacy blocking adapter backed by the same training job manager |
| `POST /stop_training` | Legacy cancellation adapter for the active training run |
| `POST /save_model` | Save a successfully completed training result |
| `GET/POST /settings` | Read or update model/runtime settings |
| `GET /stream` | Server-sent processing events |
| `GET /images/<path>` | Serve cache artifacts |

All `POST`, `PUT`, `PATCH`, and `DELETE` requests require the `X-RootDetector-Token` returned by `/api/session`. The browser installs this header automatically. The server rejects cross-origin requests, unexpected hostnames, and legacy mutation-by-`GET` calls. It also validates request-controlled filenames and decoded image content before processing.

The service is still a single-user desktop application, not a remote or multi-user service. Ordinary launches are restricted to `localhost`, `127.0.0.1`, or `::1`; do not expose it publicly. Docker sets `ROOTDETECTOR_ALLOW_CONTAINER_BIND=1` only so Flask can listen inside the container, while Compose publishes port 5000 exclusively on host loopback.

Uploads default to 256 MiB per file. Set `ROOTDETECTOR_MAX_UPLOAD_MIB` before startup to raise or lower that limit (whole-number MiB, 1–4096); for example, `set ROOTDETECTOR_MAX_UPLOAD_MIB=512` in Windows Command Prompt before launching `StartRootDetector.bat`, or `ROOTDETECTOR_MAX_UPLOAD_MIB=512 python main.py` on Linux/macOS. The total multipart request may exceed the file limit by up to 1 MiB for form overhead. `GET /api/session` reports the effective file limit, which the browser checks before transfer; the server enforces it again. Raising it does not relax the 200-million decoded-pixel safety limit or guarantee sufficient RAM/GPU memory. Tracking rejects either image dimension above 32,768 pixels to prevent coordinate overflow; use a consistent, reviewed crop for such inputs. Other limits are 16 files per request and 240 UTF-8 filename bytes. Accepted encodings are PNG, JPEG, and TIFF/TIF. An identical re-upload is reused; a different file with the same basename returns HTTP `409` rather than overwriting cached data.

Responses include content-type, referrer, frame, permissions, and Content Security Policy headers. The CSP is transitional: legacy templates still require inline script/style and `eval`, which must be removed before those allowances can be dropped.

## Windows Package Behavior

The upstream 2023 Windows-binaries ZIP is a PyInstaller distribution. It used `main.bat`, `main/main.exe`, and `models/pretrained_models.txt`; it did not contain `main.py`.

The release builder produces the same directory-bundle/full-ZIP format and adds `RootDetector.exe`, a small WebView2 window host. It writes **only `StartRootDetector.bat`** as the browser fallback. The host starts the unchanged `main/main.exe` analysis process without a console or automatic browser launch, waits for `/api/session`, and displays the loopback UI in one window. The backend remains local and owns all scientific computation. `BUILD-INFO.txt` identifies the source commit and Actions run. Existing older packages are unaffected; scripts that invoke `main.bat` must use the new launcher with a new package.

The window host is built separately with `requirements-desktop-windows.txt` so PyInstaller does not duplicate the large CPU/CUDA runtime. It requires Microsoft WebView2 Runtime; the BAT launcher and the installer's browser-fallback Start-menu shortcut remain available. `GET /api/desktop/activity` lets the host warn before closing active pipeline, training, or Detection export/transfer jobs; it also asks users to confirm that session results were saved and checked before the cache is cleared on exit. Window-host diagnostics go to `logs/desktop-host.log` in a portable package or `%LOCALAPPDATA%\RootDetector\logs\desktop-host.log` for an install. Browser and CLI behavior remain unchanged when `ROOTDETECTOR_DESKTOP_HOST` is unset.

Large Detection Download All requests create an asynchronous ZIP64 archive through `POST /api/exports/detection`; `GET /api/exports/detection/<id>` reports preparation progress, and `GET /api/exports/detection/<id>/download` serves the same disk file with a stable URL, content length, and HTTP range support. `GET /api/exports/detection` returns the latest ready archive for restart recovery. The server validates cached result paths and preparation sidecars, writes a temporary ZIP, then atomically publishes it under `exports/` (installed: `%LOCALAPPDATA%\RootDetector\exports`). No bulk browser Blob is generated. The UI deliberately reports only **archive ready**, not **saved**, because a browser Save dialog can fail after the request starts. Only the latest app-managed Detection ZIP is kept for recovery. Superseded managed copies are pruned after active downloads finish. Files saved by users and pre-RC8 legacy archives are not pruned. The ephemeral cache still clears on startup/exit, so a completed archive must be prepared before closing to preserve that run's detection results.

The desktop host uses an unpacked PyInstaller directory: the earlier self-extracting host was quarantined by Defender on ML-Desk. The pinned pywebview 5.0.4 disables downloads by default, so the host explicitly enables them; WebView2 then opens a Windows Save dialog for detection/tracking ZIP exports. Qualify both Defender behavior and a real window export on each final package, rather than relying on API-only download tests.

Runtime diagnostics are written to `logs/rootdetector.log` beside the portable application and rotated at 5 MiB with three backups. `GET /api/diagnostics` produces a support ZIP containing those logs, `BUILD-INFO.txt`, and a privacy-limited system snapshot. It excludes input images, results, and environment variables; logs can contain research filenames and technical paths and should be reviewed before sharing. Pipeline error IDs correlate the browser message with log entries.

Browser-only failures can be reported to `POST /api/diagnostics/client`; fields are length-bounded, normalized to one line, and written with a correlation ID. Result-image downloads retry only interrupted, timeout, rate-limit, and server-error responses. Permanent client errors such as HTTP 404 fail immediately. In portable builds, `torch.__version__` can retain a `+cpu` label even after first-launch replacement libraries make CUDA available, so diagnostics report the effective inference device and CUDA availability separately from package metadata.

The browser fallback launcher:

1. Changes the working directory to the extracted package, including paths containing spaces.
2. sets `ROOT_PATH` to that directory;
3. starts `main\main.exe`;
4. leaves the console open so first-run progress and errors remain visible.

When `--prune-torchlibs` is used, the first launch downloads the required Windows PyTorch libraries. The application then downloads and verifies missing model packages and loads the configured models. The primary `RootDetector.exe` launcher shows the local UI in its own window; the fallback BAT opens the default browser. Users should not run the source `main.py` from a packaged download.

The PyTorch-library downloader verifies pinned wheel hashes, bounds downloads/extraction, stages replacement atomically, and verifies a local runtime manifest before reuse. Code signing and Python/runtime modernization remain follow-ups.

## Windows Release Workflow

The `release/**` branch runs core/browser tests and both Windows builds. Use a draft fork PR and verify the exact commit before promotion. Actions artifacts are temporary; **Build Windows Binaries** produces the portable ZIP, and **Build Windows Installer** produces Setup. Preview installers use the artifact suffix `-preview`.

1. Test a fresh recursive checkout. Check the pinned [DigIT-Base-UI](https://github.com/ExPlEcoGreifswald/DigIT-Base-UI) revision and model hashes. Run the core, real-model, browser and packaging tests.
2. Verify all three package digests, `release.json` and `BUILD-INFO.txt`. Test clean online and offline Setup, RC9 migration, offline reuse, interrupted downloads, CPU/CUDA switching, guarded upgrade, data preservation, portable provisioning, reviewed-label training and a real WebView2 Save. Check archive contents, statistics, CRC and restart recovery.
3. After fork acceptance and upstream review, build the exact approved ExPlEco release commit with matching version and channel. Repeat final artifact tests. Draft a release containing `RootDetector-Windows-Online-Setup.exe`, `RootDetector-Windows-Setup.exe`, `RootDetector-Windows-portable.zip` and matching SHA-256 files. Never include researcher data or settings.
4. Use a matching tag such as `v0.1.0` for stable releases. Mark release candidates as prereleases. After approval, publish, check anonymous downloads and verify discovery from an earlier version.

**About → Check for updates** reads up to 20 published ExPlEco releases on demand. Only matching version/channel tags with a nonempty uploaded package qualify. Stable builds ignore previews. Model releases, historic calendar tags and drafts are excluded. The app only opens the release page. RC8 still checks the fork and needs a one-time manual upgrade. Keep `release.json`, `backend/release.py`, the browser link validator and related tests in sync.

## Build Commands

On Windows with the legacy dependencies installed:

```powershell
python fetch_pretrained_models.py
python build.py --zip --prune-torchlibs
```

For Setup, follow the installer workflow on a clean Windows x64 checkout. Run `python component_catalog.py fetch-wheels`, build `python build.py --online-payload` with the CPU dependencies, switch Torch and TorchVision to the pinned CUDA builds in `requirements-runtime-windows.txt`, then run `python build.py --installer-payload --component-catalog`. This checks provenance, adds notices, validates DLLs and generates the catalog. Only then compile `packaging/windows/RootDetector.iss` with Inno Setup twice (with and without `/DOnline`, passing `/DAppVersion` from `release.json`). Compare `builds/*-sizes.json`, catalog sizes, compiled EXE sizes and job timings separately. The catalog is embedded, not a remotely mutable feed.

## Fork Workflow

Use your own fork as `origin`. Fetch from `ExPlEcoGreifswald/RootDetector` as `upstream` and leave upstream pushes disabled. Resolve diverged histories through a reviewed pull request rather than forcing an update.

```bash
git fetch upstream
git switch main
git merge --ff-only upstream/main
git push origin main
git switch -c feature/my-change
```

Keep commits focused and explicitly mention changes to the model manifest, generated release behavior, or the `base/` submodule pointer.

## Known Constraints and Next Work

- Python 3.7, PyTorch 1.10, Flask 2.0, PyInstaller 5.1, and the runtime download approach are legacy.
- Cache contents and automated run state are temporary and not resumable after restart.
- Inference is sequential and progress between model operations is more precise than progress inside an operation.
- Filename-based pairing requires supported dates and cannot yet be edited through a dedicated pairing interface.
- Browser training uses `learning_rate`; the backend also accepts the legacy `lr` compatibility alias.
- The application is a trusted local desktop service, not a hardened multi-user server.
- Signed Windows installation, macOS/Linux distributables, accessibility, and dependency modernization remain open roadmap work.

Report reproducible problems in [ExPlEco issues](https://github.com/ExPlEcoGreifswald/RootDetector/issues). Include package and version, operating system, device mode and steps to reproduce. Do not post private images or unredacted logs.
