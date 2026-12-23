import os
import re
import glob
import shutil
import zipfile
import asyncio
import secrets
import logging
from datetime import datetime
from time import time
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
    for origin in os.getenv("ALLOWED_ORIGINS", "*").split(",")
    if origin.strip()
]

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
    timestamp = Column(DateTime, default=datetime.utcnow)

Base.metadata.create_all(bind=engine_db)

# --- 2. FastAPI Initialization & Security Headers ---
app = FastAPI(
    title="Distributed Renderer Node",
    docs_url=None if ENV == "production" else "/docs",
    redoc_url=None if ENV == "production" else "/redoc",
    openapi_url=None if ENV == "production" else "/openapi.json",
)

gpu_lock = asyncio.Lock()
current_queue_count = 0

# Job state tracking for safe cancellation & IDOR prevention
cancelled_clients: set[str] = set()
active_processes: dict[str, asyncio.subprocess.Process] = {}
active_containers: dict[str, str] = {}
client_cancel_tokens: dict[str, str] = {}
ip_rate_limits: dict[str, list[float]] = {}

app.add_middleware(
    CORSMiddleware,
    allow_origins=ALLOWED_ORIGINS,
    allow_credentials=False if "*" in ALLOWED_ORIGINS else True,
    allow_methods=["GET", "POST", "OPTIONS"],
    allow_headers=["Content-Type", "X-API-Key", "X-Cancel-Token"],
)

@app.middleware("http")
async def add_security_headers(request: Request, call_next):
    response = await call_next(request)
    response.headers["X-Content-Type-Options"] = "nosniff"
    response.headers["X-Frame-Options"] = "DENY"
    response.headers["Referrer-Policy"] = "strict-origin-when-cross-origin"
    response.headers["Permissions-Policy"] = "geolocation=(), microphone=(), camera=()"
    response.headers["Content-Security-Policy"] = "default-src 'self'; frame-ancestors 'none';"
    return response

def check_rate_limit(client_ip: str) -> bool:
    now = time()
    timestamps = [t for t in ip_rate_limits.get(client_ip, []) if now - t < RATE_LIMIT_WINDOW]
    if len(timestamps) >= RATE_LIMIT_MAX_REQUESTS:
        ip_rate_limits[client_ip] = timestamps
        return False
    timestamps.append(now)
    ip_rate_limits[client_ip] = timestamps
    return True

def verify_api_key(provided_key: str | None) -> bool:
    if not API_ACCESS_TOKEN:
        return True
    if not provided_key:
        return False
    return secrets.compare_digest(provided_key, API_ACCESS_TOKEN)

class ConnectionManager:
    def __init__(self):
        self.active_connections: dict[str, WebSocket] = {}

    async def connect(self, websocket: WebSocket, client_id: str):
        await websocket.accept()
        self.active_connections[client_id] = websocket

    def disconnect(self, client_id: str):
        self.active_connections.pop(client_id, None)

    async def send_progress(self, message: str, client_id: str):
        ws = self.active_connections.get(client_id)
        if ws:
            try:
                await ws.send_text(message)
            except Exception:
                pass

manager = ConnectionManager()

def cleanup_files(file_paths: list[str], dir_paths: list[str]):
    for path in file_paths:
        try:
            if os.path.exists(path):
                os.remove(path)
        except Exception as e:
            logger.warning(f"Failed to remove file {path}: {e}")
    for path in dir_paths:
        try:
            if os.path.exists(path) and os.path.isdir(path):
                shutil.rmtree(path, ignore_errors=True)
        except Exception as e:
            logger.warning(f"Failed to remove dir {path}: {e}")

def safe_extract_zip(zip_path: str, extract_to: str):
    """Prevents Zip Slip (path traversal) and Zip Bomb (disk exhaustion) attacks."""
    total_uncompressed = 0
    base_dir = os.path.abspath(extract_to)

    with zipfile.ZipFile(zip_path, "r") as zf:
        members = zf.infolist()
        if len(members) > MAX_ZIP_FILES:
            raise ValueError(f"ZIP archive contains too many files (max {MAX_ZIP_FILES}).")

        for member in members:
            if member.is_dir():
                continue

            total_uncompressed += member.file_size
            if total_uncompressed > MAX_ZIP_EXTRACTED_BYTES:
                raise ValueError("ZIP archive exceeds maximum allowed uncompressed size.")

            # Normalize and verify target path stays inside extract_to
            target_path = os.path.abspath(os.path.join(base_dir, member.filename))
            if not target_path.startswith(base_dir + os.sep):
                raise ValueError("Malicious path traversal detected inside ZIP archive.")

            os.makedirs(os.path.dirname(target_path), exist_ok=True)
            with zf.open(member, "r") as source, open(target_path, "wb") as target:
                shutil.copyfileobj(source, target, length=1024 * 1024)

