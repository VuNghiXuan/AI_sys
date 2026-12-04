from __future__ import annotations
import hashlib, json, logging, os, shutil
from pathlib import Path
from typing import Any, Callable, Dict, List, Optional, Tuple

logger = logging.getLogger(__name__)
IGNORED_SYNC_PARTS = {".git", "__pycache__", ".venv", "venv", ".idea", ".vscode"}
IGNORED_SYNC_FILES = {"db.sqlite3", "db.sqlite3-journal", "db.sqlite3-wal", "db.sqlite3-shm"}

def should_ignore_sync_path(rel_posix: str) -> bool:
    clean = rel_posix.strip('/').replace('\\', '/')
    if not clean:
        return False
    if set(clean.split("/")) & IGNORED_SYNC_PARTS:
        return True
    fname = clean.split("/")[-1]
    return fname in IGNORED_SYNC_FILES or fname.endswith(".pyc")

def get_roots(default_main: Path, default_sandbox: Path, default_backup: Path) -> Tuple[Path, Path, Path]:
    main_root = Path(os.environ.get("VNX_MAIN_ROOT") or os.environ.get("AI_SYS_MAIN_ROOT") or default_main)
    sandbox_root = Path(os.environ.get("VNX_SANDBOX_ROOT") or os.environ.get("AI_SYS_SANDBOX_ROOT") or default_sandbox)
    backup_base = Path(os.environ.get("VNX_BACKUP_ROOT") or default_backup)
    return main_root, sandbox_root, backup_base

def resolve_state_file(base_dir: Path, config_state_file: Path, backup_base: Path) -> Path:
    custom_state = (os.environ.get("VNX_ENV_STATE_FILE") or "").strip()
    return Path(custom_state) if custom_state else (config_state_file if (base_dir / "config").exists() else (backup_base / "env_state.json"))

def hash_tree(root_dir: Path, include_ignored: bool = False) -> Dict[str, str]:
    hashes: Dict[str, str] = {}
    if not root_dir.exists():
        return hashes
    for root, dirs, files in os.walk(root_dir):
        root_p = Path(root)
        if not include_ignored:
            dirs[:] = [d for d in dirs if not should_ignore_sync_path(str((root_p / d).relative_to(root_dir)).replace('\\', '/'))]
        for name in files:
            file_path = root_p / name
            if not file_path.is_file():
                continue
            rel = str(file_path.relative_to(root_dir)).replace('\\', '/')
            if not include_ignored and should_ignore_sync_path(rel):
                continue
            try:
                hashes[rel] = hashlib.sha256(file_path.read_bytes()).hexdigest()[:12]
            except OSError:
                hashes[rel] = f"err:{file_path.stat().st_size if file_path.exists() else 0}"
        for dname in dirs:
            rel_dir = str((root_p / dname).relative_to(root_dir)).replace('\\', '/') + "/"
            if not include_ignored and should_ignore_sync_path(rel_dir.rstrip("/")):
                continue
            if not any(k.startswith(rel_dir) for k in hashes):
                hashes.setdefault(f"__empty_dir__:{rel_dir}", "dir")
    return hashes

def inspect_sandbox_sync_state(roots: Tuple[Path, Path, Path], limit_files: int = 10) -> Dict[str, Any]:
    main_root, sandbox_root, _ = roots
    if not sandbox_root.exists() or not any(sandbox_root.iterdir()):
        return {"state": "missing_or_empty", "main_root": str(main_root), "sandbox_root": str(sandbox_root), "different_count": 0, "missing_in_sandbox_count": 0, "extra_in_sandbox_count": 0, "different_sample": [], "missing_sample": [], "extra_sample": []}
    main_map, sand_map = hash_tree(main_root), hash_tree(sandbox_root)
    extra = sorted(set(sand_map) - set(main_map))
    missing = sorted(set(main_map) - set(sand_map))
    different = sorted(k for k in (set(main_map) & set(sand_map)) if main_map[k] != sand_map[k])
    return {"state": "diverged" if (missing or different) else "in_sync", "main_root": str(main_root), "sandbox_root": str(sandbox_root), "different_count": len(different), "missing_in_sandbox_count": len(missing), "extra_in_sandbox_count": len(extra), "different_sample": different[:limit_files], "missing_sample": missing[:limit_files], "extra_sample": extra[:limit_files]}
def copy_missing_files_from_main_to_sandbox(roots: Tuple[Path, Path, Path]) -> Tuple[bool, str, List[str]]:
    main_root, sandbox_root, _ = roots
    if not main_root.exists():
        return False, f"Khong tim thay thu muc MAIN: {main_root}", []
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
            rel = str(src_file.relative_to(main_root)).replace('\\', '/')
            if should_ignore_sync_path(rel):
                continue
            dst_file = sandbox_root / rel
            if not dst_file.exists():
                dst_file.parent.mkdir(parents=True, exist_ok=True)
                shutil.copy2(src_file, dst_file)
                copied.append(rel)
    if not copied:
        return True, "SANDBOX da co du moi file hien co tren MAIN (khong co file thieu can chep bu).", []
    preview = ", ".join(copied[:8]) + ("..." if len(copied) > 8 else "")
    return True, f"Da chep bu {len(copied)} file thieu tu MAIN sang SANDBOX ({preview}).", copied

