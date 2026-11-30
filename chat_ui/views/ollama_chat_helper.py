# ============================================================================
# File Path: chat_ui/views/ollama_chat_helper.py
# Module: Goi LLM Local Ollama Va Checkpoint Khi Gian Doan
# Linked Files: chat_ui/views/views_vibe.py, chat_ui/services/checkpoint_service.py,
#               core_policy/env_manager.py
# ============================================================================

from __future__ import annotations

import json
import urllib.request

from django.conf import settings

from chat_ui.services.checkpoint_service import save_checkpoint
from core_policy.env_manager import get_active_env


def record_interruption_checkpoint(reason: str = "interrupted", summary: str = "", next_step: str = "") -> None:
    """Hook gọi khi gặp sự cố gián đoạn lúc đang dùng Sandbox."""
    current = get_active_env()
    if current.get("active_env") == "sandbox":
        save_checkpoint(
            reason=reason,
            summary=summary or f"Gián đoạn ({reason}) khi đang làm việc trên AI_sys_sandbox.",
            next_step_summary=next_step or "Kiểm tra tiến độ và xác nhận chạy tiếp trên AI_sys_sandbox.",
        )


def call_ollama_fallback(prompt: str, profile: str, active_env: str) -> str:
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