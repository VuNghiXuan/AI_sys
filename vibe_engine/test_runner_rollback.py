from pathlib import Path
from types import SimpleNamespace
import tempfile
from unittest.mock import patch

from django.test import TestCase

from intent_router.pipeline import route_intent_query
from vibe_engine.intent_bridge import (
    VibeTargetSpec,
    classify_vibe_intent_with_ollama,
    resolve_vibe_target_from_intent,
)
from vibe_engine.ollama_bridge import call_ollama_with_fallback, find_ollama_client
from vibe_engine.repair_loop import RepairSummary, repair_file_loop
from vibe_engine.runner import ApplyResult, apply_and_verify_vibe_change


class VibeRunnerRollbackTests(TestCase):
    def test_three_distinct_error_rounds_then_unfixable_rollback(self):
        with tempfile.TemporaryDirectory() as tmp:
            p = Path(tmp) / "sample.py"
            p.write_text("def f():\nx = 1\n", encoding="utf-8")
            stages = [
                "def f():\n    pass\nPath.cwd()\n",
                "from pathlib import Path\nPath.cwd()\ndef f():\n    return 1(\n",
            ]

            def hook(fp, err, idx):
                if idx <= len(stages):
                    fp.write_text(stages[idx - 1], encoding="utf-8")
                    return True
                return False

            spec = VibeTargetSpec(zone="vibe_sys", intent_name="vibe.fix_bug", target_file=p)
            res = apply_and_verify_vibe_change(spec, Path(tmp) / "bak", max_retries=3, repair_hook=hook)
            self.assertFalse(res.applied)
            self.assertTrue(res.rolled_back)
            self.assertEqual(len(res.repair.seen_signatures), 3)
            self.assertEqual(p.read_text(encoding="utf-8"), "def f():\nx = 1\n")

    def test_repeated_error_stops_and_rolls_back(self):
        with tempfile.TemporaryDirectory() as tmp:
            p = Path(tmp) / "dup.py"
            p.write_text("def g(:\n    pass\n", encoding="utf-8")

            def hook(fp, err, idx):
                fp.write_text("def g(:\n    pass\n", encoding="utf-8")
                return True

            spec = VibeTargetSpec(zone="vibe_sys", intent_name="vibe.fix_bug", target_file=p)
            res = apply_and_verify_vibe_change(spec, Path(tmp) / "bak", max_retries=3, repair_hook=hook)
            self.assertFalse(res.applied)
            self.assertTrue(res.rolled_back)
            self.assertTrue(res.repair.last_error.startswith("Repeated:"))

    def test_ollama_fallback_classify_and_llm_repair_loop(self):
        with tempfile.TemporaryDirectory() as tmp:
            self.assertIsNone(find_ollama_client(Path(tmp)))
            out, src = call_ollama_with_fallback(
                "ping",
                fallback="vibe.edit_function",
                root_path=Path(tmp),
                host="http://127.0.0.1:9",
                timeout=0.2,
            )
            self.assertEqual(out, "vibe.edit_function")
            self.assertEqual(src, "fallback")

            broken = Path(tmp) / "broken.py"
            broken.write_text("def h(:\n    return 1\n", encoding="utf-8")
            with patch(
                "vibe_engine.ollama_bridge.call_ollama_with_fallback",
                return_value=("vibe.write_test", "mock"),
            ):
                intent, origin = classify_vibe_intent_with_ollama("them test")
                self.assertEqual(intent, "vibe.write_test")
                self.assertEqual(origin, "mock")

            with patch(
                "vibe_engine.repair_loop.call_ollama_with_fallback",
                return_value=("def h():\n    return 42\n", "mock"),
            ):
                summary = repair_file_loop(
                    broken,
                    zone="vibe_sys",
                    max_retries=2,
                    import_map={},
                    use_llm=True,
                )
                self.assertTrue(summary.success)
                self.assertIn("return 42", broken.read_text(encoding="utf-8"))

    def test_route_intent_query_with_vibe_classify_and_apply(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            target_file = root / "intent_router" / "pipeline.py"
            target_file.parent.mkdir(parents=True, exist_ok=True)
            target_file.write_text("def sample():\n    return 1\n", encoding="utf-8")
            bak_dir = root / "backups"

            fake_apply = ApplyResult(
                applied=True,
                rolled_back=False,
                backup_path=bak_dir / "pipeline.py.bak",
                repair=RepairSummary(True, 1),
            )

            with patch(
                "vibe_engine.intent_bridge.classify_vibe_intent_with_ollama",
                return_value=("vibe.edit_function", "mock_ollama"),
            ) as mock_cls, patch(
                "intent_router.pipeline.build_elicitation",
                return_value=SimpleNamespace(needs_elicitation=False),
            ), patch(
                "vibe_engine.runner.apply_and_verify_vibe_change",
                return_value=fake_apply,
            ) as mock_apply:
                res = route_intent_query(
                    raw_text="cap nhat ham runner",
                    zone="vibe_sys",
                    root_path=root,
                    use_vibe_llm=True,
                    apply_vibe_changes=True,
                    backup_dir=bak_dir,
                )

            self.assertEqual(res.intent_code, "vibe.edit_function")
            self.assertEqual(res.action_result.get("vibe_origin"), "mock_ollama")
            vibe_apply = res.action_result.get("vibe_apply") or {}
            self.assertTrue(vibe_apply.get("applied"))
            self.assertFalse(vibe_apply.get("rolled_back"))
            self.assertEqual(Path(vibe_apply.get("target", "")), target_file)
            mock_cls.assert_called_once()
            mock_apply.assert_called_once()

    def test_apply_and_verify_vibe_change_rolls_back_when_repair_fails(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            target_file = root / "vibe_engine" / "sample_target.py"
            target_file.parent.mkdir(parents=True, exist_ok=True)
            original_content = "def keep_me():\n    return 'original'\n"
            bad_content = "def keep_me(\n    return 'broken'\n"
            target_file.write_text(original_content, encoding="utf-8")
            bak_dir = root / "backups"

            spec = resolve_vibe_target_from_intent(
                SimpleNamespace(intent="vibe.edit_function"),
                zone="vibe_sys",
                root_path=root,
            )
            spec.target_file.parent.mkdir(parents=True, exist_ok=True)
            spec.target_file.write_text(original_content, encoding="utf-8")

            failed_repair = RepairSummary(
                success=False,
                attempts=2,
                last_error="SyntaxError: invalid syntax",
            )

            def _fake_repair_fail(*args, **kwargs):
                spec.target_file.write_text(bad_content, encoding="utf-8")
                return failed_repair

            with patch("vibe_engine.runner.repair_file_loop", side_effect=_fake_repair_fail) as mock_repair:
                result = apply_and_verify_vibe_change(
                    spec=spec,
                    backup_dir=bak_dir,
                    max_retries=2,
                )

            self.assertFalse(result.applied)
            self.assertTrue(result.rolled_back)
            self.assertEqual(spec.target_file.read_text(encoding="utf-8"), original_content)
            mock_repair.assert_called_once()
