# RenderVerse roadmap · SEC24ITS0679

Phase 1 starts at `83a284c`. Each phase gets its own branch and review PR from the latest approved baseline. Mark a phase complete only when the PR records evidence for its acceptance checks.

| Phase and goal | Status | Acceptance checks | Pull request |
| --- | --- | --- | --- |
| 1. Establish a repeatable Blender rendering baseline | Merged · d08a787 | Download a readable frame, observe live logs, cancel an active job, and verify that the next job completes on the GPU worker. | [PR #1](https://github.com/kavishselvarasu/RenderVerse/pull/1) |
| 2. Run external jobs safely | Private pilot in review | Demonstrate owner-only job access, bounded uploads and extraction, isolated workers, resource and time limits, and artifact retrieval and expiry across restarts. | [Draft PR #2](https://github.com/kavishselvarasu/RenderVerse/pull/2) |
| 3. Train on one node | In progress | Complete a trusted PyTorch training run, stream epoch metrics and VRAM readings, and reload the downloaded model for a repeatable prediction. | [Draft PR #3](https://github.com/kavishselvarasu/RenderVerse/pull/3) |
| 4. Schedule across nodes | Planned | Register two workers, route by available resources, detect a lost heartbeat, and retry with a single published result. | Pending |
| 5. Pilot shared GPU access | Planned | Have a provider offer capacity and a requester complete a job. Enforce a quota and reconcile recorded usage against worker logs. | Pending |

## Phase 3 evidence

The [training pilot](ml/README.md) branches from Phase 2 commit 49ee881 for review. Phase 2 remains unmerged. A Cloud CPU adapter delivered five epochs through the UI with validation accuracy rising from 84.63% to 94.96%. Reloading weights from the browser ZIP reproduced 397 predictions. The NVIDIA container and worker handoff checks remain pending.

## Private ML pilot

Defer public account registration during local testing. Keep individual worker keys for private access. Require authenticated ownership, isolation and quota checks before opening submissions to other users.

1. On a new phase branch, package one reviewed PyTorch classifier and a small fixed dataset in a versioned worker image. Accept bounded numeric settings only. No uploaded Python, package installation or remote dataset URLs.
2. Reuse the single GPU slot, cancellation, limits, network isolation and per-job output storage. Stream epochs, validation loss, accuracy and device readings.
3. Save weights as safetensors with metrics and run configuration. Load them in a fresh trusted process and verify predictions on held-out data. Check cancellation, cross-key access denial, timeouts and cleanup.
4. Compare repeated local and worker runs using the same seed, hardware, data and training settings. Add editor integration through the same API after these checks pass.

## Phase 2 evidence

A single Cloud CPU adapter comparison of the 16-frame Wolf turntable used 20% of scene dimensions for the standard baseline. Blender plus output took 30.489 s at 384 × 216 and 64 samples and 8.034 s in preview at 192 × 108 and 8 samples. Both MP4s contained 16 frames. Quality differs. Repeat on NVIDIA hardware before drawing performance conclusions.

Performance reports and CSV export passed a 16-frame Wolf browser run with reduced-resolution CPU Blender and simulated GPU readings. The CSV included frames 1–16 once each. Verify device measurements on the Windows worker before using them in research.

Cloud Chromium displayed Blender frame writes and a rolling ETA on the 16-frame Wolf CPU test. For Windows validation, compare load, VRAM, temperature and power with `nvidia-smi` while rendering. Confirm the counter advances once per frame, samples restart, encoding follows the final frame and cancellation stops updates.

Chromium submitted the Wolf turntable through the Cloud CPU adapter at 10% resolution. Blender reported a Cycles sample limit of 64. FFprobe confirmed 16 frames at 8 fps and a duration of 2.00 seconds. Repeat at full resolution on the NVIDIA worker.

See the [security review and release gates](ARCHITECTURE.md) and [compatibility checks](README.md). Cloud tested a non-root Docker probe with read-only input and root filesystems and a writable output directory. A separate CPU adapter exercised Blender 5.2.6 and FFmpeg with a multi-scene ZIP and frame numbers 11–12. The revised Docker images and mount permissions need Windows NVIDIA validation. External jobs remain out of scope until the release gates are met.

## Phase 1 evidence

| Check | Result on the phase branch |
| --- | --- |
| Cloud API | Four pytest cases passed. Empty render request returned 422. Live WebSocket messages reached the browser. |
| Cloud frontend | Vite build and ESLint passed. Chromium submitted `test_scene.blend`, displayed progress and History (1), and decoded the PNG download as 288 × 162. |
| Cloud CPU experiment | Blender Python 5.2.6 rendered at 15% resolution through a temporary local test adapter in place of Docker. The first active request returned 499 after cancellation. The next queued request acquired the lock and returned a PNG. |
| NVIDIA worker | Windows worker check passed with Blender 5.2.2 LTS. Both jobs reported an NVIDIA GeForce RTX 3050 Laptop GPU via CUDA. The cancellation endpoint returned 200 and the first render returned 499. The queued render finished 8/8 samples and returned HTTP 200 with a 1,595,312-byte PNG. |
| Windows output | The supplied 1920 × 1080 image shows the rendered cube. A separate post-test Docker snapshot showed no running containers. |
| Windows GPU monitoring | Across 25 device-wide samples at two-second intervals, utilization peaked at 94%, VRAM at 1,656 MiB of 4,096 MiB, temperature at 77.19 °C and power at 31.57 W. Utilization returned to 0% and memory to 904 MiB. These sampled peaks include other applications. |
| Browser cancellation | The Windows tester confirmed that Cancel Render stopped the multi-frame job and its container disappeared from Docker Desktop. The SQLite status for this manual run was not independently checked. |

The temporary CPU adapter was limited to the tracked scene. The repository's normal render path requires Docker and NVIDIA. The development check's `--allow-cpu` option only relaxes the device-log check.

The initial Windows run failed before device detection because Docker Desktop was offline. After startup, the client measured **0.298 s** from cancellation request to observed queue handoff. Blender reported **14.50 s** for the second job’s single frame including **0.51 s** saving. These are single observations. OptiX and HIP initialization warnings appeared alongside successful CUDA discovery.

## Repeat the checks

From `backend` with the Python environment activated, install test dependencies with `python -m pip install pytest httpx websockets` and run `python -m pytest -q`. From `frontend`, run `npm ci`, `npm run build`, then `npm run lint`.

For the worker run, use an idle Windows/WSL2 machine with NVIDIA Docker support. Use this branch and the same Docker context as the API. The check submits two real render jobs and cancels the first.

1. Record `git rev-parse HEAD`, `nvidia-smi` and `docker image inspect renderverse-node:5.2 --format "{{.Id}}"`. Verify the image with `docker run --rm --gpus all renderverse-node:5.2 blender --version`.
2. In `backend`, activate the environment and run `python -m uvicorn main:app --host 127.0.0.1 --port 8000` with one worker. Monitor GPU activity with `nvidia-smi -l 1`.
3. In another activated terminal in `backend`, run `python tests/check_render_worker.py`. If API authentication is enabled, supply the same `RENDERVERSE_API_KEY` through the environment. The check waits for CUDA detection, queues a second job, cancels the first, checks HTTP 499, and validates the second PNG response. Use `docker ps` to confirm both named containers are gone.
4. In `frontend`, run `npm run dev`. Open the local UI, upload `test_scene.blend`, choose Cycles, 8 samples, frames 1–1. Verify live logs, open the downloaded image, and record its dimensions. Repeat with frames 1–10 and click Cancel Render during rendering. Confirm the container exits and the database records Cancelled.
5. Attach the results to the PR. Record failed runs as well as successes, including the two job IDs, GPU model, driver, Blender version, peak observed VRAM, and time from cancellation request to observed handoff. CUDA discovery alone does not prove GPU utilization.

For a paper, separate cold starts from warm runs. Keep scene, resolution, samples and hardware fixed across repeated trials. Report the trial count, failures, median and spread. The client observes handoff after the cancellation response and the queued job's acquisition message. This timing includes HTTP and WebSocket delays.
