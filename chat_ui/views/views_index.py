# ============================================================================
# File Path: chat_ui/views/views_index.py
# Module: View Render Giao Dien Va Endpoint JSON Cho Chat UI
# Linked Files: chat_ui/urls.py,
#               chat_ui/views/views_vibe.py,
#               chat_ui/services/chat_command_router.py,
#               chat_ui/services/env_backup_service.py,
#               chat_ui/services/services_index.py,
#               core_policy/env_manager.py,
#               core_policy/loader.py
# Purpose: Phuc vu trang giao dien chat/dieu phoi va xu ly request POST /api/chat
#          (bat lenh dieu khien moi truong/sandbox/backup truoc khi goi LLM).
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
from chat_ui.services.services_index import xu_ly_prompt_chat
from core_policy.env_manager import get_active_env
from core_policy.loader import tai_cau_hinh_chien_thuat

logger = logging.getLogger(__name__)


@require_GET
@ensure_csrf_cookie
def trang_chu(request: HttpRequest) -> HttpResponse:
    """Hien thi giao dien chinh kem profile, ngan sach va moi truong hien hanh."""
    policy = tai_cau_hinh_chien_thuat(bat_buoc_tai_lai=True)
    budget = policy.lay_ngan_sach_hieu_luc()
    env_info = get_active_env()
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
        },
    )


@require_POST
def api_chat(request: HttpRequest) -> JsonResponse:
    """Nhan prompt tu UI: xu ly lenh he thong truoc, neu khong moi goi gateway."""
    try:
        payload: dict[str, Any] = json.loads(request.body.decode("utf-8") or "{}")
    except (UnicodeDecodeError, json.JSONDecodeError):
        return JsonResponse({"error": "JSON payload không hợp lệ."}, status=400)

    prompt = str(payload.get("prompt") or "").strip()
    ghi_tep = bool(payload.get("ghi_tep", False))
    profile = str(payload.get("profile") or "quality_first_free_first").strip()

    if not prompt:
        return JsonResponse({"error": "Vui lòng nhập nội dung prompt."}, status=400)

    # 1. Bat cac lenh dieu khien moi truong / sandbox / 3 backup / day AI_sys
    # Khong dung request.session de tranh loi khi chua migrate bang django_session
    try:
        cmd_res = try_handle_chat_command(
            prompt=prompt,
            session=None,
            profile=profile,
        )
    except Exception as exc:
        logger.error("Loi xu ly chat_command_router: %s", exc, exc_info=True)
        return JsonResponse({"error": f"Lỗi điều khiển môi trường: {exc}"}, status=500)

    if cmd_res is not None:
        cmd_res["env"] = get_active_env()
        return JsonResponse(cmd_res)

    # 2. Neu khong phai lenh dieu khien he thong -> di qua luong chat/gateway
    try:
        ket_qua = xu_ly_prompt_chat(prompt=prompt, ghi_tep=ghi_tep)
        if isinstance(ket_qua, dict):
            ket_qua.setdefault("profile", profile)
            ket_qua["env"] = get_active_env()
        return JsonResponse(ket_qua)
    except Exception as exc:
        logger.error("Loi xu ly xu_ly_prompt_chat: %s", exc, exc_info=True)
        return JsonResponse({"error": str(exc)}, status=500)