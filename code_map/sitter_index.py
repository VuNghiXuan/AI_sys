# ============================================================================
# File Path: code_map/sitter_index.py
# Module: Source Structure Indexer Via Tree-sitter And File Links
# Linked Files: core_policy/loader.py,
#               code_map/scanner.py,
#               code_map/context_builder.py
# Purpose: Extract symbols (classes, functions, variables), line spans, and
#          import/dependency links across files via Tree-sitter (with AST fallback).
# ============================================================================

from __future__ import annotations

import ast
import logging
import re
from dataclasses import dataclass, field
from pathlib import Path

from core_policy.loader import FileLimitConfig, load_routing_policy

from .scanner import scan_file_list

logger = logging.getLogger(__name__)

NGON_NGU_THEO_DUOI: dict[str, str] = {
    ".py": "python",
    ".js": "javascript",
    ".jsx": "javascript",
    ".ts": "typescript",
    ".tsx": "tsx",
    ".html": "html",
    ".css": "css",
    ".sql": "sql",
    ".json": "json",
}

MAU_IMPORT_TEXT = re.compile(
    r"""(?:^\s*(?:from|import)\s+([\w.]+)|import\s+.*?from\s+['"]([^'"]+)['"]|require\(\s*['"]([^'"]+)['"]\s*\))""",
    re.MULTILINE,
)


@dataclass
class CodeSymbol:
    """Represent a function, class, or top-level definition in a file."""

    name: str
    kind: str
    dong_bat_dau: int
    dong_ket_thuc: int


@dataclass
class FileIndexRecord:
    """Structural index and import links for a source file."""

    duong_dan: str
    ngon_ngu: str
    so_dong: int
    ky_hieu: list[CodeSymbol] = field(default_factory=list)
    imports: list[str] = field(default_factory=list)
    imported_by: list[str] = field(default_factory=list)


def _lay_parser_tree_sitter(ngon_ngu: str):
    """Initialize a Tree-sitter parser if grammar packages are available."""
    try:
        from tree_sitter_language_pack import get_parser  # type: ignore

        return get_parser(ngon_ngu)
    except Exception:
        return None


def _trich_ast_python(ma_nguon: str) -> tuple[list[CodeSymbol], list[str]]:
    """Parse Python quickly via stdlib ast when no external parser is used."""
    ky_hieu: list[CodeSymbol] = []
    imports: list[str] = []
    try:
        tree = ast.parse(ma_nguon)
    except SyntaxError:
        return ky_hieu, imports

    for node in ast.walk(tree):
        if isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef)):
            kind = "async_function" if isinstance(node, ast.AsyncFunctionDef) else "function"
            ky_hieu.append(
                CodeSymbol(
                    name=node.name,
                    kind=kind,
                    dong_bat_dau=getattr(node, "lineno", 1),
                    dong_ket_thuc=getattr(node, "end_lineno", getattr(node, "lineno", 1)),
                )
            )
        elif isinstance(node, ast.ClassDef):
            ky_hieu.append(
                CodeSymbol(
                    name=node.name,
                    kind="class",
                    dong_bat_dau=getattr(node, "lineno", 1),
                    dong_ket_thuc=getattr(node, "end_lineno", getattr(node, "lineno", 1)),
                )
            )
        elif isinstance(node, ast.Import):
            for alias in node.names:
                imports.append(alias.name)
        elif isinstance(node, ast.ImportFrom) and node.module:
            imports.append(node.module)

    return ky_hieu, sorted(set(imports))


