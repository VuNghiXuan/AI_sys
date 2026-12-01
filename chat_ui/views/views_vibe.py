# ============================================================================
# File Path: chat_ui/views/views_vibe.py
# Module: Views Dieu Khien Giao Dien Workbench, API Moi Truong Va API Chat
# Linked Files: chat_ui/urls.py, chat_ui/views/vibe_guidance.py,
#               chat_ui/views/ollama_chat_helper.py,
#               chat_ui/services/chat_command_router.py,
#               chat_ui/services/env_backup_service.py,
#               chat_ui/services/checkpoint_service.py,
#               core_policy/env_manager.py, core_policy/intent_seed.py
# ============================================================================

from __future__ import annotations

import json
import logging
import urllib.error
from typing import Any, Dict

from django.conf import settings
from django.http import HttpRequest, JsonResponse
from django.shortcuts import render
from django.views.decorators.http import require_GET, require_POST

from chat_ui.services.chat_command_router import try_handle_chat_command
from chat_ui.services.checkpoint_service import (
    format_checkpoint_entry_prompt,
    load_checkpoint,
    save_checkpoint,
)
from chat_ui.services.env_backup_service import (
    format_sync_divergence_prompt,
    inspect_sandbox_sync_state,
    sync_main_to_sandbox,
)
from chat_ui.views.ollama_chat_helper import (
    call_ollama_fallback,
    record_interruption_checkpoint,
)
from chat_ui.views.vibe_guidance import (
    attach_candidates_if_clarify,
    build_main_vibe_guidance,
    looks_like_code_write_on_main,
)
from core_policy.env_manager import get_active_env, set_active_env
from core_policy.intent_seed import seed_canonical_intents

logger = logging.getLogger(__name__)


@require_GET
def workbench_index(request: HttpRequest):
    """Hiển thị trang Workbench kèm ngữ cảnh môi trường và trạng thái checkpoint hiện tại."""
    env_info = get_active_env()
    return render(
        request,
        "chat_ui/layout/index.html",
        {
            "env_info": env_info,
            "has_checkpoint": bool(load_checkpoint()),
        },
    )


@require_GET
def env_status_api(request: HttpRequest):
    """Trả về thông tin môi trường, đường dẫn làm việc và trạng thái checkpoint nếu có."""
    try:
        return JsonResponse(
            {
                "ok": True,
                "env": get_active_env(),
                "has_checkpoint": bool(load_checkpoint()),
            }
        )
    except Exception as exc:
        logger.error("Lỗi đọc trạng thái môi trường: %s", exc, exc_info=True)
        return JsonResponse({"ok": False, "error": str(exc)}, status=500)


@require_POST
def env_switch_api(request: HttpRequest):
    """Chuyển ngữ cảnh môi trường giữa main và sandbox; lưu checkpoint khi rời sandbox và kiểm tra lệch khi vào sandbox."""
    try:
        body = json.loads(request.body.decode("utf-8") or "{}")
        target_env = (body.get("env") or "").strip().lower()
        current = get_active_env()
        prev_env = current.get("active_env", "main")

        if prev_env == "sandbox" and target_env != "sandbox":
            save_checkpoint(
                reason="api_switch_leave_sandbox",
                summary="Chuyển từ SANDBOX về MAIN qua API.",
                next_step_summary="Quay lại SANDBOX và xác nhận chạy tiếp phần việc đang làm dở.",
            )

        updated = set_active_env(target_env)
        extra_notice = ""
        notice_mode = "switched"

        if updated.get("active_env") == "sandbox":
            ckpt = load_checkpoint()
            if ckpt:
                extra_notice = format_checkpoint_entry_prompt(ckpt)
                notice_mode = "checkpoint_pending"
            else:
                sync_state = inspect_sandbox_sync_state()
                if sync_state["state"] == "missing_or_empty":
                    _, sync_msg = sync_main_to_sandbox(include_snapshot=False)
                    extra_notice = sync_msg
                    notice_mode = "auto_synced"
                elif sync_state["state"] == "diverged":
                    extra_notice = format_sync_divergence_prompt(sync_state)
                    notice_mode = "sync_diverged"

        return JsonResponse(
            {
                "ok": True,
                "env": updated,
                "has_checkpoint": bool(load_checkpoint()),
                "notice_mode": notice_mode,
                "notice": extra_notice,
            }
        )
    except ValueError as exc:
        return JsonResponse({"ok": False, "error": str(exc)}, status=400)
    except Exception as exc:
        logger.error("Lỗi chuyển môi trường: %s", exc, exc_info=True)
        return JsonResponse({"ok": False, "error": str(exc)}, status=500)


