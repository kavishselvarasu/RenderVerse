import json
import os
import re
import tempfile
from pathlib import Path
from dataclasses import dataclass, field
from fastapi import HTTPException
import worker
import telemetry
import artifacts
import sqlite3
from contextlib import asynccontextmanager
import shutil
import zipfile
import asyncio
import secrets
import logging
from datetime import datetime, timezone
from time import time, monotonic
from fastapi import (
    FastAPI, UploadFile, File, BackgroundTasks,
    WebSocket, WebSocketDisconnect, Form, Request, Header
)
from fastapi.responses import FileResponse, JSONResponse
from fastapi.middleware.cors import CORSMiddleware
from sqlalchemy import create_engine, Column, Integer, String, DateTime, event
from sqlalchemy.orm import sessionmaker, declarative_base

# --- 0. Secure Logging & Environment Configuration ---
logging.basicConfig(
    level=logging.INFO,
    format="%(asctime)s [%(levelname)s] %(message)s"
)
logger = logging.getLogger("renderverse")

ENV = os.getenv("ENV", "development").lower()
API_ACCESS_TOKEN = os.getenv("RENDERVERSE_API_KEY", "")  # Optional shared secret if set
ALLOWED_ORIGINS = [
    origin.strip()
    for origin in os.getenv("ALLOWED_ORIGINS", "http://localhost:5173,http://127.0.0.1:5173,http://127.0.0.1:8000").split(",")
    if origin.strip()
]

if ENV == "production" and (
    (not artifacts.KEYS and len(API_ACCESS_TOKEN) < 32)
    or not os.getenv("ALLOWED_ORIGINS") or not ALLOWED_ORIGINS or "*" in ALLOWED_ORIGINS
):
    raise RuntimeError("Set RENDERVERSE_USER_KEYS or a strong RENDERVERSE_API_KEY and explicit ALLOWED_ORIGINS in production.")

MAX_UPLOAD_BYTES = int(os.getenv("MAX_UPLOAD_MB", "500")) * 1024 * 1024  # 500 MB default
MAX_ZIP_EXTRACTED_BYTES = int(os.getenv("MAX_EXTRACTED_MB", "1024")) * 1024 * 1024  # 1 GB default
MAX_ZIP_FILES = 500
MAX_QUEUE_SIZE = 10
RATE_LIMIT_WINDOW = 60  # seconds
RATE_LIMIT_MAX_REQUESTS = 15  # max render requests per IP per minute

ALLOWED_ENGINES = {"CYCLES", "BLENDER_EEVEE"}
ALLOWED_FORMATS = {"ZIP", "MP4"}
CLIENT_ID_REGEX = re.compile(r"^[a-zA-Z0-9_-]{6,64}$")

# --- 1. Database Setup (with SQLite WAL mode) ---
SQLALCHEMY_DATABASE_URL = os.getenv("DATABASE_URL", "sqlite:///./renderverse.db")
engine_db = create_engine(
    SQLALCHEMY_DATABASE_URL,
    connect_args={"check_same_thread": False}
)

@event.listens_for(engine_db, "connect")
def set_sqlite_pragma(dbapi_connection, connection_record):
    cursor = dbapi_connection.cursor()
    cursor.execute("PRAGMA journal_mode=WAL")
    cursor.execute("PRAGMA foreign_keys=ON")
    cursor.close()

SessionLocal = sessionmaker(autocommit=False, autoflush=False, bind=engine_db)
Base = declarative_base()

class RenderLog(Base):
    __tablename__ = "render_logs"
    id = Column(Integer, primary_key=True, index=True)
    client_id = Column(String, index=True)
    filename = Column(String)
    status = Column(String, default="Queued")
    timestamp = Column(DateTime, default=lambda: datetime.now(timezone.utc).replace(tzinfo=None))

Base.metadata.create_all(bind=engine_db)

# --- 2. FastAPI Initialization & Security Headers ---
@asynccontextmanager
async def lifespan(app):
    task = asyncio.create_task(artifacts.sweep()) if artifacts.ROOT.exists() or artifacts.KEYS else None
    try:
        yield
    finally:
        if task:
            task.cancel()
            await asyncio.gather(task, return_exceptions=True)


app = FastAPI(
    lifespan=lifespan,
    title="Distributed Renderer Node",
    docs_url=None if ENV == "production" else "/docs",
    redoc_url=None if ENV == "production" else "/redoc",
    openapi_url=None if ENV == "production" else "/openapi.json",
)

