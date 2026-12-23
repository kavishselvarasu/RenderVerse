"""Build the web client and start a single loopback RenderVerse worker."""
import os
from pathlib import Path
import shutil
import subprocess
import sys

ROOT = Path(__file__).resolve().parent


def main():
    docker = shutil.which("docker")
    npm = shutil.which("npm")
    if not docker or not npm:
        sys.exit("Install Docker and Node.js before launching the worker.")
    if subprocess.run([docker, "info", "--format", "{{.ServerVersion}}"]).returncode:
        sys.exit("Start Docker Desktop in Linux container mode and try again.")
    for image in ("renderverse-node:5.2", "linuxserver/ffmpeg"):
        if subprocess.run([docker, "image", "inspect", "--format", "{{.Id}}", image]).returncode:
            sys.exit(f"Missing {image}. Follow the image setup in README.md.")
    frontend = ROOT / "frontend"
    if not (frontend / "node_modules").is_dir():
        subprocess.run([npm, "ci"], cwd=frontend, check=True)
    subprocess.run([npm, "run", "build"], cwd=frontend, check=True,
                   env={**os.environ, "VITE_BACKEND_HOST": "127.0.0.1", "VITE_BACKEND_PORT": "8000"})
    os.chdir(ROOT / "backend")
    os.environ["SERVE_FRONTEND"] = "1"
    os.environ["ALLOWED_ORIGINS"] = "http://127.0.0.1:8000"
    os.execv(sys.executable, [sys.executable, "-m", "uvicorn", "main:app",
                              "--host", "127.0.0.1", "--port", "8000", "--workers", "1"])


if __name__ == "__main__":
    main()
