# ============================================================================
# File Path: chat_ui/services/env_backup_service.py
# Module: Dich Vu Quan Ly Moi Truong AI_sys / AI_sys_sandbox Va 3 Ban Backup
# Linked Files: chat_ui/services/checkpoint_service.py,
#               chat_ui/services/chat_command_router.py,
#               chat_ui/views/views_vibe.py,
#               core_policy/env_manager.py,
#               config/env_state.json
# Purpose: Dong bo trang thai env_state.json, chuyen moi truong main/sandbox,
#          kiem tra lech dong bo main/sandbox, chup snapshot Sandbox, xoay vong
#          3 ban backup (xoa 03, 02->03, 01->02, hien tai->01) va day Sandbox
#          sang AI_sys voi 100% file/thu muc o giai doan hien tai.
# ============================================================================

from __future__ import annotations

import ast
import datetime
import hashlib
import json
import logging
import os
import shutil
from pathlib import Path
from typing import Any, Dict, List, Optional, Tuple

logger = logging.getLogger(__name__)

BASE_DIR = Path(__file__).resolve().parents[2]
DEFAULT_MAIN_ROOT = Path(r"D:\ThanhVu\ChatBox\AI_sys")
DEFAULT_SANDBOX_ROOT = Path(r"D:\ThanhVu\ChatBox\AI_sys_sandbox")
DEFAULT_BACKUP_BASE = Path(r"D:\ThanhVu\ChatBox\AI_sys_backups")

CONFIG_STATE_FILE = BASE_DIR / "config" / "env_state.json"


def _get_roots() -> Tuple[Path, Path, Path]:
    """Lấy đường dẫn MAIN, SANDBOX và thư mục chứa 3 bản backup theo biến môi trường hoặc mặc định."""
    main_root = Path(os.environ.get("VNX_MAIN_ROOT") or os.environ.get("AI_SYS_MAIN_ROOT") or DEFAULT_MAIN_ROOT)
    sandbox_root = Path(
        os.environ.get("VNX_SANDBOX_ROOT") or os.environ.get("AI_SYS_SANDBOX_ROOT") or DEFAULT_SANDBOX_ROOT
    )
    backup_base = Path(os.environ.get("VNX_BACKUP_ROOT") or DEFAULT_BACKUP_BASE)
    return main_root, sandbox_root, backup_base


def _resolve_state_file(backup_base: Path) -> Path:
    """Chọn đường dẫn file lưu trạng thái môi trường hiện tại (ưu tiên VNX_ENV_STATE_FILE)."""
    custom_state = (os.environ.get("VNX_ENV_STATE_FILE") or "").strip()
    if custom_state:
        return Path(custom_state)
    if (BASE_DIR / "config").exists():
        return CONFIG_STATE_FILE
    return backup_base / "env_state.json"


def _hash_tree(root_dir: Path) -> Dict[str, str]:
    """Tính hash từng file (giữ 100% file/thư mục, bao gồm cả .git và file ẩn) để đối chiếu."""
    hashes: Dict[str, str] = {}
    if not root_dir.exists():
        return hashes
    for root, dirs, files in os.walk(root_dir):
        root_p = Path(root)
        for name in files:
            file_path = root_p / name
            if not file_path.is_file():
                continue
            rel = str(file_path.relative_to(root_dir)).replace("\\", "/")
            try:
                hashes[rel] = hashlib.sha256(file_path.read_bytes()).hexdigest()[:12]
            except OSError:
                logger.warning("Không đọc được file khi tính hash: %s", file_path, exc_info=True)
                hashes[rel] = f"err:{file_path.stat().st_size if file_path.exists() else 0}"
        for dname in dirs:
            dir_path = root_p / dname
            rel_dir = str(dir_path.relative_to(root_dir)).replace("\\", "/") + "/"
            if not any(k.startswith(rel_dir) for k in hashes):
                hashes.setdefault(f"__empty_dir__:{rel_dir}", "dir")
    return hashes


def inspect_sandbox_sync_state(limit_files: int = 10) -> Dict[str, Any]:
    """Kiểm tra trạng thái Sandbox so với MAIN: missing_or_empty | in_sync | diverged."""
    main_root, sandbox_root, _ = _get_roots()
    if not sandbox_root.exists() or not any(sandbox_root.iterdir()):
        return {
            "state": "missing_or_empty",
            "main_root": str(main_root),
            "sandbox_root": str(sandbox_root),
            "different_count": 0,
            "missing_in_sandbox_count": 0,
            "extra_in_sandbox_count": 0,
            "different_sample": [],
            "missing_sample": [],
            "extra_sample": [],
        }

    main_map = _hash_tree(main_root)
    sand_map = _hash_tree(sandbox_root)

    extra_in_sandbox = sorted(set(sand_map) - set(main_map))
    missing_in_sandbox = sorted(set(main_map) - set(sand_map))
    different = sorted(k for k in (set(main_map) & set(sand_map)) if main_map[k] != sand_map[k])

    is_diverged = bool(extra_in_sandbox or missing_in_sandbox or different)
    return {
        "state": "diverged" if is_diverged else "in_sync",
        "main_root": str(main_root),
        "sandbox_root": str(sandbox_root),
        "different_count": len(different),
        "missing_in_sandbox_count": len(missing_in_sandbox),
        "extra_in_sandbox_count": len(extra_in_sandbox),
        "different_sample": different[:limit_files],
        "missing_sample": missing_in_sandbox[:limit_files],
        "extra_sample": extra_in_sandbox[:limit_files],
    }


