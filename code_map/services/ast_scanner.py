# File Path: map_code/services/ast_scanner.py
# Module: Quet danh sach tep, dem so dong thuc te va boc ky hieu ma nguon bang AST
# Lien ket: map_code/services/symbol_map_service.py, core_policy/loader.py
# Ghi chu: Cung cap du lieu cau truc that (ground truth) de chong bia khi tra cuu va lap bang.

from __future__ import annotations

import ast
import logging
from dataclasses import dataclass, field
from pathlib import Path
from typing import Iterable

logger = logging.getLogger(__name__)

DEFAULT_SCAN_EXTENSIONS: tuple[str, ...] = (".py",)
DEFAULT_IGNORED_DIRS: set[str] = {
    ".git",
    ".venv",
    "venv",
    "__pycache__",
    "migrations",
    "node_modules",
}
DEFAULT_LINE_WARNING_LIMIT: int = 300


@dataclass
class ScannedFileInfo:
    """Thong tin tep thuc te va so dong de lam moc doi chieu."""

    relative_path: str
    extension: str
    line_count: int
    near_or_over_limit: bool = False


@dataclass
class SymbolItem:
    """Thong tin ky hieu (class, function, async_function, variable) rut trich tu AST."""

    name: str
    kind: str
    start_line: int
    end_line: int
    parent_class: str | None = None


@dataclass
class FileAstSummary:
    """Tong hop cau truc AST cua mot tep Python."""

    relative_path: str
    line_count: int
    parse_ok: bool
    parse_error: str | None = None
    classes: list[SymbolItem] = field(default_factory=list)
    functions: list[SymbolItem] = field(default_factory=list)
    async_functions: list[SymbolItem] = field(default_factory=list)
    module_variables: list[SymbolItem] = field(default_factory=list)


