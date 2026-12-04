import json, os, shutil, tempfile
from pathlib import Path
from core_policy.config_validator import validate_zone_patch
from core_policy.vibe_zone_config import load_zones_config, save_zones_config

DEFAULT_PREFS = {"model_strategy": "local_first", "sync_mode": "manual"}
SYNC_CANDIDATE_REL_PATHS = (
    "config/intents.json",
    "config/response_templates.json",
    "core_policy/intent_router.py",
    "core_policy/code_map.py",
    "chat_ui/templates/chat_ui/intent_templates.json",
)


def _prefs_path(sandbox_root=None):
    env_p = os.environ.get("VNX_VIBE_CENTRAL_PREFS_FILE", "").strip()
    if env_p:
        return Path(env_p)
    root = Path(sandbox_root) if sandbox_root else Path(".")
    return root / "config" / "vibe_central_prefs.json"


def _load_prefs(sandbox_root=None):
    p = _prefs_path(sandbox_root=sandbox_root)
    if not p.exists():
        return {}
    try:
        data = json.loads(p.read_text(encoding="utf-8"))
        return data if isinstance(data, dict) else {}
    except Exception:
        return {}


def _save_prefs(data, sandbox_root=None):
    p = _prefs_path(sandbox_root=sandbox_root)
    p.parent.mkdir(parents=True, exist_ok=True)
    fd, tmp_name = tempfile.mkstemp(prefix="prefs_", suffix=".tmp", dir=str(p.parent))
    try:
        with os.fdopen(fd, "w", encoding="utf-8") as fh:
            json.dump(data, fh, indent=2, ensure_ascii=False)
        os.replace(tmp_name, str(p))
        return str(p)
    except Exception:
        if os.path.exists(tmp_name):
            os.unlink(tmp_name)
        raise


def get_central_config_overview(sandbox_root=None):
    cfg = load_zones_config(sandbox_root=sandbox_root)
    zones = dict(cfg.get("zones")) if isinstance(cfg, dict) and isinstance(cfg.get("zones"), dict) else {}
    prefs = _load_prefs(sandbox_root=sandbox_root)
    merged = {}
    for zname, zdata in zones.items():
        item = dict(zdata) if isinstance(zdata, dict) else {}
        zpref = prefs.get(zname) if isinstance(prefs.get(zname), dict) else {}
        item["model_strategy"] = zpref.get("model_strategy", DEFAULT_PREFS["model_strategy"])
        item["sync_mode"] = zpref.get("sync_mode", DEFAULT_PREFS["sync_mode"])
        merged[zname] = item
    return merged


def update_zone_central_config(zone, patch, sandbox_root=None):
    errors = validate_zone_patch(zone, patch)
    if errors:
        return {"ok": False, "errors": errors}
    cfg = load_zones_config(sandbox_root=sandbox_root)
    if not isinstance(cfg, dict):
        cfg = {}
    zones = cfg.setdefault("zones", {})
    z_cfg = dict(zones.get(zone) or {})
    zone_patch = {k: v for k, v in patch.items() if k not in ("model_strategy", "sync_mode")}
    z_cfg.update(zone_patch)
    zones[zone] = z_cfg
    saved_zones = save_zones_config(cfg, sandbox_root=sandbox_root)

    prefs = _load_prefs(sandbox_root=sandbox_root)
    zpref = dict(prefs.get(zone) or {})
    for pk in ("model_strategy", "sync_mode"):
        if pk in patch:
            zpref[pk] = patch[pk]
    prefs[zone] = zpref
    saved_prefs = _save_prefs(prefs, sandbox_root=sandbox_root)

    combined = dict(z_cfg)
    combined["model_strategy"] = zpref.get("model_strategy", DEFAULT_PREFS["model_strategy"])
    combined["sync_mode"] = zpref.get("sync_mode", DEFAULT_PREFS["sync_mode"])
    return {"ok": True, "zone": zone, "config": combined, "saved": saved_zones, "prefs_saved": saved_prefs}


def sync_main_to_sandbox_summary(main_root=None, sandbox_root=None, rel_paths=None, copy_missing=True, dry_run=False):
    m_dir = Path(main_root) if main_root else Path("../AI_sys")
    s_dir = Path(sandbox_root) if sandbox_root else Path(".")
    targets = tuple(rel_paths) if rel_paths is not None else SYNC_CANDIDATE_REL_PATHS
    copied, missing_in_main, skipped_existing = [], [], []
    for rel in targets:
        src_file = m_dir / rel
        dst_file = s_dir / rel
        if not src_file.exists():
            missing_in_main.append(str(rel))
            continue
        if dst_file.exists():
            skipped_existing.append(str(rel))
            continue
        if copy_missing and not dry_run:
            dst_file.parent.mkdir(parents=True, exist_ok=True)
            shutil.copy2(src_file, dst_file)
        copied.append(str(rel))
    return {
        "ok": m_dir.exists() and s_dir.exists(),
        "main_exists": m_dir.exists(),
        "sandbox_exists": s_dir.exists(),
        "dry_run": bool(dry_run),
        "copied_missing": copied,
        "skipped_existing": skipped_existing,
        "missing_in_main": missing_in_main,
    }
