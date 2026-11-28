# core_policy/env_manager.py
"""Quản lý trạng thái và đường dẫn môi trường AI_sys và AI_sys_sandbox."""

from __future__ import annotations

import json
import logging
import os
from pathlib import Path
from typing import Dict

logger = logging.getLogger(__name__)

DEFAULT_MAIN_ROOT = Path(r"D:\ThanhVu\ChatBox\AI_sys")
DEFAULT_SANDBOX_ROOT = Path(r"D:\ThanhVu\ChatBox\AI_sys_sandbox")
VALID_ENVS = ("main", "sandbox")

BASE_PROJECT_DIR = Path(__file__).resolve().parent.parent
STATE_FILE_PATH = BASE_PROJECT_DIR / "config" / "env_state.json"

SANDBOX_SUBDIRS = (
    "config",
    "config/policy",
    "core_policy",
    "code_map",
    "app_builder",
    "chat_ui",
    "logs",
)


def get_env_paths(env_name: str | None = None) -> Dict[str, str]:
    """Trả về bộ đường dẫn chuẩn theo môi trường main hoặc sandbox."""
    normalized = (env_name or "main").strip().lower()
    if normalized not in VALID_ENVS:
        normalized = "main"

    main_root = Path(os.environ.get("AI_SYS_MAIN_ROOT", str(DEFAULT_MAIN_ROOT)))
    sandbox_root = Path(
        os.environ.get("AI_SYS_SANDBOX_ROOT", str(DEFAULT_SANDBOX_ROOT))
    )
    active_root = sandbox_root if normalized == "sandbox" else main_root

    return {
        "active_env": normalized,
        "active_root": str(active_root),
        "main_root": str(main_root),
        "sandbox_root": str(sandbox_root),
        "sandbox_exists": sandbox_root.exists(),
    }


def ensure_sandbox_exists(sandbox_root: Path | None = None) -> Path:
    """Tạo thư mục sandbox và các thư mục con cơ bản nếu chưa tồn tại."""
    target = Path(sandbox_root) if sandbox_root else Path(
        os.environ.get("AI_SYS_SANDBOX_ROOT", str(DEFAULT_SANDBOX_ROOT))
    )
    target.mkdir(parents=True, exist_ok=True)
    for sub in SANDBOX_SUBDIRS:
        (target / sub).mkdir(parents=True, exist_ok=True)
    logger.info("Đã đảm bảo thư mục sandbox tồn tại tại: %s", target)
    return target


def get_active_env() -> Dict[str, str]:
    """Đọc môi trường hiện tại từ config/env_state.json (mặc định main)."""
    selected = "main"
    if STATE_FILE_PATH.exists():
        try:
            raw = json.loads(STATE_FILE_PATH.read_text(encoding="utf-8"))
            candidate = str(raw.get("active_env", "main")).strip().lower()
            if candidate in VALID_ENVS:
                selected = candidate
        except Exception as exc:
            logger.warning("Không đọc được env_state.json, dùng mặc định main: %s", exc)

    info = get_env_paths(selected)
    if selected == "sandbox":
        ensure_sandbox_exists(Path(info["sandbox_root"]))
        info["sandbox_exists"] = True
    return info


def set_active_env(env_name: str) -> Dict[str, str]:
    """Chuyển môi trường active_env ('main' | 'sandbox') và lưu trạng thái."""
    normalized = (env_name or "").strip().lower()
    if normalized not in VALID_ENVS:
        raise ValueError(f"Môi trường không hợp lệ: {env_name}. Chỉ hỗ trợ {VALID_ENVS}.")

    info = get_env_paths(normalized)
    if normalized == "sandbox":
        ensure_sandbox_exists(Path(info["sandbox_root"]))
        info["sandbox_exists"] = True

    STATE_FILE_PATH.parent.mkdir(parents=True, exist_ok=True)
    payload = {
        "active_env": normalized,
        "active_root": info["active_root"],
    }
    STATE_FILE_PATH.write_text(
        json.dumps(payload, ensure_ascii=False, indent=2),
        encoding="utf-8",
    )
    logger.info("Đã chuyển môi trường làm việc sang: %s (%s)", normalized, info["active_root"])
    return info