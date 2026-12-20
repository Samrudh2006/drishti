"""Read-only first-run inventory and conservative local model budgets."""

from __future__ import annotations

import ctypes
import json
import shutil
import subprocess
import sys
import urllib.request
from dataclasses import dataclass
from typing import Any

from .model_defaults import DEFAULT_MODEL, VISION_MODEL

GIB = 1 << 30
OLLAMA = "http://127.0.0.1:11434"
SMALL = "qwen2.5:0.5b"
PLANNER = "qwen2.5:1.5b"
# The model a vision turn is routed to. It is named here, from `model_defaults`, and it
# is NOT `DEFAULT_MODEL`: the default is the small text model a fresh install plans with,
# and a vision turn sent to a model that cannot see is a fault whichever way the default
# goes. It was `DEFAULT_MODEL` until 20 December 2026, which meant every vision turn in
# the shipped loop was handed to a text-only model.
VISION = VISION_MODEL


def memory() -> tuple[int, int]:
    if sys.platform == "win32":

        class Memory(ctypes.Structure):
            _fields_ = [("length", ctypes.c_uint32), ("load", ctypes.c_uint32)] + [
                (name, ctypes.c_uint64)
                for name in ("total", "available", "page", "page_free", "virt", "virt_free", "ext")
            ]

        status = Memory()
        status.length = ctypes.sizeof(status)
        if ctypes.windll.kernel32.GlobalMemoryStatusEx(ctypes.byref(status)):
            return int(status.total), int(status.available)
    if sys.platform.startswith("linux"):
        try:
            with open("/proc/meminfo", encoding="utf-8") as stream:
                fields = {
                    line.split(":", 1)[0]: int(line.split()[1]) * 1024 for line in stream if len(line.split()) >= 3
                }
            total, free = fields["MemTotal"], fields["MemAvailable"]
            for limit_path, used_path in (
                ("/sys/fs/cgroup/memory.max", "/sys/fs/cgroup/memory.current"),
                ("/sys/fs/cgroup/memory/memory.limit_in_bytes", "/sys/fs/cgroup/memory/memory.usage_in_bytes"),
            ):
                try:
                    with open(limit_path, encoding="utf-8") as stream:
                        cap = int(stream.read().strip())
                    with open(used_path, encoding="utf-8") as stream:
                        used = int(stream.read().strip())
                    if cap < total:
                        total, free = cap, min(free, max(0, cap - used))
                except (OSError, ValueError):
                    pass
            return total, free
        except (OSError, ValueError, KeyError):
            pass
    if sys.platform == "darwin":
        try:
            total = int(subprocess.check_output(["/usr/sbin/sysctl", "-n", "hw.memsize"], timeout=2))
            return total, 0  # unified/free GPU memory not proven by total RAM
        except (OSError, ValueError, subprocess.SubprocessError):
            pass
    return 0, 0


def accelerator() -> tuple[str, int | None]:
    # Largest single device's currently free VRAM, never sum multiple devices.
    if binary := shutil.which("nvidia-smi"):
        try:
            data = subprocess.check_output(
                [binary, "--query-gpu=name,memory.free", "--format=csv,noheader,nounits"],
                timeout=2,
                text=True,
                stderr=subprocess.DEVNULL,
            )
            devices = [
                (name.strip(), int(free.strip()) << 20)
                for line in data.splitlines()
                for name, free in [line.rsplit(",", 1)]
            ]
            if devices:
                return max(devices, key=lambda x: x[1])
        except (OSError, ValueError, subprocess.SubprocessError):
            pass
    if sys.platform == "win32":
        # Do not treat Win32_VideoController.AdapterRAM as usable VRAM (32-bit,
        # unreliable at >4 GB, and can describe shared memory).
        try:
            names = subprocess.check_output(
                [
                    "powershell.exe",
                    "-NoProfile",
                    "-NonInteractive",
                    "-Command",
                    "Get-CimInstance Win32_VideoController | ForEach-Object {$_.Name}",
                ],
                timeout=2,
                text=True,
                errors="replace",
                stderr=subprocess.DEVNULL,
            )
            return " / ".join(n.strip() for n in names.splitlines() if n.strip()) or "none detected", None
        except (OSError, subprocess.SubprocessError):
            pass
    return "none confirmed", None


@dataclass(frozen=True)
class Budget:
    total: int
    available: int
    gpu: str
    vram: int | None
    ollama: str
    pulled: frozenset[str]

    @property
    def tier(self) -> str:
        if self.vram is not None and self.vram >= 5 * GIB and self.available >= 3 * GIB:
            return "gpu-budget"
        if self.available >= 5 * GIB:
            return "cpu-small"
        return "cpu-lean"

    @property
    def local(self) -> dict[str, str]:
        if self.ollama != "ready":
            return {}
        if self.tier == "cpu-lean" and self.available < 2 * GIB:
            return {}
        picks = {"router": SMALL, "planner": SMALL if self.tier == "cpu-lean" else PLANNER}
        if self.tier != "cpu-lean":
            picks["vision"] = VISION
        return {role: model for role, model in picks.items() if model in self.pulled}

    def line(self, cloud: str) -> str:
        measured = (
            f"RAM {self.total / GIB:.1f} GiB total / {self.available / GIB:.1f} GiB available"
            if self.total
            else "RAM unverified"
        )
        gpu = self.gpu.replace("\r", " ").replace("\n", " ")[:95]
        vram = f"{self.vram / GIB:.1f} GiB free VRAM" if self.vram is not None else "usable VRAM unverified"
        models = ", ".join(f"{role}={self.local.get(role, 'none')}" for role in ("router", "vision", "planner"))
        return f"Brains: {measured}; GPU {gpu}, {vram}; {self.tier}; Ollama {self.ollama} ({len(self.pulled)} pulled); offline candidates (not enabled): {models}; {cloud}."


def probe() -> Budget:
    total, available = memory()
    gpu, vram = accelerator()
    status = "not found" if not shutil.which("ollama") else "installed, not reachable"
    pulled: frozenset[str] = frozenset()
    try:
        opener = urllib.request.build_opener(urllib.request.ProxyHandler({}))
        with opener.open(f"{OLLAMA}/api/tags", timeout=0.8) as reply:
            tags: Any = json.load(reply)
        models = tags.get("models")
        if isinstance(models, list):
            pulled = frozenset(
                row["name"] for row in models if isinstance(row, dict) and isinstance(row.get("name"), str)
            )
            status = "ready"
    except (OSError, ValueError, AttributeError):
        pass
    return Budget(total, available, gpu, vram, status, pulled)
