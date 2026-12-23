"""Run manually against a dedicated local RenderVerse server with an idle worker."""
import argparse
import asyncio
import os
import secrets
from pathlib import Path
from time import monotonic

import httpx
from websockets import connect


async def check(port, require_cuda):
    host = f"127.0.0.1:{port}"
    scene = Path(__file__).resolve().parents[2] / "test_scene.blend"
    headers = {}
    if key := os.getenv("RENDERVERSE_API_KEY"):
        headers["X-API-Key"] = key
    async with httpx.AsyncClient(base_url=f"http://{host}", headers=headers, timeout=300) as api:
        first, second = secrets.token_hex(8), secrets.token_hex(8)
        tokens = {job: {"X-Cancel-Token": secrets.token_hex(32)} for job in (first, second)}
        tasks = {}

        async def render(job, frames):
            with scene.open("rb") as stream:
                return await api.post(
                    "/render", headers=tokens[job], files={"file": (scene.name, stream)},
                    data={"client_id": job, "samples": 8, "end_frame": frames},
                )

        async def progress(ws, job, marker):
            while True:
                receive = asyncio.create_task(ws.recv())
                try:
                    await asyncio.wait([receive, tasks[job]], return_when=asyncio.FIRST_COMPLETED)
                    if not receive.done():
                        response = tasks[job].result()
                        raise RuntimeError(f"{job} returned HTTP {response.status_code} before {marker}")
                    line = receive.result()
                finally:
                    receive.cancel()
                print(job, line, flush=True)
                if marker in line:
                    return


        async with connect(f"ws://{host}/ws/{first}") as a, connect(f"ws://{host}/ws/{second}") as b:
            await a.send(tokens[first]["X-Cancel-Token"])
            await b.send(tokens[second]["X-Cancel-Token"])
            try:
                tasks[first] = asyncio.create_task(render(first, 10))
                marker = "(Type: CUDA)" if require_cuda else "DEVICE_LOG:"
                await asyncio.wait_for(progress(a, first, marker), 120)
                tasks[second] = asyncio.create_task(render(second, 1))
                await asyncio.wait_for(progress(b, second, "Queued:"), 30)
                if tasks[first].done():
                    raise RuntimeError("First job finished before cancellation")
                start = monotonic()
                cancel = await api.post(f"/cancel/{first}", headers=tokens[first])
                cancel.raise_for_status()
                await asyncio.wait_for(progress(b, second, "GPU Acquired"), 30)
                handoff_seconds = monotonic() - start
                if (await tasks[first]).status_code != 499:
                    raise RuntimeError("Expected HTTP 499 from the cancelled render")
                print(f"Cancellation request to observed handoff: {handoff_seconds:.3f}s")
                await asyncio.wait_for(progress(b, second, marker), 120)
                result = await tasks[second]
                result.raise_for_status()
                if not result.content.startswith(b"\x89PNG\r\n\x1a\n") or result.content[-8:] != bytes.fromhex("49454e44ae426082"):
                    raise RuntimeError("Expected a complete PNG download")
                print(f"Received {len(result.content)} PNG bytes for {second}")
            finally:
                for job, task in tasks.items():
                    if not task.done():
                        await api.post(f"/cancel/{job}", headers=tokens[job])
                await asyncio.gather(*tasks.values(), return_exceptions=True)


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--port", type=int, default=8000)
    parser.add_argument("--allow-cpu", action="store_true", help="Accept CPU device logs for development checks")
    args = parser.parse_args()
    asyncio.run(check(args.port, require_cuda=not args.allow_cpu))
