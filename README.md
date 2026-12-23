# RenderVerse

Read the [project handbook and agent handoff](HANDOFF.md) for Windows training, clean installation, architecture, test evidence and next steps.

The [Phase 3 training guide](ml/README.md) covers the optional trusted PyTorch image and the Train tab.

RenderVerse currently runs Blender jobs on one operator-managed NVIDIA worker. The [roadmap](ROADMAP.md) tracks the phases. The [architecture and security review](ARCHITECTURE.md) describes the trust boundary, remaining risks and plans for ML and editor integration.

## Run the private pilot

Use trusted scenes on a dedicated machine. After the prerequisites and installation below, start Docker Desktop, activate the backend Python environment and run `python launch.py` from the repository root. Open **http://127.0.0.1:8000**. The launcher checks both local images, installs missing frontend dependencies, builds the website and serves the UI and API together on loopback. The first build needs npm registry access. Stop with Ctrl+C after jobs finish.

For direct development use the two-server commands below. Allow only explicit browser origins with `ALLOWED_ORIGINS` (comma separated). The defaults allow the local Vite UI and the loopback launcher. Keep one Uvicorn process.

### Starting another job or restarting the worker

Choose **Render another project** after download to reset project settings and focus the upload control. The key and tab history stay available. Reloading clears tab history.

Run only one worker per GPU. If Windows reports 10048, identify the listener before restarting. In PowerShell run `Get-NetTCPConnection -LocalPort 8000 -State Listen | ForEach-Object { Get-CimInstance Win32_Process -Filter "ProcessId = $($_.OwningProcess)" } | Select-Object ProcessId,CommandLine`. Stop an old RenderVerse instance with Ctrl+C in its original terminal after jobs finish. If detached, use `Stop-Process -Id <verified PID> -Confirm` only after confirming it is your idle worker. The launcher checks the port before building and keeps the server attached to the terminal.

### Speed and dashboard

Standard uses the saved resolution and requested sample count. Fast preview halves the saved resolution percentage (rounded down, minimum 1%), caps samples at eight, lowers intermediate PNG compression and uses the veryfast H.264 preset. All requested frames are retained. For a final render switch back to Standard. Playback FPS only changes playback speed.

Open Dashboard to compare successful runs in the current tab. Queue measures waiting for the GPU slot. Blender covers the worker process including container startup. Output includes frame checks and packaging or encoding. Total measures submission through receipt of the file in the browser, including transfer. CSV timing columns repeat per run, so do not sum them over rows. Reloading clears these comparisons. Worker downloads remain subject to key and retention settings.

Docker limits individual file size using MAX_OUTPUT_MB. This does not bound aggregate disk consumption. Keep public uploads disabled until per-job storage quotas and the other security gates are verified.

### Live render monitoring

During Blender rendering, the job WebSocket reports the current frame and completed writes. The percentage counts saved frames. Sample updates apply to one frame and can restart at 1. After the first frame, estimated time remaining uses up to five recent frame durations. Complex frames can take longer. Queueing, encoding, packaging and transfer are separate. Output checks still run after 100% of frames are written.

Run `nvidia-smi` in the same shell as the backend to check driver access. The worker queries all visible NVIDIA devices about every two seconds during rendering. These are device-wide readings, including other apps. A dash means an unsupported sensor. The worker does not persist readings.

After completion, open **Performance report** under your download or in **Dashboard → This tab**. Download the CSV before reloading, changing keys or closing the tab. Worker history retains eligible render outputs only.

- Each `frame` row measures time between the worker receiving Blender start and write events. Check the reported frame count for missing events. Queue time and video encoding are outside these measurements.
- Each `poll` row represents one device per sensor query, or an empty reading if unavailable. Blank fields mean unavailable. Elapsed seconds use the worker's monotonic clock from render preparation. Peaks are sampled maxima. Short jobs may have few readings.
- For research, record hardware, driver, Blender version, scene and resolution separately by run ID. The CSV omits filenames and keys. Keep settings constant across repeated runs and report variation.

Two optional worker settings are disabled by default (zero). Set them in the worker environment before launch. Choose limits based on the device manufacturer's guidance and measured workload requirements.

- `RV_MAX_GPU_TEMP_C` blocks startup of a render and requests cancellation of active Blender rendering at or above the configured temperature. The worker checks about every two seconds and stops the render if temperature data is unavailable.
- `RV_MIN_FREE_VRAM_MIB` requires that much free memory before the job starts. Missing memory data blocks admission. This check cannot reserve memory or prevent an out-of-memory error later.

Both checks cover all GPUs reported by nvidia-smi. Use a dedicated worker. Keep hardware protections enabled. These checks depend on driver readings and container cleanup. Validate with simulated readings before enabling them on a real device.

