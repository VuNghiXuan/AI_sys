# ============================================================================
# File Path: code_map/scanner.py
# Module: Real File Scanner, Extension Filter And Line Counter
# Linked Files: core_policy/loader.py,
#               code_map/sitter_index.py,
#               code_map/context_builder.py
# Purpose: Scan real source/doc files in the project, skipping ignored
#          directories, counting lines, and filtering by extension or line threshold.
# ============================================================================

from __future__ import annotations

import logging
from dataclasses import dataclass
from pathlib import Path

from core_policy.loader import FileLimitConfig, load_routing_policy

logger = logging.getLogger(__name__)


@dataclass
class FileInfo:
    """Basic metadata for a file_path on disk."""

    rel_path: str
    extension: str
    line_count: int
    size_bytess: int


def _is_ignored(duong_dan: Path, root: Path, ignore_dirs: set[str]) -> bool:
    """Check if a file_path or directory matches the exclude list."""
    try:
        rel_parts = duong_dan.relative_to(root).parts
    except ValueError:
        return True
    return any(part in ignore_dirs for part in rel_parts)


def count_file_lines(file_path: Path) -> int:
    """Count lines in a text or source file_path."""
    try:
        with file_path.open(encoding="utf-8", errors="ignore") as f:
            return sum(1 for _ in f)
    except OSError:
        return 0


def scan_file_list(
    project_root: str | Path,
    file_exts: str | list[str] | tuple[str, ...] | None = None,
    max_files: int | None = None,
    file_limits: FileLimitConfig | None = None,
) -> list[FileInfo]:
    """Scan file_path entries by extension (if given) while skipping ignored directories."""
    root = Path(project_root).resolve()
    if not root.exists() or not root.is_dir():
        return []

    limits = file_limits or load_routing_policy().file_limits
    ignore_dirs = set(limits.ignore_dirs)
    max_items = max_files if max_files is not None else 500

    ext_filter: set[str] | None = None
    if file_exts:
        raw_list = [file_exts] if isinstance(file_exts, str) else list(file_exts)
        ext_filter = {
            ("." + item.lstrip(".").lower())
            for item in raw_list
            if item and item.strip()
        }

    results: list[FileInfo] = []
    for file_path in sorted(root.rglob("*")):
        if not file_path.is_file() or _is_ignored(file_path, root, ignore_dirs):
            continue
        ext = file_path.suffix.lower()
        if ext_filter is not None and ext not in ext_filter:
            continue
        try:
            stat = file_path.stat()
            size_bytes = int(stat.st_size)
        except OSError:
            size_bytes = 0
        rel = file_path.relative_to(root).as_posix()
        results.append(
            FileInfo(
                rel_path=rel,
                extension=ext,
                line_count=count_file_lines(file_path),
                size_bytess=size_bytes,
            )
        )
        if len(results) >= max_items:
            break

    logger.debug("Quet %d file_path tu %s (loc_duoi=%s)", len(results), root.name, sorted(ext_filter or []))
    return results


def find_files_exceeding_lines(
    project_root: str | Path,
    line_threshold: int = 300,
    file_exts: str | list[str] | tuple[str, ...] | None = (".py",),
    file_limits: FileLimitConfig | None = None,
) -> list[FileInfo]:
    """Return file_path items exceeding the line threshold, sorted descending."""
    file_list = scan_file_list(
        project_root=project_root,
        file_exts=file_exts,
        max_files=2000,
        file_limits=file_limits,
    )
    exceeding = [t for t in file_list if t.line_count > line_threshold]
    exceeding.sort(key=lambda item: (-item.line_count, item.rel_path))
    return exceeding