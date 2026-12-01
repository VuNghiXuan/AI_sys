# File Path: map_code/services/symbol_map_service.py
# Module: Tong hop ban do ma nguon that (ground truth) tu AST scanner, usage finder va hooks
# Lien ket: map_code/services/ast_scanner.py, map_code/services/usage_finder.py,
#           map_code/services/extension_hooks.py
# Ghi chu: Gom du lieu thuc te (tep, so dong, ky hieu, diem goi) de chong LLM bia khi
#          tong hop, lap bang so sanh hoac ho tro luong tren sandbox.

from __future__ import annotations

import logging
from dataclasses import asdict, dataclass, field
from pathlib import Path
from typing import Any, Iterable

from code_map.services.ast_scanner import AstCodeScanner, FileAstSummary, ScannedFileInfo
from code_map.services.extension_hooks import RerankHook, TreeSitterHook
from code_map.services.usage_finder import SymbolLocation, SymbolUsageFinder

logger = logging.getLogger(__name__)


@dataclass
class GroundTruthBundle:
    """Goi du lieu xac thuc tu ma nguon de chong bia khi tra cuu, so sanh hoac lap bang."""

    query: str
    root_path: str
    files: list[dict[str, Any]] = field(default_factory=list)
    symbols_by_file: list[dict[str, Any]] = field(default_factory=list)
    definitions: list[dict[str, Any]] = field(default_factory=list)
    references: list[dict[str, Any]] = field(default_factory=list)
    warnings: list[str] = field(default_factory=list)
    hook_status: dict[str, Any] = field(default_factory=dict)

    def to_dict(self) -> dict[str, Any]:
        """Chuyen doi goi du lieu sang dict thuan de de dang serialize hoac truyen cho tang tren."""
        return asdict(self)