def _duyet_node_tree_sitter(node, ma_bytes: code_bytes, ky_hieu: list[CodeSymbol], do_sau: int = 0) -> None:
    """Walk Tree-sitter syntax tree to collect function, class, or component definitions."""
    if do_sau > 10:
        return
    loai_node = getattr(node, "type", "")
    if loai_node in {
        "function_definition",
        "async_function_definition",
        "class_definition",
        "method_definition",
        "function_declaration",
    }:
        name = ""
        for child in getattr(node, "children", []):
            if "identifier" in getattr(child, "type", ""):
                name = ma_bytes[child.start_byte:child.end_byte].decode("utf-8", errors="ignore").strip()
                if name:
                    break
        if name:
            ky_hieu.append(
                CodeSymbol(
                    name=name,
                    kind=loai_node,
                    dong_bat_dau=node.start_point[0] + 1,
                    dong_ket_thuc=node.end_point[0] + 1,
                )
            )
    for child in getattr(node, "children", []):
        _duyet_node_tree_sitter(child, ma_bytes, ky_hieu, do_sau + 1)


def _trich_imports_text(ma_nguon: str) -> list[str]:
    """Extract basic imported modules and paths from source text."""
    ds: list[str] = []
    for match in MAU_IMPORT_TEXT.finditer(ma_nguon):
        target = next((g for g in match.groups() if g), "")
        if target:
            ds.append(target)
    return sorted(set(ds))


def build_repo_map(
    goc_du_an: str | Path,
    max_tep: int = 250,
    file_limits: FileLimitConfig | None = None,
) -> dict[str, FileIndexRecord]:
    """Index source files and build bidirectional import relationships."""
    root = Path(goc_du_an).resolve()
    limits = file_limits or load_routing_policy().file_limits
    file_list = scan_file_list(
        project_root=root,
        file_exts=list(NGON_NGU_THEO_DUOI.keys()),
        max_files=max_tep,
        file_limits=limits,
    )

    ban_do: dict[str, FileIndexRecord] = {}
    parser_cache: dict[str, object] = {}

    for item in file_list:
        ngon_ngu = NGON_NGU_THEO_DUOI.get((getattr(item,"ext",None) or getattr(item,"extension",None) or Path(getattr(item,"rel_path",None) or getattr(item,"path","")).suffix.lower()), "text")
        tep_day_du = root / Path(getattr(item,"rel_path",None) or getattr(item,"path","")).as_posix()
        try:
            noi_dung = tep_day_du.read_text(encoding="utf-8", errors="ignore")
        except OSError:
            continue

        ky_hieu: list[CodeSymbol] = []
        imports: list[str] = []

        if ngon_ngu not in parser_cache:
            parser_cache[ngon_ngu] = _lay_parser_tree_sitter(ngon_ngu)
        parser = parser_cache[ngon_ngu]

        if parser is not None:
            ma_bytes = noi_dung.encode("utf-8", errors="ignore")
            tree = parser.parse(ma_bytes)
            _duyet_node_tree_sitter(tree.root_node, ma_bytes, ky_hieu)
            imports = _trich_imports_text(noi_dung)
        elif ngon_ngu == "python":
            ky_hieu, imports = _trich_ast_python(noi_dung)
        else:
            imports = _trich_imports_text(noi_dung)

        ban_do[Path(getattr(item,"rel_path",None) or getattr(item,"path","")).as_posix()] = FileIndexRecord(
            duong_dan=Path(getattr(item,"rel_path",None) or getattr(item,"path","")).as_posix(),
            ngon_ngu=ngon_ngu,
            so_dong=int(getattr(item,"line_count",0) or 0),
            ky_hieu=ky_hieu,
            imports=imports,
        )

    # Build imported_by links from module names and paths
    all_keys = list(ban_do.keys())
    for rel, record in ban_do.items():
        for imp in record.imports:
            imp_path = imp.replace(".", "/")
            for ung_vien in all_keys:
                if ung_vien == rel:
                    continue
                if imp_path in ung_vien or Path(ung_vien).stem == imp.split(".")[-1]:
                    if rel not in ban_do[ung_vien].imported_by:
                        ban_do[ung_vien].imported_by.append(rel)

    logger.debug("Da lap ban do Tree-sitter/AST cho %d tep", len(ban_do))
    return ban_do