gpu_lock = asyncio.Lock()
ip_rate_limits: dict[str, list[float]] = {}
app.add_middleware(
    CORSMiddleware,
    allow_origins=ALLOWED_ORIGINS,
    allow_credentials=False if "*" in ALLOWED_ORIGINS else True,
    expose_headers=["X-Artifact-Saved", "X-Render-Times"],
    allow_methods=["GET", "POST", "OPTIONS"],
    allow_headers=["Content-Type", "X-API-Key", "X-Cancel-Token"],
)

@app.middleware("http")
async def add_security_headers(request: Request, call_next):
    if request.method == "POST":
        origin = request.headers.get("origin")
        if origin and origin not in ALLOWED_ORIGINS:
            return JSONResponse({"error": "Origin denied."}, status_code=403)
        if not verify_api_key(request.headers.get("x-api-key")):
            return JSONResponse({"error": "Unauthorized API key."}, status_code=401)
        if request.url.path in {"/render", "/train"}:
            client_ip = request.client.host if request.client else "unknown"
            if not check_rate_limit(client_ip):
                return JSONResponse({"error": "Render request rate exceeded."}, status_code=429)
            size = request.headers.get("content-length", "")
            if request.url.path == "/train" and (size != "0" or "transfer-encoding" in request.headers):
                return JSONResponse({"error": "Training accepts no uploads."}, status_code=400)
            if not size.isdecimal() or "transfer-encoding" in request.headers:
                return JSONResponse({"error": "Content-Length required."}, status_code=411)
            if int(size) > MAX_UPLOAD_BYTES + 1024**2:
                return JSONResponse({"error": "Request exceeds upload limit."}, status_code=413)
    response = await call_next(request)
    response.headers["Cache-Control"] = "private, no-store"
    response.headers["X-Content-Type-Options"] = "nosniff"
    response.headers["X-Frame-Options"] = "DENY"
    response.headers["Referrer-Policy"] = "strict-origin-when-cross-origin"
    response.headers["Permissions-Policy"] = "geolocation=(), microphone=(), camera=()"
    response.headers["Content-Security-Policy"] = "default-src 'self'; style-src 'self' 'unsafe-inline'; img-src 'self' blob:; media-src 'self' blob:; frame-ancestors 'none';"
    return response

def check_rate_limit(client_ip: str) -> bool:
    now = time()
    if len(ip_rate_limits) >= 4096:
        for address, hits in list(ip_rate_limits.items()):
            if not hits or now - hits[-1] >= RATE_LIMIT_WINDOW:
                del ip_rate_limits[address]
        if client_ip not in ip_rate_limits and len(ip_rate_limits) >= 4096:
            return False
    timestamps = [t for t in ip_rate_limits.get(client_ip, []) if now - t < RATE_LIMIT_WINDOW]
    if len(timestamps) >= RATE_LIMIT_MAX_REQUESTS:
        ip_rate_limits[client_ip] = timestamps
        return False
    timestamps.append(now)
    ip_rate_limits[client_ip] = timestamps
    return True

def verify_api_key(provided_key: str | None) -> bool:
    if artifacts.KEYS:
        return artifacts.owner(provided_key) is not None
    if not API_ACCESS_TOKEN:
        return True
    if not provided_key:
        return False
    return secrets.compare_digest(provided_key.encode(), API_ACCESS_TOKEN.encode())


@dataclass
class Job:
    token: str
    owner: str | None = None
    finalizing: bool = False
    cancelled: asyncio.Event = field(default_factory=asyncio.Event)


jobs: dict[str, Job] = {}
connections: dict[str, tuple[str, WebSocket]] = {}
TOKEN = re.compile(r"[a-zA-Z0-9_-]{32,128}")


@app.websocket("/ws/{client_id}")
async def websocket_endpoint(websocket: WebSocket, client_id: str):
    origin = websocket.headers.get("origin")
    if len(connections) >= 64 or not CLIENT_ID_REGEX.fullmatch(client_id) or (origin and origin not in ALLOWED_ORIGINS):
        await websocket.close(code=1008)
        return
    await websocket.accept()
    try:
        token = await asyncio.wait_for(websocket.receive_text(), 10)
        if not TOKEN.fullmatch(token) or client_id in connections:
            await websocket.close(code=1008)
            return
        if client_id in jobs and not secrets.compare_digest(jobs[client_id].token, token):
            await websocket.close(code=1008)
            return
        connections[client_id] = (token, websocket)
        while True:
            await asyncio.wait_for(websocket.receive_text(), worker.TIMEOUT + 300)
    except (WebSocketDisconnect, asyncio.TimeoutError):
        pass
    finally:
        if client_id in connections and connections[client_id][1] is websocket:
            connections.pop(client_id)


