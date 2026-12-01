# File Path: intent_router/view_adapter.py
# Module: Dieu phoi du lieu giua IntentPipelineRouter va cac Django view (index / vibe)

from __future__ import annotations

from pathlib import Path
from typing import Any, Callable

from intent_router.pipeline_order import IntentPipelineRouter, RouterContext


def _default_main_root() -> Path:
    return Path(__file__).resolve().parent.parent


def build_router(main_root: Path | None = None) -> IntentPipelineRouter:
    return IntentPipelineRouter(main_root=main_root or _default_main_root())


def route_prompt_for_view(
    prompt: str,
    active_env: str,
    ghi_tep: bool = False,
    router: IntentPipelineRouter | None = None,
    switch_env_fn: Callable[[str], Any] | None = None,
) -> dict[str, Any]:
    active_router = router or build_router()
    ctx = RouterContext(active_env=(active_env or "main").strip().lower())
    routed = active_router.route(prompt=prompt, ctx=ctx)
    steps: list[dict[str, Any]] = list(routed.get("steps") or [])
    current_env = ctx.active_env

    for step in steps:
        if step.get("intent") == "SWITCH_ENV" and step.get("target_env"):
            next_env = str(step["target_env"]).strip().lower()
            if next_env in {"main", "sandbox"} and next_env != current_env:
                if switch_env_fn is not None:
                    switch_env_fn(next_env)
                current_env = next_env
                step["env_switched_to"] = current_env

    if ghi_tep and current_env == "main":
        for step in steps:
            if step.get("intent") == "WRITE_CODE":
                step["blocked_on_main"] = True

    blocked_steps = [s for s in steps if s.get("blocked_on_main")]
    if not blocked_steps and ghi_tep and current_env == "main":
        blocked_steps = [{"step": len(steps) + 1, "query_part": prompt, "intent": "WRITE_CODE", "target_env": "main", "blocked_on_main": True}]

    ground_truth_steps = [s for s in steps if isinstance(s.get("ground_truth"), dict) and s["ground_truth"].get("found")]
    elicitation_steps = [s for s in steps if s.get("needs_elicitation")]

    return {
        "active_env": ctx.active_env,
        "effective_env": current_env,
        "steps": steps,
        "blocked_on_main": bool(blocked_steps),
        "blocked_steps": blocked_steps,
        "has_elicitation": bool(routed.get("has_elicitation") or elicitation_steps),
        "elicitation_steps": elicitation_steps,
        "ground_truth_steps": ground_truth_steps,
    }
