"""Build the web client and start a single loopback RenderVerse worker."""
import os
from pathlib import Path
import shutil
import socket
import subprocess
import sys

ROOT = Path(__file__).resolve().parent


def check_port(port=8000):
    with socket.socket() as probe:
        if os.name == "nt":
            probe.setsockopt(socket.SOL_SOCKET, socket.SO_EXCLUSIVEADDRUSE, 1)
        else:
            probe.setsockopt(socket.SOL_SOCKET, socket.SO_REUSEADDR, 1)
        try:
            probe.bind(("127.0.0.1", port))
        except OSError as exc:
            sys.exit(
                f"Cannot use 127.0.0.1:{port} ({exc}).\n"
                "If RenderVerse is running, use its existing tab or stop it with Ctrl+C "
                "in the original terminal after jobs finish. Then run python launch.py again.\n"
                f"Check the listener in PowerShell: Get-NetTCPConnection -LocalPort {port} "
                "-State Listen | Select-Object LocalAddress,OwningProcess"
            )


def main():
    check_port()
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
    # Keep PowerShell attached to this process on Windows so Ctrl+C stops it.
    import uvicorn
    sys.path.insert(0, str(ROOT / "backend"))
    uvicorn.run("main:app", host="127.0.0.1", port=8000, workers=1)


if __name__ == "__main__":
    main()
