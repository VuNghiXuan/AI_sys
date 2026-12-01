# File Path: intent_router/code_map_bridge.py
# Module: Cong noi sang code_map cho nhom intent CODE_* dung chung main va sandbox

from __future__ import annotations

import logging
from pathlib import Path
from typing import Any

from code_map.services.intent_ground_truth import CODE_INTENTS, MultiIntentCodeResolver

logger = logging.getLogger(__name__)


class CodeMapBridge:
    """Cung cap ground truth tu code_map cho ca main va sandbox."""

    def __init__(self, main_root: Path, sandbox_root: Path | None = None) -> None:
        self.main_root = Path(main_root).resolve()
        self.sandbox_root = Path(sandbox_root).resolve() if sandbox_root else self.main_root

    def root_for_env(self, active_env: str) -> Path:
        if (active_env or "").strip().lower() == "sandbox":
            return self.sandbox_root
        return self.main_root

    def resolve_code_intent(self, sub_intent: dict[str, Any], active_env: str = "main") -> dict[str, Any]:
        intent = str(sub_intent.get("intent") or "").strip()
        if intent not in CODE_INTENTS:
            return {"handled": False, "found": False, "facts": {}, "warnings": []}

        target_root = self.root_for_env(active_env)
        resolver = MultiIntentCodeResolver(root_path=target_root)
        gt = resolver.resolve_sub_intent(sub_intent)
        return {
            "handled": True,
            "env": active_env,
            "root_path": str(target_root),
            "found": gt.found,
            "facts": gt.facts,
            "warnings": gt.warnings,
        }