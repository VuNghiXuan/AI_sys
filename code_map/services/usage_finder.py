# File Path: map_code/services/usage_finder.py
# Module: Tim vi tri dinh nghia va cac diem su dung/goi ky hieu (class, ham, bien) qua AST
# Lien ket: map_code/services/ast_scanner.py, map_code/services/symbol_map_service.py
# Ghi chu: Cung cap danh sach vi tri that (tep + so dong) de chong bia khi truy vet ma nguon.

from __future__ import annotations

import ast
import logging
from dataclasses import dataclass
from pathlib import Path
from typing import Iterable

from code_map.services.ast_scanner import ScannedFileInfo

logger = logging.getLogger(__name__)

MAX_SNIPPET_LEN: int = 120


@dataclass
class SymbolLocation:
    """Mot vi tri dinh nghia hoac su dung/goi ky hieu trong ma nguon."""

    symbol_name: str
    relative_path: str
    line: int
    role: str  # Vi du: "definition", "call", "reference", "attribute_access"
    context_snippet: str = ""


class SymbolUsageFinder:
    """Bo tim noi dinh nghia va noi su dung/goi ky hieu bang cay AST Python."""

    def __init__(self, max_snippet_len: int = MAX_SNIPPET_LEN) -> None:
        # Gioi han do dai doan trich dong de giu du lieu gon khi tong hop hoac lap bang.
        self.max_snippet_len: int = max(20, int(max_snippet_len))

    def _get_line_snippet(self, lines: list[str], lineno: int) -> str:
        """Lay noi dung dong ma nguon theo so dong 1-based."""
        if lineno <= 0 or lineno > len(lines):
            return ""
        text = lines[lineno - 1].strip()
        if len(text) <= self.max_snippet_len:
            return text
        return text[: self.max_snippet_len - 3] + "..."

    def _parse_tree_safe(self, file_path: Path, rel_path: str) -> tuple[ast.AST | None, list[str]]:
        """Doc tep va phan tich AST an toan; neu loi cu phap thi ghi log va bo qua file do."""
        try:
            source_text = file_path.read_text(encoding="utf-8", errors="ignore")
            lines = source_text.splitlines()
            tree = ast.parse(source_text, filename=rel_path)
            return tree, lines
        except SyntaxError as exc:
            logger.warning(
                "Bo qua quet su dung do loi cu phap AST tai %s (dong %s): %s",
                rel_path,
                exc.lineno,
                exc.msg,
            )
            return None, []
        except OSError as exc:
            logger.warning("Khong doc duoc tep %s khi quet ky hieu: %s", rel_path, exc)
            return None, []

    def _iter_target_paths(
        self,
        root_path: Path,
        scanned_files: Iterable[ScannedFileInfo] | None = None,
    ) -> list[tuple[Path, str]]:
        """Chuan hoa danh sach (duong_dan_tep, duong_dan_tuong_doi) de quet nhat quan."""
        root = Path(root_path).resolve()
        items: list[tuple[Path, str]] = []

        if scanned_files is not None:
            for info in scanned_files:
                full_path = (root / info.relative_path).resolve()
                if full_path.exists() and full_path.is_file():
                    items.append((full_path, info.relative_path))
            return items

        if not root.exists() or not root.is_dir():
            logger.warning("Thu muc goc khong ton tai khi tim ky hieu: %s", root)
            return []

        for py_file in sorted(root.rglob("*.py")):
            parts = set(py_file.parts)
            if {".venv", "venv", ".git", "__pycache__", "migrations"} & parts:
                continue
            items.append((py_file.resolve(), py_file.resolve().relative_to(root).as_posix()))
        return items

    def find_symbol_definitions(
        self,
        symbol_name: str,
        root_path: Path,
        scanned_files: Iterable[ScannedFileInfo] | None = None,
    ) -> list[SymbolLocation]:
        """Tim tat ca vi tri dinh nghia class, function, async function hoac bien cap module."""
        target_name = symbol_name.strip()
        if not target_name:
            return []

        definitions: list[SymbolLocation] = []
        for full_path, rel_path in self._iter_target_paths(root_path, scanned_files):
            tree, lines = self._parse_tree_safe(full_path, rel_path)
            if tree is None or not isinstance(tree, ast.Module):
                continue

            for node in tree.body:
                if isinstance(node, (ast.ClassDef, ast.FunctionDef, ast.AsyncFunctionDef)):
                    if node.name == target_name:
                        definitions.append(
                            SymbolLocation(
                                symbol_name=target_name,
                                relative_path=rel_path,
                                line=node.lineno,
                                role="definition",
                                context_snippet=self._get_line_snippet(lines, node.lineno),
                            )
                        )
                    # Kiem tra ca method ben trong class neu nguoi dung tim ten ham/method.
                    if isinstance(node, ast.ClassDef):
                        for child in node.body:
                            if isinstance(child, (ast.FunctionDef, ast.AsyncFunctionDef)):
                                if child.name == target_name:
                                    definitions.append(
                                        SymbolLocation(
                                            symbol_name=target_name,
                                            relative_path=rel_path,
                                            line=child.lineno,
                                            role="method_definition",
                                            context_snippet=self._get_line_snippet(lines, child.lineno),
                                        )
                                    )
                elif isinstance(node, (ast.Assign, ast.AnnAssign)):
                    names: list[str] = []
                    if isinstance(node, ast.Assign):
                        names = [t.id for t in node.targets if isinstance(t, ast.Name)]
                    elif isinstance(node, ast.AnnAssign) and isinstance(node.target, ast.Name):
                        names = [node.target.id]
                    if target_name in names:
                        definitions.append(
                            SymbolLocation(
                                symbol_name=target_name,
                                relative_path=rel_path,
                                line=node.lineno,
                                role="definition",
                                context_snippet=self._get_line_snippet(lines, node.lineno),
                            )
                        )

        return definitions

    def find_symbol_references(
        self,
        symbol_name: str,
        root_path: Path,
        scanned_files: Iterable[ScannedFileInfo] | None = None,
        include_definitions: bool = False,
    ) -> list[SymbolLocation]:
        """Tim cac diem goi ham/class, truy cap thuoc tinh hoac tham chieu ten bien trong AST."""
        target_name = symbol_name.strip()
        if not target_name:
            return []

        references: list[SymbolLocation] = []
        for full_path, rel_path in self._iter_target_paths(root_path, scanned_files):
            tree, lines = self._parse_tree_safe(full_path, rel_path)
            if tree is None:
                continue

            for node in ast.walk(tree):
                lineno = getattr(node, "lineno", None)
                if not isinstance(lineno, int):
                    continue

                if isinstance(node, ast.Call):
                    # Truong hop goi truc tiep `ten_ham(...)` hoac goi qua thuoc tinh `obj.ten_ham(...)`.
                    is_direct_call = isinstance(node.func, ast.Name) and node.func.id == target_name
                    is_attr_call = isinstance(node.func, ast.Attribute) and node.func.attr == target_name
                    if is_direct_call or is_attr_call:
                        references.append(
                            SymbolLocation(
                                symbol_name=target_name,
                                relative_path=rel_path,
                                line=lineno,
                                role="call",
                                context_snippet=self._get_line_snippet(lines, lineno),
                            )
                        )
                elif isinstance(node, ast.Attribute) and node.attr == target_name:
                    references.append(
                        SymbolLocation(
                            symbol_name=target_name,
                            relative_path=rel_path,
                            line=lineno,
                            role="attribute_access",
                            context_snippet=self._get_line_snippet(lines, lineno),
                        )
                    )
                elif isinstance(node, ast.Name) and node.id == target_name:
                    # Chi ghi nhan khi khong phai dong khai bao class/def tru khi bat include_definitions.
                    if not include_definitions and isinstance(node.ctx, ast.Store):
                        continue
                    references.append(
                        SymbolLocation(
                            symbol_name=target_name,
                            relative_path=rel_path,
                            line=lineno,
                            role="reference",
                            context_snippet=self._get_line_snippet(lines, lineno),
                        )
                    )

        return references