async def kill_client_job(client_id: str):
    """Force-stops any running Docker container and subprocess for a cancelled client."""
    cancelled_clients.add(client_id)

    container_name = active_containers.pop(client_id, None)
    if container_name:
        try:
            kill_proc = await asyncio.create_subprocess_exec(
                "docker", "rm", "-f", container_name,
                stdout=asyncio.subprocess.DEVNULL,
                stderr=asyncio.subprocess.DEVNULL
            )
            await kill_proc.wait()
        except Exception as e:
            logger.warning(f"Failed to kill container {container_name}: {e}")

    proc = active_processes.pop(client_id, None)
    if proc and proc.returncode is None:
        try:
            proc.kill()
        except Exception:
            pass

@app.websocket("/ws/{client_id}")
async def websocket_endpoint(websocket: WebSocket, client_id: str):
    if not CLIENT_ID_REGEX.match(client_id):
        await websocket.close(code=1008)
        return
    await manager.connect(websocket, client_id)
    try:
        while True:
            await websocket.receive_text()
    except WebSocketDisconnect:
        manager.disconnect(client_id)

@app.post("/cancel/{client_id}")
async def cancel_render(
    client_id: str,
    x_cancel_token: str | None = Header(default=None),
    x_api_key: str | None = Header(default=None),
):
    if not verify_api_key(x_api_key):
        return JSONResponse(status_code=401, content={"error": "Unauthorized API key."})

    if not CLIENT_ID_REGEX.match(client_id):
        return JSONResponse(status_code=400, content={"error": "Invalid client_id format."})

    # Verify cancel token to prevent IDOR (other users cancelling someone else's job)
    expected_token = client_cancel_tokens.get(client_id)
    if expected_token and (not x_cancel_token or not secrets.compare_digest(expected_token, x_cancel_token)):
        logger.warning(f"Unauthorized cancel attempt for job {client_id}")
        return JSONResponse(status_code=403, content={"error": "Invalid cancellation token."})

    logger.info(f"Cancelling job for client_id={client_id}")
    await manager.send_progress("Cancelling job and releasing GPU for next task in queue...", client_id)
    await kill_client_job(client_id)

    db = SessionLocal()
    try:
        job = db.query(RenderLog).filter(RenderLog.client_id == client_id).first()
        if job and job.status not in ["Completed", "Failed"]:
            job.status = "Cancelled"
            db.commit()
    finally:
        db.close()

    return {"status": "cancelled", "client_id": client_id}

