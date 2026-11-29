# ============================================================================
# File Path: core_policy/env_manager.py
# Module: Quan Ly Trang Thai Va Duong Dan Moi Truong AI_sys / AI_sys_sandbox
# Linked Files: config/env_state.json,
#               chat_ui/services/env_backup_service.py,
#               chat_ui/services/checkpoint_service.py,
#               chat_ui/services/chat_command_router.py,
#               chat_ui/views_vibe.py
# Purpose: Doc/ghi trang thai moi truong (main/sandbox) nguyen tu, chuan hoa
#          duong dan thu muc va khong tao thu muc con rong che lap trang thai
#          chua dong bo cua Sandbox.
# ============================================================================

"""Quản lý trạng thái và đường dẫn môi trường AI_sys và AI_sys_sandbox."""

from __future__ import annotations

import json
import logging
import os
import tempfile
from pathlib import Path
from typing import Dict

logger = logging.getLogger(__name__)

DEFAULT_MAIN_ROOT = Path(r"D:\ThanhVu\ChatBox\AI_sys")
DEFAULT_SANDBOX_ROOT = Path(r"D:\ThanhVu\ChatBox\AI_sys_sandbox")
VALID_ENVS = ("main", "sandbox")

BASE_PROJECT_DIR = Path(__file__).resolve().parent.parent
STATE_FILE_PATH = BASE_PROJECT_DIR / "config" / "env_state.json"


def _resolve_root(env_keys: tuple[str, ...], fallback: Path) -> Path:
    """Đọc đường dẫn thư mục theo danh sách biến môi trường ưu tiên, nếu không có thì dùng mặc định."""
    for key in env_keys:
        val = os.environ.get(key, "").strip()
        if val:
            return Path(val)
    return fallback


def _get_state_file_path() -> Path:
    """Trả về đường dẫn file lưu trạng thái môi trường (ưu tiên VNX_ENV_STATE_FILE)."""
    custom = os.environ.get("VNX_ENV_STATE_FILE", "").strip()
    if custom:
        return Path(custom)
    return STATE_FILE_PATH


def _atomic_write_state(state_file: Path, payload: Dict[str, object]) -> None:
    """Ghi file trạng thái môi trường an toàn bằng file tạm và os.replace."""
    state_file.parent.mkdir(parents=True, exist_ok=True)
    serialized = json.dumps(payload, ensure_ascii=False, indent=2)
    fd, tmp_name = tempfile.mkstemp(prefix=".env_state_", suffix=".tmp", dir=str(state_file.parent))
    tmp_path = Path(tmp_name)
    try:
        with os.fdopen(fd, "w", encoding="utf-8") as handle:
            handle.write(serialized)
            handle.flush()
            os.fsync(handle.fileno())
        os.replace(str(tmp_path), str(state_file))
    except Exception:
        logger.error("Lỗi ghi nguyên tử file trạng thái %s", state_file, exc_info=True)
        if tmp_path.exists():
            try:
                tmp_path.unlink()
            except OSError:
                pass
        raise


def get_env_paths(env_name: str | None = None) -> Dict[str, object]:
    """Trả về bộ đường dẫn chuẩn theo môi trường bản chính (main) hoặc thử nghiệm (sandbox)."""
    normalized = (env_name or "main").strip().lower()
    if normalized not in VALID_ENVS:
        normalized = "main"

    main_root = _resolve_root(("VNX_MAIN_ROOT", "AI_SYS_MAIN_ROOT"), DEFAULT_MAIN_ROOT)
    sandbox_root = _resolve_root(("VNX_SANDBOX_ROOT", "AI_SYS_SANDBOX_ROOT"), DEFAULT_SANDBOX_ROOT)
    active_root = sandbox_root if normalized == "sandbox" else main_root

    return {
        "active_env": normalized,
        "active_root": str(active_root),
        "main_root": str(main_root),
        "sandbox_root": str(sandbox_root),
        "sandbox_exists": sandbox_root.exists(),
    }


def ensure_sandbox_exists(sandbox_root: Path | None = None) -> Path:
    """Đảm bảo thư mục gốc sandbox tồn tại mà không tạo cây thư mục con rỗng trước khi đồng bộ."""
    target = Path(sandbox_root) if sandbox_root else _resolve_root(
        ("VNX_SANDBOX_ROOT", "AI_SYS_SANDBOX_ROOT"), DEFAULT_SANDBOX_ROOT
    )
    target.mkdir(parents=True, exist_ok=True)
    logger.info("Đã đảm bảo thư mục gốc sandbox tồn tại tại: %s", target)
    return target


def get_active_env() -> Dict[str, object]:
    """Đọc môi trường hiện tại từ file trạng thái (mặc định là main)."""
    state_file = _get_state_file_path()
    selected = "main"
    if state_file.exists():
        try:
            raw = json.loads(state_file.read_text(encoding="utf-8"))
            candidate = str(raw.get("active_env", "main")).strip().lower()
            if candidate in VALID_ENVS:
                selected = candidate
        except Exception as exc:
            logger.warning("Không đọc được file trạng thái môi trường %s, dùng mặc định main: %s", state_file, exc)

    info = get_env_paths(selected)
    if selected == "sandbox":
        ensure_sandbox_exists(Path(str(info["sandbox_root"])))
        info["sandbox_exists"] = True
    return info


def set_active_env(env_name: str) -> Dict[str, object]:
    """Chuyển môi trường hiện tại ('main' hoặc 'sandbox') và lưu ra file trạng thái."""
    normalized = (env_name or "").strip().lower()
    if normalized not in VALID_ENVS:
        raise ValueError(f"Môi trường không hợp lệ: {env_name}. Chỉ hỗ trợ {VALID_ENVS}.")

    info = get_env_paths(normalized)
    if normalized == "sandbox":
        ensure_sandbox_exists(Path(str(info["sandbox_root"])))
        info["sandbox_exists"] = True

    state_file = _get_state_file_path()
    payload = {
        "active_env": normalized,
        "active_root": info["active_root"],
    }
    _atomic_write_state(state_file, payload)
    logger.info("Đã chuyển môi trường làm việc sang: %s (%s)", normalized, info["active_root"])
    return info