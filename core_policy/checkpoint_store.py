from __future__ import annotations
import datetime, json, logging, os, tempfile, uuid
from pathlib import Path
from typing import Any, Dict, List, Optional

logger = logging.getLogger(__name__)
FINAL_CONFIRM_WORDS = ("chay tiep", "xac nhan", "dong y", "ok", "chot")
VALID_ZONES = ("vibe_sys", "vibe_customer")
DEFAULT_ZONE = "vibe_sys"
DEFAULT_MAX_CHECKPOINTS = 5

def normalize_zone(zone: Optional[str]) -> str:
    z = (zone or "").strip().lower()
    return z if z in VALID_ZONES else DEFAULT_ZONE

def get_checkpoint_file(default_file: Optional[Path] = None) -> Path:
    env_override = (os.environ.get("VNX_CHECKPOINT_FILE") or "").strip()
    if env_override:
        return Path(env_override)
    return default_file if default_file is not None else (Path(__file__).resolve().parents[1] / "config" / "sandbox_checkpoint.json")

def atomic_write_json(target_file: Path, data: Dict[str, Any]) -> None:
    target_file.parent.mkdir(parents=True, exist_ok=True)
    serialized = json.dumps(data, ensure_ascii=False, indent=2)
    fd, tmp_name = tempfile.mkstemp(prefix=".ckpt_", suffix=".tmp", dir=str(target_file.parent))
    tmp_path = Path(tmp_name)
    try:
        with os.fdopen(fd, "w", encoding="utf-8") as handle:
            handle.write(serialized); handle.flush(); os.fsync(handle.fileno())
        os.replace(str(tmp_path), str(target_file))
    except Exception:
        logger.error("Loi ghi nguyen tu file checkpoint %s", target_file, exc_info=True)
        if tmp_path.exists():
            try: tmp_path.unlink()
            except OSError: pass
        raise
def _load_raw_store(default_file: Optional[Path] = None) -> Dict[str, Any]:
    ckpt_file = get_checkpoint_file(default_file)
    if not ckpt_file.exists(): return {"active_zone": DEFAULT_ZONE, "zones": {"vibe_sys": [], "vibe_customer": []}}
    try: raw = json.loads(ckpt_file.read_text(encoding="utf-8"))
    except Exception:
        logger.warning("Khong doc duoc file checkpoint %s", ckpt_file, exc_info=True)
        return {"active_zone": DEFAULT_ZONE, "zones": {"vibe_sys": [], "vibe_customer": []}}
    if not isinstance(raw, dict): return {"active_zone": DEFAULT_ZONE, "zones": {"vibe_sys": [], "vibe_customer": []}}
    zones = raw.get("zones") if isinstance(raw.get("zones"), dict) else {}
    out_zones = {z: list(zones.get(z) or []) for z in VALID_ZONES}
    if raw.get("status") in ("interrupted", "awaiting_choice", "awaiting_final_confirm") and not any(out_zones.values()):
        z = normalize_zone((raw.get("extra_context") or {}).get("zone") if isinstance(raw.get("extra_context"), dict) else raw.get("zone"))
        item = dict(raw); item["zone"] = z; item.setdefault("id", uuid.uuid4().hex[:8])
        item.setdefault("stopping_point", raw.get("summary") or ""); item.setdefault("next_step", raw.get("next_step_summary") or "")
        out_zones[z] = [item]
    return {"active_zone": normalize_zone(raw.get("active_zone")), "zones": out_zones}

def list_zone_checkpoints(zone: Optional[str] = None, default_file: Optional[Path] = None) -> List[Dict[str, Any]]:
    st = _load_raw_store(default_file); z = normalize_zone(zone or st.get("active_zone"))
    return [c for c in st["zones"].get(z, []) if isinstance(c, dict) and c.get("status") in ("interrupted", "awaiting_choice", "awaiting_final_confirm")]

def load_checkpoint(default_file: Optional[Path] = None, zone: Optional[str] = None) -> Optional[Dict[str, Any]]:
    st = _load_raw_store(default_file); z = normalize_zone(zone or st.get("active_zone"))
    for cand in (z, *(x for x in VALID_ZONES if x != z)):
        arr = [c for c in st["zones"].get(cand, []) if isinstance(c, dict) and c.get("status") in ("interrupted", "awaiting_choice", "awaiting_final_confirm")]
        if arr: return arr[-1]
    return None

def _write_store(st: Dict[str, Any], default_file: Optional[Path] = None) -> None:
    latest = None
    for z in (st.get("active_zone"), *VALID_ZONES):
        arr = st["zones"].get(normalize_zone(z)) or []
        if arr: latest = arr[-1]; break
    out: Dict[str, Any] = {"active_zone": normalize_zone(st.get("active_zone")), "zones": st["zones"]}
    if latest:
        for k in ("status", "reason", "created_at", "updated_at", "summary", "stopping_point", "next_step", "next_step_summary", "completed_items", "touched_files", "extra_context", "zone", "id"):
            if k in latest: out[k] = latest[k]
    atomic_write_json(get_checkpoint_file(default_file), out)

