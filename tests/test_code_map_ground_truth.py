from pathlib import Path
import tempfile
from django.test import SimpleTestCase
from code_map.ground_truth import compare_ground_truth_roots, find_ground_truth_callers, find_ground_truth_symbols, get_symbol_snippet, list_ground_truth_files

class CodeMapGroundTruthTests(SimpleTestCase):
    def test_filters_symbols_callers_and_snippet(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            (root / ".venv" / "lib").mkdir(parents=True)
            (root / ".venv" / "lib" / "skip_me.py").write_text("x = 1\n", encoding="utf-8")
            (root / "db.sqlite3").write_text("db", encoding="utf-8")
            (root / "pkg").mkdir()
            (root / "pkg" / "a.py").write_text("def helper_fn(x):\n    return x + 1\n", encoding="utf-8")
            (root / "pkg" / "b.py").write_text("from pkg.a import helper_fn\ndef run_fn():\n    return helper_fn(2)\n", encoding="utf-8")
            files = [f.path for f in list_ground_truth_files(root, limit=None)]
            self.assertIn("pkg/a.py", files)
            self.assertNotIn(".venv/lib/skip_me.py", files)
            self.assertNotIn("db.sqlite3", files)
            self.assertEqual(len(list_ground_truth_files(root, limit=1)), 1)
            syms = find_ground_truth_symbols(root, "helper_fn", exact=True)
            self.assertEqual(len(syms), 1)
            callers = find_ground_truth_callers(root, "helper_fn")
            self.assertTrue(any(c.file_path == "pkg/b.py" and c.kind == "call" for c in callers))
            snip = get_symbol_snippet(root, "pkg/a.py", "helper_fn", context_lines=0)
            self.assertTrue(any("def helper_fn" in line for _, line in snip))

    def test_compare_roots(self):
        with tempfile.TemporaryDirectory() as tmp:
            l = Path(tmp) / "left"
            r = Path(tmp) / "right"
            l.mkdir(); r.mkdir()
            (l / "common.py").write_text("K = 1\n", encoding="utf-8")
            (r / "common.py").write_text("K = 1\n", encoding="utf-8")
            (r / "extra.py").write_text("V = 2\n", encoding="utf-8")
            diff = compare_ground_truth_roots(l, r)
            self.assertEqual(diff.common_count, 1)
            self.assertEqual(diff.only_right, ["extra.py"])
