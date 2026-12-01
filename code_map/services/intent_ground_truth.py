# File Path: code_map/services/intent_ground_truth.py
# Module: Cau noi CodeSymbolMapService voi cac sub-intent tra cuu ma nguon

from __future__ import annotations

import logging
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

from code_map.services.symbol_map_service import CodeSymbolMapService

logger = logging.getLogger(__name__)

CODE_INTENTS: set[str] = {
    "CODE_LIST_FILES",
    "CODE_LINE_COUNT",
    "CODE_SYMBOLS_IN_FILE",
    "CODE_SYMBOL_DEF",
    "CODE_SYMBOL_USAGES",
    "CODE_COMPARE_TABULATE",
}


@dataclass
class SubIntentGroundTruth:
    intent: str
    query_part: str
    symbol_name: str = ""
    filter_term: str = ""
    found: bool = False
    facts: dict[str, Any] = field(default_factory=dict)
    warnings: list[str] = field(default_factory=list)


class MultiIntentCodeResolver:
    """Tra cuu du lieu that (ground truth) cho tung sub-intent thuoc nhom CODE_*."""

    def __init__(
        self,
        root_path: Path,
        map_service: CodeSymbolMapService | None = None,
    ) -> None:
        self.root_path = Path(root_path).resolve()
        self.map_service = map_service if map_service is not None else CodeSymbolMapService()

    def resolve_sub_intent(self, sub_intent: dict[str, Any]) -> SubIntentGroundTruth:
        intent = str(sub_intent.get("intent") or "").strip()
        query_part = str(sub_intent.get("query_part") or "").strip()
        symbol_name = str(sub_intent.get("symbol_name") or "").strip()
        filter_term = str(sub_intent.get("filter_term") or "").strip()

        if intent not in CODE_INTENTS:
            return SubIntentGroundTruth(
                intent=intent,
                query_part=query_part,
                symbol_name=symbol_name,
                filter_term=filter_term,
                found=False,
            )

        bundle = self.map_service.build_ground_truth_bundle(
            query=query_part,
            root_path=self.root_path,
            symbol_name=symbol_name,
            filter_term=filter_term,
        ).to_dict()

        found = self._evaluate_found(intent, bundle, symbol_name, filter_term)
        facts = self._extract_facts_for_intent(intent, bundle, symbol_name)

        return SubIntentGroundTruth(
            intent=intent,
            query_part=query_part,
            symbol_name=symbol_name,
            filter_term=filter_term,
            found=found,
            facts=facts,
            warnings=list(bundle.get("warnings") or []),
        )

    def _evaluate_found(
        self,
        intent: str,
        bundle: dict[str, Any],
        symbol_name: str,
        filter_term: str,
    ) -> bool:
        if intent in {"CODE_LIST_FILES", "CODE_LINE_COUNT"}:
            return len(bundle.get("files") or []) > 0
        if intent == "CODE_SYMBOLS_IN_FILE":
            return len(bundle.get("symbols_by_file") or []) > 0
        if intent == "CODE_SYMBOL_DEF":
            return len(bundle.get("definitions") or []) > 0
        if intent == "CODE_SYMBOL_USAGES":
            return len(bundle.get("references") or []) > 0
        if intent == "CODE_COMPARE_TABULATE":
            has_files = len(bundle.get("files") or []) > 0
            has_syms = bool(symbol_name) and (
                len(bundle.get("definitions") or []) > 0
                or len(bundle.get("references") or []) > 0
            )
            return has_files or has_syms
        return bool(filter_term or symbol_name)

    def _extract_facts_for_intent(
        self,
        intent: str,
        bundle: dict[str, Any],
        symbol_name: str,
    ) -> dict[str, Any]:
        if intent == "CODE_LIST_FILES":
            return {
                "files": [
                    {
                        "relative_path": f["relative_path"],
                        "extension": f["extension"],
                    }
                    for f in bundle.get("files") or []
                ]
            }
        if intent == "CODE_LINE_COUNT":
            return {
                "files": [
                    {
                        "relative_path": f["relative_path"],
                        "line_count": f["line_count"],
                        "near_or_over_limit": f["near_or_over_limit"],
                    }
                    for f in bundle.get("files") or []
                ]
            }
        if intent == "CODE_SYMBOLS_IN_FILE":
            return {"symbols_by_file": bundle.get("symbols_by_file") or []}
        if intent == "CODE_SYMBOL_DEF":
            return {
                "symbol_name": symbol_name,
                "definitions": bundle.get("definitions") or [],
            }
        if intent == "CODE_SYMBOL_USAGES":
            return {
                "symbol_name": symbol_name,
                "references": bundle.get("references") or [],
            }
        return {
            "files": bundle.get("files") or [],
            "symbols_by_file": bundle.get("symbols_by_file") or [],
            "definitions": bundle.get("definitions") or [],
            "references": bundle.get("references") or [],
            "hook_status": bundle.get("hook_status") or {},
        }