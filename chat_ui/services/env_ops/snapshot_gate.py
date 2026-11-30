# ============================================================================
# File Path: chat_ui/services/env_ops/snapshot_gate.py
# Module: Snapshot Sandbox (Toi Da 3 Ban) & Cong Kiem Tra AST / < 300 Dong
# Linked Files: chat_ui/services/env_backup_service.py,
#               chat_ui/services/router/env_actions.py
# Purpose: Chup snapshot ban thu muc goc SANDBOX truoc khi dong bo (xoay
#          vong toi da 3 ban) va kiem tra AST + < 300 dong truoc khi promote.
# ============================================================================

from __future__ import annotations

import os
import stat
import ast
import datetime
import logging
import shutil
from pathlib import Path
from typing import Callable, Dict, List, Tuple

logger = logging.getLogger(__name__)

MAX_SNAPSHOT_VERSIONS = 3
MAX_CODE_LINES = 300


def _prune_old_snapshots(snap_dir: Path, keep_versions: int = MAX_SNAPSHOT_VERSIONS) -> List[str]:
    """Giữ tối đa keep_versions bản snapshot gần nhất (mặc định 3), xóa các bản cũ hơn."""
    if not snap_dir.exists() or keep_versions < 1:
        return []
    entries = sorted(
        [p for p in snap_dir.iterdir() if p.is_dir() and p.name.startswith("snapshot_")],
        key=lambda p: p.name,
    )
    removed: List[str] = []
    if len(entries) > keep_versions:
        for stale in entries[: len(entries) - keep_versions]:
            shutil.rmtree(stale, onerror=_remove_readonly_onerror)
            removed.append(stale.name)
    return removed


def create_sandbox_snapshot(
    sandbox_root: Path,
    backup_base: Path,
    tag: str = "pre_sync",
    keep_versions: int = MAX_SNAPSHOT_VERSIONS,
) -> Tuple[bool, str]:
    """Chụp bản thư mục gốc AI_sys_sandbox trước khi đồng bộ/ghi đè và xoay vòng tối đa 3 bản."""
    if not sandbox_root.exists():
        return False, f"Chưa có thư mục Sandbox để chụp ảnh nhanh: {sandbox_root}"
    stamp = datetime.datetime.now().strftime("%Y%m%d_%H%M%S_%f")
    snap_dir = backup_base / "sandbox_snapshots"
    snap_path = snap_dir / f"snapshot_{stamp}_{tag}"
    snap_dir.mkdir(parents=True, exist_ok=True)
    shutil.copytree(sandbox_root, snap_path, symlinks=True)
    pruned = _prune_old_snapshots(snap_dir, keep_versions=keep_versions)
    logger.info("Đã tạo snapshot Sandbox tại %s (xóa cũ: %s)", snap_path, pruned)
    note = f"Đã chụp snapshot gốc Sandbox -> {snap_path}"
    if pruned:
        note += f" (đã dọn snapshot cũ: {', '.join(pruned)}, giữ tối đa {keep_versions} bản)"
    return True, note


def build_sandbox_evidence_report(
    main_root: Path,
    sandbox_root: Path,
    hash_tree_fn: Callable[[Path], Dict[str, str]],
    limit_files: int = 20,
) -> Dict[str, object]:
    """Tổng hợp diff AI_sys vs AI_sys_sandbox và kiểm tra cú pháp AST + giới hạn < 300 dòng."""
    main_map = hash_tree_fn(main_root)
    sand_map = hash_tree_fn(sandbox_root)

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
                if line_count >= MAX_CODE_LINES:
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
        "passed_quality_gate": not syntax_errors and not over_300_lines,
    }


def format_quality_gate_blockers(report: Dict[str, object]) -> str:
    """Định dạng thông báo chặn đẩy sang MAIN khi vi phạm AST hoặc >= 300 dòng."""
    lines = ["Chặn đẩy sang AI_sys vì chưa đạt cổng kiểm tra chất lượng trên SANDBOX:"]
    syntax_errors = list(report.get("syntax_errors") or [])
    over_lines = list(report.get("over_300_lines") or [])
    if syntax_errors:
        lines.append("- Lỗi cú pháp AST:")
        for err in syntax_errors[:10]:
            lines.append(f"  * {err}")
    if over_lines:
        lines.append(f"- File chạm/vượt ngưỡng {MAX_CODE_LINES} dòng:")
        for item in over_lines[:10]:
            lines.append(f"  * {item}")
    lines.append("Vui lòng sửa lỗi cú pháp và tách nhỏ file < 300 dòng trên SANDBOX trước khi đẩy sang AI_sys.")
    return "\n".join(lines)

def _remove_readonly_onerror(func, path, _exc_info) -> None:
    try:
        os.chmod(path, stat.S_IWRITE)
        func(path)
    except OSError:
        logger.warning("Không thể xóa file/thư mục bị khóa tạm thời: %s", path)