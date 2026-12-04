
import json
import logging
import os
import tempfile
from pathlib import Path
from typing import Any, Dict, Optional

logger = logging.getLogger(__name__)
VALID_ZONES = ("vibe_sys", "vibe_customer")
DEFAULT_ZONE = "vibe_sys"
DEFAULT_MAX_CKPT = 5
SHARED_MAIN_INTENT_RATIO = 0.9
SYSTEM_ONLY_PACKAGES = {"pytest"}
SYS_EXECUTION_INTENTS = (
    "analyze_and_write_tc",
    "add_or_edit_code",
    "run_tests",
    "deploy_to_ops",
    "update_system",
)


def default_zones_config(sandbox_root: Optional[Path] = None) -> Dict[str, Any]:
    base = Path(sandbox_root) if sandbox_root else Path(__file__).resolve().parents[1]
    return {
        "active_zone": DEFAULT_ZONE,
        "inherit_main_ratio": SHARED_MAIN_INTENT_RATIO,
        "zones": {
            "vibe_sys": {
                "workspace": str(base / "zones" / "vibe_sys"),
                "env_name": "venv_vibe_sys",
                "packages": ["django", "pytest"],
                "max_checkpoints": DEFAULT_MAX_CKPT,
                "sys_execution_intents": list(SYS_EXECUTION_INTENTS),
            },
            "vibe_customer": {
                "workspace": str(base / "zones" / "vibe_customer"),
                "env_name": "venv_vibe_customer",
                "packages": ["requests"],
                "max_checkpoints": DEFAULT_MAX_CKPT,
                "sys_execution_intents": [],
            },
        },
    }


def get_zones_config_file(default_file: Optional[Path] = None) -> Path:
    env_ov = (os.environ.get("VNX_VIBE_ZONES_FILE") or "").strip()
    if env_ov:
        return Path(env_ov)
    return default_file if default_file is not None else (
        Path(__file__).resolve().parents[1] / "config" / "vibe_zones.json"
    )

def _atomic_write(target: Path, data: Dict[str, Any]) -> None:
    target.parent.mkdir(parents=True, exist_ok=True)
    raw = json.dumps(data, ensure_ascii=False, indent=2)
    fd, tmp_name = tempfile.mkstemp(prefix=".vz_", suffix=".tmp", dir=str(target.parent))
    tp = Path(tmp_name)
    try:
        with os.fdopen(fd, "w", encoding="utf-8") as fh:
            fh.write(raw)
            fh.flush()
            os.fsync(fh.fileno())
        os.replace(str(tp), str(target))
    except Exception:
        logger.error("Loi ghi nguyen tu %s", target, exc_info=True)
        if tp.exists():
            try:
                tp.unlink()
            except OSError:
                pass
        raise


def validate_zones_config(cfg: Dict[str, Any], sandbox_root: Optional[Path] = None) -> Dict[str, Any]:
    base = default_zones_config(sandbox_root)
    if not isinstance(cfg, dict):
        raise ValueError("Cau hinh phan khu phai la dict.")
    active = str(cfg.get("active_zone") or base["active_zone"]).strip().lower()
    if active not in VALID_ZONES:
        raise ValueError(f"Phan khu khong hop le: {active}")
    in_z = cfg.get("zones") if isinstance(cfg.get("zones"), dict) else {}
    out_z: Dict[str, Any] = {}
    for z in VALID_ZONES:
        zb = dict(base["zones"][z])
        zi = in_z.get(z) if isinstance(in_z.get(z), dict) else {}
        mc = int(zi.get("max_checkpoints", zb["max_checkpoints"]))
        if mc < 1:
            raise ValueError(f"max_checkpoints cua {z} phai >= 1")
        pr = zi.get("packages", zb["packages"])
        if not isinstance(pr, list):
            raise ValueError(f"packages cua {z} phai la list")
        pkgs = [str(x).strip() for x in pr if str(x).strip()]
        if z == "vibe_customer" and any(pk.lower() in SYSTEM_ONLY_PACKAGES for pk in pkgs):
            raise ValueError("vibe_customer khong keo goi dac thu he thong")
        out_z[z] = {
            "workspace": str(zi.get("workspace") or zb["workspace"]).strip(),
            "env_name": str(zi.get("env_name") or zb["env_name"]).strip(),
            "packages": pkgs,
            "max_checkpoints": mc,
            "sys_execution_intents": list(zb["sys_execution_intents"]) if z == "vibe_sys" else [],
        }
    return {"active_zone": active, "inherit_main_ratio": SHARED_MAIN_INTENT_RATIO, "zones": out_z}


def load_zones_config(default_file: Optional[Path] = None, sandbox_root: Optional[Path] = None) -> Dict[str, Any]:
    cf = get_zones_config_file(default_file)
    base = default_zones_config(sandbox_root)
    if not cf.exists():
        return base
    try:
        return validate_zones_config(json.loads(cf.read_text(encoding="utf-8")), sandbox_root=sandbox_root)
    except Exception:
        logger.warning("Cau hinh loi, dung mac dinh", exc_info=True)
        return base


def save_zones_config(cfg: Dict[str, Any], default_file: Optional[Path] = None, sandbox_root: Optional[Path] = None) -> Dict[str, Any]:
    val = validate_zones_config(cfg, sandbox_root=sandbox_root)
    _atomic_write(get_zones_config_file(default_file), val)
    return val