@app.post("/render")
async def render_blend(
    request: Request,
    background_tasks: BackgroundTasks,
    file: UploadFile = File(...),
    client_id: str = Form(...),
    engine: str = Form("CYCLES"),
    samples: int = Form(64),
    start_frame: int = Form(1),
    end_frame: int = Form(1),
    output_format: str = Form("ZIP"),
    x_cancel_token: str | None = Header(default=None),
    x_api_key: str | None = Header(default=None),
):
    global current_queue_count

    # --- 1. Authentication & Rate Limiting ---
    if not verify_api_key(x_api_key):
        return JSONResponse(status_code=401, content={"error": "Unauthorized API key."})

    client_ip = request.client.host if request.client else "unknown"
    if not check_rate_limit(client_ip):
        return JSONResponse(status_code=429, content={"error": "Rate limit exceeded. Please wait a minute."})

    # --- 2. Strict Input Validation ---
    if not CLIENT_ID_REGEX.match(client_id):
        return JSONResponse(status_code=400, content={"error": "Invalid client_id format."})

    engine = engine.upper().strip()
    if engine not in ALLOWED_ENGINES:
        return JSONResponse(status_code=400, content={"error": "Invalid render engine selected."})

    output_format = output_format.upper().strip()
    if output_format not in ALLOWED_FORMATS:
        return JSONResponse(status_code=400, content={"error": "Invalid output format selected."})

    if not (1 <= samples <= 1024):
        return JSONResponse(status_code=400, content={"error": "Samples must be between 1 and 1024."})

    if start_frame < 1 or end_frame < start_frame or (end_frame - start_frame) > 1000:
        return JSONResponse(status_code=400, content={"error": "Invalid frame range (max 1000 frames per job)."})

    if current_queue_count >= MAX_QUEUE_SIZE:
        return JSONResponse(status_code=503, content={"error": "Server queue is full. Please try again shortly."})

    # Sanitize uploaded filename to prevent Path Traversal
    raw_filename = os.path.basename(file.filename or "")
    safe_filename = re.sub(r"[^a-zA-Z0-9._-]", "_", raw_filename)
    file_ext = os.path.splitext(safe_filename)[1].lower()
    if file_ext not in {".blend", ".zip"}:
        return JSONResponse(status_code=400, content={"error": "Only .blend and .zip files are allowed."})

    if x_cancel_token:
        client_cancel_tokens[client_id] = x_cancel_token

    db = SessionLocal()
    job = RenderLog(client_id=client_id, filename=safe_filename, status="Queued")
    db.add(job)
    db.commit()
    db.refresh(job)

    # Isolate every job into its own dedicated directory so Docker NEVER mounts host source code or DB
    jobs_root = os.path.abspath("jobs")
    job_dir = os.path.join(jobs_root, f"job_{client_id}")
    staging_dir = os.path.join(job_dir, "staging")
    output_dir = os.path.join(job_dir, "frames")
    gpu_script_path = os.path.join(job_dir, "enable_gpu.py")

    os.makedirs(staging_dir, exist_ok=True)
    os.makedirs(output_dir, exist_ok=True)
    current_queue_count += 1

    try:
        # --- 3. Streamed File Upload with Size Cap ---
        uploaded_path = os.path.join(staging_dir, safe_filename)
        bytes_written = 0
        with open(uploaded_path, "wb") as f:
            while chunk := await file.read(1024 * 1024):  # Read in 1 MB chunks
                bytes_written += len(chunk)
                if bytes_written > MAX_UPLOAD_BYTES:
                    job.status = "Failed"
                    db.commit()
                    background_tasks.add_task(cleanup_files, [], [job_dir])
                    return JSONResponse(status_code=413, content={"error": "Uploaded file exceeds 500 MB limit."})
                f.write(chunk)

        if client_id in cancelled_clients:
            job.status = "Cancelled"
            db.commit()
            background_tasks.add_task(cleanup_files, [], [job_dir])
            return JSONResponse(status_code=499, content={"error": "Render cancelled by user."})

        blend_file_path = uploaded_path

        if file_ext == ".zip":
            await manager.send_progress("Extracting and verifying ZIP project folder...", client_id)
            try:
                safe_extract_zip(uploaded_path, staging_dir)
                blend_files = glob.glob(os.path.join(staging_dir, "**/*.blend"), recursive=True)
                if not blend_files:
                    job.status = "Failed"
                    db.commit()
                    background_tasks.add_task(cleanup_files, [], [job_dir])
                    return JSONResponse(status_code=400, content={"error": "No .blend file found inside the ZIP archive."})

                blend_file_path = blend_files[0]
                await manager.send_progress(f"Found project file: {os.path.basename(blend_file_path)}", client_id)
            except zipfile.BadZipFile:
                job.status = "Failed"
                db.commit()
                background_tasks.add_task(cleanup_files, [], [job_dir])
                return JSONResponse(status_code=400, content={"error": "Uploaded file is not a valid ZIP archive."})
            except ValueError as ve:
                job.status = "Failed"
                db.commit()
                background_tasks.add_task(cleanup_files, [], [job_dir])
                return JSONResponse(status_code=400, content={"error": str(ve)})

        # Compute path relative to job_dir for isolated container mount (/work)
        rel_blend_path = os.path.relpath(blend_file_path, job_dir).replace(os.sep, "/")
        container_blend_path = f"/work/{rel_blend_path}"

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
            "bpy.context.scene.cycles.device = 'GPU'\n"
        )

        with open(gpu_script_path, "w") as f:
            f.write(gpu_script)

        await manager.send_progress("Queued: Waiting for GPU availability...", client_id)

        # --- 4. Mutex Lock Queue & Hardened Container Execution ---
        async with gpu_lock:
            if client_id in cancelled_clients:
                job.status = "Cancelled"
                db.commit()
                background_tasks.add_task(cleanup_files, [], [job_dir])
                return JSONResponse(status_code=499, content={"error": "Render cancelled while in queue."})

            job.status = "Rendering"
            db.commit()
            await manager.send_progress(f"GPU Acquired! Rendering frames {start_frame} to {end_frame}...", client_id)

            container_name = f"renderverse_{client_id}"
            active_containers[client_id] = container_name

            # Hardened Docker execution:
            # 1. Mounts ONLY job_dir to /work (protects host code & database)
            # 2. --network none (prevents container from making outbound network attacks)
            # 3. --cap-drop=ALL & no-new-privileges (prevents privilege escalation)
            # 4. -Y flag passed to Blender (disables untrusted embedded .blend auto-exec scripts)
            docker_cmd = [
                "docker", "run", "--rm",
                "--name", container_name,
                "--gpus", "all",
                "--network", "none",
                "--cap-drop=ALL",
                "--security-opt", "no-new-privileges",
                "--pids-limit", "256",
                "-v", f"{job_dir}:/work",
                "renderverse-node:5.2",
                "blender", "-b", "-Y", container_blend_path,
                "-P", "/work/enable_gpu.py",
                "-E", engine,
                "-F", "PNG", "-o", "/work/frames/frame_####",
                "-s", str(int(start_frame)),
                "-e", str(int(end_frame)),
                "-a"
            ]

            process = await asyncio.create_subprocess_exec(
                *docker_cmd,
                stdout=asyncio.subprocess.PIPE,
                stderr=asyncio.subprocess.PIPE
            )
            active_processes[client_id] = process

            while True:
                line = await process.stdout.readline()
                if not line:
                    break
                decoded_line = line.decode("utf-8", errors="replace").strip()
                logger.info(f"[{client_id}] {decoded_line}")

                if any(k in decoded_line for k in ["Rendered", "Fra:", "Saved:", "DEVICE_LOG"]):
                    await manager.send_progress(decoded_line, client_id)

            await process.wait()
            active_processes.pop(client_id, None)
            active_containers.pop(client_id, None)

            if client_id in cancelled_clients:
                job.status = "Cancelled"
                db.commit()
                background_tasks.add_task(cleanup_files, [], [job_dir])
                return JSONResponse(status_code=499, content={"error": "Render cancelled by user."})

            if process.returncode != 0:
                job.status = "Failed"
                db.commit()
                stderr_data = await process.stderr.read()
                logger.error(f"Render error [{client_id}]: {stderr_data.decode('utf-8', errors='replace')}")
                background_tasks.add_task(cleanup_files, [], [job_dir])
                return JSONResponse(
                    status_code=500,
                    content={"error": "Render failed inside the isolated GPU container. Check file integrity."}
                )

            # --- Single Image Handling ---
            if start_frame == end_frame:
                await manager.send_progress("Rendering complete. Sending image...", client_id)
                rendered_images = glob.glob(os.path.join(output_dir, "*.png"))
                if not rendered_images:
                    job.status = "Failed"
                    db.commit()
                    background_tasks.add_task(cleanup_files, [], [job_dir])
                    return JSONResponse(status_code=500, content={"error": "No rendered image found."})

                image_path = rendered_images[0]
                final_image_path = os.path.join(job_dir, f"render_{client_id}.png")
                shutil.copy(image_path, final_image_path)

                job.status = "Completed"
                db.commit()

                background_tasks.add_task(cleanup_files, [], [job_dir])
                return FileResponse(final_image_path, media_type="image/png", filename=f"render_{client_id}.png")

            # --- FFmpeg Video Generation ---
            elif output_format == "MP4":
                await manager.send_progress("Rendering complete. Encoding to MP4 via FFmpeg...", client_id)
                mp4_filename = f"render_{client_id}.mp4"
                mp4_host_path = os.path.join(job_dir, mp4_filename)
                ffmpeg_container = f"ffmpeg_{client_id}"
                active_containers[client_id] = ffmpeg_container

                ffmpeg_cmd = [
                    "docker", "run", "--rm",
                    "--name", ffmpeg_container,
                    "--network", "none",
                    "--cap-drop=ALL",
                    "--security-opt", "no-new-privileges",
                    "-v", f"{job_dir}:/work",
                    "linuxserver/ffmpeg",
                    "-y", "-framerate", "24",
                    "-i", "/work/frames/frame_%04d.png",
                    "-c:v", "libx264", "-pix_fmt", "yuv420p",
                    f"/work/{mp4_filename}"
                ]

                ffmpeg_proc = await asyncio.create_subprocess_exec(
                    *ffmpeg_cmd,
                    stdout=asyncio.subprocess.PIPE,
                    stderr=asyncio.subprocess.PIPE
                )
                active_processes[client_id] = ffmpeg_proc
                await ffmpeg_proc.wait()
                active_processes.pop(client_id, None)
                active_containers.pop(client_id, None)

                if client_id in cancelled_clients:
                    job.status = "Cancelled"
                    db.commit()
                    background_tasks.add_task(cleanup_files, [], [job_dir])
                    return JSONResponse(status_code=499, content={"error": "Render cancelled during video encoding."})

                job.status = "Completed"
                db.commit()

                background_tasks.add_task(cleanup_files, [], [job_dir])
                return FileResponse(mp4_host_path, media_type="video/mp4", filename=mp4_filename)

            # --- Standard ZIP Generation ---
            else:
                await manager.send_progress("Rendering complete. Compressing frames into ZIP...", client_id)
                zip_base = os.path.join(job_dir, f"render_{client_id}")
                shutil.make_archive(zip_base, "zip", output_dir)
                zip_host_path = f"{zip_base}.zip"

                job.status = "Completed"
                db.commit()

                background_tasks.add_task(cleanup_files, [], [job_dir])
                return FileResponse(zip_host_path, media_type="application/zip", filename=f"render_{client_id}.zip")

    finally:
        current_queue_count = max(0, current_queue_count - 1)
        cancelled_clients.discard(client_id)
        client_cancel_tokens.pop(client_id, None)
        active_processes.pop(client_id, None)
        active_containers.pop(client_id, None)
        db.close()