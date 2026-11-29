# ============================================================================
# File Path: tests/test_env_checkpoint_workflow.py
# Module: Bo Test Tich Hop Moi Truong AI_sys / Sandbox, 3 Backup & Checkpoint
# Linked Files: chat_ui/services/env_backup_service.py,
#               chat_ui/services/checkpoint_service.py,
#               chat_ui/services/chat_command_router.py,
#               chat_ui/services/multi_intent_service.py,
#               chat_ui/views/views_vibe.py,
#               core_policy/env_manager.py
# Purpose: Kiem thu tu dong dong bo 100% file, phat hien lech dong bo,
#          checkpoint nguyen tu, xoay vong 3 ban backup, khoa ghi tren MAIN
#          va cac tinh huong multi-intent thuc te / hoi lai khi mo ho.
# ============================================================================

from __future__ import annotations

import json
import os
import shutil
import tempfile
import time
import unittest
from pathlib import Path
from unittest import mock

import django

os.environ.setdefault("DJANGO_SETTINGS_MODULE", "config.settings")
django.setup()

from chat_ui.services.chat_command_router import try_handle_chat_command
from chat_ui.services.checkpoint_service import clear_checkpoint, load_checkpoint, save_checkpoint
from chat_ui.services.env_backup_service import (
    get_env_context,
    inspect_sandbox_sync_state,
    promote_sandbox_to_main,
    rotate_three_backups,
    set_active_env,
    sync_main_to_sandbox,
)
from chat_ui.services.multi_intent_service import looks_like_multi_intent
from chat_ui.views.views_vibe import _looks_like_code_write_on_main, record_interruption_checkpoint
from core_policy import env_manager
from core_policy.models import ConversationState