def clear_checkpoint(default_file: Optional[Path] = None, zone: Optional[str] = None) -> bool:
    cf = get_checkpoint_file(default_file)
    if zone is None:
        if not cf.exists(): return False
        try: cf.unlink(); return True
        except Exception: logger.error("Loi xoa checkpoint %s", cf, exc_info=True); return False
    st = _load_raw_store(default_file); z = normalize_zone(zone)
    if not st["zones"].get(z): return False
    st["zones"][z] = []; _write_store(st, default_file); return True

def should_save_checkpoint_on_leave(has_sandbox_changes: bool = False, has_unfinished_work: bool = False, default_file: Optional[Path] = None, zone: Optional[str] = None) -> bool:
    if has_sandbox_changes or has_unfinished_work: return True
    ck = load_checkpoint(default_file, zone=zone)
    return bool(ck and (ck.get("next_step_summary") or ck.get("next_step") or ck.get("completed_items")))

def resolve_zone_max_checkpoints(zone: str, sandbox_root=None) -> int:
    z = normalize_zone(zone)
    try:
        cfg = load_zones_config(sandbox_root=sandbox_root)
        return max(1, int((cfg.get("zones") or {}).get(z, {}).get("max_checkpoints", DEFAULT_MAX_CHECKPOINTS)))
    except Exception:
        return DEFAULT_MAX_CHECKPOINTS


def restore_checkpoint(checkpoint_id=None, default_file=None, zone=None, sandbox_root=None):
    st = _load_raw_store(default_file)
    z = normalize_zone(zone or st.get("active_zone"))
    arr = [
        c for c in st["zones"].get(z, [])
        if isinstance(c, dict) and c.get("status") in ("interrupted", "awaiting_choice", "awaiting_final_confirm")
    ]
    if not arr:
        return None
    picked = next(
        (c for c in arr if checkpoint_id and str(c.get("id")) == str(checkpoint_id).strip()),
        arr[-1],
    )
    picked["status"] = "awaiting_final_confirm"
    picked["updated_at"] = datetime.datetime.now().isoformat(timespec="seconds")
    st["active_zone"] = z
    st["zones"][z] = [c for c in st["zones"][z] if c.get("id") != picked.get("id")] + [picked]
    _write_store(st, default_file)
    return picked


def save_checkpoint(reason: str = "leave_sandbox", summary: str = "", completed_items: Optional[List[str]] = None, next_step_summary: str = "", touched_files: Optional[List[str]] = None, extra_context: Optional[Dict[str, Any]] = None, default_file: Optional[Path] = None, zone: Optional[str] = None, stopping_point: str = "", max_checkpoints: Optional[int] = None, sandbox_root: Optional[Path] = None) -> Dict[str, Any]:
    z = normalize_zone(zone or ((extra_context or {}).get("zone") if isinstance(extra_context, dict) else None))
    lim = max(1, int(max_checkpoints)) if max_checkpoints is not None else resolve_zone_max_checkpoints(z, sandbox_root=sandbox_root)
    st = _load_raw_store(default_file); st["active_zone"] = z
    ex = st["zones"][z][-1] if st["zones"][z] else {}; now = datetime.datetime.now().isoformat(timespec="seconds")
    stop_pt = stopping_point.strip() or summary.strip() or ex.get("stopping_point") or "Tam dung tren SANDBOX."
    nxt = next_step_summary.strip() or ex.get("next_step_summary") or "Tiep tuc thuc hien phan viec con lai tren AI_sys_sandbox."
    entry: Dict[str, Any] = {"id": uuid.uuid4().hex[:8], "zone": z, "status": "awaiting_choice", "reason": reason, "created_at": ex.get("created_at") or now, "updated_at": now, "summary": summary.strip() or ex.get("summary") or "Dang lam do tren AI_sys_sandbox.", "stopping_point": stop_pt, "next_step": nxt, "next_step_summary": nxt, "completed_items": list(dict.fromkeys((ex.get("completed_items") or []) + (completed_items or []))), "touched_files": list(dict.fromkeys((ex.get("touched_files") or []) + (touched_files or []))), "extra_context": extra_context if extra_context is not None else (ex.get("extra_context") or {})}
    arr = list(st["zones"][z]) + [entry]
    st["zones"][z] = arr[-lim:] if len(arr) > lim else arr
    _write_store(st, default_file); return entry

def set_checkpoint_stage(stage: str, default_file: Optional[Path] = None, zone: Optional[str] = None) -> Optional[Dict[str, Any]]:
    st = _load_raw_store(default_file); z = normalize_zone(zone or st.get("active_zone"))
    if not st["zones"].get(z): return None
    st["zones"][z][-1]["status"] = stage; st["zones"][z][-1]["updated_at"] = datetime.datetime.now().isoformat(timespec="seconds")
    _write_store(st, default_file); return st["zones"][z][-1]
