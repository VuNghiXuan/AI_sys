# ============================================================================
# File Path: core_policy/hardware.py
# Module: Automatic Hardware Detector And Safe Local Threshold Calculator
# Linked Files: core_policy/loader.py,
#               core_policy/gateway.py
# Purpose: Detect CPU cores, total/available RAM, GPU/VRAM info (if present),
#          and compute safe parameters for local models.
# ============================================================================

from __future__ import annotations

import logging
import os
import platform
import subprocess
from dataclasses import dataclass, field
from typing import Any

import psutil

from .loader import HardwareConfig

logger = logging.getLogger(__name__)


@dataclass
class GpuInfo:
    """Basic GPU info when a supported driver is available."""

    ten: str
    total_vram_mb: int | None = None
    free_vram_mb: int | None = None


@dataclass
class HardwareProfile:
    """Hardware state snapshot at the current moment."""

    os_name: str
    logical_cpus: int
    physical_cpus: int
    total_ram_mb: int
    available_ram_mb: int
    ram_usage_percent: float
    suggested_num_thread: int
    suggested_num_ctx: int
    gpus: list[GpuInfo] = field(default_factory=list)

    def has_enough_ram(self, min_required_mb: int) -> bool:
        """Check if available RAM meets the minimum for local models."""
        return self.available_ram_mb >= min_required_mb

    def to_dict(self) -> dict[str, Any]:
        """Chuyen ho so thanh dict phuc vu log hoac tra API."""
        return {
            "os_name": self.os_name,
            "logical_cpus": self.logical_cpus,
            "physical_cpus": self.physical_cpus,
            "total_ram_mb": self.total_ram_mb,
            "available_ram_mb": self.available_ram_mb,
            "ram_usage_percent": self.ram_usage_percent,
            "suggested_num_thread": self.suggested_num_thread,
            "suggested_num_ctx": self.suggested_num_ctx,
            "gpu_count": len(self.gpus),
            "gpus": [g.__dict__ for g in self.gpus],
        }


def _probe_nvidia_gpu() -> list[GpuInfo]:
    """Read VRAM info via nvidia-smi if an NVIDIA GPU is present."""
    try:
        kq = subprocess.run(
            [
                "nvidia-smi",
                "--query-gpu=name,memory.total,memory.free",
                "--format=csv,noheader,nounits",
            ],
            capture_output=True,
            text=True,
            timeout=2.0,
            check=False,
        )
    except OSError:
        return []

    if kq.returncode != 0 or not kq.stdout.strip():
        return []

    ds: list[GpuInfo] = []
    for dong in kq.stdout.strip().splitlines():
        phan = [p.strip() for p in dong.split(",")]
        if len(phan) < 3:
            continue
        try:
            total_mb = int(float(phan[1]))
            free_mb = int(float(phan[2]))
        except ValueError:
            total_mb, free_mb = None, None
        ds.append(GpuInfo(ten=phan[0], total_vram_mb=total_mb, free_vram_mb=free_mb))
    return ds


def _compute_safe_num_ctx(available_ram_mb: int, cap_max: int) -> int:
    """Compute safe context window from available RAM."""
    if available_ram_mb >= 16384:
        suggested = 8192
    elif available_ram_mb >= 8192:
        suggested = 4096
    elif available_ram_mb >= 4096:
        suggested = 2048
    else:
        suggested = 1024
    return max(1024, min(suggested, cap_max))


def detect_hardware(config: HardwareConfig | None = None) -> HardwareProfile:
    """Detect current CPU, RAM, and GPU resources."""
    cfg = config or HardwareConfig()
    vm = psutil.virtual_memory()
    logical_cpus = os.cpu_count() or 4
    physical_cpus = psutil.cpu_count(logical=False) or max(1, logical_cpus // 2)
    total_ram_mb = int(vm.total // (1024 * 1024))
    available_ram_mb = int(vm.available // (1024 * 1024))

    # Reserve at least 2 threads for OS and UI
    goi_y_thread = max(1, min(logical_cpus - 2 if logical_cpus > 4 else logical_cpus, 16))
    goi_y_ctx = _compute_safe_num_ctx(available_ram_mb, cfg.local_max_ctx_cap)
    gpus = _probe_nvidia_gpu() if cfg.auto_detect else []

    profile = HardwareProfile(
        os_name=f"{platform.system()} {platform.release()}",
        logical_cpus=logical_cpus,
        physical_cpus=physical_cpus,
        total_ram_mb=total_ram_mb,
        available_ram_mb=available_ram_mb,
        ram_usage_percent=float(vm.percent),
        suggested_num_thread=goi_y_thread,
        suggested_num_ctx=goi_y_ctx,
        gpus=gpus,
    )
    logger.debug(
        "Phan cung: RAM trong=%d/%dMB (%.1f%%), CPU=%d, num_ctx=%d",
        profile.available_ram_mb,
        profile.total_ram_mb,
        profile.ram_usage_percent,
        profile.logical_cpus,
        profile.suggested_num_ctx,
    )
    return profile