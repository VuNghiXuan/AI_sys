from __future__ import annotations

from dataclasses import dataclass, field
from pathlib import Path
from types import SimpleNamespace
from typing import Any

from .elicitation import ElicitationPrompt, build_elicitation, handle_follow_up_reply
from .normalizer import ScoredCandidate, normalize_query, split_sub_queries

_VIBE_MUTATING_INTENTS = frozenset({
    "vibe.create_module",
    "vibe.edit_function",
    "vibe.fix_bug",
    "vibe.write_test",
    "vibe.split_refactor",
})


@dataclass
class IntentRoutingResult:
    raw_text: str
    intent_code: str
    branch: str = "read"
    confidence: float = 0.0
    zone: str = "vibe_sys"
    candidates: list[ScoredCandidate] = field(default_factory=list)
    elicitation: ElicitationPrompt | None = None
    sub_queries: list[str] = field(default_factory=list)
    action_result: dict[str, Any] = field(default_factory=dict)
    context_summary: str = ""


def _call_bridge(fn_name: str, *args, **kwargs):
    try:
        from . import bridge as _b
        fn = getattr(_b, fn_name, None)
        if callable(fn):
            return fn(*args, **kwargs)
    except Exception:
        pass
    return {"ok": False, "reason": "BRIDGE_UNAVAILABLE"}


def _classify_vibe_safe(raw_text: str, intent_code: str, root: Path) -> tuple[str, str]:
    try:
        import os
        from vibe_engine.intent_bridge import classify_vibe_intent_with_ollama
        try:
            timeout = float(os.environ.get("VIBE_LLM_TIMEOUT", "20.0"))
        except ValueError:
            timeout = 20.0
        return classify_vibe_intent_with_ollama(
            query=raw_text or "",
            raw_hint=intent_code,
            root_path=root,
            timeout=timeout,
        )
    except Exception as exc:
        return intent_code, f"error:{type(exc).__name__}"


def _apply_vibe_safe(
    vibe_intent: str,
    zone: str,
    root: Path,
    backup_dir: Path | None,
    use_vibe_llm: bool,
) -> dict[str, Any]:
    try:
        from vibe_engine.intent_bridge import resolve_vibe_target_from_intent
        from vibe_engine.runner import apply_and_verify_vibe_change

        spec = resolve_vibe_target_from_intent(
            SimpleNamespace(intent=vibe_intent),
            zone=zone,
            root_path=root,
        )
        if not spec.target_file.exists():
            return {"applied": False, "skipped": "missing_target", "target": str(spec.target_file)}
        bak_root = backup_dir or (root / ".vibe_backups" / zone)
        res = apply_and_verify_vibe_change(
            spec=spec,
            backup_dir=bak_root,
            max_retries=2,
            repair_hook=None,
        )
        return {
            "applied": res.applied,
            "rolled_back": res.rolled_back,
            "backup_path": str(res.backup_path) if res.backup_path else None,
            "repair_success": res.repair.success,
            "target": str(spec.target_file),
            "use_vibe_llm": use_vibe_llm,
        }
    except Exception as exc:
        return {"applied": False, "error": f"{type(exc).__name__}: {exc}"}


def route_intent_query(
    raw_text: str,
    zone: str = "vibe_sys",
    root_path: Path | None = None,
    token_budget: int = 800,
    alias_path: Path | None = None,
    follow_up_reply: str | None = None,
    require_2c: bool = False,
    use_vibe_llm: bool = False,
    apply_vibe_changes: bool = False,
    backup_dir: Path | None = None,
) -> IntentRoutingResult:
    root = Path(root_path or Path.cwd())
    norm = normalize_query(raw_text or "", zone=zone, alias_path=alias_path)
    cands = list(getattr(norm, "candidates", []) or [])
    intent_code = getattr(norm, "intent_code", "UNKNOWN_CODE_INTENT")
    branch = getattr(norm, "branch", "read")
    conf = float(getattr(norm, "confidence", 0.0) or 0.0)
    subs = split_sub_queries(raw_text or "")
    if follow_up_reply:
        fu = handle_follow_up_reply(follow_up_reply, cands, raw_text or "", alias_path=alias_path)
        if fu and fu.resolved_intent:
            intent_code = fu.resolved_intent
            conf = max(conf, 0.85)
    vibe_origin = ""
    if use_vibe_llm or intent_code.startswith("vibe.") or intent_code == "UNKNOWN_CODE_INTENT":
        classified, vibe_origin = _classify_vibe_safe(raw_text or "", intent_code, root)
        if intent_code.startswith("vibe.") or use_vibe_llm:
            intent_code = classified
    el = build_elicitation(intent_code, conf, raw_text or "", cands, require_2c=require_2c)
    act: dict[str, Any] = {}
    if not el.needs_elicitation:
        if intent_code in ("KNOWLEDGE_QUERY", "VIBE_RULE_LOOKUP"):
            act = _call_bridge("query_knowledge_hook", raw_text or "", kind="vibe_rule" if intent_code == "VIBE_RULE_LOOKUP" else "knowledge", zone=zone)
        elif branch == "write":
            act = _call_bridge("execute_write_branch", intent_code, {"root_path": str(root)}, zone=zone)
        else:
            act = _call_bridge("execute_read_branch", intent_code, {"root_path": str(root)}, zone=zone)
        if vibe_origin:
            act["vibe_origin"] = vibe_origin
        if apply_vibe_changes and intent_code in _VIBE_MUTATING_INTENTS:
            act["vibe_apply"] = _apply_vibe_safe(intent_code, zone, root, backup_dir, use_vibe_llm)
    max_chars = max(120, int(token_budget or 800) * 4)
    summary = f"intent={intent_code} branch={branch} zone={zone} subs={len(subs)}"[:max_chars]
    return IntentRoutingResult(
        raw_text=raw_text or "",
        intent_code=intent_code,
        branch=branch,
        confidence=conf,
        zone=zone,
        candidates=cands,
        elicitation=el,
        sub_queries=subs,
        action_result=act,
        context_summary=summary,
    )