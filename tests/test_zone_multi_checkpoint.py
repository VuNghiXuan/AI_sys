import os
import tempfile
from pathlib import Path
from django.test import SimpleTestCase
from core_policy.vibe_zone_config import save_zones_config
from core_policy.checkpoint_store import list_zone_checkpoints, resolve_zone_max_checkpoints, restore_checkpoint, save_checkpoint
from chat_ui.services.checkpoint_service import format_checkpoint_entry_prompt, format_zone_checkpoints


class ZoneMultiCheckpointTests(SimpleTestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.root = Path(self.tmp.name)
        self.cfg_dir = self.root / "config"
        self.cfg_dir.mkdir(parents=True, exist_ok=True)
        self.cfg_file = self.cfg_dir / "vibe_zones.json"
        self.ckpt_file = self.root / "checkpoints.json"
        self._prev_env = os.environ.get("VNX_VIBE_ZONES_FILE")
        os.environ["VNX_VIBE_ZONES_FILE"] = str(self.cfg_file)
        save_zones_config(
            {"zones": {"vibe_sys": {"max_checkpoints": 5}, "vibe_customer": {"max_checkpoints": 5}}},
            sandbox_root=self.root,
        )

    def tearDown(self):
        if self._prev_env is None:
            os.environ.pop("VNX_VIBE_ZONES_FILE", None)
        else:
            os.environ["VNX_VIBE_ZONES_FILE"] = self._prev_env
        self.tmp.cleanup()

    def test_max_checkpoints_and_n5_cap_per_zone(self):
        self.assertEqual(resolve_zone_max_checkpoints("vibe_sys", sandbox_root=self.root), 5)
        self.assertEqual(resolve_zone_max_checkpoints("vibe_customer", sandbox_root=self.root), 5)
        for i in range(1, 8):
            save_checkpoint(
                summary=f"Sys ckpt {i}",
                stopping_point=f"Dung tai buoc {i} (vibe_sys)",
                next_step_summary=f"Chay tiep buoc {i + 1} (vibe_sys)",
                default_file=self.ckpt_file,
                zone="vibe_sys",
                sandbox_root=self.root,
            )
        for j in range(1, 4):
            save_checkpoint(
                summary=f"Cus ckpt {j}",
                stopping_point=f"Dung tai buoc {j} (vibe_customer)",
                next_step_summary=f"Chay tiep buoc {j + 1} (vibe_customer)",
                default_file=self.ckpt_file,
                zone="vibe_customer",
                sandbox_root=self.root,
            )
        sys_items = list_zone_checkpoints("vibe_sys", default_file=self.ckpt_file)
        cus_items = list_zone_checkpoints("vibe_customer", default_file=self.ckpt_file)
        self.assertEqual(len(sys_items), 5)
        self.assertEqual(len(cus_items), 3)
        self.assertEqual(sys_items[0]["stopping_point"], "Dung tai buoc 3 (vibe_sys)")
        self.assertEqual(sys_items[-1]["next_step_summary"], "Chay tiep buoc 8 (vibe_sys)")

    def test_list_and_restore_by_zone_with_stop_and_next_step(self):
        save_checkpoint(
            summary="Dang sua router",
            stopping_point="Da cap nhat bang anh xa intent",
            next_step_summary="Kiem tra luong goi intent_router",
            default_file=self.ckpt_file,
            zone="vibe_sys",
            sandbox_root=self.root,
        )
        ck_cus = save_checkpoint(
            summary="Dang chuan hoa luong khach",
            stopping_point="Da tao mau phan hoi khach hang",
            next_step_summary="Chay thu nghiem tin hieu khach hang",
            default_file=self.ckpt_file,
            zone="vibe_customer",
            sandbox_root=self.root,
        )
        listing_sys = format_zone_checkpoints("vibe_sys", default_file=self.ckpt_file, sandbox_root=self.root)
        self.assertIn("vibe_sys", listing_sys)
        self.assertIn("Da cap nhat bang anh xa intent", listing_sys)
        self.assertIn("Kiem tra luong goi intent_router", listing_sys)

        restored = restore_checkpoint(checkpoint_id=ck_cus["id"], default_file=self.ckpt_file, zone="vibe_customer", sandbox_root=self.root)
        self.assertIsNotNone(restored)
        self.assertEqual(restored["status"], "awaiting_final_confirm")
        prompt = format_checkpoint_entry_prompt(restored)
        self.assertIn("Dang chuan hoa luong khach", prompt)
        self.assertEqual(restored.get("stopping_point"), "Da tao mau phan hoi khach hang")
        self.assertIn("Chay thu nghiem tin hieu khach hang", prompt)
