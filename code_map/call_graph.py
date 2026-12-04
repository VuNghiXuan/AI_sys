from __future__ import annotations
import ast
from dataclasses import dataclass, field
from pathlib import Path

@dataclass
class CallerMatch:
    file_path: str
    line: int
    kind: str
    snippet: str

@dataclass
class DependencySummary:
    file_path: str
    imports: list[str] = field(default_factory=list)
    imported_by: list[str] = field(default_factory=list)

def read_line_slice(file_path: str | Path, start_line: int, end_line: int, context_lines: int = 0) -> list[tuple[int, str]]:
    p = Path(file_path)
    if not p.exists() or not p.is_file():
        return []
    raw = p.read_text(encoding="utf-8", errors="replace").splitlines()
    if not raw:
        return []
    pad = max(0, int(context_lines))
    lo = max(1, int(start_line) - pad)
    hi = min(len(raw), max(lo, int(end_line) + pad))
    return [(idx, raw[idx - 1]) for idx in range(lo, hi + 1)]

def _ast_hits_in_file(tree: ast.AST, target: str) -> list[tuple[int, str]]:
    hits: list[tuple[int, str]] = []
    leaf = [x for x in target.split(".") if x][-1]
    for node in ast.walk(tree):
        lineno = getattr(node, "lineno", 0) or 0
        if lineno <= 0:
            continue
        if isinstance(node, ast.Import):
            for alias in node.names:
                if alias.name == target or alias.name.endswith("." + leaf) or alias.asname == leaf:
                    hits.append((lineno, "import"))
        elif isinstance(node, ast.ImportFrom):
            mod = node.module or ""
            for alias in node.names:
                full = f"{mod}.{alias.name}" if mod else alias.name
                if full == target or alias.name == leaf or alias.asname == leaf:
                    hits.append((lineno, "from_import"))
        elif isinstance(node, ast.Call):
            fn = node.func
            if isinstance(fn, ast.Name) and fn.id == leaf:
                hits.append((lineno, "call"))
            elif isinstance(fn, ast.Attribute) and fn.attr == leaf:
                hits.append((lineno, "attr_call"))
        elif isinstance(node, ast.Attribute) and node.attr == leaf:
            hits.append((lineno, "attr_ref"))
        elif isinstance(node, ast.Name) and node.id == leaf:
            hits.append((lineno, "name_ref"))
    seen: set[tuple[int, str]] = set()
    out: list[tuple[int, str]] = []
    for item in sorted(hits, key=lambda x: (x[0], x[1])):
        if item not in seen:
            seen.add(item)
            out.append(item)
    return out

def find_symbol_callers(py_files: list[tuple[str, Path]], symbol_name: str, limit: int = 30, include_refs: bool = True) -> list[CallerMatch]:
    needle = (symbol_name or "").strip()
    if not needle or limit <= 0:
        return []
    kinds = {"call", "attr_call", "import", "from_import"} if not include_refs else {"call", "attr_call", "import", "from_import", "attr_ref", "name_ref"}
    matches: list[CallerMatch] = []
    for rel_path, full_path in sorted(py_files, key=lambda item: item[0]):
        try:
            raw_src = full_path.read_text(encoding="utf-8", errors="replace")
            tree = ast.parse(raw_src, filename=rel_path)
        except (OSError, SyntaxError):
            continue
        lines = raw_src.splitlines()
        for lineno, kind in _ast_hits_in_file(tree, needle):
            if kind not in kinds:
                continue
            snip = lines[lineno - 1].strip() if 1 <= lineno <= len(lines) else ""
            matches.append(CallerMatch(file_path=rel_path, line=lineno, kind=kind, snippet=snip))
            if len(matches) >= limit:
                return matches
    return matches

def build_dependency_summary(target_rel: str, repo_map: dict[str, object]) -> DependencySummary:
    rec = repo_map.get(target_rel)
    if rec is None:
        return DependencySummary(file_path=target_rel)
    imports = sorted(set(getattr(rec, "imports", []) or []))
    imported_by = sorted(set(getattr(rec, "imported_by", []) or []))
    return DependencySummary(file_path=target_rel, imports=imports, imported_by=imported_by)
