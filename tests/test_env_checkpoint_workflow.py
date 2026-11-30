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
#          checkpoint nguyen tu, xoay vong 3 ban backup, khoa ghi tren MAIN,
#          cac tinh huong multi-intent thuc te / hoi lai / 2A, chi dan vibe
#          va endpoint env_switch_api / api_chat.
# ============================================================================

from __future__ import annotations

import json
import os
import shutil
import tempfile
import time
import unittest
import urllib.error
from pathlib import Path
from unittest import mock

import django

os.environ.setdefault("DJANGO_SETTINGS_MODULE", "config.settings")
django.setup()

from django.test import RequestFactory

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
from chat_ui.services.multi_intent_service import looks_like_multi_intent, split_multi_intents
from chat_ui.views.views_vibe import (
    _build_main_vibe_guidance,
    _looks_like_code_write_on_main,
    api_chat,
    env_switch_api,
    record_interruption_checkpoint,
)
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
        self.factory = RequestFactory()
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

    def test_10_vibe_guidance_elicitation_and_2a_flow(self) -> None:
        """Kiểm tra chỉ dẫn vibe 4 bước từ MAIN, chọn số gợi ý, 2A sửa tên file và xác nhận đẩy AI_sys."""
        guidance = _build_main_vibe_guidance("thêm bộ lọc telemetry theo phiên")
        self.assertEqual(len(guidance["steps"]), 4)
        self.assertIn("SANDBOX", guidance["starter_prompt"])

        clarify = try_handle_chat_command("backup", session=None)
        self.assertIsNotNone(clarify)
        self.assertEqual(clarify["che_do"], "env_clarify")

        none_choice = try_handle_chat_command("4", session=None)
        self.assertIsNotNone(none_choice)
        self.assertEqual(none_choice["che_do"], "intent_new_proposal")

        edit_2a = try_handle_chat_command("2A: đặt lại tên file là chat_ui/services/telemetry_filter.py", session=None)
        self.assertIsNotNone(edit_2a)
        self.assertIn("chat_ui/services/telemetry_filter.py", edit_2a["noi_dung"])

        approve_new = try_handle_chat_command("chốt thêm mới", session=None)
        self.assertIsNotNone(approve_new)
        self.assertEqual(approve_new["che_do"], "intent_new_approved")
        self.assertEqual(approve_new["active_env"], "sandbox")

    def test_11_env_switch_and_chat_api_endpoints(self) -> None:
        """Kiểm thử API chuyển môi trường, khóa ghi trên MAIN qua api_chat và fallback khi Ollama lỗi."""
        req_sb = self.factory.post("/api/env/switch/", data=json.dumps({"env": "sandbox"}), content_type="application/json")
        res_sb = env_switch_api(req_sb)
        payload_sb = json.loads(res_sb.content.decode("utf-8"))
        self.assertEqual(res_sb.status_code, 200)
        self.assertTrue(payload_sb["ok"])
        self.assertEqual(payload_sb["env"]["active_env"], "sandbox")

        req_main = self.factory.post("/api/env/switch/", data=json.dumps({"env": "main"}), content_type="application/json")
        res_main = env_switch_api(req_main)
        payload_main = json.loads(res_main.content.decode("utf-8"))
        self.assertTrue(payload_main["has_checkpoint"])

        req_guard = self.factory.post(
            "/api/chat/",
            data=json.dumps({"prompt": "sửa code thêm bộ đếm token"}),
            content_type="application/json",
        )
        res_guard = api_chat(req_guard)
        payload_guard = json.loads(res_guard.content.decode("utf-8"))
        self.assertEqual(res_guard.status_code, 200)
        self.assertEqual(payload_guard["che_do"], "main_write_guarded")
        self.assertIn("sandbox_starter_prompt", payload_guard)

        with mock.patch("chat_ui.views.views_vibe._call_ollama_fallback", side_effect=urllib.error.URLError("refused")):
            req_llm = self.factory.post(
                "/api/chat/",
                data=json.dumps({"prompt": "giải thích kiến trúc hàng đợi"}),
                content_type="application/json",
            )
            res_llm = api_chat(req_llm)
            payload_llm = json.loads(res_llm.content.decode("utf-8"))
            self.assertEqual(res_llm.status_code, 503)
            self.assertEqual(payload_llm["che_do"], "chan_ngan_sach_hoac_loi_nguon")

    def test_12_complex_multi_intent_prompts(self) -> None:
        """Kiểm thử prompt đa vế nhiều từ nối/viết tắt và giữ thứ tự kiểm kê trước khi chuyển."""
        self._safe_write_text(self.main_root / "worker_app" / "apps.py", "class WorkerConfig:\n    pass\n")
        clauses = split_multi_intents("ls file xong thi xem ds app roi chuyen snbox")
        self.assertGreaterEqual(len(clauses), 2)

        res = try_handle_chat_command("thong ke file xong thi xem cac app roi chuyen sanbox", session=None)
        self.assertIsNotNone(res)
        self.assertEqual(res["che_do"], "multi_intent")
        self.assertEqual(res["active_env"], "sandbox")
        self.assertIn("[MAIN]", res["noi_dung"])
        self.assertIn("worker_app", res["noi_dung"])


if __name__ == "__main__":
    unittest.main()

    # python -u manage.py test tests.test_env_checkpoint_workflow -v 2