from __future__ import annotations
import os
from pathlib import Path
from typing import Any, Dict, List, Optional, Tuple

from chat_ui.services.env_ops.snapshot_gate import (
    _remove_readonly_onerror,
    build_sandbox_evidence_report,
    format_quality_gate_blockers,
)
from core_policy.env_manager import (
    DEFAULT_MAIN_ROOT,
    DEFAULT_SANDBOX_ROOT,
    _get_state_file_path,
    get_active_env as _get_active_env,
    set_active_env as _em_set_active_env,
)
from core_policy.sandbox_sync import (
    copy_missing_files_from_main_to_sandbox as _ss_copy_missing,
    copy_tree_full as _ss_copy_tree_full,
    get_env_context as _ss_get_env_context,
    get_roots as _ss_get_roots,
    hash_tree as _ss_hash_tree,
    inspect_sandbox_sync_state as _ss_inspect_state,
    promote_sandbox_to_main as _ss_promote,
    resolve_state_file as _ss_resolve_state_file,
    rotate_three_backups as _ss_rotate_three,
    set_active_env as _ss_set_active_env,
)
DEFAULT_BACKUP_ROOT = Path(os.environ.get("VNX_BACKUP_ROOT", str(DEFAULT_MAIN_ROOT.parent / "AI_sys_backups")))

def _default_roots() -> Tuple[Path, Path, Path]:
    info = _get_active_env()
    main_p = Path(str(info.get("main_root") or DEFAULT_MAIN_ROOT))
    sand_p = Path(str(info.get("sandbox_root") or DEFAULT_SANDBOX_ROOT))
    backup_p = Path(os.environ.get("VNX_BACKUP_ROOT", str(main_p.parent / "AI_sys_backups")))
    return _ss_get_roots(main_p, sand_p, backup_p)

def _default_state_file(roots: Tuple[Path, Path, Path]) -> Path:
    return _ss_resolve_state_file(roots[1], _get_state_file_path(), roots[2])

def ui_get_env_context(session: Optional[dict] = None, roots: Optional[Tuple[Path, Path, Path]] = None, state_file: Optional[Path] = None) -> Dict[str, str]:
    r = roots or _default_roots()
    sf = state_file or _default_state_file(r)
    return _ss_get_env_context(r, sf, session)

def ui_set_active_env(target_env: str, session: Optional[dict] = None, roots: Optional[Tuple[Path, Path, Path]] = None, state_file: Optional[Path] = None) -> Dict[str, str]:
    r = roots or _default_roots()
    sf = state_file or _default_state_file(r)
    _em_set_active_env(target_env)
    return _ss_set_active_env(target_env, r, sf, session)

def ui_inspect_sandbox_sync_state(roots: Optional[Tuple[Path, Path, Path]] = None, limit_files: int = 10) -> Dict[str, Any]:
    r = roots or _default_roots()
    return _ss_inspect_state(r, limit_files=limit_files)

def ui_copy_missing_files_from_main_to_sandbox(roots: Optional[Tuple[Path, Path, Path]] = None) -> Tuple[bool, str, List[str]]:
    r = roots or _default_roots()
    return _ss_copy_missing(r)

def ui_rotate_three_backups(roots: Optional[Tuple[Path, Path, Path]] = None) -> Tuple[bool, List[str]]:
    r = roots or _default_roots()
    return _ss_rotate_three(r)

def ui_promote_sandbox_to_main(roots: Optional[Tuple[Path, Path, Path]] = None, skip_quality_gate: bool = False) -> Tuple[bool, str]:
    r = roots or _default_roots()
    def _evidence() -> Dict[str, Any]:
        return build_sandbox_evidence_report(r[0], r[1], lambda d: _ss_hash_tree(d, include_ignored=False))
    res = _ss_promote(r, _remove_readonly_onerror, _evidence, format_quality_gate_blockers, skip_quality_gate=skip_quality_gate)
    if isinstance(res, tuple) and len(res) == 2:
        return bool(res[0]), str(res[1])
    text = str(res)
    return (not text.startswith("Dung day") and not text.startswith("Chan day")), text

def ui_copy_tree_full(src_dir: Path, dst_dir: Path, preserve_db: bool = True) -> Tuple[bool, str]:
    return _ss_copy_tree_full(src_dir, dst_dir, _remove_readonly_onerror, preserve_db=preserve_db)

from chat_ui.services.env_ops.snapshot_gate import create_sandbox_snapshot as _snap_create_sandbox_snapshot

def create_sandbox_snapshot(sandbox_root: Optional[Path] = None, backup_base: Optional[Path] = None, tag: str = "pre_sync", keep_versions: int = 3) -> Tuple[bool, str]:
    r = _default_roots()
    s_root = sandbox_root or r[1]
    b_root = backup_base or r[2]
    return _snap_create_sandbox_snapshot(s_root, b_root, tag=tag, keep_versions=keep_versions)

def format_sync_divergence_prompt(sync_info: Optional[Dict[str, Any]] = None) -> str:
    if not isinstance(sync_info, dict) or not sync_info:
        return ""
    missing = list(sync_info.get("missing_in_sandbox") or sync_info.get("added_sample") or [])
    modified = list(sync_info.get("modified_files") or sync_info.get("modified_sample") or [])
    drift = bool(sync_info.get("has_drift") or missing or modified)
    if not drift:
        return "Sandbox và AI_sys đang đồng bộ."
    lines = ["Phát hiện chênh lệch giữa AI_sys và AI_sys_sandbox:"]
    if missing:
        lines.append(f"- File thiếu trên Sandbox ({len(missing)}): " + ", ".join(str(x) for x in missing[:8]))
    if modified:
        lines.append(f"- File khác nội dung ({len(modified)}): " + ", ".join(str(x) for x in modified[:8]))
    return chr(10).join(lines)

def sync_main_to_sandbox(roots: Optional[Tuple[Path, Path, Path]] = None, include_snapshot: bool = True, preserve_db: bool = True) -> Tuple[bool, str]:
    r = roots or _default_roots()
    notes: List[str] = []
    if include_snapshot and r[1].exists():
        ok_snap, snap_msg = create_sandbox_snapshot(r[1], r[2], tag="pre_sync_from_main")
        notes.append(snap_msg)
        if not ok_snap:
            return False, chr(10).join(notes)
    ok_copy, copy_msg = ui_copy_tree_full(r[0], r[1], preserve_db=preserve_db)
    notes.append(copy_msg)
    return ok_copy, chr(10).join(notes)

from core_policy.sandbox_applier import apply_sandbox_write, restore_file_snapshot


def apply_sandbox_file(rel_path: str, content: str, zone: str = "vibe_sys", sandbox_root=None, ):
    root = Path(sandbox_root) if sandbox_root else _default_roots()[1]
    return apply_sandbox_write(rel_path=rel_path, content=content, zone=zone, sandbox_root=root)


def restore_sandbox_file(rel_path: str, version: int = 1, zone: str = "vibe_sys", sandbox_root=None):
    root = Path(sandbox_root) if sandbox_root else _default_roots()[1]
    return restore_file_snapshot(rel_path=rel_path, version=version, zone=zone, sandbox_root=root)
