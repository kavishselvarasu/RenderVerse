"""Submit one trusted local scene and verify PNG, ZIP and MP4 downloads."""
import argparse
import os
from pathlib import Path
import secrets
import subprocess
from time import monotonic
import zipfile

import httpx


def check(client, args, start, end, fmt):
    destination = args.output / f"{args.project.stem}-{start}-{end}.{fmt.lower()}"
    fields = {
        "client_id": secrets.token_hex(16), "scene_path": args.scene,
        "camera_mode": args.camera, "engine": args.engine, "samples": 8, "start_frame": start, "end_frame": end,
        "output_format": "MP4" if fmt == "MP4" else "ZIP",
    }
    before = monotonic()
    with args.project.open("rb") as file, client.stream(
        "POST", "/render", data=fields, files={"file": (args.project.name, file)},
        headers={"X-Cancel-Token": secrets.token_hex(32)},
    ) as response:
        if response.is_error:
            raise RuntimeError(f"{fmt} HTTP {response.status_code}: {response.read()[:300]!r}")
        with destination.open("xb") as output:
            for chunk in response.iter_bytes():
                output.write(chunk)
    elapsed = monotonic() - before
    if fmt == "ZIP":
        expected = {f"frame_{i:04d}.png" for i in range(start, end + 1)}
        with zipfile.ZipFile(destination) as frames:
            if set(frames.namelist()) != expected or frames.testzip():
                raise ValueError("Missing or corrupt sequence frames")
    else:
        with destination.open("rb") as result:
            header = result.read(24)
        if fmt == "PNG":
            if not header.startswith(b"\x89PNG\r\n\x1a\n"):
                raise ValueError("Invalid PNG signature")
            print("Dimensions", int.from_bytes(header[16:20], "big"), int.from_bytes(header[20:24], "big"))
        elif header[4:8] != b"ftyp":
            raise ValueError("Invalid MP4 header")
        elif args.ffprobe:
            count = subprocess.check_output([
                "ffprobe", "-v", "error", "-select_streams", "v:0", "-count_frames",
                "-show_entries", "stream=nb_read_frames", "-of", "csv=p=0", str(destination)
            ], text=True)
            if int(count.strip()) != end - start + 1:
                raise ValueError("Unexpected video frame count")
    print(f"{fields['client_id']} {destination} {destination.stat().st_size} bytes in {elapsed:.2f}s")


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("project", type=Path)
    parser.add_argument("--output", type=Path, required=True, help="New output directory")
    parser.add_argument("--scene", default="", help="Exact relative .blend path for ZIP projects")
    parser.add_argument("--engine", choices=["CYCLES", "BLENDER_EEVEE"], default="CYCLES")
    parser.add_argument("--camera", choices=["scene", "auto"], default="scene")
    parser.add_argument("--port", type=int, default=8000)
    parser.add_argument("--ffprobe", action="store_true", help="Count decoded MP4 frames with ffprobe")
    args = parser.parse_args()
    args.output.mkdir(parents=True, exist_ok=False)
    headers = {}
    if key := os.getenv("RENDERVERSE_API_KEY"):
        headers["X-API-Key"] = key
    with httpx.Client(base_url=f"http://127.0.0.1:{args.port}", headers=headers, timeout=3700) as client:
        check(client, args, 1, 1, "PNG")
        check(client, args, 11, 12, "ZIP")
        check(client, args, 11, 12, "MP4")
