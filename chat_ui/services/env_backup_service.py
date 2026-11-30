from __future__ import annotations

import hashlib
import json
import logging
import os
import shutil
from pathlib import Path
from typing import Any, Dict, List, Optional, Tuple
from chat_ui.services.env_ops.snapshot_gate import _remove_readonly_onerror

from chat_ui.services.env_ops import (
    MAX_SNAPSHOT_VERSIONS,
    build_sandbox_evidence_report as _build_evidence_report_impl,
    create_sandbox_snapshot as _create_snapshot_impl,
    format_quality_gate_blockers,
)

logger = logging.getLogger(__name__)

BASE_DIR = Path(__file__).resolve().parents[2]
DEFAULT_MAIN_ROOT = Path(r"D:\ThanhVu\ChatBox\AI_sys")
DEFAULT_SANDBOX_ROOT = Path(r"D:\ThanhVu\ChatBox\AI_sys_sandbox")
DEFAULT_BACKUP_BASE = Path(r"D:\ThanhVu\ChatBox\AI_sys_backups")
CONFIG_STATE_FILE = BASE_DIR / "config" / "env_state.json"

IGNORED_SYNC_PARTS = {".git", "__pycache__", ".venv", "venv", ".idea", ".vscode"}
IGNORED_SYNC_FILES = {"db.sqlite3", "db.sqlite3-journal", "db.sqlite3-wal", "db.sqlite3-shm"}


def _should_ignore_sync_path(rel_posix: str) -> bool:
    clean = rel_posix.strip("/").replace("\\", "/")
    if not clean:
        return False
    if set(clean.split("/")) & IGNORED_SYNC_PARTS:
        return True
    fname = clean.split("/")[-1]
    return fname in IGNORED_SYNC_FILES or fname.endswith(".pyc")


def _get_roots() -> Tuple[Path, Path, Path]:
    main_root = Path(os.environ.get("VNX_MAIN_ROOT") or os.environ.get("AI_SYS_MAIN_ROOT") or DEFAULT_MAIN_ROOT)
    sandbox_root = Path(os.environ.get("VNX_SANDBOX_ROOT") or os.environ.get("AI_SYS_SANDBOX_ROOT") or DEFAULT_SANDBOX_ROOT)
    backup_base = Path(os.environ.get("VNX_BACKUP_ROOT") or DEFAULT_BACKUP_BASE)
    return main_root, sandbox_root, backup_base


def _resolve_state_file(backup_base: Path) -> Path:
    custom_state = (os.environ.get("VNX_ENV_STATE_FILE") or "").strip()
    if custom_state:
        return Path(custom_state)
    return CONFIG_STATE_FILE if (BASE_DIR / "config").exists() else (backup_base / "env_state.json")


def _hash_tree(root_dir: Path, include_ignored: bool = False) -> Dict[str, str]:
    hashes: Dict[str, str] = {}
    if not root_dir.exists():
        return hashes
    for root, dirs, files in os.walk(root_dir):
        root_p = Path(root)
        if not include_ignored:
            dirs[:] = [d for d in dirs if not _should_ignore_sync_path(str((root_p / d).relative_to(root_dir)).replace("\\", "/"))]
        for name in files:
            file_path = root_p / name
            if not file_path.is_file():
                continue
            rel = str(file_path.relative_to(root_dir)).replace("\\", "/")
            if not include_ignored and _should_ignore_sync_path(rel):
                continue
            try:
                hashes[rel] = hashlib.sha256(file_path.read_bytes()).hexdigest()[:12]
            except OSError:
                hashes[rel] = f"err:{file_path.stat().st_size if file_path.exists() else 0}"
        for dname in dirs:
            rel_dir = str((root_p / dname).relative_to(root_dir)).replace("\\", "/") + "/"
            if not include_ignored and _should_ignore_sync_path(rel_dir.rstrip("/")):
                continue
            if not any(k.startswith(rel_dir) for k in hashes):
                hashes.setdefault(f"__empty_dir__:{rel_dir}", "dir")
    return hashes


def inspect_sandbox_sync_state(limit_files: int = 10) -> Dict[str, Any]:
    main_root, sandbox_root, _ = _get_roots()
    if not sandbox_root.exists() or not any(sandbox_root.iterdir()):
        return {
            "state": "missing_or_empty", "main_root": str(main_root), "sandbox_root": str(sandbox_root),
            "different_count": 0, "missing_in_sandbox_count": 0, "extra_in_sandbox_count": 0,
            "different_sample": [], "missing_sample": [], "extra_sample": [],
        }
    main_map, sand_map = _hash_tree(main_root), _hash_tree(sandbox_root)
    extra = sorted(set(sand_map) - set(main_map))
    missing = sorted(set(main_map) - set(sand_map))
    different = sorted(k for k in (set(main_map) & set(sand_map)) if main_map[k] != sand_map[k])
    return {
        "state": "diverged" if (missing or different) else "in_sync",
        "main_root": str(main_root), "sandbox_root": str(sandbox_root),
        "different_count": len(different), "missing_in_sandbox_count": len(missing), "extra_in_sandbox_count": len(extra),
        "different_sample": different[:limit_files], "missing_sample": missing[:limit_files], "extra_sample": extra[:limit_files],
    }