@require_POST
def api_chat(request: HttpRequest):
    """Xử lý prompt qua chat: nạp chuẩn ý định nếu cần, bắt lệnh/checkpoint/hỏi lại ý định, hoặc gọi LLM."""
    try:
        body: Dict[str, Any] = json.loads(request.body.decode("utf-8") or "{}")
    except json.JSONDecodeError:
        return JsonResponse({"error": "Dữ liệu JSON không hợp lệ."}, status=400)

    prompt = (body.get("prompt") or "").strip()
    profile = (body.get("profile") or "quality_first_free_first").strip()
    if not prompt:
        return JsonResponse({"error": "Vui lòng nhập nội dung prompt."}, status=400)

    current_env = get_active_env()
    active_env = current_env.get("active_env", "main")

    try:
        seed_canonical_intents()
    except Exception:
        logger.warning("Bỏ qua seed ý định tự động do DB chưa sẵn sàng hoặc đang lỗi", exc_info=True)

    cmd_res = try_handle_chat_command(prompt=prompt, session=None, profile=profile)
    if cmd_res is not None:
        cmd_res["env"] = get_active_env()
        cmd_res.setdefault("has_checkpoint", bool(load_checkpoint()))
        attach_candidates_if_clarify(cmd_res)
        return JsonResponse(cmd_res)

    from intent_router import route_prompt_for_view
    routed = route_prompt_for_view(prompt=prompt, active_env=active_env, ghi_tep=False, switch_env_fn=set_active_env)
    current_env = get_active_env()
    if routed["blocked_on_main"] or looks_like_code_write_on_main(prompt, current_env.get("active_env", "main")):
        guidance = build_main_vibe_guidance(prompt)
        return JsonResponse({"noi_dung": guidance["message"], "che_do": "main_write_guarded", "provider": "local_guard", "profile": profile, "env": current_env, "has_checkpoint": bool(load_checkpoint()), "vibe_steps": guidance["steps"], "sandbox_starter_prompt": guidance["starter_prompt"]})
    if routed["has_elicitation"]:
        msgs = [s.get("elicitation_message", "") for s in routed["elicitation_steps"] if s.get("elicitation_message")]
        return JsonResponse({"noi_dung": "\n\n".join(msgs), "che_do": "intent_elicitation", "provider": "intent_router", "profile": profile, "env": current_env, "has_checkpoint": bool(load_checkpoint()), "steps": routed["steps"]})
    if routed["ground_truth_steps"]:
        gt_lines = [f"[{s.get('intent')}] {s.get('ground_truth', {}).get('summary') or s.get('ground_truth')}" for s in routed["ground_truth_steps"]]
        return JsonResponse({"noi_dung": "\n".join(gt_lines), "che_do": "code_map_ground_truth", "provider": "intent_router", "profile": profile, "env": current_env, "has_checkpoint": bool(load_checkpoint()), "steps": routed["steps"]})

    try:
        reply_text = call_ollama_fallback(prompt=prompt, profile=profile, active_env=active_env)
        return JsonResponse(
            {
                "noi_dung": reply_text,
                "che_do": "local_ollama",
                "provider": getattr(settings, "OLLAMA_FAST_MODEL", "qwen2.5:3b"),
                "profile": profile,
                "env": get_active_env(),
                "has_checkpoint": bool(load_checkpoint()),
            }
        )
    except urllib.error.URLError as exc:
        record_interruption_checkpoint(reason="ollama_connection_error", summary=f"Lỗi kết nối LLM khi xử lý: {prompt[:80]}")
        logger.warning("Lỗi kết nối Ollama: %s", exc)
        return JsonResponse(
            {
                "noi_dung": f"Không kết nối được Ollama local: {exc}",
                "che_do": "chan_ngan_sach_hoac_loi_nguon",
                "provider": "-",
                "profile": profile,
                "env": get_active_env(),
                "has_checkpoint": bool(load_checkpoint()),
            },
            status=503,
        )
    except Exception as exc:
        record_interruption_checkpoint(reason="api_chat_exception", summary=f"Lỗi xử lý prompt: {prompt[:80]}")
        logger.error("Lỗi xử lý api_chat: %s", exc, exc_info=True)
        return JsonResponse({"error": str(exc)}, status=500)