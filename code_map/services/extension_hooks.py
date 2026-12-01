# File Path: map_code/services/extension_hooks.py
# Module: Cong noi mo rong (hook) cho Tree-sitter va Rerank trong app map_code
# Lien ket: map_code/services/ast_scanner.py, map_code/services/symbol_map_service.py
# Ghi chu: Mac dinh tat ca hai hook de giu toc do cao va tranh ton tai nguyen som;
#          khi du an mo rong da ngon ngu/code chua hoan chinh hoac RAG lon thi cam vao dung cong.

from __future__ import annotations

import logging
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any, Callable

logger = logging.getLogger(__name__)

# Mac dinh tat de uu tien AST thuan tuy va giu he thong nhe tren may local.
TREE_SITTER_ENABLED: bool = False
RERANK_ENABLED: bool = False


@dataclass
class HookExecutionResult:
    """Ket qua chuan hoa khi goi cac hook mo rong (tree_sitter hoac rerank)."""

    hook_name: str
    enabled: bool
    applied: bool
    reason: str
    payload: Any = None
    metadata: dict[str, Any] = field(default_factory=dict)


class TreeSitterHook:
    """Cong noi cho bo phan tich ma nguon Tree-sitter khi mo rong da ngon ngu hoac code viet do."""

    def __init__(
        self,
        enabled: bool = TREE_SITTER_ENABLED,
        adapter_fn: Callable[[Path, str], dict[str, Any]] | None = None,
    ) -> None:
        # Cho phep ghi de co cau hinh hoac dang ky ham adapter rieng khi can mo rong.
        self.enabled: bool = bool(enabled)
        self._adapter_fn = adapter_fn

    def register_adapter(self, adapter_fn: Callable[[Path, str], dict[str, Any]]) -> None:
        """Dang ky ham adapter thuc thi Tree-sitter cho tung ngon ngu/grammar."""
        self._adapter_fn = adapter_fn
        logger.info("Da dang ky adapter cho TreeSitterHook.")

    def is_ready(self) -> bool:
        """Kiem tra hook Tree-sitter da duoc bat va co adapter san sang hay chua."""
        return bool(self.enabled and callable(self._adapter_fn))

    def parse_file_fallback(self, file_path: Path, language: str = "unknown") -> HookExecutionResult:
        """Thuc thi hook Tree-sitter neu da bat; mac dinh tra ve trang thai chua bat de AST xu ly."""
        target = Path(file_path)
        if not self.enabled:
            return HookExecutionResult(
                hook_name="tree_sitter",
                enabled=False,
                applied=False,
                reason="tree_sitter_disabled_by_default",
                payload=None,
                metadata={"file": target.as_posix(), "language": language},
            )

        if not callable(self._adapter_fn):
            logger.warning(
                "TreeSitterHook dang bat nhung chua dang ky adapter cho tep %s (%s).",
                target,
                language,
            )
            return HookExecutionResult(
                hook_name="tree_sitter",
                enabled=True,
                applied=False,
                reason="tree_sitter_adapter_not_registered",
                payload=None,
                metadata={"file": target.as_posix(), "language": language},
            )

        try:
            parsed_data = self._adapter_fn(target, language)
            return HookExecutionResult(
                hook_name="tree_sitter",
                enabled=True,
                applied=True,
                reason="tree_sitter_adapter_executed",
                payload=parsed_data,
                metadata={"file": target.as_posix(), "language": language},
            )
        except Exception as exc:
            # Bat loi an toan de khong lam vo luong tra cuu khi thu nghiem grammar moi.
            logger.warning("Loi khi chay TreeSitterHook tren tep %s: %s", target, exc)
            return HookExecutionResult(
                hook_name="tree_sitter",
                enabled=True,
                applied=False,
                reason=f"tree_sitter_adapter_error: {exc}",
                payload=None,
                metadata={"file": target.as_posix(), "language": language},
            )


class RerankHook:
    """Cong noi cho bo xep hang lai (rerank) ung vien truy xuat khi kho tai lieu/code phinh to."""

    def __init__(
        self,
        enabled: bool = RERANK_ENABLED,
        rerank_fn: Callable[[str, list[dict[str, Any]], int], list[dict[str, Any]]] | None = None,
    ) -> None:
        # Mac dinh tat rerank; khi bat se xep hang lai danh sach ung vien theo muc do phu hop voi truy van.
        self.enabled: bool = bool(enabled)
        self._rerank_fn = rerank_fn

    def register_reranker(
        self,
        rerank_fn: Callable[[str, list[dict[str, Any]], int], list[dict[str, Any]]],
    ) -> None:
        """Dang ky ham rerank tuong thich giao dien (query, candidates, top_k)."""
        self._rerank_fn = rerank_fn
        logger.info("Da dang ky ham xep hang cho RerankHook.")

    def is_ready(self) -> bool:
        """Kiem tra RerankHook da bat va co ham xu ly san sang hay chua."""
        return bool(self.enabled and callable(self._rerank_fn))

    def rerank_candidates(
        self,
        query: str,
        candidates: list[dict[str, Any]],
        top_k: int = 5,
    ) -> HookExecutionResult:
        """Cat top_k truc tiep khi tat; neu bat va co adapter thi chay rerank va tra danh sach da sap."""
        limit = max(1, int(top_k))
        items = list(candidates or [])
        sliced_items = items[:limit]

        if not self.enabled:
            return HookExecutionResult(
                hook_name="rerank",
                enabled=False,
                applied=False,
                reason="rerank_disabled_by_default",
                payload=sliced_items,
                metadata={"query": query, "input_count": len(items), "top_k": limit},
            )

        if not callable(self._rerank_fn):
            logger.warning("RerankHook dang bat nhung chua dang ky ham rerank; giu thu tu goc.")
            return HookExecutionResult(
                hook_name="rerank",
                enabled=True,
                applied=False,
                reason="rerank_adapter_not_registered",
                payload=sliced_items,
                metadata={"query": query, "input_count": len(items), "top_k": limit},
            )

        try:
            ranked_items = self._rerank_fn(query, items, limit)
            final_items = list(ranked_items or [])[:limit]
            return HookExecutionResult(
                hook_name="rerank",
                enabled=True,
                applied=True,
                reason="rerank_adapter_executed",
                payload=final_items,
                metadata={"query": query, "input_count": len(items), "top_k": limit},
            )
        except Exception as exc:
            # Khi rerank gap su co, tra ve danh sach cat theo thu tu goc de khong lam dut ket qua.
            logger.warning("Loi khi chay RerankHook cho truy van '%s': %s", query, exc)
            return HookExecutionResult(
                hook_name="rerank",
                enabled=True,
                applied=False,
                reason=f"rerank_adapter_error: {exc}",
                payload=sliced_items,
                metadata={"query": query, "input_count": len(items), "top_k": limit},
            )