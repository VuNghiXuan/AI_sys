from dataclasses import dataclass, field
from pathlib import Path

VIBE_INTENT_SCHEMAS: dict[str, dict[str, object]] = {
    "vibe.create_module": {"max_lines": 300, "needs_target_file": False, "needs_test": True},
    "vibe.edit_function": {"max_lines": 300, "needs_target_file": True, "needs_test": True},
    "vibe.fix_bug": {"max_lines": 300, "needs_target_file": True, "needs_test": True},
    "vibe.write_test": {"max_lines": 300, "needs_target_file": True, "needs_test": True},
    "vibe.split_refactor": {"max_lines": 300, "needs_target_file": True, "needs_test": True},
    "vibe.checkpoint_sync": {"max_lines": 300, "needs_target_file": False, "needs_test": False},
}

_INTENT_TARGET_SPECS: dict[str, tuple[tuple[str, ...], str, list[str]]] = {
    "vibe.create_module": (
        ("vibe_engine", "new_module.py"),
        "create_module",
        ["vibe_engine.tests", "intent_router.tests_intent_router"],
    ),
    "vibe.edit_function": (
        ("intent_router", "pipeline.py"),
        "edit_function",
        ["intent_router.tests_intent_router", "vibe_engine.tests"],
    ),
    "vibe.fix_bug": (
        ("vibe_engine", "repair_loop.py"),
        "repair_file_loop",
        ["vibe_engine.tests"],
    ),
    "vibe.write_test": (
        ("vibe_engine", "tests.py"),
        "test_ollama_fallback_classify_and_llm_repair_loop",
        ["vibe_engine.tests"],
    ),
    "vibe.split_refactor": (
        ("vibe_engine", "intent_bridge.py"),
        "resolve_vibe_target_from_intent",
        ["vibe_engine.tests", "intent_router.tests_intent_router"],
    ),
    "vibe.checkpoint_sync": (
        ("vibe_engine", "runner.py"),
        "checkpoint_sync",
        ["vibe_engine.tests"],
    ),
}


@dataclass
class VibeTargetSpec:
    zone: str
    intent_name: str
    target_file: Path
    symbol_name: str = ""
    test_labels: list[str] = field(default_factory=list)


def normalize_zone(zone: str) -> str:
    z = (zone or "vibe_sys").strip().lower()
    return z if z in ("vibe_sys", "vibe_customer") else "vibe_sys"


def resolve_vibe_intent(raw_intent: str | None) -> str:
    key = (raw_intent or "").strip().lower()
    if key in VIBE_INTENT_SCHEMAS:
        return key
    if "test" in key:
        return "vibe.write_test"
    if "fix" in key or "err" in key or "bug" in key:
        return "vibe.fix_bug"
    if "split" in key or "refactor" in key:
        return "vibe.split_refactor"
    if "create" in key or "new" in key:
        return "vibe.create_module"
    if "check" in key or "sync" in key:
        return "vibe.checkpoint_sync"
    return "vibe.edit_function"


def resolve_vibe_target_from_intent(routing_result, zone: str, root_path: Path) -> VibeTargetSpec:
    z = normalize_zone(zone)
    raw = getattr(routing_result, "intent", "vibe.edit_function") if routing_result else "vibe.edit_function"
    intent_name = resolve_vibe_intent(raw)
    rel_parts, symbol_name, test_labels = _INTENT_TARGET_SPECS.get(
        intent_name,
        (("intent_router", "pipeline.py"), "edit_function", ["intent_router.tests_intent_router"]),
    )
    target_path = Path(root_path).joinpath(*rel_parts)
    if z == "vibe_customer" and rel_parts and rel_parts[0] == "vibe_engine":
        target_path = Path(root_path) / "vibe_customer" / Path(*rel_parts[1:])
    return VibeTargetSpec(
        zone=z,
        intent_name=intent_name,
        target_file=target_path,
        symbol_name=symbol_name,
        test_labels=list(test_labels),
    )


def build_context_slice(file_path: Path, focus_line: int = 1, radius: int = 15, max_chars: int = 1600) -> str:
    p = Path(file_path)
    if not p.exists():
        return ""
    lines = p.read_text(encoding="utf-8", errors="replace").splitlines()
    start = max(0, focus_line - 1 - radius)
    end = min(len(lines), focus_line + radius)
    snippet = "\n".join(f"{i + 1}: {lines[i]}" for i in range(start, end))
    return snippet[:max_chars]


def classify_vibe_intent_with_ollama(
    query: str,
    raw_hint: str | None = None,
    root_path: Path = Path("."),
    model: str = "qwen2.5-coder:7b",
    timeout: float = 2.5,
) -> tuple[str, str]:
    from vibe_engine.ollama_bridge import call_ollama_with_fallback

    fb = resolve_vibe_intent(raw_hint or query)
    allowed = ", ".join(VIBE_INTENT_SCHEMAS.keys())
    prompt = "Pick intent from [" + allowed + "] for: " + (query or "").strip()[:240]
    out, src = call_ollama_with_fallback(
        prompt,
        fallback=fb,
        root_path=root_path,
        model=model,
        timeout=timeout,
    )
    lines = (out or "").strip().splitlines()
    cand = lines[0].strip().strip("`\"'") if lines else ""
    return (cand, src) if cand in VIBE_INTENT_SCHEMAS else (fb, f"{src}:validated")