def format_sync_divergence_prompt(report: Dict[str, Any]) -> str:
    """Tạo thông báo rõ ràng khi phát hiện Sandbox đang lệch với MAIN và hỏi đồng bộ lại."""
    lines = [
        "Phát hiện nội dung AI_sys_sandbox đang LỆCH so với AI_sys (main):",
        f"- File khác nội dung: {report.get('different_count', 0)}",
        f"- File thiếu ở Sandbox (có ở main): {report.get('missing_in_sandbox_count', 0)}",
        f"- File/mục thêm ở Sandbox (chưa có ở main): {report.get('extra_in_sandbox_count', 0)}",
    ]
    diff_sample = report.get("different_sample") or []
    if diff_sample:
        lines.append(f"- Ví dụ file khác: {', '.join(diff_sample[:5])}")
    lines.append("Bạn có muốn đồng bộ lại toàn bộ (100% file/thư mục) từ AI_sys sang AI_sys_sandbox không?")
    lines.append("Gõ 'đồng bộ sandbox' hoặc 'ok' để đồng bộ, hoặc giữ nguyên Sandbox hiện tại để làm tiếp.")
    return "\n".join(lines)


def create_sandbox_snapshot(tag: str = "auto") -> Tuple[bool, str]:
    """Chụp ảnh nhanh hiện trạng AI_sys_sandbox (100% file) trước khi đồng bộ/ghi đè."""
    _, sandbox_root, backup_base = _get_roots()
    if not sandbox_root.exists():
        return False, f"Chưa có thư mục Sandbox để chụp ảnh nhanh: {sandbox_root}"
    stamp = datetime.datetime.now().strftime("%Y%m%d_%H%M%S")
    snap_dir = backup_base / "sandbox_snapshots"
    snap_path = snap_dir / f"snapshot_{stamp}_{tag}"
    snap_dir.mkdir(parents=True, exist_ok=True)
    shutil.copytree(sandbox_root, snap_path, symlinks=True)
    logger.info("Đã tạo snapshot Sandbox tại %s", snap_path)
    return True, f"Đã chụp ảnh nhanh Sandbox -> {snap_path}"


def build_sandbox_evidence_report(limit_files: int = 20) -> Dict[str, object]:
    """Tổng hợp diff đối chiếu AI_sys vs AI_sys_sandbox và kiểm tra cú pháp/số dòng file Python."""
    main_root, sandbox_root, _ = _get_roots()
    main_map = _hash_tree(main_root)
    sand_map = _hash_tree(sandbox_root)

    added = sorted(set(sand_map) - set(main_map))
    removed = sorted(set(main_map) - set(sand_map))
    modified = sorted(k for k in (set(main_map) & set(sand_map)) if main_map[k] != sand_map[k])

    syntax_errors: List[str] = []
    over_300_lines: List[str] = []

    if sandbox_root.exists():
        for py_file in sandbox_root.rglob("*.py"):
            rel = str(py_file.relative_to(sandbox_root)).replace("\\", "/")
            try:
                source = py_file.read_text(encoding="utf-8")
                ast.parse(source, filename=rel)
                line_count = len(source.splitlines())
                if line_count > 300:
                    over_300_lines.append(f"{rel} ({line_count} dòng)")
            except SyntaxError as exc:
                syntax_errors.append(f"{rel}: dòng {exc.lineno} - {exc.msg}")
            except Exception:
                logger.warning("Không kiểm tra AST được file %s", py_file, exc_info=True)

    return {
        "added_count": len(added),
        "modified_count": len(modified),
        "removed_count": len(removed),
        "added_sample": added[:limit_files],
        "modified_sample": modified[:limit_files],
        "removed_sample": removed[:limit_files],
        "syntax_errors": syntax_errors,
        "over_300_lines": over_300_lines,
    }


def get_env_context(session: Optional[dict] = None) -> Dict[str, str]:
    """Lấy trạng thái môi trường hiện hành (mặc định 'main' nếu chưa có file trạng thái)."""
    main_root, sandbox_root, backup_base = _get_roots()
    active = "main"
    state_file = _resolve_state_file(backup_base)

    if state_file.exists():
        try:
            raw = json.loads(state_file.read_text(encoding="utf-8"))
            if raw.get("active_env") in ("main", "sandbox"):
                active = raw["active_env"]
        except Exception:
            logger.warning("Không đọc được file trạng thái %s, dùng mặc định main", state_file, exc_info=True)
    elif session and session.get("active_env") in ("main", "sandbox"):
        active = session["active_env"]

    active_root = str(sandbox_root if active == "sandbox" else main_root)
    return {
        "active_env": active,
        "active_root": active_root,
        "main_root": str(main_root),
        "sandbox_root": str(sandbox_root),
        "backup_root": str(backup_base),
        "state_file": str(state_file),
    }