@app.get("/worker/access")
def worker_access(x_api_key: str | None = Header(default=None)):
    """Check access before a large upload. POST still enforces authorization."""
    if not verify_api_key(x_api_key):
        raise HTTPException(401, "Enter the configured worker key under Private worker access.")
    return {"saved_history": bool(artifacts.KEYS)}


@app.get("/results")
def list_results(x_api_key: str = Header(default="")):
    user = artifacts.owner(x_api_key)
    if not user:
        raise HTTPException(401, "Individual worker key required.")
    return artifacts.history(user)


@app.get("/results/{identifier}")
def download_result(identifier: str, x_api_key: str = Header(default="")):
    user = artifacts.owner(x_api_key)
    if not user:
        raise HTTPException(401, "Individual worker key required.")
    return artifacts.download(user, identifier)


@app.post("/cancel/{client_id}")
async def cancel_render(client_id: str, x_cancel_token: str = Header(default=""),
                        x_api_key: str = Header(default="")):
    job = jobs.get(client_id)
    if not job or job.owner != artifacts.owner(x_api_key):
        raise HTTPException(404, "No active job.")
    if not TOKEN.fullmatch(x_cancel_token) or not secrets.compare_digest(job.token, x_cancel_token):
        raise HTTPException(403, "Invalid cancellation token.")
    if job.finalizing:
        raise HTTPException(409, "Output already finalized.")
    job.cancelled.set()
    return {"status": "cancelling", "client_id": client_id}


async def wait_for_slot(job):
    # Keep one lock waiter per job to preserve FIFO order while accepting cancellations.
    acquire = asyncio.create_task(gpu_lock.acquire())
    cancelled = asyncio.create_task(job.cancelled.wait())
    try:
        await asyncio.wait([acquire, cancelled], return_when=asyncio.FIRST_COMPLETED)
        if job.cancelled.is_set():
            raise HTTPException(499, "Job cancelled while queued.")
        acquire.result()
    except (HTTPException, asyncio.CancelledError):
        if acquire.done() and not acquire.cancelled() and acquire.result():
            gpu_lock.release()
        else:
            acquire.cancel()
        raise
    finally:
        cancelled.cancel()


def reporter(client_id, job):
    async def report(message):
        connection = connections.get(client_id)
        if connection and secrets.compare_digest(connection[0], job.token):
            try:
                await asyncio.wait_for(connection[1].send_text(message), 2)
            except (asyncio.TimeoutError, WebSocketDisconnect, RuntimeError, OSError):
                if connections.get(client_id) is connection:
                    connections.pop(client_id)

    return report


async def run_gpu(command, job, monitor, report):
    if telemetry.MAX_TEMP or telemetry.MIN_FREE:
        await report("Checking GPU safety limits...")
        monitor.gpus = await asyncio.to_thread(telemetry.gpu_readings)
        if job.cancelled.is_set():
            raise HTTPException(499, "Job cancelled during GPU checks.")
        issue = telemetry.safety_issue(monitor.gpus, preflight=True)
        if issue:
            raise HTTPException(503, issue)
    await monitor.update()
    started = monotonic()
    polling = asyncio.create_task(monitor.poll(job.cancelled))
    try:
        await asyncio.wait_for(worker.run_container(command, job.cancelled, monitor.log), worker.TIMEOUT)
    except HTTPException as exc:
        if exc.status_code == 499 and monitor.stopped:
            raise HTTPException(503, monitor.stopped) from exc
        raise
    finally:
        polling.cancel()
        await asyncio.gather(polling, return_exceptions=True)
    if monitor.stopped:
        raise HTTPException(503, monitor.stopped)
    return started, monotonic()


