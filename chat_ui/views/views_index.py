# ============================================================================
# File Path: chat_ui/views/views_index.py
# Module: View Render Giao Dien Va Endpoint JSON Cho Chat UI
# Linked Files: chat_ui/urls.py,
#               chat_ui/views/views_vibe.py,
#               chat_ui/services/chat_command_router.py,
#               chat_ui/services/checkpoint_service.py,
#               chat_ui/services/env_backup_service.py,
#               chat_ui/services/services_index.py,
#               core_policy/env_manager.py,
#               core_policy/intent_seed.py,
#               core_policy/loader.py,
#               chat_ui/templates/chat_ui/layout/base.html,
#               chat_ui/templates/chat_ui/layout/index.html
# Purpose: Phuc vu trang giao dien chat/dieu phoi va xu ly request POST /api/chat
#          (bat lenh dieu khien moi truong/sandbox/backup/checkpoint/hoi lai
#          y dinh truoc khi goi gateway).
# ============================================================================

from __future__ import annotations

import json
import logging
from typing import Any

from django.http import HttpRequest, HttpResponse, JsonResponse
from django.shortcuts import render
from django.views.decorators.csrf import ensure_csrf_cookie
from django.views.decorators.http import require_GET, require_POST

from chat_ui.services.chat_command_router import try_handle_chat_command
from chat_ui.services.checkpoint_service import load_checkpoint
from chat_ui.services.services_index import xu_ly_prompt_chat
from core_policy.env_manager import get_active_env
from core_policy.intent_seed import normalize_vi_text, seed_canonical_intents
from core_policy.loader import tai_cau_hinh_chien_thuat
from core_policy.models import ConversationState

logger = logging.getLogger(__name__)

# Các từ khóa gợi ý sửa/tạo/ghi code — cần đi qua Sandbox, không ghi trực tiếp lên AI_sys
_CODE_WRITE_KEYWORDS = (
    "sua code",
    "sua ham",
    "sua file",
    "viet code",
    "them tinh nang",
    "tao file",
    "toi uu code",
    "fix bug",
)


def _should_block_direct_main_write(prompt: str, ghi_tep: bool, active_env: str) -> bool:
    """Chặn yêu cầu ghi/sửa code trực tiếp khi đang ở môi trường bản chính (main / AI_sys)."""
    if active_env != "main":
        return False
    if ghi_tep:
        return True
    norm = normalize_vi_text(prompt)
    return any(kw in norm for kw in _CODE_WRITE_KEYWORDS)


def _ensure_canonical_intents_safe() -> None:
    """Nạp dữ liệu ý định/từ khóa chuẩn nếu bảng DB đã tồn tại; bỏ qua êm nếu chưa migrate."""
    try:
        seed_canonical_intents()
    except Exception:
        logger.debug("Bỏ qua nạp ý định tự động do bảng DB chưa sẵn sàng", exc_info=True)


def _attach_candidates_if_clarify(res: dict[str, Any]) -> None:
    """Đính kèm danh sách ứng viên khi đang hỏi lại ý định để UI dựng nút chọn theo số."""
    if res.get("che_do") not in ("env_clarify_1a_2c", "env_clarify") or res.get("candidates"):
        return
    try:
        state = ConversationState.objects.filter(session_key="default_workbench").first()
        if state and state.last_candidates_json:
            parsed = json.loads(state.last_candidates_json)
            if isinstance(parsed, list) and parsed:
                res["candidates"] = parsed
    except Exception:
        logger.debug("Không đọc được last_candidates_json cho UI", exc_info=True)


@require_GET
@ensure_csrf_cookie
def trang_chu(request: HttpRequest) -> HttpResponse:
    """Hiển thị giao diện chính kèm profile, ngân sách, checkpoint và ngữ cảnh môi trường."""
    policy = tai_cau_hinh_chien_thuat(bat_buoc_tai_lai=True)
    budget = policy.lay_ngan_sach_hieu_luc()
    env_info = get_active_env()
    has_checkpoint = bool(load_checkpoint())
    return render(
        request,
        "chat_ui/layout/index.html",
        {
            "active_profile": policy.active_profile,
            "profiles": list(policy.profiles.keys()),
            "max_step_tokens": budget.max_total_tokens_per_step,
            "max_llm_calls": budget.max_llm_calls_per_turn,
            "max_output_files": policy.file_limits.max_output_files_per_turn,
            "env_info": env_info,
            "has_checkpoint": has_checkpoint,
        },
    )


@require_POST
def api_chat(request: HttpRequest) -> JsonResponse:
    """Nhận prompt từ UI: bắt lệnh hệ thống / checkpoint / hỏi lại ý định trước, rồi kiểm tra an toàn main/sandbox."""
    try:
        payload: dict[str, Any] = json.loads(request.body.decode("utf-8") or "{}")
    except (UnicodeDecodeError, json.JSONDecodeError):
        return JsonResponse({"error": "JSON payload không hợp lệ."}, status=400)

    prompt = str(payload.get("prompt") or "").strip()
    ghi_tep = bool(payload.get("ghi_tep", False))
    profile = str(payload.get("profile") or "quality_first_free_first").strip()

    if not prompt:
        return JsonResponse({"error": "Vui lòng nhập nội dung prompt."}, status=400)

    _ensure_canonical_intents_safe()
    current_env = get_active_env()
    active_env = str(current_env.get("active_env") or "main")

    # Không dùng request.session để tránh lỗi khi chưa khởi tạo bảng django_session
    try:
        cmd_res = try_handle_chat_command(
            prompt=prompt,
            session=None,
            profile=profile,
        )
    except Exception as exc:
        logger.error("Lỗi xử lý chat_command_router: %s", exc, exc_info=True)
        return JsonResponse({"error": f"Lỗi điều khiển môi trường: {exc}"}, status=500)

    if cmd_res is not None:
        cmd_res["env"] = get_active_env()
        cmd_res.setdefault("has_checkpoint", bool(load_checkpoint()))
        _attach_candidates_if_clarify(cmd_res)
        return JsonResponse(cmd_res)

    # Chặn ghi/sửa code trực tiếp trên bản chính AI_sys để buộc qua luồng Sandbox an toàn
    if _should_block_direct_main_write(prompt=prompt, ghi_tep=ghi_tep, active_env=active_env):
        return JsonResponse(
            {
                "noi_dung": (
                    "Đang đứng ở bản chính MAIN (AI_sys) — thao tác ghi/sửa code trực tiếp đang được khóa an toàn.\n"
                    "Hãy chuyển sang SANDBOX (AI_sys_sandbox) trước (gõ 'chuyển sang sandbox' hoặc bấm nút Chuyển Sandbox)."
                ),
                "che_do": "main_write_guarded",
                "provider": "local_guard",
                "profile": profile,
                "env": current_env,
                "has_checkpoint": bool(load_checkpoint()),
            }
        )

    try:
        ket_qua = xu_ly_prompt_chat(prompt=prompt, ghi_tep=ghi_tep)
        if isinstance(ket_qua, dict):
            ket_qua.setdefault("profile", profile)
            ket_qua["env"] = get_active_env()
            ket_qua.setdefault("has_checkpoint", bool(load_checkpoint()))
        return JsonResponse(ket_qua)
    except Exception as exc:
        logger.error("Lỗi xử lý xu_ly_prompt_chat: %s", exc, exc_info=True)
        return JsonResponse({"error": str(exc)}, status=500)