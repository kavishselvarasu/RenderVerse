import asyncio
import io
import zipfile

import pytest
from fastapi.testclient import TestClient

import main
import worker


@pytest.fixture
def client(monkeypatch, tmp_path):
    monkeypatch.chdir(tmp_path)
    monkeypatch.setattr(main, "ip_rate_limits", {})
    monkeypatch.setattr(main, "jobs", {})
    monkeypatch.setattr(main, "gpu_lock", asyncio.Lock())
    with TestClient(main.app) as test:
        yield test


def archive(names):
    data = io.BytesIO()
    with zipfile.ZipFile(data, "w") as project:
        for name in names:
            project.writestr(name, b"BLENDER")
    return data.getvalue()


def submit(client, data=None, file=None, headers=None):
    return client.post("/render", data={"client_id": "testjob1", **(data or {})},
                       files={"file": file or ("scene.blend", b"BLENDER")}, headers=headers)


def test_token_and_duplicate(client):
    job = main.Job("a" * 32)
    main.jobs["testjob1"] = job
    assert submit(client).status_code == 409
    assert client.post("/cancel/testjob1").status_code == 403
    assert not job.cancelled.is_set()
    assert client.post("/cancel/testjob1", headers={"X-Cancel-Token": job.token}).status_code == 200
    assert job.cancelled.is_set()


def test_private_worker(client, monkeypatch):
    monkeypatch.setattr(main, "API_ACCESS_TOKEN", "private")
    assert submit(client).status_code == 401
    assert client.post("/cancel/unknown").status_code == 401
    assert submit(client, headers={"Origin": "https://example.org", "X-API-Key": "private"}).status_code == 403


def test_limits(client, monkeypatch):
    monkeypatch.setattr(main, "MAX_UPLOAD_BYTES", 5)
    assert submit(client).status_code == 413
    assert submit(client, {"end_frame": 1001}).status_code == 400


def test_scene_choice(client, monkeypatch):
    bundle = ("set.zip", archive(["folder/hero.BLEND", "linked.blend"]))
    assert submit(client, file=bundle).status_code == 400
    assert submit(client, {"scene_path": "unknown.blend"}, bundle).status_code == 400

    async def render(command, cancelled, report):
        assert "/input/project/folder/hero.BLEND" in command
        assert "-Y" in command and "--read-only" in command
        assert command[command.index("--network") + 1] == "none"
        assert command[command.index("--user") + 1].split(":")[0] != "0"
        assert "--pids-limit" in command and "--memory" in command and "--cpus" in command
        assert command[command.index("-v") + 1].endswith(":/input:ro")
        out = command[command.index("-v") + 3].removesuffix(":/output:rw")
        (main.Path(out) / "frame_0001.png").write_bytes(b"\x89PNG\r\n\x1a\nfixture")

    monkeypatch.setattr(worker, "run_container", render)
    assert submit(client, {"scene_path": "folder/hero.BLEND"}, bundle).status_code == 200
    assert not list(main.Path("jobs").iterdir())


def test_timeout_releases_slot(client, monkeypatch):
    async def slow(*args):
        await asyncio.sleep(5)

    monkeypatch.setattr(worker, "TIMEOUT", 0.05)
    monkeypatch.setattr(worker, "run_container", slow)
    assert submit(client).status_code == 504
    assert not main.gpu_lock.locked()
    assert not main.jobs


def test_missing_frames(client, monkeypatch):
    async def no_frames(*args):
        pass

    monkeypatch.setattr(worker, "run_container", no_frames)
    assert submit(client, {"end_frame": 2}).status_code == 502


def test_saved_results_are_private_and_expire(client, monkeypatch):
    import artifacts

    keys = ["a" * 32, "b" * 32]
    monkeypatch.setattr(artifacts, "KEYS", keys)
    alice, bob = [{"X-API-Key": key} for key in keys]

    async def render(command, cancelled, report):
        out = command[command.index("-v") + 3].removesuffix(":/output:rw")
        (main.Path(out) / "frame_0001.png").write_bytes(b"\x89PNG\r\n\x1a\nfixture")

    monkeypatch.setattr(worker, "run_container", render)
    response = submit(client, headers=alice)
    assert response.headers["X-Artifact-Saved"] == "true"
    assert client.get("/results").status_code == 401
    assert client.get("/results", headers=bob).json() == []
    item, = client.get("/results", headers=alice).json()
    url = "/results/" + item["id"]
    assert client.get(url, headers=bob).status_code == 404
    assert client.get(url, headers=alice).content == response.content
    monkeypatch.setattr(artifacts, "time", lambda: item["expires"] + 1)
    assert client.get(url, headers=alice).status_code == 404
    artifacts.purge()
    assert not (artifacts.ROOT / item["id"]).exists()