def format_sync_divergence_prompt(report: Dict[str, Any]) -> str:
    diff_cnt = int(report.get("different_count", 0) or 0)
    miss_cnt = int(report.get("missing_in_sandbox_count", 0) or 0)
    extra_cnt = int(report.get("extra_in_sandbox_count", 0) or 0)
    lines = [
        "Phát hiện AI_sys_sandbox đang có điểm cần đối chiếu với AI_sys (main):",
        f"- File khác nội dung (mâu thuẫn): {diff_cnt}",
        f"- File thiếu ở Sandbox (có ở main): {miss_cnt}",
        f"- File/mục thử nghiệm thêm ở Sandbox: {extra_cnt}",
    ]
    if report.get("different_sample"):
        lines.append(f"- Ví dụ file khác: {', '.join(report['different_sample'][:5])}")
    if report.get("missing_sample"):
        lines.append(f"- Ví dụ file thiếu ở Sandbox: {', '.join(report['missing_sample'][:5])}")
    hints: List[str] = []
    if miss_cnt > 0:
        hints.append("'chép bù file thiếu'")
    if diff_cnt > 0:
        hints.append("'đồng bộ sandbox'")
    hints.append("'giữ nguyên'")
    lines.append("Chọn thao tác: " + ", ".join(hints) + " (hoặc gõ số thứ tự tương ứng).")
    return "\n".join(lines)


def create_sandbox_snapshot(tag: str = "pre_sync", keep_versions: int = MAX_SNAPSHOT_VERSIONS) -> Tuple[bool, str]:
    _, sandbox_root, backup_base = _get_roots()
    return _create_snapshot_impl(sandbox_root, backup_base, tag=tag, keep_versions=keep_versions)


def copy_missing_files_from_main_to_sandbox() -> Tuple[bool, str, List[str]]:
    main_root, sandbox_root, _ = _get_roots()
    if not main_root.exists():
        return False, f"Không tìm thấy thư mục MAIN: {main_root}", []
    sandbox_root.mkdir(parents=True, exist_ok=True)
    copied: List[str] = []
    for root, dirs, files in os.walk(main_root):
        dirs[:] = [d for d in dirs if d not in IGNORED_SYNC_PARTS]
        root_p = Path(root)
        for dname in dirs:
            dst_dir = sandbox_root / (root_p / dname).relative_to(main_root)
            if not dst_dir.exists():
                dst_dir.mkdir(parents=True, exist_ok=True)
        for fname in files:
            src_file = root_p / fname
            if not src_file.is_file():
                continue
            rel = str(src_file.relative_to(main_root)).replace("\\", "/")
            if _should_ignore_sync_path(rel):
                continue
            dst_file = sandbox_root / rel
            if not dst_file.exists():
                dst_file.parent.mkdir(parents=True, exist_ok=True)
                shutil.copy2(src_file, dst_file)
                copied.append(rel)
    if not copied:
        return True, "SANDBOX đã có đủ mọi file hiện có trên MAIN (không có file thiếu cần chép bù).", []
    preview = ", ".join(copied[:8]) + ("..." if len(copied) > 8 else "")
    return True, f"Đã chép bù {len(copied)} file thiếu từ MAIN sang SANDBOX ({preview}).", copied


def build_sandbox_evidence_report(limit_files: int = 20) -> Dict[str, object]:
    main_root, sandbox_root, _ = _get_roots()
    return _build_evidence_report_impl(main_root, sandbox_root, _hash_tree, limit_files=limit_files)


def get_env_context(session: Optional[dict] = None) -> Dict[str, str]:
    main_root, sandbox_root, backup_base = _get_roots()
    active = "main"
    state_file = _resolve_state_file(backup_base)
    if state_file.exists():
        try:
            raw = json.loads(state_file.read_text(encoding="utf-8"))
            if raw.get("active_env") in ("main", "sandbox"):
                active = raw["active_env"]
        except Exception:
            logger.warning("Không đọc được file trạng thái %s", state_file, exc_info=True)
    elif session and session.get("active_env") in ("main", "sandbox"):
        active = session["active_env"]
    return {
        "active_env": active,
        "active_root": str(sandbox_root if active == "sandbox" else main_root),
        "main_root": str(main_root), "sandbox_root": str(sandbox_root),
        "backup_root": str(backup_base), "state_file": str(state_file),
    }