class CodeSymbolMapService:
    """Dich vu dieu phoi tra cuu ma nguon that cho app map_code (uu tien AST, san sang hook)."""

    def __init__(
        self,
        scanner: AstCodeScanner | None = None,
        usage_finder: SymbolUsageFinder | None = None,
        tree_sitter_hook: TreeSitterHook | None = None,
        rerank_hook: RerankHook | None = None,
    ) -> None:
        # Khoi tao mac dinh cac thanh phan cot loi; cho phep tiem (inject) de test hoac mo rong.
        self.scanner: AstCodeScanner = scanner if scanner is not None else AstCodeScanner()
        self.usage_finder: SymbolUsageFinder = (
            usage_finder if usage_finder is not None else SymbolUsageFinder()
        )
        self.tree_sitter_hook: TreeSitterHook = (
            tree_sitter_hook if tree_sitter_hook is not None else TreeSitterHook()
        )
        self.rerank_hook: RerankHook = rerank_hook if rerank_hook is not None else RerankHook()

    def build_file_line_report(
        self,
        root_path: Path,
        filter_term: str = "",
    ) -> list[dict[str, Any]]:
        """Lap danh sach tep thuc te va so dong de tra cuu hoac lap bang tong quan."""
        scanned: list[ScannedFileInfo] = self.scanner.scan_project_files(
            root_path=root_path,
            filter_term=filter_term,
        )
        return [asdict(item) for item in scanned]

    def _summarize_file_with_fallback(
        self,
        full_path: Path,
        root: Path,
    ) -> tuple[FileAstSummary, str | None]:
        """Trich xuat AST cho tep; neu loi cu phap thi kiem tra hook Tree-sitter (neu bat)."""
        summary = self.scanner.extract_file_symbols(file_path=full_path, root_path=root)
        warning_msg: str | None = None

        if not summary.parse_ok:
            warning_msg = (
                f"Tep {summary.relative_path} khong parse duoc bang AST: {summary.parse_error}"
            )
            # Khi tep loi cu phap hoac dang viet do, goi thu hook Tree-sitter neu da bat.
            hook_res = self.tree_sitter_hook.parse_file_fallback(
                file_path=full_path,
                language="python",
            )
            if hook_res.applied:
                logger.info(
                    "Da dung hook Tree-sitter bo sung cho tep %s (%s).",
                    summary.relative_path,
                    hook_res.reason,
                )

        return summary, warning_msg

    def inspect_symbol_map(
        self,
        symbol_name: str,
        root_path: Path,
        scanned_files: Iterable[ScannedFileInfo] | None = None,
    ) -> dict[str, list[dict[str, Any]]]:
        """Tim vi tri dinh nghia va cac diem su dung/goi cua mot ky hieu trong ma nguon."""
        root = Path(root_path).resolve()
        definitions: list[SymbolLocation] = self.usage_finder.find_symbol_definitions(
            symbol_name=symbol_name,
            root_path=root,
            scanned_files=scanned_files,
        )
        references: list[SymbolLocation] = self.usage_finder.find_symbol_references(
            symbol_name=symbol_name,
            root_path=root,
            scanned_files=scanned_files,
            include_definitions=False,
        )
        return {
            "definitions": [asdict(item) for item in definitions],
            "references": [asdict(item) for item in references],
        }

    def _rank_candidates_if_needed(
        self,
        query: str,
        candidates: list[dict[str, Any]],
        top_k: int = 20,
    ) -> tuple[list[dict[str, Any]], dict[str, Any]]:
        """Ap dung RerankHook (mac dinh tat) len danh sach ung vien de chuan hoa top_k."""
        rerank_res = self.rerank_hook.rerank_candidates(
            query=query,
            candidates=candidates,
            top_k=top_k,
        )
        ranked_files = (
            rerank_res.payload if isinstance(rerank_res.payload, list) else candidates[:top_k]
        )
        return ranked_files, {
            "rerank_enabled": rerank_res.enabled,
            "rerank_applied": rerank_res.applied,
            "rerank_reason": rerank_res.reason,
        }

    def build_ground_truth_bundle(
        self,
        query: str,
        root_path: Path,
        target_files: Iterable[str] | None = None,
        symbol_name: str = "",
        filter_term: str = "",
        top_k_files: int = 20,
    ) -> GroundTruthBundle:
        """Tao goi du lieu that (ground truth) cho mot truy van hoac mot ve trong multi_intent."""
        root = Path(root_path).resolve()
        warnings: list[str] = []

        all_scanned = self.scanner.scan_project_files(root_path=root, filter_term=filter_term)
        if target_files:
            allowed = {Path(p).as_posix() for p in target_files}
            selected_files = [f for f in all_scanned if f.relative_path in allowed]
        else:
            selected_files = all_scanned

        file_dicts = [asdict(f) for f in selected_files]
        ranked_file_dicts, rerank_meta = self._rank_candidates_if_needed(
            query=query,
            candidates=file_dicts,
            top_k=top_k_files,
        )

        # Chi phan tich AST sau cho nhom tep duoc chon/xep hang de giu toc do nhanh.
        kept_rel_paths = {item["relative_path"] for item in ranked_file_dicts}
        kept_scanned = [f for f in selected_files if f.relative_path in kept_rel_paths]

        symbols_by_file: list[dict[str, Any]] = []
        for f_info in kept_scanned:
            full_path = (root / f_info.relative_path).resolve()
            summary, warn = self._summarize_file_with_fallback(full_path=full_path, root=root)
            if warn:
                warnings.append(warn)
            if f_info.near_or_over_limit:
                warnings.append(
                    f"Tep {f_info.relative_path} co {f_info.line_count} dong (gan/vuot nguong 300 dong)."
                )
            symbols_by_file.append(
                {
                    "relative_path": summary.relative_path,
                    "line_count": summary.line_count,
                    "parse_ok": summary.parse_ok,
                    "parse_error": summary.parse_error,
                    "classes": [asdict(c) for c in summary.classes],
                    "functions": [asdict(fn) for fn in summary.functions],
                    "async_functions": [asdict(afn) for afn in summary.async_functions],
                    "module_variables": [asdict(v) for v in summary.module_variables],
                }
            )

        definitions_out: list[dict[str, Any]] = []
        references_out: list[dict[str, Any]] = []
        if symbol_name.strip():
            found = self.inspect_symbol_map(
                symbol_name=symbol_name.strip(),
                root_path=root,
                scanned_files=kept_scanned,
            )
            definitions_out = found["definitions"]
            references_out = found["references"]

        hook_status = {
            "tree_sitter_enabled": self.tree_sitter_hook.enabled,
            "tree_sitter_ready": self.tree_sitter_hook.is_ready(),
            **rerank_meta,
        }

        return GroundTruthBundle(
            query=query,
            root_path=root.as_posix(),
            files=ranked_file_dicts,
            symbols_by_file=symbols_by_file,
            definitions=definitions_out,
            references=references_out,
            warnings=warnings,
            hook_status=hook_status,
        )