def test_cancel_queued_job_preserves_active_lock(monkeypatch):
    async def run():
        lock = asyncio.Lock()
        monkeypatch.setattr(main, "gpu_lock", lock)
        await lock.acquire()
        job = main.Job("a" * 32)
        queued = asyncio.create_task(main.wait_for_slot(job))
        await asyncio.sleep(0)
        job.cancelled.set()
        with pytest.raises(main.HTTPException) as exc:
            await asyncio.wait_for(queued, 1)
        assert exc.value.status_code == 499
        assert lock.locked()
        lock.release()
        await asyncio.wait_for(lock.acquire(), 1)
        lock.release()

    asyncio.run(run())


def test_scene_check_skips_gpu_and_cleans_up(client, monkeypatch):
    import json
    from pathlib import Path

    async def inspect(command, cancelled, report):
        assert "-Y" in command and "--gpus" not in command and "-a" not in command
        assert command[-1] == "/input/scene_tools.py"
        source = Path(command[command.index("-v") + 1].removesuffix(":/input:ro"))
        assert (source / "scene_tools.py").is_file()
        assert json.loads((source / "settings.json").read_text())["inspect"]
        out = Path(command[command.index("-v") + 3].removesuffix(":/output:rw"))
        (out / "scene.json").write_text('{"camera":"","first":1,"last":16}')

    monkeypatch.setattr(worker, "run_container", inspect)
    response = submit(client, {"inspect_only": "true"})
    assert response.status_code == 200
    assert response.json()["camera"] == ""
    assert not list(Path("jobs").iterdir())
    assert not main.gpu_lock.locked()


def test_camera_inputs(client):
    assert submit(client, {"camera_mode": "invalid"}).status_code == 400
    assert submit(client, {"camera_mode": "turntable", "end_frame": 1}).status_code == 400


@pytest.mark.parametrize("settings,rate,samples", [({}, "24", 64), ({"fps": 8, "samples": 12}, "8", 12)])
def test_video_settings(client, monkeypatch, settings, rate, samples):
    async def render(command, cancelled, report):
        index = command.index("-v")
        src = main.Path(command[index + 1].removesuffix(":/input:ro"))
        out = main.Path(command[index + 3].removesuffix(":/output:rw"))
        if "-framerate" in command:
            assert command[command.index("-framerate") + 1] == rate
            assert command[command.index("-frames:v") + 1] == "2"
            (out / "result.mp4").write_bytes(b"0000ftypfixture")
        else:
            assert f"cycles.samples = {samples}\n" in (src / "enable_gpu.py").read_text()
            for frame in (1, 2):
                (out / f"frame_{frame:04d}.png").write_bytes(b"\x89PNG\r\n\x1a\nfixture")

    monkeypatch.setattr(worker, "run_container", render)
    response = submit(client, {"output_format": "MP4", "end_frame": 2, **settings})
    assert response.content == b"0000ftypfixture"


def test_invalid_fps(client):
    for fps in (0, 61, "invalid"):
        assert submit(client, {"fps": fps}).status_code == 422


def test_gpu_preflight(client, monkeypatch):
    monkeypatch.setattr(main.telemetry, "MIN_FREE", 1024)
    monkeypatch.setattr(main.telemetry, "gpu_readings", lambda: [{"total": 4096, "used": 3500}])
    response = submit(client)
    assert response.status_code == 503 and "free VRAM" in response.text
    assert not main.gpu_lock.locked() and not main.jobs


def test_thermal_stop_releases_slot(client, monkeypatch):
    monkeypatch.setattr(main.telemetry, "MAX_TEMP", 80)
    readings = iter([[{"temp": 62}], [{"temp": 80}]])
    monkeypatch.setattr(main.telemetry, "gpu_readings", lambda: next(readings))

    async def render(command, cancelled, report):
        await asyncio.wait_for(cancelled.wait(), 5)
        raise main.HTTPException(499, "Job cancelled.")

    monkeypatch.setattr(worker, "run_container", render)
    response = submit(client)
    assert response.status_code == 503 and "Let it cool" in response.text
    assert not main.gpu_lock.locked() and not main.jobs


def test_access_before_upload(client, monkeypatch):
    monkeypatch.setattr(main.artifacts, "KEYS", [])
    monkeypatch.setattr(main, "API_ACCESS_TOKEN", "")
    assert client.get("/worker/access").json() == {"saved_history": False}
    shared = {"X-API-Key": "shared"}
    monkeypatch.setattr(main, "API_ACCESS_TOKEN", "shared")
    assert client.get("/worker/access").status_code == 401
    assert client.get("/worker/access", headers=shared).json() == {"saved_history": False}
    monkeypatch.setattr(main.artifacts, "KEYS", ["x" * 32])
    for headers in ({}, shared, {"X-API-Key": "incorrect"}):
        assert client.get("/worker/access", headers=headers).status_code == 401
    response = client.get("/worker/access", headers={"X-API-Key": "x" * 32})
    assert response.json() == {"saved_history": True}
    assert "no-store" in response.headers["cache-control"]
    assert submit(client).status_code == 401