class AstCodeScanner:
    """Bo quet tep va boc tach ky hieu ma nguon Python bang thu vien ast chuan."""

    def __init__(
        self,
        extensions: Iterable[str] | None = None,
        ignored_dirs: Iterable[str] | None = None,
        line_warning_limit: int = DEFAULT_LINE_WARNING_LIMIT,
    ) -> None:
        # Chuan hoa danh sach duoi tep va thu muc bo qua de tranh quet rac he thong.
        raw_exts = extensions if extensions is not None else DEFAULT_SCAN_EXTENSIONS
        self.extensions: set[str] = {
            ext.lower() if ext.startswith(".") else f".{ext.lower()}"
            for ext in raw_exts
        }
        self.ignored_dirs: set[str] = (
            set(ignored_dirs) if ignored_dirs is not None else set(DEFAULT_IGNORED_DIRS)
        )
        self.line_warning_limit: int = max(1, int(line_warning_limit))

    def _should_skip_dir(self, dir_name: str) -> bool:
        """Kiem tra thu muc co thuoc danh sach bo qua khi duyet du an hay khong."""
        return dir_name in self.ignored_dirs or dir_name.startswith(".")

    def _count_file_lines(self, file_path: Path) -> int:
        """Dem so dong thuc te cua tep theo chuan splitlines()."""
        content = file_path.read_text(encoding="utf-8", errors="ignore")
        return len(content.splitlines())

    def scan_project_files(
        self,
        root_path: Path,
        filter_term: str = "",
    ) -> list[ScannedFileInfo]:
        """Quet cac tep hop le trong du an va tra ve so dong thuc te."""
        root = Path(root_path).resolve()
        if not root.exists() or not root.is_dir():
            logger.warning("Thu muc goc khong ton tai khi quet tep: %s", root)
            return []

        normalized_filter = filter_term.strip().lower()
        results: list[ScannedFileInfo] = []

        for current_dir, dirnames, filenames in __import__("os").walk(root):
            # Loc truc tiep dirnames de os.walk khong di sau vao thu muc bi bo qua.
            dirnames[:] = sorted(
                d for d in dirnames if not self._should_skip_dir(d)
            )
            current_path = Path(current_dir)

            for filename in sorted(filenames):
                file_path = current_path / filename
                ext = file_path.suffix.lower()
                if ext not in self.extensions:
                    continue

                rel_path = file_path.relative_to(root).as_posix()
                if normalized_filter and normalized_filter not in rel_path.lower():
                    continue

                line_count = self._count_file_lines(file_path)
                near_or_over = line_count >= int(self.line_warning_limit * 0.85)
                results.append(
                    ScannedFileInfo(
                        relative_path=rel_path,
                        extension=ext,
                        line_count=line_count,
                        near_or_over_limit=near_or_over,
                    )
                )

        return results

    def _extract_class_methods(
        self,
        class_node: ast.ClassDef,
        class_name: str,
    ) -> tuple[list[SymbolItem], list[SymbolItem]]:
        """Tach cac method thuong va async method ben trong mot class."""
        sync_methods: list[SymbolItem] = []
        async_methods: list[SymbolItem] = []

        for child in class_node.body:
            if isinstance(child, ast.FunctionDef):
                sync_methods.append(
                    SymbolItem(
                        name=child.name,
                        kind="method",
                        start_line=child.lineno,
                        end_line=getattr(child, "end_lineno", child.lineno),
                        parent_class=class_name,
                    )
                )
            elif isinstance(child, ast.AsyncFunctionDef):
                async_methods.append(
                    SymbolItem(
                        name=child.name,
                        kind="async_method",
                        start_line=child.lineno,
                        end_line=getattr(child, "end_lineno", child.lineno),
                        parent_class=class_name,
                    )
                )

        return sync_methods, async_methods

    def _extract_assign_names(self, node: ast.AST) -> list[str]:
        """Lay ten bien tu lenh gan don gian hoac chu thich kieu (AnnAssign)."""
        names: list[str] = []
        if isinstance(node, ast.Assign):
            for target in node.targets:
                if isinstance(target, ast.Name):
                    names.append(target.id)
                elif isinstance(target, (ast.Tuple, ast.List)):
                    for elt in target.elts:
                        if isinstance(elt, ast.Name):
                            names.append(elt.id)
        elif isinstance(node, ast.AnnAssign):
            if isinstance(node.target, ast.Name):
                names.append(node.target.id)
        return names

    def extract_file_symbols(
        self,
        file_path: Path,
        root_path: Path | None = None,
    ) -> FileAstSummary:
        """Phan tich mot tep Python bang AST va tra ve danh sach class, ham, bien."""
        target = Path(file_path).resolve()
        rel_path = (
            target.relative_to(Path(root_path).resolve()).as_posix()
            if root_path is not None
            else target.as_posix()
        )

        if not target.exists() or not target.is_file():
            logger.warning("Tep khong ton tai khi trich xuat AST: %s", target)
            return FileAstSummary(
                relative_path=rel_path,
                line_count=0,
                parse_ok=False,
                parse_error="file_not_found",
            )

        source_text = target.read_text(encoding="utf-8", errors="ignore")
        line_count = len(source_text.splitlines())

        try:
            tree = ast.parse(source_text, filename=rel_path)
        except SyntaxError as exc:
            # Khi tep loi cu phap hoac dang viet do, tra ve parse_ok=False de tang tren can hook Tree-sitter.
            logger.warning("Loi cu phap AST tai %s (dong %s): %s", rel_path, exc.lineno, exc.msg)
            return FileAstSummary(
                relative_path=rel_path,
                line_count=line_count,
                parse_ok=False,
                parse_error=f"SyntaxError at line {exc.lineno}: {exc.msg}",
            )

        classes: list[SymbolItem] = []
        functions: list[SymbolItem] = []
        async_functions: list[SymbolItem] = []
        module_variables: list[SymbolItem] = []

        for node in tree.body:
            if isinstance(node, ast.ClassDef):
                classes.append(
                    SymbolItem(
                        name=node.name,
                        kind="class",
                        start_line=node.lineno,
                        end_line=getattr(node, "end_lineno", node.lineno),
                    )
                )
                sync_methods, async_methods = self._extract_class_methods(node, node.name)
                functions.extend(sync_methods)
                async_functions.extend(async_methods)
            elif isinstance(node, ast.FunctionDef):
                functions.append(
                    SymbolItem(
                        name=node.name,
                        kind="function",
                        start_line=node.lineno,
                        end_line=getattr(node, "end_lineno", node.lineno),
                    )
                )
            elif isinstance(node, ast.AsyncFunctionDef):
                async_functions.append(
                    SymbolItem(
                        name=node.name,
                        kind="async_function",
                        start_line=node.lineno,
                        end_line=getattr(node, "end_lineno", node.lineno),
                    )
                )
            elif isinstance(node, (ast.Assign, ast.AnnAssign)):
                end_ln = getattr(node, "end_lineno", node.lineno)
                for var_name in self._extract_assign_names(node):
                    module_variables.append(
                        SymbolItem(
                            name=var_name,
                            kind="variable",
                            start_line=node.lineno,
                            end_line=end_ln,
                        )
                    )

        return FileAstSummary(
            relative_path=rel_path,
            line_count=line_count,
            parse_ok=True,
            classes=classes,
            functions=functions,
            async_functions=async_functions,
            module_variables=module_variables,
        )