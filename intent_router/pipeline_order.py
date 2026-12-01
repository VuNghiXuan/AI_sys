# File Path: intent_router/pipeline_order.py
# Module: Doc ngu canh, tach multi-intent, sap thu tu an toan va dieu phoi

from __future__ import annotations

import re
from dataclasses import dataclass
from pathlib import Path
from typing import Any

from code_map.services.intent_ground_truth import CODE_INTENTS
from intent_router.code_map_bridge import CodeMapBridge
from intent_router.elicitation_engine import format_elicitation_message, propose_new_intent_package
from intent_router.normalizer_alias import ConceptClassifier, build_default_classifier, normalize_vi_text

READ_INTENTS: set[str] = CODE_INTENTS | {"ENV_STATUS"}
MUTATE_INTENTS: set[str] = {"SWITCH_ENV", "WRITE_CODE"}


@dataclass
class RouterContext:
    active_env: str = "main"
    last_intent: str = ""
    last_target_file: str = ""
    pending_confirmation: dict[str, Any] | None = None


class IntentPipelineRouter:
    """Dieu phoi 4 tang: ngu canh -> kh khai niem/n-gram/alias -> tach y & thu tu an toan -> gate/elicitation."""

    def __init__(
        self,
        main_root: Path,
        sandbox_root: Path | None = None,
        classifier: ConceptClassifier | None = None,
    ) -> None:
        self.classifier = classifier or build_default_classifier()
        self.bridge = CodeMapBridge(main_root=main_root, sandbox_root=sandbox_root)

    def split_clauses(self, prompt: str) -> list[str]:
        parts = re.split(
            r"\s*(?:\n+|;|\bva\b|\broi\b|\btien the\b|\bsau do\b)\s*",
            (prompt or "").strip(),
            flags=re.IGNORECASE,
        )
        clauses = [p.strip(" ,.") for p in parts if p and p.strip(" ,.")]
        return clauses or [(prompt or "").strip()]

    def _extract_target_env(self, norm_clause: str, current_env: str) -> str:
        if "sandbox" in norm_clause:
            return "sandbox"
        if "main" in norm_clause or "ai_sys" in norm_clause:
            return "main"
        return current_env

    def _order_steps(self, steps: list[dict[str, Any]]) -> list[dict[str, Any]]:
        has_switch = any(s["intent"] == "SWITCH_ENV" for s in steps)
        if has_switch:
            return sorted(steps, key=lambda item: item["step"])

        def _rank(item: dict[str, Any]) -> tuple[int, int]:
            intent = item["intent"]
            if intent in READ_INTENTS:
                return (0, item["step"])
            if intent == "WRITE_CODE":
                return (2, item["step"])
            return (1, item["step"])

        return sorted(steps, key=_rank)

    def route(
        self,
        prompt: str,
        ctx: RouterContext | None = None,
        confidence_threshold: float = 0.5,
    ) -> dict[str, Any]:
        state = ctx or RouterContext()
        clauses = self.split_clauses(prompt)
        effective_env = state.active_env
        steps: list[dict[str, Any]] = []

        for idx, clause in enumerate(clauses, start=1):
            res = self.classifier.classify(clause)
            target_env = self._extract_target_env(res.normalized_text, effective_env)
            if res.intent == "SWITCH_ENV":
                effective_env = target_env

            blocked_on_main = (
                res.intent == "WRITE_CODE"
                and effective_env == "main"
                and target_env != "sandbox"
            )

            sub_intent: dict[str, Any] = {
                "step": idx,
                "query_part": clause,
                "intent": res.intent,
                "confidence": res.confidence,
                "action": res.action,
                "target": res.target,
                "target_env": target_env,
                "blocked_on_main": blocked_on_main,
                "candidates": res.candidates,
            }

            if res.intent in CODE_INTENTS and res.confidence >= confidence_threshold:
                sub_intent["ground_truth"] = self.bridge.resolve_code_intent(
                    sub_intent,
                    active_env=effective_env,
                )
            elif res.confidence < confidence_threshold:
                sub_intent["needs_elicitation"] = True
                sub_intent["elicitation_message"] = format_elicitation_message(clause, res.candidates)
                sub_intent["new_intent_proposal"] = propose_new_intent_package(
                    clause,
                    active_env=effective_env,
                )

            steps.append(sub_intent)

        ordered_steps = self._order_steps(steps)
        if ordered_steps:
            state.last_intent = ordered_steps[-1]["intent"]

        return {
            "active_env": state.active_env,
            "effective_env": effective_env,
            "clause_count": len(ordered_steps),
            "steps": ordered_steps,
            "has_elicitation": any(s.get("needs_elicitation") for s in ordered_steps),
        }