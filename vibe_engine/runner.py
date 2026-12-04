import shutil
from collections.abc import Callable
from dataclasses import dataclass
from pathlib import Path
from vibe_engine.checks import CheckResult
from vibe_engine.intent_bridge import VibeTargetSpec
from vibe_engine.repair_loop import RepairSummary, repair_file_loop

@dataclass
class ApplyResult:
    applied: bool
    rolled_back: bool
    backup_path: Path | None
    repair: RepairSummary

def create_sandbox_backup(file_path: Path, backup_dir: Path) -> Path:
    backup_dir.mkdir(parents=True, exist_ok=True)
    dst = backup_dir / f"{Path(file_path).name}.bak"
    shutil.copy2(file_path, dst)
    return dst

def apply_and_verify_vibe_change(
    spec: VibeTargetSpec,
    backup_dir: Path,
    max_retries: int = 3,
    repair_hook: Callable[[Path, CheckResult, int], bool] | None = None,
    use_llm: bool = False,
) -> ApplyResult:
    target = Path(spec.target_file)
    bak = create_sandbox_backup(target, backup_dir)
    rep = repair_file_loop(
        target,
        zone=spec.zone,
        max_retries=max_retries,
        repair_hook=repair_hook,
        use_llm=use_llm,
    )
    if not rep.success:
        shutil.copy2(bak, target)
        return ApplyResult(applied=False, rolled_back=True, backup_path=bak, repair=rep)
    return ApplyResult(applied=True, rolled_back=False, backup_path=bak, repair=rep)