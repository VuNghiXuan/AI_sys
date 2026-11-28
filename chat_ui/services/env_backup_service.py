# ============================================================================
# File Path: chat_ui/services/env_backup_service.py
# Module: Dich Vu Quan Ly Moi Truong AI_sys / AI_sys_sandbox Va 3 Ban Backup
# Linked Files: chat_ui/services/chat_command_router.py,
#               chat_ui/views/views_index.py,
#               chat_ui/views/views_vibe.py,
#               core_policy/env_manager.py,
#               config/env_state.json
# Purpose: Dong bo trang thai env_state.json, chuyen moi truong main/sandbox,
#          dong bo code sang Sandbox, xoay vong 3 ban backup (xoa 03, 02->03,
#          01->02, hien tai->01) va day Sandbox sang AI_sys an toan.
# ============================================================================

from __future__ import annotations

import json
import os
import shutil
from pathlib import Path
from typing import Dict, List, Optional, Tuple

BASE_DIR = Path(__file__).resolve().parents[2]
MAIN_ROOT = Path(os.environ.get("VNX_MAIN_ROOT", r"D:\ThanhVu\ChatBox\AI_sys"))
SANDBOX_ROOT = Path(os.environ.get("VNX_SANDBOX_ROOT", r"D:\ThanhVu\ChatBox\AI_sys_sandbox"))
BACKUP_BASE = Path(os.environ.get("VNX_BACKUP_ROOT", r"D:\ThanhVu\ChatBox\AI_sys_backups"))

# Uu tien dung config/env_state.json cua du an de dong bo voi giao dien/core_policy
CONFIG_STATE_FILE = BASE_DIR / "config" / "env_state.json"
FALLBACK_STATE_FILE = BACKUP_BASE / "env_state.json"

IGNORE_NAMES = {
    ".git",
    "__pycache__",
    ".pytest_cache",
    ".venv",
    "venv",
    "env",
    "node_modules",
    ".idea",
    ".vscode",
}


def _resolve_state_file() -> Path:
    if (BASE_DIR / "config").exists():
        return CONFIG_STATE_FILE
    return FALLBACK_STATE_FILE


def get_env_context(session: Optional[dict] = None) -> Dict[str, str]:
    """Lay trang thai moi truong hien hanh tu config/env_state.json."""
    active = "sandbox"
    state_file = _resolve_state_file()
    if state_file.exists():
        try:
            raw = json.loads(state_file.read_text(encoding="utf-8"))
            if raw.get("active_env") in ("main", "sandbox"):
                active = raw["active_env"]
        except Exception:
            pass
    elif session and session.get("active_env") in ("main", "sandbox"):
        active = session["active_env"]

    active_root = str(SANDBOX_ROOT if active == "sandbox" else MAIN_ROOT)
    return {
        "active_env": active,
        "active_root": active_root,
        "main_root": str(MAIN_ROOT),
        "sandbox_root": str(SANDBOX_ROOT),
        "backup_root": str(BACKUP_BASE),
        "state_file": str(state_file),
    }


def set_active_env(target_env: str, session: Optional[dict] = None) -> Dict[str, str]:
    """Chuyen moi truong dang hoat dong sang 'main' hoac 'sandbox' va ghi file."""
    normalized = "sandbox" if target_env.strip().lower() in ("sandbox", "ai_sys_sandbox") else "main"
    active_root = str(SANDBOX_ROOT if normalized == "sandbox" else MAIN_ROOT)

    state_file = _resolve_state_file()
    state_file.parent.mkdir(parents=True, exist_ok=True)
    state_file.write_text(
        json.dumps(
            {
                "active_env": normalized,
                "active_root": active_root,
            },
            ensure_ascii=False,
            indent=2,
        ),
        encoding="utf-8",
    )
    if session is not None:
        session["active_env"] = normalized
    return get_env_context(session)


def _ignore_filter(src: str, names: List[str]) -> List[str]:
    """Loai bo thu muc rac va file tam khi sao chep/dong bo."""
    skipped: List[str] = []
    for name in names:
        if name in IGNORE_NAMES or name.endswith(".pyc") or name.endswith(".pyo"):
            skipped.append(name)
    return skipped


def _copy_tree_clean(src_dir: Path, dst_dir: Path) -> Tuple[bool, str]:
    """Sao chep sach thu muc src_dir sang dst_dir."""
    if not src_dir.exists():
        return False, f"Khong tim thay thu muc nguon: {src_dir}"
    dst_dir.parent.mkdir(parents=True, exist_ok=True)
    if dst_dir.exists():
        shutil.rmtree(dst_dir)
    shutil.copytree(src_dir, dst_dir, ignore=_ignore_filter)
    return True, f"Da dong bo {src_dir} -> {dst_dir}"


def sync_main_to_sandbox() -> Tuple[bool, str]:
    """Tao moi hoac cap nhat AI_sys_sandbox tu AI_sys."""
    ok, msg = _copy_tree_clean(MAIN_ROOT, SANDBOX_ROOT)
    if not ok:
        return False, msg
    return True, f"Da tao/cap nhat Sandbox thanh cong tu {MAIN_ROOT} -> {SANDBOX_ROOT}."


def rotate_three_backups() -> Tuple[bool, List[str]]:
    """Xoay vong 3 ban backup: xoa 03, chuyen 02->03, 01->02, luu AI_sys hien tai->01."""
    logs: List[str] = []
    b1 = BACKUP_BASE / "backup_01"
    b2 = BACKUP_BASE / "backup_02"
    b3 = BACKUP_BASE / "backup_03"

    BACKUP_BASE.mkdir(parents=True, exist_ok=True)

    if b3.exists():
        shutil.rmtree(b3)
        logs.append("1. Da xoa ban backup_03 cu.")
    else:
        logs.append("1. Khong co backup_03 cu (bo qua xoa).")

    if b2.exists():
        shutil.move(str(b2), str(b3))
        logs.append("2. Da chuyen backup_02 -> backup_03.")
    else:
        logs.append("2. Khong co backup_02 (bo qua chuyen 02->03).")

    if b1.exists():
        shutil.move(str(b1), str(b2))
        logs.append("3. Da chuyen backup_01 -> backup_02.")
    else:
        logs.append("3. Khong co backup_01 (bo qua chuyen 01->02).")

    if MAIN_ROOT.exists():
        shutil.copytree(MAIN_ROOT, b1, ignore=_ignore_filter)
        logs.append(f"4. Da luu ban AI_sys hien tai -> {b1}.")
        return True, logs

    logs.append(f"4. Loi: Khong tim thay {MAIN_ROOT} de luu vao backup_01.")
    return False, logs


def promote_sandbox_to_main() -> Tuple[bool, str]:
    """Xoay vong 3 ban backup truoc, sau do day code tu AI_sys_sandbox sang AI_sys."""
    if not SANDBOX_ROOT.exists():
        return False, f"Khong tim thay thu muc Sandbox: {SANDBOX_ROOT}"

    ok_rot, rot_logs = rotate_three_backups()
    if not ok_rot:
        return False, "Dung day sang AI_sys vi xoay vong backup loi:\n" + "\n".join(rot_logs)

    ok_cp, cp_msg = _copy_tree_clean(SANDBOX_ROOT, MAIN_ROOT)
    if not ok_cp:
        return False, "\n".join(rot_logs) + f"\nLoi khi day code sang AI_sys: {cp_msg}"

    return True, "\n".join(rot_logs) + f"\n5. Da day code tu {SANDBOX_ROOT} sang {MAIN_ROOT} thanh cong."