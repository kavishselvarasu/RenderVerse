"""Per-render progress and optional host NVIDIA readings."""
import asyncio
import json
import math
import re
import shutil
import subprocess
import time
from collections import deque

# Runs inside the Blender process. Flush even when Docker pipes stdout.
FRAME_HOOKS = """
def rv_start(scene, *args):
    print("RV_START", scene.frame_current, flush=True)

def rv_written(scene, *args):
    print("RV_WRITTEN", scene.frame_current, flush=True)

bpy.app.handlers.render_pre.append(rv_start)
bpy.app.handlers.render_write.append(rv_written)
"""


def gpu_readings():
    executable = shutil.which("nvidia-smi")
    if not executable:
        return []
    try:
        output = subprocess.run([
            executable, "--query-gpu=index,utilization.gpu,memory.used,memory.total,temperature.gpu,power.draw",
            "--format=csv,noheader,nounits",
        ], capture_output=True, text=True, timeout=2, check=True).stdout
    except (OSError, subprocess.SubprocessError, UnicodeError):
        return []

    def number(field):
        try:
            value = float(field)
            return value if math.isfinite(value) and value >= 0 else None
        except ValueError:
            return None

    readings = []
    for row in output.splitlines():
        fields = row.split(",")
        if len(fields) == 6 and fields[0].strip().isdigit():
            readings.append(dict(zip(("index", "load", "used", "total", "temp", "power"),
                                     map(number, fields))))
    return readings


class RenderMonitor:
    def __init__(self, first, last, report):
        self.first = first
        self.total = last - first + 1
        self.report = report
        self.done = 0
        self.started = None
        self.durations = deque(maxlen=5)
        self.gpus = None
        self.sample = None

    async def finish(self, stage):
        await self.report("RV_STATUS " + json.dumps({
            "done": self.total, "total": self.total, "stage": stage,
        }))
        await self.report(stage)

    async def update(self):
        eta = None
        if self.durations and self.done < self.total:
            mean = sum(self.durations) / len(self.durations)
            elapsed = time.monotonic() - self.started if self.started is not None else 0
            eta = math.ceil(mean * (self.total - self.done - 1) + max(0, mean - elapsed))
        await self.report("RV_STATUS " + json.dumps({
            "done": self.done, "total": self.total, "eta": eta, "gpus": self.gpus, "sample": self.sample,
            "frame": self.first + self.done if self.started is not None else None,
        }))

    async def log(self, line):
        event = re.fullmatch(r"RV_(START|WRITTEN) (\d+)", line)
        if not event:
            sample = re.search(r"\bSample\s+(\d+\s*/\s*\d+)", line, re.I)
            if sample and self.started is not None:
                self.sample = sample[1]
                await self.update()
            await self.report(line)
            return
        if self.done >= self.total or int(event[2]) != self.first + self.done:
            return
        self.sample = None
        if event[1] == "START":
            self.started = time.monotonic()
        else:
            if self.started is not None:
                self.durations.append(time.monotonic() - self.started)
            self.started = None
            self.done += 1
        await self.update()

    async def poll(self):
        while True:
            self.gpus = await asyncio.to_thread(gpu_readings)
            await self.update()
            await asyncio.sleep(2)
