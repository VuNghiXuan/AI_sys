# File: tests/test_sync_filter_and_numeric_options.py | Linked: env_backup_service.py, env_actions.py, single_command.py
from __future__ import annotations

import os
import tempfile
import unittest
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import patch

from chat_ui.services.checkpoint_service import clear_checkpoint, load_checkpoint, save_checkpoint
from chat_ui.services.env_backup_service import (
    ui_copy_missing_files_from_main_to_sandbox,
    format_sync_divergence_prompt,
    ui_inspect_sandbox_sync_state,
    ui_set_active_env,
    sync_main_to_sandbox,
)
from chat_ui.services.router.env_actions import handle_enter_sandbox
from chat_ui.services.router.single_command import try_single_system_command


def _make_state(**kwargs) -> SimpleNamespace:
    base = {
        "active_env": "sandbox",
        "last_intent_code": "",
        "last_candidates_json": "",
        "pending_action": "",
        "save": lambda update_fields=None: None,
    }
    base.update(kwargs)
    return SimpleNamespace(**base)


class SyncFilterAndNumericOptionsTests(unittest.TestCase):
    def setUp(self) -> None:
        self.tmp = tempfile.TemporaryDirectory()
        self.base = Path(self.tmp.name)
        self.main_root = self.base / "AI_sys"
        self.sandbox_root = self.base / "AI_sys_sandbox"
        self.backup_root = self.base / "AI_sys_backups"
        self.state_file = self.base / "config" / "env_state.json"
        self.ckpt_file = self.base / "config" / "sandbox_checkpoint.json"

        (self.main_root / "pkg").mkdir(parents=True, exist_ok=True)
        (self.main_root / "pkg" / "app.py").write_text("VALUE = 1\n", encoding="utf-8")

        self.env_patch = patch.dict(
            os.environ,
            {
                "VNX_MAIN_ROOT": str(self.main_root),
                "VNX_SANDBOX_ROOT": str(self.sandbox_root),
                "VNX_BACKUP_ROOT": str(self.backup_root),
                "VNX_ENV_STATE_FILE": str(self.state_file),
                "VNX_CHECKPOINT_FILE": str(self.ckpt_file),
            },
            clear=False,
        )
        self.env_patch.start()
        ui_set_active_env("sandbox")

    def tearDown(self) -> None:
        clear_checkpoint()
        self.env_patch.stop()
        self.tmp.cleanup()

    def test_01_ignore_git_pycache_pyc_and_db_in_sync_check(self) -> None:
        """Lọc nhiễu .git/, __pycache__/, *.pyc và db.sqlite3 khi đối chiếu main vs sandbox."""
        (self.sandbox_root / "pkg").mkdir(parents=True, exist_ok=True)
        (self.sandbox_root / "pkg" / "app.py").write_text("VALUE = 1\n", encoding="utf-8")

        # Tạo file nhiễu khác nhau ở cả 2 bên
        (self.main_root / ".git").mkdir(parents=True, exist_ok=True)
        (self.main_root / ".git" / "HEAD").write_text("ref: refs/heads/main\n", encoding="utf-8")
        (self.sandbox_root / ".git").mkdir(parents=True, exist_ok=True)
        (self.sandbox_root / ".git" / "HEAD").write_text("ref: refs/heads/sandbox\n", encoding="utf-8")

        (self.sandbox_root / "pkg" / "__pycache__").mkdir(parents=True, exist_ok=True)
        (self.sandbox_root / "pkg" / "__pycache__" / "app.cpython-312.pyc").write_bytes(b"\x00\x01")
        (self.main_root / "db.sqlite3").write_bytes(b"MAIN_DB_DATA")
        (self.sandbox_root / "db.sqlite3").write_bytes(b"SANDBOX_DB_DATA")

        info = ui_inspect_sandbox_sync_state()
        self.assertEqual(info["state"], "in_sync")
        self.assertEqual(info["different_count"], 0)
        self.assertEqual(info["missing_in_sandbox_count"], 0)

    def test_02_sync_preserves_sandbox_sqlite_db(self) -> None:
        """Đồng bộ main -> sandbox không ghi đè db.sqlite3 của sandbox."""
        (self.sandbox_root / "pkg").mkdir(parents=True, exist_ok=True)
        (self.sandbox_root / "pkg" / "app.py").write_text("VALUE = 999\n", encoding="utf-8")
        (self.main_root / "db.sqlite3").write_bytes(b"MAIN_DB_V2")
        (self.sandbox_root / "db.sqlite3").write_bytes(b"KEEP_SANDBOX_DB")

        ok, _ = sync_main_to_sandbox(include_snapshot=False)
        self.assertTrue(ok)
        self.assertEqual((self.sandbox_root / "pkg" / "app.py").read_text(encoding="utf-8"), "VALUE = 1\n")
        self.assertEqual((self.sandbox_root / "db.sqlite3").read_bytes(), b"KEEP_SANDBOX_DB")

    def test_03_hide_copy_missing_hint_and_option_when_missing_is_zero(self) -> None:
        """Khi missing_in_sandbox_count == 0, không gợi ý chép bù file thiếu thừa."""
        (self.sandbox_root / "pkg").mkdir(parents=True, exist_ok=True)
        (self.sandbox_root / "pkg" / "app.py").write_text("VALUE = 2\n", encoding="utf-8")

        info = ui_inspect_sandbox_sync_state()
        self.assertEqual(info["state"], "diverged")
        self.assertEqual(info["missing_in_sandbox_count"], 0)
        self.assertEqual(info["different_count"], 1)

        prompt_text = format_sync_divergence_prompt(info)
        self.assertNotIn("chép bù file thiếu", prompt_text.lower())

        state = _make_state(active_env="main", pending_action="")
        res = handle_enter_sandbox("default", None, state)
        labels = [opt["label"] for opt in res.get("options", [])]
        self.assertNotIn("Chép bù file thiếu", labels)
        self.assertIn("Đồng bộ sandbox", labels)

    def test_04_numeric_selection_in_diverged_sync_prompt(self) -> None:
        """Gõ số '1' hoặc '2' chọn đúng hành động khi sandbox lệch main."""
        (self.main_root / "pkg" / "extra_main.py").write_text("EXTRA = True\n", encoding="utf-8")
        (self.sandbox_root / "pkg").mkdir(parents=True, exist_ok=True)
        (self.sandbox_root / "pkg" / "app.py").write_text("VALUE = 2\n", encoding="utf-8")

        state = _make_state(active_env="main", pending_action="")
        res = handle_enter_sandbox("default", None, state)
        self.assertEqual(state.pending_action, "confirm_sync_diverged_sandbox")
        self.assertEqual(res["options"][0]["index"], 1)
        self.assertEqual(res["options"][0]["label"], "Chép bù file thiếu")

        ctx = {"active_env": "sandbox", "active_root": str(self.sandbox_root), "backup_root": str(self.backup_root)}
        picked_res = try_single_system_command("1", ctx, state)
        self.assertIsNotNone(picked_res)
        self.assertTrue((self.sandbox_root / "pkg" / "extra_main.py").exists())
        self.assertEqual(state.pending_action, "")

    def test_05_numeric_selection_in_checkpoint_flow(self) -> None:
        """Gõ số '1' (Tiếp tục) rồi '1' (chạy tiếp) hoặc '2' (Hủy) hoạt động đúng ở checkpoint."""
        ui_copy_missing_files_from_main_to_sandbox()
        save_checkpoint(reason="wip", summary="Sửa UI", next_step_summary="Chạy kiểm thử")

        state = _make_state(active_env="main", pending_action="")
        enter_res = handle_enter_sandbox("default", None, state)
        self.assertEqual(state.pending_action, "checkpoint_choice")
        self.assertEqual([o["label"] for o in enter_res["options"]], ["Tiếp tục", "Hủy"])

        ctx = {"active_env": "sandbox", "active_root": str(self.sandbox_root), "backup_root": str(self.backup_root)}
        step1 = try_single_system_command("1", ctx, state)
        self.assertEqual(step1["che_do"], "checkpoint_awaiting_final_confirm")
        self.assertEqual(state.pending_action, "checkpoint_final_confirm")

        step2 = try_single_system_command("1", ctx, state)
        self.assertEqual(step2["che_do"], "checkpoint_resumed")
        self.assertIsNone(load_checkpoint())


if __name__ == "__main__":
    unittest.main()