@app.post("/train")
async def train(request: Request, background_tasks: BackgroundTasks, client_id: str, epochs: int,
                x_cancel_token: str = Header(default=""), x_api_key: str | None = Header(default=None)):
    if set(request.query_params) != {"client_id", "epochs"} or not 1 <= epochs <= 20:
        raise HTTPException(400, "Choose 1 to 20 epochs for the built-in classifier.")
    if not CLIENT_ID_REGEX.fullmatch(client_id) or not TOKEN.fullmatch(x_cancel_token):
        raise HTTPException(400, "Invalid job ID or cancellation token.")
    if client_id in jobs:
        raise HTTPException(409, "Job ID already active.")
    if len(jobs) >= MAX_QUEUE_SIZE:
        raise HTTPException(503, "Server queue is full.")
    job = Job(x_cancel_token, artifacts.owner(x_api_key))
    report = reporter(client_id, job)
    jobs[client_id] = job
    root = None
    delivered = False
    try:
        await report("Queued for training…")
        await wait_for_slot(job)
        try:
            Path("jobs").mkdir(exist_ok=True)
            root = Path(tempfile.mkdtemp(dir="jobs")).resolve()
            source, out = root / "input", root / "output"
            source.mkdir()
            out.mkdir()
            command = worker.sandbox("rvtrain_" + root.name, source, out) + [
                "--gpus", "all", "renderverse-train:1", "--epochs", str(epochs)]
            await report("Starting the PyTorch worker…")
            monitor = telemetry.RenderMonitor(1, epochs, report)
            await run_gpu(command, job, monitor, report)
            if job.cancelled.is_set():
                raise HTTPException(499, "Training cancelled.")
            result = out / "training.zip"
            if worker.check_file(result, b"PK\x03\x04") > min(worker.MAX_OUTPUT, 1024**2):
                raise HTTPException(502, "Unexpected training output size.")
            job.finalizing = True
            background_tasks.add_task(shutil.rmtree, root, ignore_errors=True)
            delivered = True
            return FileResponse(result, filename="digits-training.zip", media_type="application/zip")
        finally:
            gpu_lock.release()
    except asyncio.TimeoutError:
        raise HTTPException(504, "Training time limit reached.")
    except OSError:
        raise HTTPException(503, "Training worker or storage unavailable.")
    finally:
        jobs.pop(client_id, None)
        if root and not delivered:
            shutil.rmtree(root, ignore_errors=True)


