import tempfile
from pathlib import Path
from django.test import TestCase

from vibe_engine.intent_bridge import (
    VIBE_INTENT_SCHEMAS,
    build_context_slice,
    normalize_zone,
    resolve_vibe_intent,
)


class VibeEngineStep2Tests(TestCase):
    def test_normalize_zone_defaults_to_vibe_sys(self):
        self.assertEqual(normalize_zone("vibe_customer"), "vibe_customer")
        self.assertEqual(normalize_zone("invalid"), "vibe_sys")

    def test_six_vibe_intents_and_context_slice(self):
        self.assertEqual(len(VIBE_INTENT_SCHEMAS), 6)
        self.assertEqual(resolve_vibe_intent("fix_bug"), "vibe.fix_bug")
        with tempfile.TemporaryDirectory() as tmp:
            p = Path(tmp) / "big.py"
            p.write_text("\n".join(f"x_{i} = {i}" for i in range(1, 80)) + "\n", encoding="utf-8")
            sliced = build_context_slice(p, focus_line=40, radius=5, max_chars=200)
            self.assertLessEqual(len(sliced), 200)
            self.assertIn("40: x_40 = 40", sliced)




    def test_resolve_vibe_target_all_six_intents_and_zones(self):
        from types import SimpleNamespace
        from vibe_engine.intent_bridge import (
            VIBE_INTENT_SCHEMAS,
            resolve_vibe_target_from_intent,
        )

        root = Path("D:/ThanhVu/ChatBox/AI_sys_sandbox")
        expected_sys = {
            "vibe.create_module": root / "vibe_engine" / "new_module.py",
            "vibe.edit_function": root / "intent_router" / "pipeline.py",
            "vibe.fix_bug": root / "vibe_engine" / "repair_loop.py",
            "vibe.write_test": root / "vibe_engine" / "tests.py",
            "vibe.split_refactor": root / "vibe_engine" / "intent_bridge.py",
            "vibe.checkpoint_sync": root / "vibe_engine" / "runner.py",
        }
        expected_customer = {
            "vibe.create_module": root / "vibe_customer" / "new_module.py",
            "vibe.edit_function": root / "intent_router" / "pipeline.py",
            "vibe.fix_bug": root / "vibe_customer" / "repair_loop.py",
            "vibe.write_test": root / "vibe_customer" / "tests.py",
            "vibe.split_refactor": root / "vibe_customer" / "intent_bridge.py",
            "vibe.checkpoint_sync": root / "vibe_customer" / "runner.py",
        }

        self.assertEqual(set(expected_sys.keys()), set(VIBE_INTENT_SCHEMAS.keys()))

        for intent_name, exp_target in expected_sys.items():
            spec = resolve_vibe_target_from_intent(
                SimpleNamespace(intent=intent_name),
                zone="vibe_sys",
                root_path=root,
            )
            self.assertEqual(spec.zone, "vibe_sys")
            self.assertEqual(spec.intent_name, intent_name)
            self.assertEqual(spec.target_file, exp_target)
            self.assertTrue(len(spec.test_labels) >= 1)

        for intent_name, exp_target in expected_customer.items():
            spec = resolve_vibe_target_from_intent(
                SimpleNamespace(intent=intent_name),
                zone="vibe_customer",
                root_path=root,
            )
            self.assertEqual(spec.zone, "vibe_customer")
            self.assertEqual(spec.intent_name, intent_name)
            self.assertEqual(spec.target_file, exp_target)
            self.assertTrue(len(spec.test_labels) >= 1)


