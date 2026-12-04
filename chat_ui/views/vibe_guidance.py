# ============================================================================
# File Path: chat_ui/views/vibe_guidance.py
# Module: Vibe Sandbox Guidance And Intent Elicitation Candidates Helper
# Linked Files: chat_ui/views/views_vibe.py, core_policy/intent_seed.py,
#               core_policy/models.py
# ============================================================================

from __future__ import annotations

import json
import logging
from typing import Any, Dict, List

from core_policy.intent_seed import normalize_vi_text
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


def looks_like_code_write_on_main(prompt: str, active_env: str) -> bool:
    """Kiểm tra nếu đang ở bản chính (AI_sys) mà yêu cầu sửa/viết code để cảnh báo chuyển Sandbox."""
    if active_env != "main":
        return False
    norm = normalize_vi_text(prompt)
    return any(kw in norm for kw in _CODE_WRITE_HINTS)


def build_main_vibe_guidance(prompt: str) -> Dict[str, Any]:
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


def attach_candidates_if_clarify(res: Dict[str, Any]) -> None:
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