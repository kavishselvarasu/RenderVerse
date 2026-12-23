import asyncio
import json
import subprocess
from types import SimpleNamespace

import telemetry


def test_device_metrics(monkeypatch):
    monkeypatch.setattr(telemetry.shutil, "which", lambda _: "/bin/nvidia-smi")
    output = "0, 88, 2304, 4096, 69, 42.25\n1, [N/A], 0, 8192, NaN, [Not Supported]\nbad"
    monkeypatch.setattr(subprocess, "run", lambda *a, **kw: SimpleNamespace(stdout=output))
    first, second = telemetry.gpu_readings()
    assert first == dict(index=0, load=88, used=2304, total=4096, temp=69, power=42.25)
    assert second == dict(index=1, load=None, used=0, total=8192, temp=None, power=None)


def test_missing_or_stalled_driver(monkeypatch):
    monkeypatch.setattr(telemetry.shutil, "which", lambda _: None)
    assert telemetry.gpu_readings() == []

    def timeout(*args, **kwargs):
        raise subprocess.TimeoutExpired("nvidia-smi", 2)

    monkeypatch.setattr(telemetry.shutil, "which", lambda _: "/bin/nvidia-smi")
    monkeypatch.setattr(subprocess, "run", timeout)
    assert telemetry.gpu_readings() == []


def test_frame_progress(monkeypatch):
    clock = [10]
    monkeypatch.setattr(telemetry, "time", SimpleNamespace(monotonic=lambda: clock[0]))
    events = []

    async def report(message):
        events.append(json.loads(message.removeprefix("RV_STATUS ")))

    async def exercise():
        monitor = telemetry.RenderMonitor(11, 13, report)
        await monitor.log("RV_START 11")
        assert events[-1]["frame"] == 11 and events[-1]["eta"] is None
        assert "elapsed" not in events[-1]
        clock[0] += 4
        await monitor.log("RV_WRITTEN 11")
        await monitor.log("RV_WRITTEN 11")
        await monitor.log("RV_WRITTEN 13")
        assert len(events) == 2 and events[-1]["done"] == 1 and events[-1]["eta"] == 8
        assert (events[-1]["written"], events[-1]["elapsed"], events[-1]["seconds"]) == (11, 4, 4)
        await monitor.log("RV_START 12")
        clock[0] += 2
        await monitor.update()
        assert events[-1]["eta"] == 6
        await monitor.log("RV_WRITTEN 12")
        assert events[-1]["eta"] == 3
        await monitor.log("RV_START 13")
        await monitor.log("RV_WRITTEN 13")
        assert events[-1]["done"] == 3 and events[-1]["eta"] is None

    asyncio.run(exercise())


def test_safety_readings(monkeypatch):
    monkeypatch.setattr(telemetry, "MAX_TEMP", 80)
    monkeypatch.setattr(telemetry, "MIN_FREE", 512)
    assert telemetry.safety_issue([])
    assert telemetry.safety_issue([{"temp": None}])
    gpu = {"temp": 79, "total": 4096, "used": 3584}
    assert telemetry.safety_issue([gpu], preflight=True) is None
    assert telemetry.safety_issue([gpu, {"temp": 81}])
    assert telemetry.safety_issue([{**gpu, "used": 4096}]) is None
