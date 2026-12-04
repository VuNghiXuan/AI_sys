# ============================================================================
# File Path: code_map/context_builder.py
# Module: Bounded Related-File Selector And Compact AI Context Builder
# Linked Files: core_policy/loader.py,
#               core_policy/budget.py,
#               code_map/scanner.py,
#               code_map/sitter_index.py
# Purpose: Filter target and related files under file_limits and token
#          budgets, extracting a compact map and snippets instead of full files.
# ============================================================================

from __future__ import annotations

import logging
from dataclasses import dataclass, field
from pathlib import Path

from core_policy.budget import estimate_tokens
from core_policy.loader import FileLimitConfig, load_routing_policy

from .sitter_index import FileIndexRecord, build_repo_map

logger = logging.getLogger(__name__)


@dataclass
class CodeContextBundle:
    """Compact context for the LLM with token stats and file list."""

    compact_map: str
    code_snippets: str
    target_files: list[str] = field(default_factory=list)
    related_files: list[str] = field(default_factory=list)
    estimated_tokens: int = 0


def _extract_keywords(query: str) -> list[str]:
    """Extract meaningful keyword phrases from the query to match files/symbols."""
    cleaned = "".join(ch.lower() if (ch.isalnum() or ch in "_./-") else " " for ch in query)
    return [tok for tok in cleaned.split() if len(tok) >= 2]


def _score_file_match(record: FileIndexRecord, tokens: list[str]) -> int:
    """Compute match score between a file record and query tokens."""
    if not tokens:
        return 0
    path_lower = record.path.lower()
    score = 0
    for tok in tokens:
        if tok in path_lower:
            score += 4
        for sym in record.symbols:
            if tok in sym.name.lower():
                score += 3
    return score


def _extract_line_slice(full_path: Path, start_line: int, end_line: int, max_lines: int = 45) -> str:
    """Read a bounded line range with line numbers for compact context."""
    try:
        lines = full_path.read_text(encoding="utf-8", errors="ignore").splitlines()
    except OSError:
        return ""
    if not lines:
        return ""
    start_idx = max(0, start_line - 1)
    end_idx = min(len(lines), max(start_idx + 1, end_line), start_idx + max_lines)
    return "\n".join(f"{idx + 1}: {lines[idx]}" for idx in range(start_idx, end_idx))


def build_code_context(
    project_root: str | Path,
    query: str,
    file_limits: FileLimitConfig | None = None,
    available_map: dict[str, FileIndexRecord] | None = None,
) -> CodeContextBundle:
    """Build a compact map and related code snippets within file/token limits."""
    root = Path(project_root).resolve()
    limits = file_limits or load_routing_policy().file_limits
    repo_map = available_map if available_map is not None else build_repo_map(root, file_limits=limits)

    tokens = _extract_keywords(query)
    ranked_records = sorted(
        repo_map.values(),
        key=lambda g: (-_score_file_match(g, tokens), g.path),
    )

    target_files: list[str] = []
    for record in ranked_records:
        if _score_file_match(record, tokens) > 0:
            target_files.append(record.path)
        if len(target_files) >= limits.max_input_files:
            break

    if not target_files and ranked_records:
        target_files = [g.path for g in ranked_records[: min(3, limits.max_input_files)]]

    # Expand up to max_related_files via import/imported_by links
    related_files: list[str] = []
    selected_files = set(target_files)
    for rel in target_files:
        record = repo_map.get(rel)
        if not record:
            continue
        related_candidates = list(record.imported_by) + [
            imp for imp in record.imports if imp in repo_map
        ]
        for candidate in related_candidates:
            if candidate in repo_map and candidate not in selected_files and candidate not in related_files:
                related_files.append(candidate)
                if len(related_files) >= limits.max_related_files:
                    break
        if len(related_files) >= limits.max_related_files:
            break

    # Build compact map within max_map_tokens budget
    map_lines: list[str] = [f"# Repo Map ({root.name}) - {len(repo_map)} indexed files"]
    for rel in target_files + related_files:
        record = repo_map.get(rel)
        if not record:
            continue
        syms = [f"{s.ten}({s.start_line}-{s.end_line})" for s in record.symbols[:6]]
        sym_txt = f" | symbols: {', '.join(syms)}" if syms else ""
        map_lines.append(f"- {rel} [{record.line_count} lines]{sym_txt}")

    repo_map_txt = "\n".join(map_lines)
    while estimate_tokens(repo_map_txt) > limits.max_map_tokens and len(map_lines) > 2:
        map_lines.pop()
        repo_map_txt = "\n".join(map_lines)

    # Extract short code snippets from top target files
    snippet_blocks: list[str] = []
    for rel in target_files[: min(3, len(target_files))]:
        record = repo_map.get(rel)
        if not record:
            continue
        if record.symbols:
            sym = record.symbols[0]
            slice_txt = _extract_line_slice(root / rel, sym.start_line, sym.end_line)
        else:
            slice_txt = _extract_line_slice(root / rel, 1, 35)
        if slice_txt:
            snippet_blocks.append(f"### {rel}\n```text\n{slice_txt}\n```")

    snippets_text = "\n\n".join(snippet_blocks)
    total_tokens = estimate_tokens(repo_map_txt) + estimate_tokens(snippets_text)
    logger.debug(
        "Built code context: dich=%d, lien_quan=%d, estimated_tokens=%d",
        len(target_files),
        len(related_files),
        total_tokens,
    )
    return CodeContextBundle(
        compact_map=repo_map_txt,
        code_snippets=snippets_text,
        target_files=target_files,
        related_files=related_files,
        estimated_tokens=total_tokens,
    )