def set_active_env(target_env: str, session: Optional[dict] = None) -> Dict[str, str]:
    main_root, sandbox_root, backup_base = _get_roots()
    normalized = "sandbox" if target_env.strip().lower() in ("sandbox", "ai_sys_sandbox") else "main"
    active_root = str(sandbox_root if normalized == "sandbox" else main_root)
    state_file = _resolve_state_file(backup_base)
    state_file.parent.mkdir(parents=True, exist_ok=True)
    state_file.write_text(json.dumps({"active_env": normalized, "active_root": active_root}, ensure_ascii=False, indent=2), encoding="utf-8")
    if session is not None:
        session["active_env"] = normalized
    return get_env_context(session)




def _copy_tree_full(src_dir: Path, dst_dir: Path, preserve_db: bool = True) -> Tuple[bool, str]:
    if not src_dir.exists():
        return False, f"Không tìm thấy thư mục nguồn: {src_dir}"
    dst_dir.parent.mkdir(parents=True, exist_ok=True)
    dst_db = dst_dir / "db.sqlite3"
    preserved_db_bytes = dst_db.read_bytes() if (preserve_db and dst_db.is_file()) else None
    if dst_dir.exists():
        shutil.rmtree(dst_dir, onerror=_remove_readonly_onerror)
    shutil.copytree(src_dir, dst_dir, symlinks=True)
    if preserve_db and preserved_db_bytes is not None:
        dst_db.parent.mkdir(parents=True, exist_ok=True)
        dst_db.write_bytes(preserved_db_bytes)
    return True, f"Đã sao chép {src_dir} -> {dst_dir}"


def sync_main_to_sandbox(include_snapshot: bool = True) -> Tuple[bool, str]:
    main_root, sandbox_root, _ = _get_roots()
    if not main_root.exists():
        return False, f"Không tìm thấy thư mục gốc AI_sys: {main_root}"
    notes: List[str] = []
    if include_snapshot and sandbox_root.exists():
        ok_snap, snap_msg = create_sandbox_snapshot(tag="pre_sync", keep_versions=MAX_SNAPSHOT_VERSIONS)
        if ok_snap:
            notes.append(snap_msg)
    ok, msg = _copy_tree_full(main_root, sandbox_root, preserve_db=True)
    if not ok:
        return False, msg
    notes.append(f"Đã đồng bộ từ {main_root} -> {sandbox_root} (giữ nguyên db.sqlite3 của sandbox).")
    return True, "\n".join(notes)


def rotate_three_backups() -> Tuple[bool, List[str]]:
    main_root, _, backup_base = _get_roots()
    logs: List[str] = []
    b1, b2, b3 = backup_base / "backup_01", backup_base / "backup_02", backup_base / "backup_03"
    backup_base.mkdir(parents=True, exist_ok=True)
    for idx, (src, dst, label) in enumerate([(b3, None, "Xóa backup_03"), (b2, b3, "backup_02 -> backup_03"), (b1, b2, "backup_01 -> backup_02")], start=1):
        if src.exists():
            shutil.rmtree(src) if dst is None else shutil.move(str(src), str(dst))
            logs.append(f"{idx}. Đã xử lý {label}.")
        else:
            logs.append(f"{idx}. Bỏ qua {label} (không tồn tại).")
    if main_root.exists():
        shutil.copytree(main_root, b1, symlinks=True)
        logs.append(f"4. Đã lưu 100% bản AI_sys hiện tại -> {b1}.")
        return True, logs
    logs.append(f"4. Lỗi: Không tìm thấy {main_root} để lưu vào backup_01.")
    return False, logs


def promote_sandbox_to_main(skip_quality_gate: bool = False) -> Tuple[bool, str]:
    main_root, sandbox_root, _ = _get_roots()
    if not sandbox_root.exists():
        return False, f"Không tìm thấy thư mục Sandbox: {sandbox_root}"
    if not skip_quality_gate:
        report = build_sandbox_evidence_report()
        if not report.get("passed_quality_gate"):
            return False, format_quality_gate_blockers(report)
    ok_rot, rot_logs = rotate_three_backups()
    if not ok_rot:
        return False, "Dừng đẩy sang AI_sys vì xoay vòng backup lỗi:\n" + "\n".join(rot_logs)
    ok_cp, cp_msg = _copy_tree_full(sandbox_root, main_root, preserve_db=True)
    if not ok_cp:
        return False, "\n".join(rot_logs) + f"\nLỗi khi đẩy code sang AI_sys: {cp_msg}"
    return True, "\n".join(rot_logs) + f"\n5. Đã đẩy từ {sandbox_root} sang {main_root} thành công."