def test_preview_and_limits(client, monkeypatch):
    import json

    async def render(command, cancelled, report):
        mount = command.index("-v")
        src = main.Path(command[mount + 1].removesuffix(":/input:ro"))
        out = main.Path(command[mount + 3].removesuffix(":/output:rw"))
        assert command[command.index("--ulimit") + 1] == f"fsize={worker.MAX_OUTPUT}:{worker.MAX_OUTPUT}"
        script = (src / "enable_gpu.py").read_text()
        assert "cycles.samples = 8\n" in script
        assert "render.resolution_percentage // 2" in script
        (out / "frame_0001.png").write_bytes(b"\x89PNG\r\n\x1a\nfixture")

    monkeypatch.setattr(worker, "run_container", render)
    assert submit(client, {"start_frame": 1048575, "end_frame": 1048575}).status_code == 400
    response = submit(client, {"samples": 64, "preview": True})
    assert response.status_code == 200
    timings = json.loads(response.headers["X-Render-Times"])
    assert set(timings) == {"queue", "blender", "output"}
    assert min(timings.values()) >= 0


TRAIN = "/train?client_id=train01&epochs=5"
TOKEN_HEADERS = {"X-Cancel-Token": "a" * 32}


def test_training_only_accepts_fixed_workload(client, monkeypatch):
    assert client.post(TRAIN).status_code == 400
    assert client.post(TRAIN, headers=TOKEN_HEADERS, content=b"file").status_code == 400
    assert client.post(TRAIN + "&script=custom", headers=TOKEN_HEADERS).status_code == 400
    assert client.post(TRAIN + "0", headers=TOKEN_HEADERS).status_code == 400
    monkeypatch.setattr(main, "API_ACCESS_TOKEN", "private")
    assert client.post(TRAIN, headers=TOKEN_HEADERS).status_code == 401
    assert not main.jobs


def test_training_sandbox_and_download(client, monkeypatch):
    async def train(command, cancelled, report):
        assert main.gpu_lock.locked()
        assert command[-5:] == ["--gpus", "all", "renderverse-train:1", "--epochs", "5"]
        assert command[command.index("--network") + 1] == "none"
        assert "--read-only" in command and "--cap-drop=ALL" in command
        out = command[command.index("-v") + 3].removesuffix(":/output:rw")
        await report('RV_EPOCH {"epoch": 1}')
        (main.Path(out) / "training.zip").write_bytes(archive(["metrics.json", "model.safetensors"]))

    monkeypatch.setattr(worker, "run_container", train)
    with client.websocket_connect("/ws/train01") as ws:
        ws.send_text("a" * 32)
        response = client.post(TRAIN, headers=TOKEN_HEADERS)
        assert response.status_code == 200
        assert zipfile.is_zipfile(io.BytesIO(response.content))
        assert any(ws.receive_text().startswith("RV_EPOCH ") for _ in range(4))
    assert not main.jobs and not main.gpu_lock.locked()
    assert not list(main.Path("jobs").iterdir())


def test_training_cancel(client, monkeypatch):
    async def training(command, cancelled, report):
        await main.cancel_render("train01", "a" * 32, None)
        assert cancelled.is_set()
        raise main.HTTPException(499, "Job cancelled.")

    monkeypatch.setattr(worker, "run_container", training)
    assert client.post(TRAIN, headers=TOKEN_HEADERS).status_code == 499
    assert not main.jobs and not main.gpu_lock.locked()


def test_training_cancelled_while_render_owns_slot(client):
    async def queued():
        await main.gpu_lock.acquire()
        try:
            task = asyncio.create_task(main.train(
                SimpleNamespace(query_params={"epochs": "5", "client_id": "train01"}),
                main.BackgroundTasks(), "train01", 5, "a" * 32, None))
            await asyncio.sleep(0)
            with pytest.raises(main.HTTPException) as forbidden:
                await main.cancel_render("train01", "b" * 32, None)
            assert forbidden.value.status_code == 403
            await main.cancel_render("train01", "a" * 32, None)
            with pytest.raises(main.HTTPException) as stopped:
                await task
            assert stopped.value.status_code == 499
            assert main.gpu_lock.locked() and not main.jobs
        finally:
            main.gpu_lock.release()

    from types import SimpleNamespace
    asyncio.run(queued())
