# File Path: map_code/tests.py
# Module: Bo kiem thu don vi cho app map_code (AST scanner, usage finder, hooks, symbol map)
# Lien ket: map_code/services/__init__.py
# Ghi chu: Kiem chung tinh dung dan cua du lieu that (ground truth), chong bia va trang thai hook.

from __future__ import annotations

import logging
import tempfile
from pathlib import Path

from django.test import SimpleTestCase

from code_map.services import (
    AstCodeScanner,
    CodeSymbolMapService,
    RerankHook,
    SymbolUsageFinder,
    TreeSitterHook,
)

logger = logging.getLogger(__name__)


class MapCodeServicesTests(SimpleTestCase):
    """Kiem thu cac dich vu tra cuu ma nguon that trong map_code."""

    def setUp(self) -> None:
        # Tao thu muc tam mo phong cau truc du an Python de test doc lap, khong le thuoc repo that.
        self.temp_dir = tempfile.TemporaryDirectory()
        self.root = Path(self.temp_dir.name)

        sample_pkg = self.root / "sample_app"
        sample_pkg.mkdir(parents=True, exist_ok=True)
        (sample_pkg / "__init__.py").write_text("", encoding="utf-8")

        (sample_pkg / "provider.py").write_text(
            "BASE_URL = 'http://127.0.0.1:11434'\n\n"
            "class SampleGateway:\n"
            "    def send_request(self, prompt: str) -> str:\n"
            "        return prompt.strip()\n\n"
            "def build_gateway() -> SampleGateway:\n"
            "    return SampleGateway()\n",
            encoding="utf-8",
        )

        (sample_pkg / "consumer.py").write_text(
            "from sample_app.provider import build_gateway\n\n"
            "def run_flow(text: str) -> str:\n"
            "    gw = build_gateway()\n"
            "    return gw.send_request(text)\n",
            encoding="utf-8",
        )

        # Tep loi cu phap de kiem tra an toan AST va fallback hook Tree-sitter.
        (sample_pkg / "broken_draft.py").write_text(
            "def unfinished_fn(x:\n    return x\n",
            encoding="utf-8",
        )

    def tearDown(self) -> None:
        # Don dep thu muc tam sau moi test case.
        self.temp_dir.cleanup()

    def test_ast_scanner_counts_lines_and_extracts_symbols(self) -> None:
        """Kiem tra quet tep, so dong thuc te va trich xuat class/function/variable."""
        scanner = AstCodeScanner()
        files = scanner.scan_project_files(self.root)
        rel_paths = [f.relative_path for f in files]

        self.assertIn("sample_app/provider.py", rel_paths)
        self.assertIn("sample_app/consumer.py", rel_paths)

        provider_info = next(f for f in files if f.relative_path == "sample_app/provider.py")
        self.assertEqual(provider_info.line_count, 8)
        self.assertFalse(provider_info.near_or_over_limit)

        summary = scanner.extract_file_symbols(self.root / "sample_app/provider.py", self.root)
        self.assertTrue(summary.parse_ok)
        self.assertEqual([c.name for c in summary.classes], ["SampleGateway"])
        self.assertIn("build_gateway", [fn.name for fn in summary.functions])
        self.assertIn("send_request", [fn.name for fn in summary.functions])
        self.assertEqual([v.name for v in summary.module_variables], ["BASE_URL"])

    def test_ast_scanner_handles_syntax_error_safely(self) -> None:
        """Kiem tra tep loi cu phap khong lam crash va tra ve parse_ok=False."""
        scanner = AstCodeScanner()
        broken_summary = scanner.extract_file_symbols(
            self.root / "sample_app/broken_draft.py",
            self.root,
        )
        self.assertFalse(broken_summary.parse_ok)
        self.assertEqual(broken_summary.line_count, 2)
        self.assertIsNotNone(broken_summary.parse_error)

    def test_usage_finder_locates_definitions_and_calls(self) -> None:
        """Kiem tra tim dung vi tri dinh nghia va diem goi/truy cap symbol."""
        finder = SymbolUsageFinder()
        defs = finder.find_symbol_definitions("build_gateway", self.root)
        refs = finder.find_symbol_references("send_request", self.root)

        self.assertEqual(len(defs), 1)
        self.assertEqual(defs[0].relative_path, "sample_app/provider.py")
        self.assertEqual(defs[0].line, 7)

        call_lines = {(r.relative_path, r.line) for r in refs if r.role == "call"}
        self.assertIn(("sample_app/consumer.py", 5), call_lines)

    def test_extension_hooks_default_disabled_and_support_adapters(self) -> None:
        """Kiem tra hook Tree-sitter va Rerank mac dinh tat va hoat dong khi dang ky adapter."""
        ts_hook = TreeSitterHook()
        self.assertFalse(ts_hook.enabled)
        self.assertFalse(ts_hook.is_ready())
        default_ts = ts_hook.parse_file_fallback(self.root / "sample_app/broken_draft.py", "python")
        self.assertFalse(default_ts.applied)
        self.assertEqual(default_ts.reason, "tree_sitter_disabled_by_default")

        rerank_hook = RerankHook()
        self.assertFalse(rerank_hook.enabled)
        candidates = [{"id": "a"}, {"id": "b"}, {"id": "c"}]
        default_rr = rerank_hook.rerank_candidates("query", candidates, top_k=2)
        self.assertFalse(default_rr.applied)
        self.assertEqual(len(default_rr.payload), 2)

        # Kiem tra khi bat va gan adapter custom.
        custom_rr = RerankHook(
            enabled=True,
            rerank_fn=lambda _q, items, top_k: list(reversed(items))[:top_k],
        )
        ranked = custom_rr.rerank_candidates("query", candidates, top_k=2)
        self.assertTrue(ranked.applied)
        self.assertEqual([x["id"] for x in ranked.payload], ["c", "b"])

    def test_symbol_map_service_builds_ground_truth_bundle(self) -> None:
        """Kiem tra CodeSymbolMapService tong hop du lieu that chong bia."""
        service = CodeSymbolMapService()
        bundle = service.build_ground_truth_bundle(
            query="Tim dinh nghia va diem goi build_gateway",
            root_path=self.root,
            symbol_name="build_gateway",
        )
        data = bundle.to_dict()

        self.assertGreaterEqual(len(data["files"]), 2)
        self.assertEqual(len(data["definitions"]), 1)
        self.assertEqual(data["definitions"][0]["relative_path"], "sample_app/provider.py")
        self.assertFalse(data["hook_status"]["tree_sitter_enabled"])
        self.assertFalse(data["hook_status"]["rerank_enabled"])
        self.assertTrue(any("broken_draft.py" in w for w in data["warnings"]))