### Keys and retention

A 401 on a scene check or render means the worker requires a valid key, even on localhost. Expand **Private worker access** and enter one configured key after every page reload. The client checks access before uploading and keeps your file selected if the key is rejected. Never paste an entire list of keys.

For a single local user in PowerShell, generate a key once, keep it in a password manager, then set it before starting the worker. Reuse the same key on restart.

```powershell
python -c "import secrets; print(secrets.token_urlsafe(32))"
$env:RENDERVERSE_USER_KEYS = Read-Host "Paste your saved worker key" -MaskInput
python launch.py
```

`-MaskInput` requires PowerShell 7.1+. In Windows PowerShell 5.1 use `$env:RENDERVERSE_USER_KEYS = (Get-Credential -UserName worker -Message "Enter the key as the password").GetNetworkCredential().Password` instead. Never share the key or commit it.

With the launcher, retained results and their index are in `backend/artifacts/`. Temporary job files in `backend/jobs/` are normally removed after delivery. The separate `backend/renderverse.db` stores job metadata including filenames and status beyond result expiry. Browser downloads remain wherever you save them.

- Local development allows trusted loopback requests by default. Set `ENV=production` to require configured credentials. This switch alone does not make the service public-ready.
- For a managed pilot set `RENDERVERSE_USER_KEYS` to comma-separated, distinct random keys, one per person. Generate each privately with `python -c "import secrets; print(secrets.token_urlsafe(32))"`. Supply values through the worker environment. Individual keys take precedence over the optional shared `RENDERVERSE_API_KEY`.
- Enter the individual key under **Private worker access**. After a refresh re-enter the same key and select **Dashboard → Load saved renders**. Key rotation changes ownership lookup. Shared-key and guest sessions get immediate downloads only. Avoid entering keys over plain HTTP outside loopback.
- `GET /results` lists up to 100 unexpired results and `GET /results/{id}` downloads one. Send the individual key in `X-API-Key`. Default retention is 24 hours with a 4096 MiB shared store. Configure `ARTIFACT_TTL_HOURS` and `ARTIFACT_STORE_MB`. A response header of `X-Artifact-Saved: false` means keep the immediate download.
- API clients send a random 32–128 character URL-safe `X-Cancel-Token` with the upload and cancellation. Send the same token as the first WebSocket text message. Production requires the token. For the command-line checks supply your individual key as the client's `RENDERVERSE_API_KEY` in a separate shell.
- Default limits are 2 CPUs, 4096 MiB host memory, 256 processes and 1800 seconds per container. Configure `WORKER_CPUS`, `WORKER_MEMORY_MB`, `JOB_TIMEOUT_SECONDS`, `MAX_OUTPUT_MB`, `MAX_UPLOAD_MB` and `MAX_EXTRACTED_MB`. Output size checks happen after generation. Provision disk quotas separately.

### Check a scene and choose a camera

1. Upload a trusted scene or ZIP. Click **Check scene** to inspect the project inside the Blender container with auto-execution disabled. The report shows the saved engine, camera, dimensions, animation indicators, frame range, base vertex count and potential dependency issues. Inspection and rendering are separate uploads.
2. Choose an output for each new project. PNG takes one frame. For MP4 video or a ZIP sequence, enter 2–1,000 frames or click **Use scene frames** after inspection. Hover, focus or tap the info buttons for help. Review the summary and estimated video length before rendering.
3. Keep **Use scene camera** for existing shots. **Auto Camera** creates a fixed camera in memory. **360° Turntable** orbits once over two or more frames while the original animation plays. A 16-frame loop at 24 fps lasts about 0.67 seconds. To direct the shot yourself, save a camera in Blender and choose **Change File**.
4. Both generated cameras prioritize rigged meshes, then fall back to visible geometry. Framing samples the first, middle and last frames. Check fast motion and complex scenes for clipping. Lighting stays as authored.

Inspection is advisory. The raw RGBA estimate covers one uncompressed 8-bit frame. Render memory depends on textures, subdivisions, simulations and the engine. Some missing dependencies, modifiers and add-ons can only be diagnosed during a real render.

API clients can submit the same multipart request to `POST /render` with `inspect_only=true` to receive JSON. For rendering set `camera_mode` to `scene` (default), `auto` or `turntable`. The compatibility checker accepts `--camera auto` for scenes without cameras.

### Blender compatibility

Use a packed .blend or a ZIP with relative linked paths. For several scenes specify the exact ZIP path, for example `shots/main.blend`. Use stored or deflated ZIP entries. Test missing textures visually. Blender can finish with placeholder materials. Projects requiring auto-run scripts, unavailable add-ons, absolute paths, external caches or newer Blender versions may fail or render differently. Eevee requires suitable headless graphics support. Output is PNG, PNG sequence ZIP or H.264 MP4 with selectable playback speed (default 24 fps). At 8 fps the same 16 frames last two seconds.