@app.post("/render")
async def render_blend(
    request: Request,
    background_tasks: BackgroundTasks,
    file: UploadFile = File(...),
    client_id: str = Form(...),
    engine: str = Form("CYCLES"),
    scene_path: str = Form(""),
    inspect_only: bool = Form(False),
    camera_mode: str = Form("scene"),
    samples: int = Form(64),
    preview: bool = Form(False),
    fps: int = Form(24, ge=1, le=60),
    start_frame: int = Form(1),
    end_frame: int = Form(1),
    output_format: str = Form("ZIP"),
    x_cancel_token: str | None = Header(default=None),
    x_api_key: str | None = Header(default=None),
):
    # --- 2. Strict Input Validation ---
    if not CLIENT_ID_REGEX.fullmatch(client_id):
        return JSONResponse(status_code=400, content={"error": "Invalid client_id format."})

    engine = engine.upper().strip()
    if engine not in ALLOWED_ENGINES:
        return JSONResponse(status_code=400, content={"error": "Invalid render engine selected."})

    output_format = output_format.upper().strip()
    if output_format not in ALLOWED_FORMATS:
        return JSONResponse(status_code=400, content={"error": "Invalid output format selected."})

    if not (1 <= samples <= 1024):
        return JSONResponse(status_code=400, content={"error": "Samples must be between 1 and 1024."})

    if preview:
        samples = min(samples, 8)

    if start_frame < 1 or end_frame > 1048574 or end_frame < start_frame or (end_frame - start_frame) >= 1000:
        return JSONResponse(status_code=400, content={"error": "Invalid frame range (max 1000 frames per job)."})

    if len(jobs) >= MAX_QUEUE_SIZE:
        return JSONResponse(status_code=503, content={"error": "Server queue is full. Please try again shortly."})

    # Sanitize uploaded filename to prevent Path Traversal
    raw_filename = os.path.basename(file.filename or "")
    safe_filename = re.sub(r"[^a-zA-Z0-9._-]", "_", raw_filename)
    file_ext = os.path.splitext(safe_filename)[1].lower()
    if file_ext not in {".blend", ".zip"}:
        return JSONResponse(status_code=400, content={"error": "Only .blend and .zip files are allowed."})

    if camera_mode not in {"scene", "auto", "turntable"}:
        raise HTTPException(400, "Invalid camera mode.")
    if not inspect_only and camera_mode == "turntable" and start_frame == end_frame:
        raise HTTPException(400, "Select at least two frames for a turntable.")
    if client_id in jobs:
        raise HTTPException(409, "Job ID already active.")
    if x_cancel_token is not None and not TOKEN.fullmatch(x_cancel_token):
        raise HTTPException(400, "Invalid job token format.")
    if ENV == "production" and not x_cancel_token:
        raise HTTPException(400, "X-Cancel-Token required.")
    job = Job(x_cancel_token or secrets.token_hex(32), artifacts.owner(x_api_key))
    jobs[client_id] = job

    report = reporter(client_id, job)

    db = SessionLocal()
    record = RenderLog(client_id=client_id, filename=safe_filename, status="Queued")
    root = None
    delivered = False
    try:
        db.add(record)
        db.commit()
        Path("jobs").mkdir(exist_ok=True)
        root = Path(tempfile.mkdtemp(dir="jobs")).resolve()
        source = root / "input"
        project = source / "project"
        frames = root / "frames"
        project.mkdir(parents=True)
        frames.mkdir()
        upload = root / "upload.zip" if file_ext == ".zip" else project / "scene.blend"
        with upload.open("xb") as target:
            while chunk := await file.read(1024**2):
                if job.cancelled.is_set():
                    raise HTTPException(499, "Job cancelled during upload.")
                if target.tell() + len(chunk) > MAX_UPLOAD_BYTES:
                    raise HTTPException(413, "File exceeds upload limit.")
                target.write(chunk)

        scene = upload
        if file_ext == ".zip":
            await report("Checking ZIP project...")
            try:
                scene = await asyncio.to_thread(
                    worker.extract_project, upload, project, MAX_ZIP_EXTRACTED_BYTES,
                    MAX_ZIP_FILES, scene_path.strip()
                )
            except ValueError as exc:
                return JSONResponse({"error": str(exc)}, status_code=400)
            except (zipfile.BadZipFile, FileExistsError, NotADirectoryError, IsADirectoryError):
                raise HTTPException(400, "Invalid ZIP project or conflicting paths.")

        with scene.open("rb") as f:
            if not f.read(8).startswith((b"BLENDER", b"\x1f\x8b", b"\x28\xb5\x2f\xfd")):
                raise HTTPException(400, "Expected a Blender scene or compressed .blend file.")
        scene_path = "/input/" + scene.relative_to(source).as_posix()
        shutil.copyfile(Path(__file__).with_name("scene_tools.py"), source / "scene_tools.py")
        (source / "settings.json").write_text(json.dumps({
            "camera": camera_mode, "start": start_frame, "end": end_frame, "inspect": inspect_only,
        }), encoding="utf-8")
        gpu_script = (
            "import bpy\n"
            "prefs = bpy.context.preferences.addons['cycles'].preferences\n"
            "prefs.compute_device_type = 'CUDA'\n"
            "prefs.get_devices()\n"
            "gpu_found = False\n"
            "for d in prefs.devices:\n"
            "    print(f'DEVICE_LOG: Found {d.name} (Type: {d.type})')\n"
            "    if d.type == 'CUDA':\n"
            "        d.use = True\n"
            "        gpu_found = True\n"
            "    else:\n"
            "        d.use = False\n"
            "if not gpu_found:\n"
            "    print('DEVICE_LOG: CRITICAL WARNING - No CUDA GPU detected inside container!')\n"
            f"bpy.context.scene.render.engine = '{engine}'\n"
            f"bpy.context.scene.cycles.samples = {int(samples)}\n"
            "if hasattr(getattr(bpy.context.scene, 'eevee', None), 'taa_render_samples'):\n"
            f"    bpy.context.scene.eevee.taa_render_samples = {int(samples)}\n"
            "if bpy.context.scene.render.engine == 'CYCLES':\n"
            "    print('DEVICE_LOG: Cycles sample limit', bpy.context.scene.cycles.samples, flush=True)\n"
            "bpy.context.scene.cycles.device = 'GPU'\n"
        )

        if preview:
            gpu_script += (
                "render = bpy.context.scene.render\n"
                "render.resolution_percentage = max(1, render.resolution_percentage // 2)\n"
                "render.image_settings.compression = 10\n"
            )
        (source / "enable_gpu.py").write_text(gpu_script + telemetry.FRAME_HOOKS, encoding="utf-8")
        await report("Queued: Waiting for GPU availability...")
        queued = monotonic()
        await wait_for_slot(job)
        try:
            acquired = monotonic()
            if job.cancelled.is_set():
                raise HTTPException(499, "Job cancelled while queued.")
            record.status = "Rendering"
            db.commit()
            command = worker.sandbox("renderverse_" + root.name, source, frames)
            if not inspect_only:
                command.extend(["--gpus", "all"])
            command.extend([
                "renderverse-node:5.2", "blender", "-b", "-Y", scene_path,
                "--python-exit-code", "1", "-P", "/input/scene_tools.py",
            ])
            if inspect_only:
                await report("Inspecting scene...")
                await asyncio.wait_for(worker.run_container(command, job.cancelled, report), min(90, worker.TIMEOUT))
                metadata = frames / "scene.json"
                if worker.check_file(metadata, b"{") > 65536:
                    raise HTTPException(502, "Unexpected scene report.")
                result = json.loads(metadata.read_text(encoding="utf-8"))
                record.status = "Inspected"
                db.commit()
                return result

            await report(f"GPU Acquired! Rendering frames {start_frame} to {end_frame}...")
            command += [
                "-P", "/input/enable_gpu.py",
                "-E", engine, "-F", "PNG", "-o", "/output/frame_####",
                "-s", str(start_frame), "-e", str(end_frame), "-a"
            ]
            monitor = telemetry.RenderMonitor(start_frame, end_frame, report)
            blender_start, blender_end = await run_gpu(command, job, monitor, report)
            images = [frames / f"frame_{i:04d}.png" for i in range(start_frame, end_frame + 1)]
            size = sum(worker.check_file(image, b"\x89PNG\r\n\x1a\n") for image in images)
            if size > worker.MAX_OUTPUT:
                raise HTTPException(413, "Rendered frames exceed the output limit.")
            if len(images) == 1:
                await monitor.finish("Preparing download...")
                result = images[0]
            elif output_format == "MP4":
                await monitor.finish("Encoding video...")
                video = root / "video"
                video.mkdir()
                result = video / "result.mp4"
                command = worker.sandbox("ffmpeg_" + root.name, frames, video) + [
                    "--entrypoint", "ffmpeg", "linuxserver/ffmpeg", "-nostdin", "-framerate", str(fps),
                    "-start_number", str(start_frame), "-i", "/input/frame_%04d.png",
                    "-frames:v", str(len(images)), "-vf", "pad=ceil(iw/2)*2:ceil(ih/2)*2",
                    "-c:v", "libx264", "-preset", "veryfast" if preview else "medium", "-pix_fmt", "yuv420p", "/output/result.mp4"
                ]
                await asyncio.wait_for(worker.run_container(command, job.cancelled, report), worker.TIMEOUT)
                worker.check_file(result, b"ftyp", 4)
            else:
                await monitor.finish("Packaging frames...")
                result = root / "result.zip"
                await asyncio.to_thread(worker.package_frames, images, result)
            if job.cancelled.is_set():
                raise HTTPException(499, "Job cancelled.")
            if result.stat().st_size > worker.MAX_OUTPUT:
                raise HTTPException(413, "Artifact exceeds the output limit.")
            timings = {
                "queue": round(acquired - queued, 3),
                "blender": round(blender_end - blender_start, 3),
                "output": round(monotonic() - blender_end, 3),
            }
            saved = False
            job.finalizing = True
            if job.owner:
                try:
                    saved = await asyncio.to_thread(artifacts.save, job.owner, safe_filename, result)
                except (OSError, sqlite3.Error):
                    logger.exception("Unable to retain output")
            record.status = "Completed"
            db.commit()
            background_tasks.add_task(shutil.rmtree, root, ignore_errors=True)
            delivered = True
            return FileResponse(result, filename=f"render_{client_id}{result.suffix}",
                                headers={"X-Artifact-Saved": str(saved).lower(), "X-Render-Times": json.dumps(timings)})
        finally:
            gpu_lock.release()
    except asyncio.TimeoutError:
        raise HTTPException(504, "Worker time limit reached.")
    except OSError:
        logger.exception("Worker or filesystem unavailable")
        raise HTTPException(503, "Check Docker availability and worker storage.")
    finally:
        if jobs.get(client_id) is job:
            jobs.pop(client_id)
        if root and not delivered:
            shutil.rmtree(root, ignore_errors=True)
        try:
            if not delivered and db.is_active and record.status != "Inspected":
                record.status = "Cancelled" if job.cancelled.is_set() else "Failed"
                db.commit()
        finally:
            db.close()


if os.getenv("SERVE_FRONTEND") == "1":
    from fastapi.staticfiles import StaticFiles

    app.mount("/", StaticFiles(directory=Path(__file__).resolve().parents[1] / "frontend/dist", html=True))