def set_active_env(target_env: str, session: Optional[dict] = None) -> Dict[str, str]:
    """Chuyển ngữ cảnh môi trường sang 'main' hoặc 'sandbox' (không tự tạo backup khi chuyển)."""
    main_root, sandbox_root, backup_base = _get_roots()
    normalized = "sandbox" if target_env.strip().lower() in ("sandbox", "ai_sys_sandbox") else "main"
    active_root = str(sandbox_root if normalized == "sandbox" else main_root)

    state_file = _resolve_state_file(backup_base)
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


def _copy_tree_full(src_dir: Path, dst_dir: Path) -> Tuple[bool, str]:
    """Sao chép 100% file và thư mục (kể cả .git và file ẩn) từ nguồn sang đích."""
    if not src_dir.exists():
        return False, f"Không tìm thấy thư mục nguồn: {src_dir}"
    dst_dir.parent.mkdir(parents=True, exist_ok=True)
    if dst_dir.exists():
        shutil.rmtree(dst_dir)
    shutil.copytree(src_dir, dst_dir, symlinks=True)
    return True, f"Đã sao chép 100% {src_dir} -> {dst_dir}"


def sync_main_to_sandbox(include_snapshot: bool = True) -> Tuple[bool, str]:
    """Tạo/đồng bộ 100% file từ AI_sys sang AI_sys_sandbox (chụp snapshot trước nếu cần)."""
    main_root, sandbox_root, _ = _get_roots()
    if not main_root.exists():
        return False, f"Không tìm thấy thư mục gốc AI_sys: {main_root}"

    notes: List[str] = []
    if include_snapshot and sandbox_root.exists():
        ok_snap, snap_msg = create_sandbox_snapshot(tag="pre_sync")
        if ok_snap:
            notes.append(snap_msg)

    ok, msg = _copy_tree_full(main_root, sandbox_root)
    if not ok:
        return False, msg
    notes.append(f"Đã đồng bộ 100% từ {main_root} -> {sandbox_root}.")
    return True, "\n".join(notes)


def rotate_three_backups() -> Tuple[bool, List[str]]:
    """Xoay vòng 3 bản backup (giữ 100% file): xóa 03, 02->03, 01->02, AI_sys hiện tại->01."""
    main_root, _, backup_base = _get_roots()
    logs: List[str] = []
    b1 = backup_base / "backup_01"
    b2 = backup_base / "backup_02"
    b3 = backup_base / "backup_03"

    backup_base.mkdir(parents=True, exist_ok=True)

    if b3.exists():
        shutil.rmtree(b3)
        logs.append("1. Đã xóa bản backup_03 cũ.")
    else:
        logs.append("1. Không có backup_03 cũ (bỏ qua xóa).")

    if b2.exists():
        shutil.move(str(b2), str(b3))
        logs.append("2. Đã chuyển backup_02 -> backup_03.")
    else:
        logs.append("2. Không có backup_02 (bỏ qua chuyển 02->03).")

    if b1.exists():
        shutil.move(str(b1), str(b2))
        logs.append("3. Đã chuyển backup_01 -> backup_02.")
    else:
        logs.append("3. Không có backup_01 (bỏ qua chuyển 01->02).")

    if main_root.exists():
        shutil.copytree(main_root, b1, symlinks=True)
        logs.append(f"4. Đã lưu 100% bản AI_sys hiện tại -> {b1}.")
        return True, logs

    logs.append(f"4. Lỗi: Không tìm thấy {main_root} để lưu vào backup_01.")
    return False, logs


def promote_sandbox_to_main() -> Tuple[bool, str]:
    """Xoay vòng 3 bản backup trước, sau đó đẩy 100% code từ AI_sys_sandbox sang AI_sys."""
    main_root, sandbox_root, _ = _get_roots()
    if not sandbox_root.exists():
        return False, f"Không tìm thấy thư mục Sandbox: {sandbox_root}"

    ok_rot, rot_logs = rotate_three_backups()
    if not ok_rot:
        return False, "Dừng đẩy sang AI_sys vì xoay vòng backup lỗi:\n" + "\n".join(rot_logs)

    ok_cp, cp_msg = _copy_tree_full(sandbox_root, main_root)
    if not ok_cp:
        return False, "\n".join(rot_logs) + f"\nLỗi khi đẩy code sang AI_sys: {cp_msg}"

    return True, "\n".join(rot_logs) + f"\n5. Đã đẩy 100% từ {sandbox_root} sang {main_root} thành công."