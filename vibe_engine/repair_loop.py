import ast
from collections.abc import Callable
from dataclasses import dataclass, field
from pathlib import Path

from vibe_engine.checks import (
    CheckResult,
    check_file_policy,
    check_symbols_and_imports,
    check_syntax_and_indent,
)
from vibe_engine.intent_bridge import build_context_slice
from vibe_engine.ollama_bridge import call_ollama_with_fallback

DEFAULT_IMPORT_MAP = {
    "Path": "from pathlib import Path",
    "json": "import json",
    "os": "import os",
}


@dataclass
class RepairSummary:
    success: bool
    attempts: int
    seen_signatures: list[str] = field(default_factory=list)
    last_error: str = ""


def _basic_fix(file_path: Path, err: CheckResult, import_map: dict[str, str]) -> bool:
    p = Path(file_path)
    src = p.read_text(encoding="utf-8")
    if err.kind == "missing_import" and err.symbol in import_map:
        stmt = import_map[err.symbol]
        if stmt not in src:
            p.write_text(stmt + "\n" + src, encoding="utf-8")
            return True
    if err.kind == "syntax" and err.line and "expected an indented block" in (err.message or ""):
        lines = src.splitlines()
        if 0 <= err.line < len(lines):
            lines.insert(err.line, "    pass")
            p.write_text("\n".join(lines) + "\n", encoding="utf-8")
            return True
    return False


def llm_repair_hook(
    file_path: Path,
    err: CheckResult,
    attempt: int,
    root_path: Path = Path("."),
    model: str = "qwen2.5-coder:7b",
    timeout: float = 3.0,
) -> bool:
    p = Path(file_path)
    src = p.read_text(encoding="utf-8")
    ctx = build_context_slice(p, focus_line=err.line or 1, radius=15, max_chars=1600)
    prompt = f"Fix ({err.kind} line {err.line}: {err.message}) try {attempt}. Valid Python only.\n{ctx}"
    cand, origin = call_ollama_with_fallback(
        prompt,
        fallback=src,
        root_path=root_path,
        model=model,
        timeout=timeout,
    )
    if origin == "fallback" or not cand or cand.strip() == src.strip():
        return False
    clean = "\n".join(
        ln for ln in cand.strip().splitlines() if not ln.strip().startswith("```")
    ).strip()
    if not clean:
        return False
    try:
        ast.parse(clean)
    except SyntaxError:
        return False
    p.write_text(clean + "\n", encoding="utf-8")
    return True


def repair_file_loop(
    file_path: Path,
    zone: str = "vibe_sys",
    max_retries: int = 3,
    import_map: dict[str, str] | None = None,
    repair_hook: Callable[[Path, CheckResult, int], bool] | None = None,
    use_llm: bool = False,
) -> RepairSummary:
    seen: list[str] = []
    amap = import_map if import_map is not None else DEFAULT_IMPORT_MAP
    for idx in range(1, max_retries + 1):
        syn = check_syntax_and_indent(file_path)
        sym = check_symbols_and_imports(file_path, known_symbols=amap) if syn.ok else syn
        pol = (
            check_file_policy(file_path, zone=zone)
            if (syn.ok and sym.ok)
            else CheckResult(ok=True, kind="policy", message="OK")
        )
        err = next((c for c in (syn, sym, pol) if not c.ok), None)
        if err is None:
            return RepairSummary(success=True, attempts=idx, seen_signatures=seen)
        sig = f"{err.kind}:{err.line}:{err.message}"
        if sig in seen:
            return RepairSummary(
                success=False,
                attempts=idx,
                seen_signatures=seen,
                last_error=f"Repeated: {sig}",
            )
        seen.append(sig)
        if repair_hook is not None:
            fixed = repair_hook(file_path, err, idx)
        else:
            fixed = _basic_fix(file_path, err, amap)
            if not fixed and use_llm:
                fixed = llm_repair_hook(file_path, err, idx)
        if not fixed:
            return RepairSummary(
                success=False,
                attempts=idx,
                seen_signatures=seen,
                last_error=sig,
            )
    return RepairSummary(
        success=False,
        attempts=max_retries,
        seen_signatures=seen,
        last_error=seen[-1] if seen else "",
    )