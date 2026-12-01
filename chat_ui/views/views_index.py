# ============================================================================
# File Path: chat_ui/views/views_index.py
# Module: View Render Giao Dien Va Endpoint JSON Cho Chat UI
# Purpose: Phuc vu trang giao dien chat/dieu phoi va xu ly request POST /api/chat
#          thong qua bo dieu phoi y dinh (route_prompt_for_view).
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
from core_policy.env_manager import get_active_env, set_active_env
from core_policy.intent_seed import seed_canonical_intents
from core_policy.loader import tai_cau_hinh_chien_thuat
from core_policy.models import ConversationState
from intent_router import route_prompt_for_view

logger = logging.getLogger(__name__)


def _ensure_canonical_intents_safe() -> None:
    """Nap du lieu y dinh chuan neu bang DB da ton tai; bo qua neu chua migrate."""
    try:
        seed_canonical_intents()
    except Exception:
        logger.debug("Bo qua nap y dinh tu dong do bang DB chua san sang", exc_info=True)


def _attach_candidates_if_clarify(res: dict[str, Any]) -> None:
    """Dinh kem danh sach ung vien khi dang hoi lai y dinh de UI dung nut chon."""
    if res.get("che_do") not in ("env_clarify_1a_2c", "env_clarify") or res.get("candidates"):
        return
    try:
        state = ConversationState.objects.filter(session_key="default_workbench").first()
        if state and state.last_candidates_json:
            parsed = json.loads(state.last_candidates_json)
            if isinstance(parsed, list) and parsed:
                res["candidates"] = parsed
    except Exception:
        logger.debug("Khong doc duoc last_candidates_json cho UI", exc_info=True)


def _format_ground_truth_lines(steps: list[dict[str, Any]]) -> list[str]:
    """Tao danh sach dong tom tat tu ground_truth_steps giong views_vibe."""
    lines: list[str] = []
    for step in steps:
        gt = step.get("ground_truth") or {}
        summary = gt.get("summary") or gt
        lines.append("[" + str(step.get("intent")) + "] " + str(summary))
    return lines


@require_GET
@ensure_csrf_cookie
def trang_chu(request: HttpRequest) -> HttpResponse:
    """Hien thi giao dien chinh kem profile, ngan sach, checkpoint va moi truong."""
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
    """Xu ly POST /api/chat: lenh he thong - - truth / chat."""
    try:
        payload: dict[str, Any] = json.loads(request.body.decode("utf-8") or "{}")
    except (UnicodeDecodeError, json.JSONDecodeError):
        return JsonResponse({"error": "JSON payload khong hop le."}, status=400)

    prompt = str(payload.get("prompt") or "").strip()
    ghi_tep = bool(payload.get("ghi_tep", False))
    profile = str(payload.get("profile") or "quality_first_free_first").strip()
    if not prompt:
        return JsonResponse({"error": "Vui long nhap noi dung prompt."}, status=400)

    _ensure_canonical_intents_safe()
    current_env = get_active_env()
    active_env = str(current_env.get("active_env") or "main")
    has_ckpt = bool(load_checkpoint())

    try:
        cmd_res = try_handle_chat_command(prompt=prompt, session=None, profile=profile)
    except Exception as exc:
        logger.error("Loi xu ly chat_command_router: %s", exc, exc_info=True)
        return JsonResponse({"error": f"Loi dieu khien moi truong: {exc}"}, status=500)

    if cmd_res is not None:
        cmd_res["env"] = get_active_env()
        cmd_res.setdefault("has_checkpoint", has_ckpt)
        _attach_candidates_if_clarify(cmd_res)
        return JsonResponse(cmd_res)

    routed = route_prompt_for_view(prompt=prompt, active_env=active_env, ghi_tep=ghi_tep, switch_env_fn=set_active_env)
    latest_env = get_active_env()
    if routed.get("blocked_on_main"):
        return JsonResponse({
            "noi_dung": (
                "Dang dung o ban chinh MAIN (AI_sys) - thao tac ghi/sua code truc tiep dang duoc khoa an toan.\n"
                "Hay chuyen sang SANDBOX (AI_sys_sandbox) truoc."
            ),
            "che_do": "main_write_guarded",
            "provider": "local_guard",
            "profile": profile,
            "env": latest_env,
            "has_checkpoint": has_ckpt,
        })

    gt_steps = routed.get("ground_truth_steps") or []
    if gt_steps:
        return JsonResponse({
            "noi_dung": "\n".join(_format_ground_truth_lines(gt_steps)),
            "che_do": "code_map_ground_truth",
            "provider": "intent_router",
            "profile": profile,
            "env": latest_env,
            "has_checkpoint": has_ckpt,
            "steps": routed.get("steps"),
        })

    try:
        ket_qua = xu_ly_prompt_chat(prompt=prompt, ghi_tep=ghi_tep)
        if isinstance(ket_qua, dict):
            ket_qua.setdefault("profile", profile)
            ket_qua["env"] = get_active_env()
            ket_qua.setdefault("has_checkpoint", has_ckpt)
        return JsonResponse(ket_qua)
    except Exception as exc:
        logger.error("Loi xu ly xu_ly_prompt_chat: %s", exc, exc_info=True)
        return JsonResponse({"error": str(exc)}, status=500)
