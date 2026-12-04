# File: tests/test_new_five_rules.py | Linked: env_backup_service.py, env_ops/, checkpoint_service.py, env_actions.py, single_command.py
from __future__ import annotations

import os
import tempfile
import time
import unittest
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import patch

from chat_ui.services.checkpoint_service import clear_checkpoint, load_checkpoint, save_checkpoint
from chat_ui.services.env_backup_service import (
    build_sandbox_evidence_report,
    ui_copy_missing_files_from_main_to_sandbox,
    create_sandbox_snapshot,
    ui_get_env_context,
    ui_promote_sandbox_to_main,
    ui_set_active_env,
)
from chat_ui.services.router.env_actions import handle_enter_main, handle_enter_sandbox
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


class FiveNewRulesTests(unittest.TestCase):
    def setUp(self) -> None:
        self.tmp = tempfile.TemporaryDirectory()
        self.base = Path(self.tmp.name)
        self.main_root = self.base / "AI_sys"
        self.sandbox_root = self.base / "AI_sys_sandbox"
        self.backup_root = self.base / "AI_sys_backups"
        self.state_file = self.base / "config" / "env_state.json"
        self.ckpt_file = self.base / "config" / "sandbox_checkpoint.json"

        (self.main_root / "pkg").mkdir(parents=True, exist_ok=True)
        (self.main_root / "pkg" / "app.py").write_text("def run():\n    return 'v1'\n", encoding="utf-8")
        (self.main_root / "pkg" / "from_main.py").write_text("VALUE = 42\n", encoding="utf-8")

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

    def test_01_sandbox_snapshot_rotates_max_three_versions(self) -> None:
        """Quy tắc 2: Snapshot SANDBOX xoay vòng giữ tối đa 3 bản."""
        self.assertEqual(ui_get_env_context()["active_env"], "sandbox")
        self.sandbox_root.mkdir(parents=True, exist_ok=True)
        for idx in range(4):
            (self.sandbox_root / "pkg").mkdir(parents=True, exist_ok=True)
            (self.sandbox_root / "pkg" / "app.py").write_text(f"V = {idx}\n", encoding="utf-8")
            ok, _ = create_sandbox_snapshot(tag=f"step{idx}")
            self.assertTrue(ok)
            time.sleep(0.01)

        snap_dir = self.backup_root / "sandbox_snapshots"
        snaps = sorted([p for p in snap_dir.iterdir() if p.is_dir() and p.name.startswith("snapshot_")])
        self.assertEqual(len(snaps), 3)
        self.assertFalse(any("step0" in p.name for p in snaps))
        self.assertTrue(any("step3" in p.name for p in snaps))

    def test_02_copy_missing_files_preserves_sandbox_edits(self) -> None:
        """Quy tắc 1: Chép bù file thiếu từ MAIN sang SANDBOX nhưng không ghi đè file đang sửa."""
        (self.sandbox_root / "pkg").mkdir(parents=True, exist_ok=True)
        edited_path = self.sandbox_root / "pkg" / "app.py"
        edited_path.write_text("def run():\n    return 'sandbox_wip'\n", encoding="utf-8")

        ok, _, copied = ui_copy_missing_files_from_main_to_sandbox()
        self.assertTrue(ok)
        self.assertIn("pkg/from_main.py", copied)
        self.assertTrue((self.sandbox_root / "pkg" / "from_main.py").exists())
        self.assertEqual(edited_path.read_text(encoding="utf-8"), "def run():\n    return 'sandbox_wip'\n")

    def test_03_smart_checkpoint_skips_clean_and_saves_when_dirty(self) -> None:
        """Quy tắc 3: Rời SANDBOX sạch/khớp MAIN không lưu checkpoint thừa; lệch/dở việc thì lưu."""
        ui_copy_missing_files_from_main_to_sandbox()
        state_clean = _make_state(active_env="sandbox", pending_action="")
        res_clean = handle_enter_main("sandbox", "default", None, state_clean)
        self.assertEqual(res_clean["active_env"], "main")
        self.assertIsNone(load_checkpoint())

        ui_set_active_env("sandbox")
        save_checkpoint(reason="wip", summary="Đang sửa tính năng", next_step_summary="Hoàn tất test")
        state_dirty = _make_state(active_env="sandbox", pending_action="")
        handle_enter_main("sandbox", "default", None, state_dirty)
        ckpt = load_checkpoint()
        self.assertIsNotNone(ckpt)
        self.assertEqual(ckpt["summary"], "Đang sửa tính năng")

    def test_04_reenter_sandbox_with_checkpoint_warns_divergence_and_copies_missing(self) -> None:
        """Quy tắc 3: Vào lại SANDBOX có checkpoint khi MAIN lệch -> cảnh báo lệch & chép bù được."""
        ui_set_active_env("main")
        (self.sandbox_root / "pkg").mkdir(parents=True, exist_ok=True)
        (self.sandbox_root / "pkg" / "app.py").write_text("def run():\n    return 'wip'\n", encoding="utf-8")
        save_checkpoint(reason="leave_sandbox", summary="Đang làm dở", next_step_summary="Chạy tiếp luồng")

        state = _make_state(active_env="main", pending_action="")
        enter_res = handle_enter_sandbox("default", None, state)
        self.assertEqual(enter_res["active_env"], "sandbox")
        self.assertIn("CẢNH BÁO LỆCH ĐỒNG BỘ", enter_res["noi_dung"])
        self.assertEqual(state.pending_action, "checkpoint_choice")

        ctx = {"active_env": "sandbox", "active_root": str(self.sandbox_root), "backup_root": str(self.backup_root)}
        copy_res = try_single_system_command("chép bù file thiếu từ main", ctx, state)
        self.assertIsNotNone(copy_res)
        self.assertTrue((self.sandbox_root / "pkg" / "from_main.py").exists())
        self.assertEqual((self.sandbox_root / "pkg" / "app.py").read_text(encoding="utf-8"), "def run():\n    return 'wip'\n")

    def test_05_quality_gate_blocks_promote_on_ast_error_or_300_plus_lines(self) -> None:
        """Quy tắc 4: Chặn promote sang MAIN nếu có lỗi AST hoặc file >= 300 dòng."""
        (self.sandbox_root / "pkg").mkdir(parents=True, exist_ok=True)
        (self.sandbox_root / "pkg" / "app.py").write_text("def broken(:\n", encoding="utf-8")
        report_ast = build_sandbox_evidence_report()
        self.assertFalse(report_ast["passed_quality_gate"])
        ok_ast, msg_ast = ui_promote_sandbox_to_main()
        self.assertFalse(ok_ast)
        self.assertIn("Lỗi cú pháp AST", msg_ast)

        long_code = "\n".join(f"X_{i} = {i}" for i in range(300)) + "\n"
        (self.sandbox_root / "pkg" / "app.py").write_text(long_code, encoding="utf-8")
        ok_lines, msg_lines = ui_promote_sandbox_to_main()
        self.assertFalse(ok_lines)
        self.assertIn("300 dòng", msg_lines)


if __name__ == "__main__":
    unittest.main()
    # cd /d D:\ThanhVu\ChatBox\AI_sys_sandbox && copy /Y D:\ThanhVu\ChatBox\AI_sys\tests\test_new_five_rules.py tests\test_new_five_rules.py && python manage.py test tests.test_new_five_rules -v 2