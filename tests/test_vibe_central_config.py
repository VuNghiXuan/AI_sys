import json
import os
import tempfile
from pathlib import Path
from django.test import SimpleTestCase
from core_policy.config_validator import validate_zone_patch
from chat_ui.services.vibe_config_service import (
    get_central_config_overview,
    sync_main_to_sandbox_summary,
    update_zone_central_config,
)


class VibeCentralConfigTests(SimpleTestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.root = Path(self.tmp.name)
        (self.root / "config").mkdir(parents=True, exist_ok=True)
        self.cfg_file = self.root / "config" / "vibe_zones.json"
        self.prefs_file = self.root / "config" / "vibe_central_prefs.json"
        self._prev_env = os.environ.get("VNX_VIBE_ZONES_FILE")
        self._prev_prefs_env = os.environ.get("VNX_VIBE_CENTRAL_PREFS_FILE")
        os.environ["VNX_VIBE_ZONES_FILE"] = str(self.cfg_file)
        os.environ["VNX_VIBE_CENTRAL_PREFS_FILE"] = str(self.prefs_file)

    def tearDown(self):
        if self._prev_env is None:
            os.environ.pop("VNX_VIBE_ZONES_FILE", None)
        else:
            os.environ["VNX_VIBE_ZONES_FILE"] = self._prev_env
        if self._prev_prefs_env is None:
            os.environ.pop("VNX_VIBE_CENTRAL_PREFS_FILE", None)
        else:
            os.environ["VNX_VIBE_CENTRAL_PREFS_FILE"] = self._prev_prefs_env
        self.tmp.cleanup()

    def test_valid_updates_and_persistent_overview_without_mutating_zones_json(self):
        self.assertEqual(validate_zone_patch("vibe_sys", {"max_checkpoints": 5, "model_strategy": "local_first", "sync_mode": "manual"}), [])
        self.assertEqual(validate_zone_patch("vibe_customer", {"max_checkpoints": 8, "model_strategy": "free_cloud_hybrid", "sync_mode": "on_demand"}), [])

        res_sys = update_zone_central_config("vibe_sys", {"max_checkpoints": 5, "model_strategy": "local_first", "sync_mode": "manual"}, sandbox_root=self.root)
        res_cus = update_zone_central_config("vibe_customer", {"max_checkpoints": 8, "model_strategy": "free_cloud_hybrid", "sync_mode": "on_demand"}, sandbox_root=self.root)
        self.assertTrue(res_sys["ok"])
        self.assertTrue(res_cus["ok"])

        raw_zones = json.loads(self.cfg_file.read_text(encoding="utf-8"))
        for z_data in raw_zones.get("zones", {}).values():
            self.assertNotIn("model_strategy", z_data)
            self.assertNotIn("sync_mode", z_data)

        overview = get_central_config_overview(sandbox_root=self.root)
        self.assertEqual(overview["vibe_sys"]["max_checkpoints"], 5)
        self.assertEqual(overview["vibe_sys"]["model_strategy"], "local_first")
        self.assertEqual(overview["vibe_sys"]["sync_mode"], "manual")
        self.assertEqual(overview["vibe_customer"]["max_checkpoints"], 8)
        self.assertEqual(overview["vibe_customer"]["model_strategy"], "free_cloud_hybrid")
        self.assertEqual(overview["vibe_customer"]["sync_mode"], "on_demand")

    def test_rejects_invalid_zone_n_and_model_strategy(self):
        bad_sys = update_zone_central_config("vibe_sys", {"max_checkpoints": 0, "model_strategy": "unknown_model"}, sandbox_root=self.root)
        bad_cus = update_zone_central_config("vibe_customer", {"max_checkpoints": 25, "model_strategy": "local_first"}, sandbox_root=self.root)
        bad_zone = update_zone_central_config("invalid_zone", {"max_checkpoints": 5}, sandbox_root=self.root)

        self.assertFalse(bad_sys["ok"])
        self.assertGreaterEqual(len(bad_sys["errors"]), 2)
        self.assertFalse(bad_cus["ok"])
        self.assertFalse(bad_zone["ok"])

    def test_sync_main_to_sandbox_copies_missing_keeps_existing_and_tracks_missing_in_main(self):
        main_dir = self.root / "AI_sys"
        sandbox_dir = self.root / "AI_sys_sandbox"
        (main_dir / "config").mkdir(parents=True, exist_ok=True)
        (sandbox_dir / "config").mkdir(parents=True, exist_ok=True)

        main_intents = json.dumps({"intents": ["from_main"]})
        main_tpl = json.dumps({"t": "main_tpl"})
        sandbox_tpl = json.dumps({"t": "sandbox_custom"})

        (main_dir / "config/intents.json").write_text(main_intents, encoding="utf-8")
        (main_dir / "config/response_templates.json").write_text(main_tpl, encoding="utf-8")
        (sandbox_dir / "config/response_templates.json").write_text(sandbox_tpl, encoding="utf-8")

        rel_targets = [
            "config/intents.json",
            "config/response_templates.json",
            "core_policy/intent_router.py",
        ]
        summary = sync_main_to_sandbox_summary(main_root=main_dir, sandbox_root=sandbox_dir, rel_paths=rel_targets)

        self.assertTrue(summary["ok"])
        self.assertEqual(summary["copied_missing"], ["config/intents.json"])
        self.assertEqual(summary["skipped_existing"], ["config/response_templates.json"])
        self.assertEqual(summary["missing_in_main"], ["core_policy/intent_router.py"])
        self.assertEqual((sandbox_dir / "config/intents.json").read_text(encoding="utf-8"), main_intents)
        self.assertEqual((sandbox_dir / "config/response_templates.json").read_text(encoding="utf-8"), sandbox_tpl)
