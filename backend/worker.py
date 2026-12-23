"""Single-node render worker. Only the output directory is writable on the host."""
import asyncio
import os
import re
import stat
import zipfile
from pathlib import Path

from fastapi import HTTPException

TIMEOUT = int(os.getenv("JOB_TIMEOUT_SECONDS", "1800"))
MEMORY_MB = int(os.getenv("WORKER_MEMORY_MB", "4096"))
CPUS = float(os.getenv("WORKER_CPUS", "2"))
MAX_OUTPUT = int(os.getenv("MAX_OUTPUT_MB", "2048")) * 1024**2
if min(TIMEOUT, MEMORY_MB, CPUS, MAX_OUTPUT) <= 0:
    raise RuntimeError("Worker limits must be positive")


def extract_project(archive, directory, max_bytes, max_files, entry):
    scenes = {}
    names = set()
    with zipfile.ZipFile(archive) as project:
        if len(project.infolist()) > max_files:
            raise ValueError("Too many archive entries.")
        for item in project.infolist():
            name = item.filename.replace("\\", "/").rstrip("/")
            parts = name.split("/")
            if any(p in ("", ".", "..") or ":" in p or p.endswith((" ", "."))
                   or re.fullmatch(r"(con|prn|aux|nul|com\d|lpt\d)(\..*)?", p, re.I)
                   for p in parts):
                raise ValueError("Archive path traversal or invalid filename.")
            if name.casefold() in names or stat.S_ISLNK(item.external_attr >> 16):
                raise ValueError("Duplicate paths and symbolic links are unsupported.")
            names.add(name.casefold())
            if item.is_dir():
                continue
            if item.flag_bits & 1 or item.compress_type not in (zipfile.ZIP_STORED, zipfile.ZIP_DEFLATED):
                raise ValueError("Use an unencrypted ZIP with standard deflate compression.")
            if item.file_size > max_bytes:
                raise ValueError("Extracted project exceeds the size limit.")
            target = directory.joinpath(*parts)
            target.parent.mkdir(parents=True, exist_ok=True)
            with project.open(item) as src, target.open("xb") as dst:
                while chunk := src.read(1024**2):
                    max_bytes -= len(chunk)
                    if max_bytes < 0:
                        raise ValueError("Extracted project exceeds the size limit.")
                    dst.write(chunk)
            if target.suffix.lower() == ".blend" and "__MACOSX" not in parts and not target.name.startswith("._"):
                scenes[name] = target
    if not scenes:
        raise ValueError("No .blend file found in the ZIP.")
    if entry:
        if entry not in scenes:
            raise ValueError("The requested .blend path is missing from the ZIP.")
        return scenes[entry]
    if len(scenes) > 1:
        raise ValueError("Multiple scenes found. Enter the main .blend path inside the ZIP.")
    return next(iter(scenes.values()))


def sandbox(name, source, output):
    uid = os.getuid() if hasattr(os, "getuid") else 1000
    gid = os.getgid() if hasattr(os, "getgid") else 1000
    return [
        "docker", "run", "--rm", "--pull=never", "--name", name, "--network", "none",
        "--user", f"{uid or 65534}:{gid or 65534}", "--read-only",
        "--cap-drop=ALL", "--security-opt", "no-new-privileges",
        "--memory", f"{MEMORY_MB}m", "--memory-swap", f"{MEMORY_MB}m",
        "--ulimit", f"fsize={MAX_OUTPUT}:{MAX_OUTPUT}",
        "--cpus", str(CPUS), "--pids-limit", "256",
        "--tmpfs", "/tmp:rw,nosuid,nodev,size=512m,mode=1777",
        "-e", "HOME=/tmp", "-e", "PYTHONUNBUFFERED=1",
        "-v", f"{source}:/input:ro", "-v", f"{output}:/output:rw",
    ]


async def run_container(command, cancelled, report):
    """Drain both log streams and remove the container before handing off the slot."""
    name = command[command.index("--name") + 1]
    proc = await asyncio.create_subprocess_exec(
        *command, stdout=asyncio.subprocess.PIPE, stderr=asyncio.subprocess.STDOUT
    )

    scene_error = None

    async def collect():
        nonlocal scene_error
        async for line in proc.stdout:
            message = line.decode(errors="replace").strip()
            if "RV_NO_CAMERA" in message or "Cannot render, no camera" in message:
                scene_error = "No active camera. Choose Auto Camera or 360° Turntable, or upload a corrected scene."
            elif "RV_NO_GEOMETRY" in message:
                scene_error = "No visible geometry to frame. Set a camera in Blender and re-upload."
            if message.startswith(("RV_START ", "RV_WRITTEN ", "RV_EPOCH ")):
                await report(message[:512])
            elif not message.startswith("RV_STATUS ") and any(tag in message for tag in ("Rendered", "Fra:", "Saved:", "DEVICE_LOG", "Sample ")):
                await report(message[:512])
        return await proc.wait()

    logs = asyncio.create_task(collect())
    stop = asyncio.create_task(cancelled.wait())
    try:
        await asyncio.wait([logs, stop], return_when=asyncio.FIRST_COMPLETED)
        if cancelled.is_set():
            raise HTTPException(499, "Job cancelled.")
        if logs.result():
            if scene_error:
                raise HTTPException(422, scene_error)
            if "renderverse-train:1" in command:
                raise HTTPException(502, "Training failed. Check Docker, CUDA and the renderverse-train:1 image.")
            raise HTTPException(502, "Worker failed. Check Docker, the image, GPU support and scene compatibility.")
    finally:
        stop.cancel()
        if proc.returncode is None:
            cleanup = await asyncio.create_subprocess_exec(
                "docker", "rm", "-f", name, stdout=asyncio.subprocess.DEVNULL,
                stderr=asyncio.subprocess.DEVNULL,
            )
            try:
                await asyncio.wait_for(cleanup.wait(), 15)
            finally:
                for child in (cleanup, proc):
                    if child.returncode is None:
                        child.kill()
                        await child.wait()
        await asyncio.gather(stop, logs, return_exceptions=True)


def check_file(path: Path, signature, offset=0):
    if path.is_symlink() or not path.is_file():
        raise HTTPException(502, "Worker did not produce the expected output file.")
    with path.open("rb") as stream:
        stream.seek(offset)
        if stream.read(len(signature)) != signature:
            raise HTTPException(502, "Unexpected output format.")
    return path.stat().st_size


def package_frames(frames, target):
    with zipfile.ZipFile(target, "w") as archive:
        for frame in frames:
            archive.write(frame, frame.name)