RenderVerse requests 64 samples by default. In Cycles this controls per-pixel quality within each frame. Adaptive sampling can stop early. A progress line such as `Sample 1/64` is an intermediate update. The completed card and this tab’s history show the Cycles limit read back from Blender when available, otherwise the request. They also show the last sample update received if the worker emits one. A log update cannot certify the exact work done for every pixel.

From `backend` run the following with a fresh output directory per test. The second command performs three real renders. It checks the single image and frames 11–12 as ZIP and video. Add `--ffprobe` for a decoded video frame count when installed.

```bash
python tests/check_render_worker.py
python tests/check_blender_project.py ../test_scene.blend --output ../check-cycles
python tests/check_blender_project.py project.zip --scene shots/main.blend --output ../check-project
python tests/check_blender_project.py ../test_scene.blend --engine BLENDER_EEVEE --output ../check-eevee
```

Repeat with owned scenes containing packed textures, linked libraries, non-ASCII filenames, baked simulations and large geometry. Record Blender version, GPU, missing assets, frame dimensions and visual differences from local reference frames. Check that ambiguous archives, missing scenes and damaged inputs fail clearly.

## Prerequisites

Before you begin, ensure you have the following installed on your system:

*   **Python 3.10+**
*   **Node.js (v22.12+ recommended)**
*   **Docker Desktop** (Make sure WSL2 integration is enabled if you are on Windows).
*   **NVIDIA GPU** with the latest drivers and CUDA Toolkit installed.
*   **NVIDIA Container Toolkit** (Allows Docker to utilize your GPU).

---

## Installation & Setup

### 1. Clone the Repository

```bash
git clone https://github.com/kavishselvarasu/RenderVerse.git

cd RenderVerse
```

### 2. Backend Setup (FastAPI)

#### Open a terminal and navigate to the backend folder:

```Bash
cd backend
```
#### Create a Python virtual environment:

```Bash
python -m venv venv
```

#### Activate the virtual environment:


### Windows (PowerShell)
```bash
.\venv\Scripts\Activate.ps1
```

### Windows (Command Prompt)
```bash
venv\Scripts\activate
```

### macOS/Linux
```bash
source venv/bin/activate
```

#### Install the required Python packages:

```Bash
pip install fastapi uvicorn sqlalchemy python-multipart websockets pytest httpx
```

From the backend directory, check for the local Blender image and pull the encoder. If the Blender image is missing, build it first with `docker build -t renderverse-node:5.2 .`. See [Phase 1 checks](ROADMAP.md) for validation.

```Bash
docker image inspect renderverse-node:5.2 --format "{{.Id}}"

docker pull linuxserver/ffmpeg
```

### 3. Frontend Setup (React/Vite)

#### Open a new terminal and navigate to the frontend folder:

```Bash
cd frontend
```

#### Install the Node dependencies:

```Bash
npm ci
```

## Running the Application
You need to run both the backend and frontend servers simultaneously in separate terminal windows.

### Start the Backend
#### From the backend directory (ensure your virtual environment is activated):

```Bash
uvicorn main:app --host 127.0.0.1 --port 8000 --reload
```

The API will be available at http://127.0.0.1:8000.

### Start the Frontend
#### From the frontend directory:

```Bash
npm run dev
```

Vite will provide a localhost URL (usually http://localhost:5173). Open this in your browser to access the Render Verse UI.

## How to Use
* Open the web interface.

* Drag and drop a .blend file (or a .zip folder if your project requires external textures).

* Specify your Render Engine (Cycles or Eevee) and Sample Count.

* Set the Start Frame and End Frame. (Note: Setting Start and End to the same number will output a single image).

* Select your desired Output Format (MP4 or ZIP).

* Click Start Render. You can monitor the process in the Live Terminal on the screen. The file will automatically download upon completion.

## Troubleshooting & Notes
* Docker & Windows nvidia-smi: If you are running Docker via WSL2 on Windows, running nvidia-smi in your Windows command prompt will not show the Docker processes in the process list. This is normal. You can verify the GPU is being used by looking at the Memory-Usage spike in nvidia-smi or monitoring the Live Terminal in the Web UI for the DEVICE_LOG: Found... message.

* Out of Memory (OOM) Errors: If your container instantly crashes without rendering, your scene (e.g., dense particle hair or high-res textures) may exceed your GPU's VRAM capacity. Try lowering the sample count, reducing texture sizes, or switching to Eevee.
