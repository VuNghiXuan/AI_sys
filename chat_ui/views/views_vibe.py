# ============================================================================
# File Path: chat_ui/views_vibe.py
# Module: Views Dieu Khien Giao Dien Workbench, API Moi Truong Va API Chat
# Linked Files: chat_ui/urls.py,
#               chat_ui/services/chat_command_router.py,
#               chat_ui/services/env_backup_service.py,
#               core_policy/env_manager.py,
#               chat_ui/templates/chat_ui/layout/base.html,
#               chat_ui/templates/chat_ui/layout/index.html,
#               chat_ui/static/chat_ui/js/workbench.js,
#               chat_ui/static/chat_ui/js/env_switcher.js
# Purpose: Hien thi Workbench, trang thai/chuyen moi truong va dinh tuyen
#          lenh dieu khien qua chat truoc khi goi LLM.
# ============================================================================

from __future__ import annotations

import json
import logging
import urllib.error
import urllib.request
from typing import Any, Dict

from django.conf import settings
from django.http import HttpRequest, JsonResponse
from django.shortcuts import render
from django.views.decorators.http import require_GET, require_POST

from chat_ui.services.chat_command_router import try_handle_chat_command
from core_policy.env_manager import get_active_env, set_active_env

logger = logging.getLogger(__name__)


def _call_ollama_fallback(prompt: str, profile: str) -> str:
    """Goi Ollama local khi prompt khong phai lenh dieu khien he thong."""
    base_url = getattr(settings, "OLLAMA_BASE_URL", "http://127.0.0.1:11434").rstrip("/")
    model_name = getattr(settings, "OLLAMA_FAST_MODEL", "qwen2.5:3b")
    timeout_sec = float(getattr(settings, "OLLAMA_CHAT_TIMEOUT", 90.0))

    payload = json.dumps(
        {
            "model": model_name,
            "prompt": f"[Profile: {profile}]\n{prompt}",
            "stream": False,
        }
    ).encode("utf-8")

    req = urllib.request.Request(
        f"{base_url}/api/generate",
        data=payload,
        headers={"Content-Type": "application/json"},
        method="POST",
    )
    with urllib.request.urlopen(req, timeout=timeout_sec) as resp:
        data = json.loads(resp.read().decode("utf-8"))
        return (data.get("response") or "").strip() or "Model khong tra ve noi dung."


@require_GET
def workbench_index(request: HttpRequest):
    """Hien thi trang Workbench kem ngu canh moi truong hien tai."""
    env_info = get_active_env()
    return render(
        request,
        "chat_ui/layout/index.html",
        {
            "env_info": env_info,
        },
    )


@require_GET
def env_status_api(request: HttpRequest):
    """Tra ve thong tin moi truong va duong dan lam viec hien tai."""
    try:
        return JsonResponse({"ok": True, "env": get_active_env()})
    except Exception as exc:
        logger.error("Loi doc trang thai moi truong: %s", exc, exc_info=True)
        return JsonResponse({"ok": False, "error": str(exc)}, status=500)


@require_POST
def env_switch_api(request: HttpRequest):
    """Chuyen ngu canh moi truong giua main (AI_sys) va sandbox (AI_sys_sandbox)."""
    try:
        body = json.loads(request.body.decode("utf-8") or "{}")
        target_env = body.get("env", "")
        updated = set_active_env(target_env)
        return JsonResponse({"ok": True, "env": updated})
    except ValueError as exc:
        return JsonResponse({"ok": False, "error": str(exc)}, status=400)
    except Exception as exc:
        logger.error("Loi chuyen moi truong: %s", exc, exc_info=True)
        return JsonResponse({"ok": False, "error": str(exc)}, status=500)


@require_POST
def api_chat(request: HttpRequest):
    """Xu ly prompt qua chat: bat lenh he thong truoc, neu khong phai moi goi LLM."""
    try:
        body: Dict[str, Any] = json.loads(request.body.decode("utf-8") or "{}")
    except json.JSONDecodeError:
        return JsonResponse({"error": "Du lieu JSON khong hop le."}, status=400)

    prompt = (body.get("prompt") or "").strip()
    profile = (body.get("profile") or "quality_first_free_first").strip()
    if not prompt:
        return JsonResponse({"error": "Vui long nhap noi dung prompt."}, status=400)

    # 1. Bat cac lenh dieu khien moi truong / sandbox / 3 backup / day AI_sys
    cmd_res = try_handle_chat_command(
        prompt=prompt,
        session=request.session,
        profile=profile,
    )
    if cmd_res is not None:
        cmd_res["env"] = get_active_env()
        return JsonResponse(cmd_res)

    # 2. Neu khong phai lenh dieu khien he thong, moi goi LLM local
    try:
        reply_text = _call_ollama_fallback(prompt=prompt, profile=profile)
        return JsonResponse(
            {
                "noi_dung": reply_text,
                "che_do": "local_ollama",
                "provider": getattr(settings, "OLLAMA_FAST_MODEL", "qwen2.5:3b"),
                "profile": profile,
                "env": get_active_env(),
            }
        )
    except urllib.error.URLError as exc:
        logger.warning("Loi ket noi Ollama: %s", exc)
        return JsonResponse(
            {
                "noi_dung": f"Khong ket noi duoc Ollama local: {exc}",
                "che_do": "chan_ngan_sach_hoac_loi_nguon",
                "provider": "-",
                "profile": profile,
                "env": get_active_env(),
            },
            status=503,
        )
    except Exception as exc:
        logger.error("Loi xu ly api_chat: %s", exc, exc_info=True)
        return JsonResponse({"error": str(exc)}, status=500)