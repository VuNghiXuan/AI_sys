from __future__ import annotations

import logging
from typing import Any, Dict, Optional

from chat_ui.services.env_backup_service import ui_get_env_context
from chat_ui.services.router.env_actions import build_router_payload
from chat_ui.services.router.single_command import handle_checkpoint_flow, has_any_phrase, try_single_system_command
from core_policy.intent_seed import ensure_intents_ready, get_or_init_conversation_state, normalize_vi_text

logger = logging.getLogger(__name__)


def try_handle_chat_command(
    prompt: str,
    session: Optional[dict] = None,
    profile: str = "quality_first_free_first",
) -> Optional[Dict[str, Any]]:
    """Điều phối trạng thái chờ xác nhận, checkpoint và lệnh hệ thống đơn lẻ."""
    msg = normalize_vi_text(prompt)
    if not msg:
        return None

    ctx = ui_get_env_context(session)
    active_env = ctx["active_env"]
    state = get_or_init_conversation_state(active_env)
    ensure_intents_ready()

    def _run_single(sub_prompt: str, _sub_session: Any = None, sub_profile: str = profile) -> Optional[Dict[str, Any]]:
        cur_ctx = ui_get_env_context(session)
        cur_state = get_or_init_conversation_state(cur_ctx["active_env"])
        return try_single_system_command(
            prompt=sub_prompt,
            ctx=cur_ctx,
            state=cur_state,
            session=session,
            profile=sub_profile,
        )

    if state.pending_action == "confirm_promote_main" and has_any_phrase(msg, ("xac nhan", "dong y", "chot", "ok")):
        return _run_single(prompt, session, profile)

    if state.pending_action == "confirm_sync_diverged_sandbox":
        return _run_single(prompt, session, profile)

    ckpt_res = handle_checkpoint_flow(msg, active_env, profile, state)
    if ckpt_res is not None:
        return ckpt_res

    return _run_single(prompt, session, profile)