class EnvCheckpointWorkflowTests(unittest.TestCase):
    """Kiểm thử cô lập trên thư mục tạm để không ảnh hưởng AI_sys thật."""

    @staticmethod
    def _safe_write_text(path: Path, content: str) -> None:
        path.parent.mkdir(parents=True, exist_ok=True)
        for _ in range(4):
            try:
                path.write_text(content, encoding="utf-8")
                return
            except PermissionError:
                time.sleep(0.05)
        path.write_text(content, encoding="utf-8")

    def setUp(self) -> None:
        self.tmp_dir = Path(tempfile.mkdtemp(prefix="vnx_env_test_"))
        self.main_root = self.tmp_dir / "AI_sys"
        self.sandbox_root = self.tmp_dir / "AI_sys_sandbox"
        self.backup_root = self.tmp_dir / "AI_sys_backups"
        self.ckpt_file = self.tmp_dir / "config" / "sandbox_checkpoint.json"
        self.state_file = self.tmp_dir / "config" / "env_state.json"

        self._safe_write_text(self.main_root / ".git" / "HEAD", "ref: refs/heads/main\n")
        (self.main_root / ".git" / "objects").mkdir(parents=True, exist_ok=True)
        self._safe_write_text(self.main_root / "app.py", "VERSION = 'main_v1'\n")

        ConversationState.objects.filter(session_key="default_workbench").delete()

        self.env_patch = mock.patch.dict(
            os.environ,
            {
                "VNX_MAIN_ROOT": str(self.main_root),
                "VNX_SANDBOX_ROOT": str(self.sandbox_root),
                "VNX_BACKUP_ROOT": str(self.backup_root),
                "VNX_CHECKPOINT_FILE": str(self.ckpt_file),
                "VNX_ENV_STATE_FILE": str(self.state_file),
            },
        )
        self.env_patch.start()
        self.state_patch = mock.patch.object(env_manager, "STATE_FILE_PATH", self.state_file)
        self.state_patch.start()
        set_active_env("main")

    def tearDown(self) -> None:
        clear_checkpoint()
        ConversationState.objects.filter(session_key="default_workbench").delete()
        self.state_patch.stop()
        self.env_patch.stop()
        if self.tmp_dir.exists():
            shutil.rmtree(self.tmp_dir, ignore_errors=True)

    def test_01_full_fidelity_sync_and_no_auto_backup_on_switch(self) -> None:
        """Chuyển sang sandbox khi chưa có dữ liệu sẽ chép 100% file (kể cả .git) và không tạo backup."""
        res = try_handle_chat_command("chuyển sang sandbox", session=None)
        self.assertIsNotNone(res)
        self.assertEqual(res["active_env"], "sandbox")
        self.assertTrue((self.sandbox_root / ".git" / "HEAD").exists())
        self.assertEqual((self.sandbox_root / "app.py").read_text(encoding="utf-8"), "VERSION = 'main_v1'\n")
        self.assertFalse((self.backup_root / "backup_01").exists())

    def test_02_detect_divergence_and_resync_or_keep(self) -> None:
        """Khi sandbox bị sửa lệch so với main, vào sandbox phải báo lệch và hỏi đồng bộ."""
        sync_main_to_sandbox(include_snapshot=False)
        self._safe_write_text(self.sandbox_root / "app.py", "VERSION = 'sandbox_modified'\n")
        self._safe_write_text(self.sandbox_root / "extra_note.txt", "temp\n")
        set_active_env("main")

        info = inspect_sandbox_sync_state()
        self.assertEqual(info["state"], "diverged")
        self.assertEqual(info["different_count"], 1)
        self.assertEqual(info["extra_in_sandbox_count"], 1)

        res = try_handle_chat_command("chuyển sang sandbox", session=None)
        self.assertEqual(res["che_do"], "sandbox_sync_diverged")

        sync_res = try_handle_chat_command("đồng bộ sandbox", session=None)
        self.assertIsNotNone(sync_res)
        self.assertEqual((self.sandbox_root / "app.py").read_text(encoding="utf-8"), "VERSION = 'main_v1'\n")
        self.assertFalse((self.sandbox_root / "extra_note.txt").exists())

    def test_03_checkpoint_view_items_cancel_and_resume_two_step(self) -> None:
        """Kiểm tra lưu checkpoint khi rời sandbox, xem mục đã làm không mất trạng thái, Hủy hoặc Tiếp tục."""
        set_active_env("sandbox")
        save_checkpoint(
            reason="manual_test",
            summary="Đang cập nhật bộ định tuyến",
            completed_items=["Tạo checkpoint_service.py", "Cập nhật env_backup_service.py"],
            next_step_summary="Kiểm tra luồng xác nhận lần cuối trên sandbox",
            touched_files=["chat_ui/services/chat_command_router.py"],
        )

        leave_res = try_handle_chat_command("chuyển sang main", session=None)
        self.assertIsNotNone(leave_res)
        self.assertIn("checkpoint", leave_res["noi_dung"].lower())
        self.assertIsNotNone(load_checkpoint())

        enter_res = try_handle_chat_command("chuyển sang sandbox", session=None)
        self.assertIsNotNone(enter_res)
        self.assertEqual(enter_res["che_do"], "sandbox_checkpoint_pending")

        view_res = try_handle_chat_command("các mục đã làm", session=None)
        self.assertIsNotNone(view_res)
        self.assertEqual(view_res["che_do"], "checkpoint_viewed_items")
        self.assertIn("Tạo checkpoint_service.py", view_res["noi_dung"])
        self.assertIsNotNone(load_checkpoint())

        cont_res = try_handle_chat_command("Tiếp tục", session=None)
        self.assertIsNotNone(cont_res)
        self.assertEqual(cont_res["che_do"], "checkpoint_awaiting_final_confirm")
        self.assertIsNotNone(load_checkpoint())

        done_res = try_handle_chat_command("chạy tiếp", session=None)
        self.assertIsNotNone(done_res)
        self.assertEqual(done_res["che_do"], "checkpoint_resumed")
        self.assertIsNone(load_checkpoint())

        save_checkpoint(reason="test_cancel", summary="Tác vụ thử hủy")
        self.assertIsNotNone(load_checkpoint())
        try_handle_chat_command("chuyển sang sandbox", session=None)
        cancel_res = try_handle_chat_command("Hủy", session=None)
        self.assertIsNotNone(cancel_res)
        self.assertEqual(cancel_res["che_do"], "checkpoint_discarded")
        self.assertIsNone(load_checkpoint())

    def test_04_interruption_hook_and_three_backup_rotation_promote(self) -> None:
        """Kiểm tra hook gián đoạn trên sandbox, xoay vòng 3 bản backup và đẩy sang AI_sys."""
        sync_main_to_sandbox(include_snapshot=False)
        self._safe_write_text(self.sandbox_root / "app.py", "VERSION = 'v2_ready'\n")
        set_active_env("sandbox")

        record_interruption_checkpoint(reason="power_loss", summary="Mất điện đột ngột")
        self.assertIsNotNone(load_checkpoint())
        clear_checkpoint()

        ok, _ = rotate_three_backups()
        self.assertTrue(ok)
        self.assertTrue((self.backup_root / "backup_01" / "app.py").exists())
        self.assertEqual((self.backup_root / "backup_01" / "app.py").read_text(encoding="utf-8"), "VERSION = 'main_v1'\n")

        ok_prom, _ = promote_sandbox_to_main()
        self.assertTrue(ok_prom)
        self.assertEqual((self.main_root / "app.py").read_text(encoding="utf-8"), "VERSION = 'v2_ready'\n")
        self.assertTrue((self.backup_root / "backup_02" / "app.py").exists())

    def test_05_main_write_guard_and_ctx_shape(self) -> None:
        """Đang ở main thì cảnh báo khi yêu cầu sửa code; ngữ cảnh môi trường trả đủ khóa."""
        self.assertTrue(_looks_like_code_write_on_main("sửa code hàm xử lý", "main"))
        self.assertFalse(_looks_like_code_write_on_main("sửa code hàm xử lý", "sandbox"))
        ctx = get_env_context(None)
        for key in ("active_env", "active_root", "main_root", "sandbox_root", "backup_root"):
            self.assertIn(key, ctx)
        self.assertTrue(json.loads(self.state_file.read_text(encoding="utf-8"))["active_env"] in ("main", "sandbox"))

    def test_06_checkpoint_confirm_variants_and_cancel_after_view(self) -> None:
        """Kiểm tra các từ khóa xác nhận lần cuối và xem mục đã làm rồi bấm Hủy."""
        set_active_env("sandbox")
        for phrase in ("xác nhận", "đồng ý", "ok", "chốt"):
            save_checkpoint(reason="variant_test", summary="Chạy thử từ khóa xác nhận", next_step_summary="Bước kế tiếp")
            try_handle_chat_command("chuyển sang sandbox", session=None)
            try_handle_chat_command("Tiếp tục", session=None)
            res = try_handle_chat_command(phrase, session=None)
            self.assertIsNotNone(res, f"Không khớp từ khóa xác nhận: {phrase}")
            self.assertEqual(res["che_do"], "checkpoint_resumed")
            self.assertIsNone(load_checkpoint())

        save_checkpoint(reason="view_then_cancel", summary="Xem rồi hủy")
        try_handle_chat_command("chuyển sang sandbox", session=None)
        try_handle_chat_command("xem tiến độ", session=None)
        self.assertIsNotNone(load_checkpoint())
        cancel_res = try_handle_chat_command("hủy checkpoint", session=None)
        self.assertIsNotNone(cancel_res)
        self.assertEqual(cancel_res["che_do"], "checkpoint_discarded")
        self.assertIsNone(load_checkpoint())

    def test_07_realistic_multi_intent_typos_and_env_switch(self) -> None:
        """Kiểm thử multi-intent thực tế: không dùng 'và', sai chính tả/thiếu dấu, đổi môi trường."""
        self._safe_write_text(self.main_root / "sample_app" / "apps.py", "class SampleConfig:\n    pass\n")

        res = try_handle_chat_command("thong ke file di, chuyen sanbox", session=None)
        self.assertIsNotNone(res)
        self.assertEqual(res["che_do"], "multi_intent")
        self.assertEqual(res["active_env"], "sandbox")
        self.assertIn("[MAIN]", res["noi_dung"])
        self.assertIn("app.py", res["noi_dung"])

        res_back = try_handle_chat_command("xem cac app, doi qua main", session=None)
        self.assertIsNotNone(res_back)
        self.assertEqual(res_back["che_do"], "multi_intent")
        self.assertEqual(res_back["active_env"], "main")
        self.assertIn("sample_app", res_back["noi_dung"])

    def test_08_unclear_multi_intent_asks_back_with_suggestions(self) -> None:
        """Khi vế trong multi-intent chưa rõ ràng, phải hỏi lại và liệt kê gợi ý ý định."""
        res = try_handle_chat_command("thong ke file di, doi thu", session=None)
        self.assertIsNotNone(res)
        self.assertEqual(res["che_do"], "env_clarify")
        self.assertIn("app.py", res["noi_dung"])
        self.assertTrue(len(res.get("candidates") or []) >= 1)

    def test_09_single_clause_and_main_write_guard_in_multi_intent(self) -> None:
        """Câu 1 ý không bị tách nhầm; vế sửa code trên MAIN bị khóa an toàn."""
        self.assertFalse(looks_like_multi_intent("tim ham xu ly loi va retry"))
        guard_res = try_handle_chat_command("thong ke file, sua code ham xu ly", session=None)
        self.assertIsNotNone(guard_res)
        self.assertIn("bị khóa trên bản chính", guard_res["noi_dung"])


if __name__ == "__main__":
    unittest.main()