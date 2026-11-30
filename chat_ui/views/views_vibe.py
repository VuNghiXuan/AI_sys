# ============================================================================
# File Path: chat_ui/views/views_vibe.py
# Module: Views Dieu Khien Giao Dien Workbench, API Moi Truong Va API Chat
# Linked Files: chat_ui/urls.py,
#               chat_ui/views/views_index.py,
#               chat_ui/services/chat_command_router.py,
#               chat_ui/services/env_backup_service.py,
#               chat_ui/services/checkpoint_service.py,
#               core_policy/env_manager.py,
#               core_policy/intent_seed.py
# Purpose: Hien thi Workbench, trang thai/chuyen moi truong (kem checkpoint &
#          kiem tra lech dong bo), dinh tuyen lenh chat va goi LLM an toan.
# ============================================================================

from __future__ import annotations

import json
import logging
import urllib.error
import urllib.request
from typing import Any, Dict, List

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
from core_policy.env_manager import get_active_env, set_active_env
from core_policy.intent_seed import normalize_vi_text, seed_canonical_intents
from core_policy.models import ConversationState

logger = logging.getLogger(__name__)

_CODE_WRITE_HINTS = (
    "sua code",
    "sua ham",
    "sua file",
    "viet code",
    "them tinh nang",
    "them ham",
    "them view",
    "tao file",
    "tao app",
    "tao module",
    "hoan chinh code",
    "chot code",
    "toi uu code",
    "fix bug",
)


def _looks_like_code_write_on_main(prompt: str, active_env: str) -> bool:
    """Kiểm tra nếu đang ở bản chính (AI_sys) mà yêu cầu sửa/viết code để cảnh báo chuyển Sandbox."""
    if active_env != "main":
        return False
    norm = normalize_vi_text(prompt)
    return any(kw in norm for kw in _CODE_WRITE_HINTS)


def _build_main_vibe_guidance(prompt: str) -> Dict[str, Any]:
    """Dựng lộ trình 4 chặng vibe code trên SANDBOX khi yêu cầu viết/sửa code phát sinh từ MAIN."""
    clean_goal = " ".join((prompt or "").strip().split())
    steps: List[str] = [
        "1. Tạo app / khung nền: Đồng bộ AI_sys_sandbox từ AI_sys (giữ 100% file/thư mục), rà AST Symbol Map chống trùng lặp, giữ file < 300 dòng code.",
        "2. Thêm / sửa code: Thao tác trên AI_sys_sandbox, đủ header đường dẫn/liên kết file, dùng logging chuẩn thay cho print().",
        "3. Test & đối chiếu diff: Chạy test & so diff với mốc AI_sys; nếu hành vi thực tế lệch thì dùng phễu truy xuất trình tự trên DOS trước khi sửa.",
        "4. Hoàn chỉnh & đẩy AI_sys: Chốt bản hoàn chỉnh trên AI_sys_sandbox, xoay vòng 3 bản backup (backup_03 -> backup_01) rồi mới đẩy sang AI_sys.",
    ]
    starter_prompt = (
        f"Chuyển sang SANDBOX và thực hiện đủ 4 bước (tạo app/khung -> thêm/sửa code "
        f"-> test & so diff -> hoàn chỉnh): {clean_goal}"
    )
    message = (
        "Bạn đang ở bản chính MAIN (AI_sys) — luồng ghi/sửa code trực tiếp đang được khóa an toàn.\n"
        f"Mục tiêu: {clean_goal}\n"
        "Lộ trình thực hiện trên SANDBOX (AI_sys_sandbox):\n"
        + "\n".join(steps)
        + "\nHãy chuyển sang SANDBOX trước rồi mới thực hiện (gõ 'chuyển sang sandbox' hoặc bấm nút bên dưới)."
    )
    return {
        "message": message,
        "steps": steps,
        "starter_prompt": starter_prompt,
    }


def _attach_candidates_if_clarify(res: Dict[str, Any]) -> None:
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


def record_interruption_checkpoint(reason: str = "interrupted", summary: str = "", next_step: str = "") -> None:
    """Hook gọi khi gặp sự cố gián đoạn (mất kết nối, hết token, ngắt điện/sập nguồn) lúc đang dùng Sandbox."""
    current = get_active_env()
    if current.get("active_env") == "sandbox":
        save_checkpoint(
            reason=reason,
            summary=summary or f"Gián đoạn ({reason}) khi đang làm việc trên AI_sys_sandbox.",
            next_step_summary=next_step or "Kiểm tra tiến độ và xác nhận chạy tiếp trên AI_sys_sandbox.",
        )


def _call_ollama_fallback(prompt: str, profile: str, active_env: str) -> str:
    """Gọi Ollama local khi không phải lệnh điều khiển hệ thống; gắn ngữ cảnh môi trường gọn."""
    base_url = getattr(settings, "OLLAMA_BASE_URL", "http://127.0.0.1:11434").rstrip("/")
    model_name = getattr(settings, "OLLAMA_FAST_MODEL", "qwen2.5:3b")
    timeout_sec = float(getattr(settings, "OLLAMA_CHAT_TIMEOUT", 90.0))

    env_label = (
        "SANDBOX (AI_sys_sandbox)"
        if active_env == "sandbox"
        else "MAIN (AI_sys - chi doc/tu van, khong sua truc tiep)"
    )
    system_instruction = (
        "Bạn là trợ lý kỹ thuật làm việc trên hệ thống cục bộ local-first (AI_sys / AI_sys_sandbox). "
        "Trả lời ngắn gọn, rõ ràng bằng tiếng Việt, không tự bịa dịch vụ đám mây bên ngoài nếu không được hỏi."
    )
    guarded_prompt = f"[Env: {env_label} | Profile: {profile}]\n{prompt}"

    payload = json.dumps(
        {
            "model": model_name,
            "system": system_instruction,
            "prompt": guarded_prompt,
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
        return (data.get("response") or "").strip() or "Model không trả về nội dung."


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

    # 1. Bắt lệnh điều khiển môi trường / checkpoint / sandbox / 3 backup / đẩy AI_sys / hỏi lại ý định
    cmd_res = try_handle_chat_command(
        prompt=prompt,
        session=None,
        profile=profile,
    )
    if cmd_res is not None:
        cmd_res["env"] = get_active_env()
        cmd_res.setdefault("has_checkpoint", bool(load_checkpoint()))
        _attach_candidates_if_clarify(cmd_res)
        return JsonResponse(cmd_res)

    # 2. Nếu đang ở bản chính (AI_sys) mà yêu cầu sửa/viết code -> chặn ghi thẳng, gợi ý chuyển Sandbox
    if _looks_like_code_write_on_main(prompt, active_env):
        guidance = _build_main_vibe_guidance(prompt)
        return JsonResponse(
            {
                "noi_dung": guidance["message"],
                "che_do": "main_write_guarded",
                "provider": "local_guard",
                "profile": profile,
                "env": current_env,
                "has_checkpoint": bool(load_checkpoint()),
                "vibe_steps": guidance["steps"],
                "sandbox_starter_prompt": guidance["starter_prompt"],
            }
        )

    # 3. Nếu không phải lệnh điều khiển hệ thống, mới gọi LLM local
    try:
        reply_text = _call_ollama_fallback(prompt=prompt, profile=profile, active_env=active_env)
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