def get_env_context(roots: Tuple[Path, Path, Path], state_file: Path, session: Optional[dict] = None) -> Dict[str, str]:
    main_root, sandbox_root, backup_base = roots
    active = "main"
    if state_file.exists():
        try:
            raw = json.loads(state_file.read_text(encoding="utf-8"))
            if raw.get("active_env") in ("main", "sandbox"):
                active = raw["active_env"]
        except Exception:
            logger.warning("Khong doc duoc file trang thai %s", state_file, exc_info=True)
    elif session and session.get("active_env") in ("main", "sandbox"):
        active = session["active_env"]
    return {"active_env": active, "active_root": str(sandbox_root if active == "sandbox" else main_root), "main_root": str(main_root), "sandbox_root": str(sandbox_root), "backup_root": str(backup_base), "state_file": str(state_file)}

def set_active_env(target_env: str, roots: Tuple[Path, Path, Path], state_file: Path, session: Optional[dict] = None) -> Dict[str, str]:
    main_root, sandbox_root, _ = roots
    normalized = "sandbox" if target_env.strip().lower() in ("sandbox", "ai_sys_sandbox") else "main"
    active_root = str(sandbox_root if normalized == "sandbox" else main_root)
    state_file.parent.mkdir(parents=True, exist_ok=True)
    state_file.write_text(json.dumps({"active_env": normalized, "active_root": active_root}, ensure_ascii=False, indent=2), encoding="utf-8")
    if session is not None:
        session["active_env"] = normalized
    return get_env_context(roots, state_file, session)
def copy_tree_full(src_dir: Path, dst_dir: Path, remove_readonly_onerror: Any, preserve_db: bool = True) -> Tuple[bool, str]:
    src_p = Path(src_dir)
    dst_p = Path(dst_dir)
    if not src_p.exists():
        return False, f'Missing source: {src_p}'
    skip_top = {'.venv', 'venv'}
    db_names = {'db.sqlite3', 'db.sqlite3-journal', 'db.sqlite3-wal', 'db.sqlite3-shm'}
    db_path = dst_p / 'db.sqlite3'
    db_bytes = db_path.read_bytes() if (preserve_db and db_path.is_file()) else None
    dst_p.mkdir(parents=True, exist_ok=True)
    src_names = {e.name for e in src_p.iterdir() if e.name not in skip_top}
    for d_entry in list(dst_p.iterdir()):
        if d_entry.name in skip_top or (preserve_db and d_entry.name in db_names):
            continue
        if d_entry.name not in src_names:
            try:
                if d_entry.is_dir() and not d_entry.is_symlink():
                    shutil.rmtree(d_entry, onerror=remove_readonly_onerror)
                else:
                    d_entry.unlink(missing_ok=True)
            except OSError:
                pass
    ignore_fn = shutil.ignore_patterns('.venv', 'venv', '__pycache__')
    for s_entry in src_p.iterdir():
        if s_entry.name in skip_top or (preserve_db and s_entry.name in db_names):
            continue
        target = dst_p / s_entry.name
        if s_entry.is_dir():
            try:
                if target.exists() and not target.is_symlink() and target.name not in {'.git'}:
                    shutil.rmtree(target, onerror=remove_readonly_onerror)
                shutil.copytree(s_entry, target, symlinks=True, dirs_exist_ok=True, ignore=ignore_fn)
            except OSError:
                shutil.copytree(s_entry, target, symlinks=True, dirs_exist_ok=True, ignore=ignore_fn)
        elif s_entry.is_file():
            try:
                shutil.copy2(s_entry, target)
            except OSError:
                pass
    if preserve_db and db_bytes is not None:
        db_path.write_bytes(db_bytes)
    return True, f'Copied {src_p} -> {dst_p}'
def rotate_three_backups(roots: Tuple[Path, Path, Path]) -> Tuple[bool, List[str]]:
    main_root, _, backup_base = roots
    logs: List[str] = []
    b1, b2, b3 = backup_base / "backup_01", backup_base / "backup_02", backup_base / "backup_03"
    backup_base.mkdir(parents=True, exist_ok=True)
    steps = [(b3, None, "Xoa backup_03"), (b2, b3, "backup_02 -> backup_03"), (b1, b2, "backup_01 -> backup_02")]
    for idx, (src, dst, label) in enumerate(steps, start=1):
        if src.exists():
            shutil.rmtree(src) if dst is None else shutil.move(str(src), str(dst))
            logs.append(f"{idx}. Da xu ly {label}.")
        else:
            logs.append(f"{idx}. Bo qua {label} (khong ton tai).")
    if main_root.exists():
        shutil.copytree(main_root, b1, symlinks=True)
        logs.append(f"4. Da luu 100% ban AI_sys hien tai -> {b1}.")
        return True, logs
    logs.append(f"4. Loi: Khong tim thay {main_root} de luu vao backup_01.")
    return False, logs

def promote_sandbox_to_main(roots: Tuple[Path, Path, Path], remove_readonly_onerror: Any, evidence_fn: Callable[[], Dict[str, Any]], blockers_fn: Callable[[Dict[str, Any]], str], skip_quality_gate: bool = False) -> Tuple[bool, str]:
    main_root, sandbox_root, _ = roots
    if not sandbox_root.exists():
        return False, f"Khong tim thay thu muc Sandbox: {sandbox_root}"
    if not skip_quality_gate:
        report = evidence_fn()
        if not report.get("passed_quality_gate"):
            return False, blockers_fn(report)
    ok_rot, rot_logs = rotate_three_backups(roots)
    if not ok_rot:
        return False, "Dung day sang AI_sys vi xoay vong backup loi:" + chr(10) + "".join(rot_logs)
    ok_cp, cp_msg = copy_tree_full(sandbox_root, main_root, remove_readonly_onerror, preserve_db=True)
    if not ok_cp:
        return False, chr(10).join(rot_logs) + f"{chr(10)}Loi khi day code sang AI_sys: {cp_msg}"
    return True, chr(10).join(rot_logs) + f"{chr(10)}5. Da day tu {sandbox_root} sang {main_root} thanh cong."
