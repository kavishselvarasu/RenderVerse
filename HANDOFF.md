# RenderVerse
**Project handbook and agent handoff · SEC24ITS0679**

Private research prototype · Phase 3A · NVIDIA Windows worker

## 01 · Start here

RenderVerse lets a browser submit a Blender job or train a fixed PyTorch classifier on a single GPU worker. It is aimed at students, independent developers and researchers who need access to spare computing capacity. The long-term goal is a network of consenting providers with scheduling, quotas and accountable usage. The current software runs one worker. There is no public marketplace, billing, arbitrary Python execution or distributed training.

**Source of truth.** [kavishselvarasu/RenderVerse](https://github.com/kavishselvarasu/RenderVerse) on branch `phase-3/trusted-training`. The application snapshot is `69e6e201ce1efe719b4f965f015d057239ed8a49`. Documentation commits may follow. Use that revision to reproduce the application. Use the current branch tip for continued development after reviewing its changes. License is MIT for the repository. Dependencies, datasets and submitted assets have their own licenses.

| Phase | Evidence and review state |
|---|---|
| 1 · Rendering | [PR 1](https://github.com/kavishselvarasu/RenderVerse/pull/1) merged. Local NVIDIA render and cancellation reported by the owner. |
| 2 · Worker safety | [PR 2](https://github.com/kavishselvarasu/RenderVerse/pull/2) targets main. Draft at handoff. Adds isolation, monitoring, history, scene checks and benchmarking. |
| 3 · Single-node ML | [PR 3](https://github.com/kavishselvarasu/RenderVerse/pull/3) targets Phase 2 at base `49ee881`. Draft. CPU training and reload tested. Windows CUDA acceptance is open. |
| 4–5 · Scheduling and pilot | Planned. Provider registration, identity, quotas, usage records and multi-worker scheduling remain future work. |

**Reading order.** Existing operator → §02. New machine → §03. Rendering → §04. Architecture and API → §§05–06. Security and storage → §07. Tests and research → §08. Troubleshooting → §09. Next agent → §10.

**Project constraints.** Keep main protected. Defer full accounts during private testing. Never substitute lower quality when benchmarking rendering speed. Keep training restricted to trusted templates. For every installation specify shell, working directory, storage and likely download size. The owner uses Windows PowerShell and E drive.

## 02 · Train now on the laptop

Use Windows PowerShell in `E:\Renderverse`. Start Docker Desktop with Linux containers. Let the image build finish first. Inspecting an image only checks that the tag exists. Check the branch and CUDA independently.

~~~powershell
Set-Location E:\Renderverse
git status -sb
docker image inspect renderverse-train:1 --format '{{.Id}}'
docker run --rm --network none --gpus all --entrypoint python renderverse-train:1 `
    -c "import torch; print(torch.cuda.get_device_name(0))"
~~~

Expect `phase-3/trusted-training`, an image ID and your NVIDIA GPU name. If a check fails, see §§03 and 09. In the existing Python environment that already starts RenderVerse, run the following once. If the Phase 3 server is already running, use that tab.

~~~powershell
Set-Location E:\Renderverse
python launch.py
~~~

1. Visit **http://127.0.0.1:8000** in Edge or Chrome. Keep PowerShell open.
2. Select **Train**. Choose **5 epochs**. Enter the worker key only if one is configured. No dataset download or file upload is needed.
3. Click **Start training**. The shared slot may be busy. Watch validation loss, accuracy, peak allocated tensor memory and worker GPU readings.
4. Click **Download weights and metrics** before switching views, refreshing or starting another run. Save `digits-training.zip`. This training result is temporary and is separate from the saved render dashboard.
5. To check the saved model, open another Windows PowerShell in the project root. Adjust the download path if the browser used a different name or directory. Extract only your trusted run.

~~~powershell
Set-Location E:\Renderverse
$zip = Join-Path $HOME 'Downloads\digits-training.zip'
$check = Join-Path $env:TEMP ("rv-" + [guid]::NewGuid())
Expand-Archive -LiteralPath $zip -DestinationPath $check
docker run --rm --network none --read-only --tmpfs /tmp `
    -v "${check}:/output:ro" renderverse-train:1 --verify
~~~

**Pass condition.** The ZIP contains `model.safetensors` and `metrics.json`. Look for “Verified held-out predictions”. Check that metrics record device `cuda` and five epochs. The verification process itself uses CPU. Keep the ZIP and metrics as evidence. Stop the server with Ctrl+C after jobs finish.

## 03 · Rebuild from source

Use Windows 11 or a compatible Windows/WSL2 installation with a supported NVIDIA driver, Docker Desktop in Linux container mode with WSL2 GPU support, Git, Python 3.12 and Node.js 22.13+ or 24 with npm. Run the checks below from Windows PowerShell. Docker Desktop manages the Linux environment. Installing host Blender, PyTorch and FFmpeg is unnecessary for this route.

**New computer only.** Start at `E:\` with no existing Renderverse directory. For an offline source bundle extract its Renderverse folder instead. A ZIP has no Git history. Use a clone for branch work.

~~~powershell
Set-Location E:\
git clone --branch phase-3/trusted-training https://github.com/kavishselvarasu/RenderVerse.git Renderverse
~~~

**Existing Git checkout only.** Start at the project root. Inspect status first. If there are local edits or divergent commits, stop and reconcile them without deleting work. If the local branch does not exist, Git can track the matching remote branch.

~~~powershell
Set-Location E:\Renderverse
git status -sb
git fetch origin
git switch phase-3/trusted-training
git pull --ff-only origin phase-3/trusted-training
git log -1 --oneline
~~~

**Fresh setup.** Windows PowerShell, project root. This creates a new backend virtual environment and installs frontend dependencies from the lockfile. Reuse a working environment instead of recreating it. npm ci replaces the local node_modules directory.

~~~powershell
Set-Location E:\Renderverse
nvidia-smi
docker info --format '{{.ServerVersion}}'
node --version
py -3.12 -m venv backend\.venv
.\backend\.venv\Scripts\python.exe -m pip install -r backend\requirements-handoff.txt
npm --prefix frontend ci
docker build -t renderverse-node:5.2 ./backend
docker pull linuxserver/ffmpeg:latest
docker build -t renderverse-train:1 ./ml
.\backend\.venv\Scripts\python.exe launch.py
~~~

The launcher checks both render images, builds the website and runs Uvicorn on loopback. It does not build the training image. Rebuild the relevant image when its Dockerfile or embedded training code changes. Blender may download hundreds of MB. The CUDA image requires several GB. Docker layers, cache and unpacked images need additional space. See §07.

## 04 · Render a project

**First check.** In New render select `E:\Renderverse\test_scene.blend`. Choose Check scene, PNG, frame 1, Cycles, Standard and 64 samples. Use the saved scene camera if present. Render, inspect the image, then use Render another project. Dashboard keeps completed runs in this tab. The Wolf and Brownian files were user-supplied experiments and are outside the Git snapshot.

**Prepare a real project.** Pack external data into Blender or ZIP the project tree using relative paths. If several .blend files exist, enter the precise main path such as `shots/main.blend`. Check scene reports camera, engine, frame range, dimensions and potential missing assets. A successful inspection cannot guarantee every texture, simulation, add-on or external cache is usable. Auto-executed scripts are disabled.

| Control | Meaning |
|---|---|
| Engine | Cycles requests CUDA. Eevee needs compatible headless graphics. Match the original engine when comparing results. |
| Camera | Scene uses the saved shot. Auto frames visible geometry. Turntable generates an orbit over multiple frames. Inspect clipping on moving scenes. |
| Samples | Cycles requests 64 by default, valid range 1–1,024. Adaptive sampling may stop early. Sample 1/64 is per-frame progress. |
| Output | PNG is one frame. ZIP keeps individual PNGs. MP4 encodes H.264 video. Choose a format explicitly on every upload. |
| Frame range | Inclusive. Up to 1,000 frames. The web form requires at least two for MP4 or ZIP. 16 frames at 24 fps last 0.67 s. At 8 fps they last 2 s. |
| Quality | Standard preserves the scene resolution. Fast preview reduces dimensions and caps samples at eight. Use Standard for equal-quality comparisons. |

**During a job.** Cancel render requests termination. Wait for confirmation before restarting. A progress bar measures completed frame writes, so encoding can still be pending at 100%. ETA uses up to five recent frame durations. GPU metrics are device-wide and may include other apps.

**After a job.** Save the download. Open Performance report or Dashboard → This tab for timings, graphs and CSV. Download CSV before reloading or changing keys. The browser can retain large output blobs in memory until the tab closes. Individual worker keys allow eligible outputs to be retrieved separately.

## 05 · Architecture and code map

**Request flow**

~~~text
Browser (React + Vite)
    | HTTP requests, ZIP or image responses, WebSocket events
FastAPI / Uvicorn (one process, one asyncio GPU lock)
    |-- render metadata -> SQLite
    |-- private render downloads -> artifact catalog + files
    |-- Blender -> checked PNGs -> PNG / ZIP / FFmpeg MP4
    |-- trusted PyTorch -> validation -> verified weights ZIP
    +-- host nvidia-smi -> telemetry and optional safety checks
~~~

| Source | Responsibility |
|---|---|
| launch.py | Checks port, Docker and images. Builds frontend/dist and serves the app on 127.0.0.1. |
| frontend/src/App.jsx, Controls.jsx | Navigation, validation, drag and drop, WebSocket, keys, cancellation, result URLs and accessible help. |
| Dashboard.jsx, RenderProgress.jsx, PerformanceReport.jsx, benchmark.js | Run comparison, frame progress, SVG charts and CSV rows. These live under frontend/src. |
| frontend/src/Training.jsx | Fixed experiment, epoch table, job control and ZIP download. |
| backend/main.py | API, CORS, job registry, shared slot, SQLAlchemy, admission checks, command assembly and responses. |
| backend/worker.py | Archive extraction, Docker restrictions, log filtering, cleanup, output checks and packaging. |
| backend/scene_tools.py, backend/Dockerfile | In-container scene inspection and camera setup. Ubuntu 22.04 and Blender 5.2.2. |
| backend/telemetry.py, artifacts.py | Blender frame callbacks, ETA, sensor polling, worker thresholds and key-scoped retention. |
| ml/Dockerfile, requirements.txt, train.py | PyTorch 2.8.0, CUDA 12.8, scikit-learn digits, fixed trainer, safetensors and independent verification. |
| backend/tests, frontend/tests | Automated checks and manual worker probes. See §08. |

**ML design.** Shuffle with seed 42, normalize 64 pixels by 16, split 1,400 training and 397 validation images. A 64 → 128 → 10 network uses ReLU, Adam at 0.003, batch size 64 and cross-entropy. Report validation loss and accuracy after each epoch. Move weights to CPU, save them, recompute validation predictions and reload in a fresh process. Verification checks serialization consistency. It cannot establish generalization to new data.

## 06 · API and integration contract

Base URL is `http://127.0.0.1:8000`. Use `/docs` for generated HTTP schemas. Browser clients use the corresponding WebSocket scheme. Keep credentials out of URLs, Git and browser build variables.

| Method and path | Contract |
|---|---|
| GET /worker/access | Checks X-API-Key and reports saved_history. A render still enforces access independently. |
| WS /ws/{client_id} | Open before the POST. Send the job token as the first text message within ten seconds. A successful handshake alone does not authorize submission. |
| POST /render | Multipart upload. Can inspect or render. Returns inspection JSON, PNG, ZIP or MP4. |
| POST /train?client_id=…&epochs=5 | Empty body, no uploads. Only client_id and epochs, 1–20. Requires a job token. Returns a temporary ZIP. |
| POST /cancel/{client_id} | Same job token and configured key. Supports waiting and running jobs. Finalization may be too late. |
| GET /results and /results/{identifier} | Individual keys only. Lists up to 100 unexpired render outputs or streams an owned file. |

**Job identity.** Create a fresh random client_id with 6–64 characters and a separate high-entropy X-Cancel-Token of 32–128 characters. Both accept ASCII letters, digits, underscore and hyphen. Always send the token with POST and cancellation. Supply X-API-Key for protected workers. The browser uses one WebSocket per job.

**Multipart fields.** Send `file`, `client_id`, `engine` (CYCLES or BLENDER_EEVEE), `camera_mode` (scene, auto, turntable), optional `scene_path`, `inspect_only`, `samples`, `preview`, `fps` (1–60), `start_frame`, `end_frame` and `output_format` (ZIP or MP4). For a PNG use equal frame numbers and ZIP. Frame numbers start at 1 and end at 1,048,574. The application supplies Content-Length. Render responses expose X-Artifact-Saved and X-Render-Times.

**Progress.** Text logs mix with `RV_STATUS ` plus JSON for render and GPU state. `RV_EPOCH ` plus JSON carries epoch, loss, accuracy as a fraction and vram_mib. Peak allocated tensor memory differs from total GPU memory use. HTTP completion is authoritative. Disconnecting the tab does not guarantee job cancellation.

**Limits.** One GPU slot per API process, ten registered jobs and 15 submissions per IP per minute. Never scale Uvicorn worker count to increase GPU throughput. Each process would maintain a separate lock and registry.

## 07 · Storage, access and security

All relative backend paths below assume the launcher starts in `E:\Renderverse` and switches to backend. Linux agents can substitute their checkout root. Recreate dependencies locally. Do not copy Windows virtual environments to Linux.

| Location | Contents and lifetime |
|---|---|
| backend/.venv · frontend/node_modules · frontend/dist | Python packages, JS packages and built website. Rebuild locally. Package caches can also use the system drive. |
| Docker Desktop storage | Three local images, layers and build cache. Check Settings → Resources → Advanced when available. E drive source does not imply E drive images. Check usage with docker system df. |
| backend/jobs | Temporary isolated job directories. Normally removed after delivery or error. Check for abandoned jobs after crashes. |
| backend/renderverse.db | SQLite render_logs with ID, client ID, filename, status and UTC timestamp. Separate from download retention. No permanent training registry. |
| backend/artifacts | Randomly named retained renders and index.sqlite3. Default 24 h and 4,096 MiB shared capacity. Cleanup runs periodically while active. |
| Browser | Tab memory holds keys, comparisons and object URLs. Save downloads separately. Never include credentials in screenshots, attachments or commits. |

**Access.** The loopback launcher permits guest operation when no keys are configured. Individual keys in `RENDERVERSE_USER_KEYS` take precedence over shared `RENDERVERSE_API_KEY`. Only individual keys enable saved render history. Store them privately and reuse the same value on restarts. Changing keys changes the owner lookup. To generate one locally in PowerShell at the root, use `python -c "import secrets; print(secrets.token_urlsafe(32))"` and save it privately. See README for masked entry. Restart after changing environment variables. A .env file is not automatically loaded.

**Operator settings.** Defaults in backend/main.py, worker.py, artifacts.py and telemetry.py apply unless explicitly overridden in the launching shell.

- MAX_UPLOAD_MB 500, MAX_EXTRACTED_MB 1024, 500 ZIP entries, MAX_OUTPUT_MB 2048. Checks and per-file limits cannot enforce a total disk quota.
- WORKER_CPUS 2, WORKER_MEMORY_MB 4096, JOB_TIMEOUT_SECONDS 1800 per container. GPU checks RV_MAX_GPU_TEMP_C and RV_MIN_FREE_VRAM_MIB default to zero, disabled. An admission check cannot reserve VRAM. Never disable hardware protections.
- ARTIFACT_TTL_HOURS 24, ARTIFACT_STORE_MB 4096, DATABASE_URL for SQLAlchemy. ENV=production requires credentials and explicit origins.

**Boundary.** Jobs run non-root with restricted mounts, a read-only container root, dropped capabilities and networking off. Blender auto-execution is disabled. The host still controls Docker and shares its kernel and GPU driver. Operators can see job data. Keep the pilot private and use trusted projects. See ARCHITECTURE.md for release gates.

## 08 · Validation and research protocol

**Windows PowerShell · project root.** These checks assume the fresh environment from §03. Run tests with a clean development configuration and no real keys. Avoid replacing the frontend build during active jobs.

~~~powershell
Set-Location E:\Renderverse\backend
.\.venv\Scripts\python.exe -m pytest -q
Set-Location E:\Renderverse\frontend
node --test tests/benchmark.test.js
npm run lint
npm run build
~~~

**Cloud Linux · Bash.** Start in the checkout root, here `/workspace/RenderVerse`. Use Python 3.12 and Node 24. The first commands install packages locally under backend/.venv and frontend/node_modules, usually tens to hundreds of MB. ML dependencies belong in a separate environment. No GPU is needed for this suite.

~~~bash
cd /workspace/RenderVerse
python3 -m venv backend/.venv
backend/.venv/bin/python -m pip install -r backend/requirements-handoff.txt
(cd backend && .venv/bin/python -m pytest -q)
(cd frontend && npm ci && node --test tests/benchmark.test.js && npm run lint && npm run build)
~~~

**Worker integration.** With a dedicated idle localhost server running, use a second PowerShell. These probes run actual jobs and can cancel test jobs. If protected, supply the individual key in the test shell's RENDERVERSE_API_KEY. Choose a new output directory each time.

~~~powershell
Set-Location E:\Renderverse\backend
.\.venv\Scripts\python.exe tests\check_render_worker.py
.\.venv\Scripts\python.exe tests\check_blender_project.py ..\test_scene.blend --output ..\check-cycles
~~~

**Evidence at handoff.** Cloud passed 30 backend tests, one CSV test, lint and build. A CPU adapter exercised the Train tab. Five CPU epochs reached 94.96% validation accuracy and 0.2277 loss. Reload reproduced 397 predictions. Independent CPU rerun confirmed this result. Docker CUDA training and mixed-job handoff on the laptop remain open. Cloud test adapters outside Git are not runtime dependencies. See ml/README.md for a standalone CPU check.

**Paper protocol.** Compare native Blender and Standard on the same machine with identical .blend, camera, resolution, samples, engine, compute backend, Blender version and output. Separate cold and warm trials. Run at least five repetitions per condition and report median, variability, failures and output checks. Record power mode, driver, GPU, image digests and commit. Compare Blender-only and end-to-end times separately. CSV timing columns repeat per run. Count each run once. Preview changes quality and cannot establish equal-quality speedup.

## 09 · Troubleshooting and recovery

| Symptom | First action |
|---|---|
| Train missing | Check branch and commit. Stop the old worker after jobs finish, run the current launch.py and hard-refresh. Save tab downloads first. |
| Image missing or CUDA unavailable | Check Docker Desktop, Linux mode, image tag and GPU detection in §02. Confirm NVIDIA driver and WSL2 support. Rebuild only the affected image. |
| Port error 10048 | An existing listener owns port 8000. Check whether the website already opens. Stop your own idle instance with Ctrl+C in the original terminal. Identify the listener before taking any other action. |
| 401 Unauthorized | Enter the same single key used at launch. Reloading clears it. A shared key cannot open individual history. Never post keys in chat. |
| 403 or missing live logs | Use the exact loopback URL, configured origin and matching job token. Check the WebSocket connection. A lost stream can leave a job running. |
| 413 / 422 / 429 | Check upload and output limits, frame range, camera, file format and form fields. For rate limiting, wait for the window to pass. |
| 499 | Cancellation was acknowledged. Confirm cleanup and the queued job starting. |
| 502 / 503 / 504 | Review the precise response. Check the worker image, GPU, free storage, safety thresholds, queue and timeout. Keep diagnostics short and redact secrets. |
| Missing textures or still Wolf | Pack dependencies, check animation and camera. A turntable moves the camera. It does not create character animation. |
| Missing GPU values | Run nvidia-smi in the server shell. Unsupported readings appear as dashes. CPU checks do not prove CUDA operation. |
| Missing downloads after refresh | Look in browser Downloads. Re-enter the individual key for unexpired saved renders. Training archives and CSVs require a local download. |

**Diagnostics only.** Windows PowerShell at the project root. These commands do not stop processes or delete files. Redact private information before sharing output.

~~~powershell
Set-Location E:\Renderverse
git status -sb
git log -1 --oneline
docker image ls
docker system df
docker ps
nvidia-smi
Get-NetTCPConnection -LocalPort 8000 -State Listen |
    Select-Object LocalAddress,OwningProcess
~~~

If an experiment fails, preserve the exact settings and last relevant error. Review jobs and artifacts before cleaning anything. Do not reset the branch, prune Docker or delete the database to resolve a routine startup issue.

## 10 · Continuation brief for the next agent

**Copy this section with the repository or source archive.** The owner is building RenderVerse, SEC24ITS0679, as a final-year project and research prototype. Start with HANDOFF.md, ROADMAP.md, ARCHITECTURE.md, README.md and ml/README.md. Check the actual branch and tests before relying on any earlier project summary. The repository skill is in .agents/skills/renderverse-development/SKILL.md. Optional external skills are not required to build.

**Working agreement.** Inspect status, current commit, remotes and PR bases. Preserve local changes. Continue Phase 3 work on phase-3/trusted-training. Do not merge PRs, edit main or change branch protection without explicit approval. Review Phase 2 before retargeting Phase 3 to main after Phase 2 integration. Give each later phase a separate branch and draft PR from the latest approved baseline. Record acceptance evidence and blockers. Use concise updates and avoid unnecessary downloads. Never ask for a real key or private dataset.

### Next work in priority order

1. **Verify Phase 3 on NVIDIA.** Follow §02. Record actual device, versions, image ID, duration, epochs, loss, accuracy and peak VRAM. Verify the browser ZIP. Attempt queued cancellation, active cancellation and a following render. Confirm no overlapping containers or stale jobs. Keep the CPU result separate.
2. **Resolve rendering performance fairly.** Follow §08 with the owner’s camera-equipped Wolf file if available. Compare matching Cycles CUDA runs before investigating OptiX, CPU limits, persistent data and WSL storage independently. Verify visual consistency and memory use. Preserve defaults until measurements justify changes.
3. **Close safety gaps.** Verify actual Docker restrictions, ownership denial, timeouts and cleanup. Add aggregate disk quotas, crash recovery, image integrity verification and host isolation. Require HTTPS/WSS and scoped identity before external access. Avoid public upload endpoints for arbitrary scripts.
4. **Expand trusted ML.** Add an explicit model and dataset registry, schema and size validation, isolated storage and reproducible evaluation. Expose the same bounded API through a Python SDK and later an editor extension. Maintain cancellation and owner checks.
5. **Scale only after validation.** Add worker registration, heartbeats, capability-aware scheduling, leases, retry and one committed result per job. Test worker loss with two machines. Then build provider consent, availability, user accounts, quotas and usage reconciliation for a supervised pilot.

**Definition of done for each change.** Document purpose, paths, risks, exact reproduction commands, test evidence, remaining hardware checks, commit and draft PR. Distinguish implemented, simulated, owner-observed and planned features. No claim of public readiness or distributed GPU acceleration follows from the current demo.
