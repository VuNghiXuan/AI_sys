# ============================================================================
# File Path: chat_ui/services/chat_command_router.py
# Module: Dieu Phoi Lenh Chat (Trinh Trang Thai, Multi-Intent & Lenh Don Le)
# Linked Files: chat_ui/services/router/env_actions.py,
#               chat_ui/services/router/single_command.py,
#               chat_ui/services/multi_intent_service.py,
#               chat_ui/services/env_backup_service.py,
#               chat_ui/services/intent_elicitation_helper.py,
#               core_policy/intent_seed.py,
#               core_policy/models.py
# Purpose: Dieu phoi cac trang thai cho xac nhan, checkpoint, chuoi
#          multi-intent va lenh he thong don le cho MAIN / SANDBOX.
# ============================================================================

from __future__ import annotations

import logging
from typing import Any, Dict, Optional

from chat_ui.services.env_backup_service import get_env_context
from chat_ui.services.intent_elicitation_helper import apply_2a_edit_if_any, match_candidate_choice
from chat_ui.services.multi_intent_service import looks_like_multi_intent, run_multi_intent_command
from chat_ui.services.router.env_actions import build_router_payload
from chat_ui.services.router.single_command import (
    handle_checkpoint_flow,
    has_any_phrase,
    try_single_system_command,
)
from core_policy.intent_seed import normalize_vi_text, seed_canonical_intents
from core_policy.models import ConversationState, IntentAlias, IntentDefinition

logger = logging.getLogger(__name__)


def _get_or_init_state(active_env: str, session_key: str = "default_workbench") -> ConversationState:
    """Lấy bản ghi trạng thái hội thoại trên DB và đồng bộ môi trường hiện tại."""
    state, _ = ConversationState.objects.get_or_create(
        session_key=session_key,
        defaults={"active_env": active_env},
    )
    if active_env and state.active_env != active_env:
        state.active_env = active_env
        state.save(update_fields=["active_env", "updated_at"])
    return state


def _ensure_intents_ready() -> None:
    """Nếu bảng ý định hoặc bảng alias trên DB còn trống thì tự nạp bộ ý định/mẫu chuẩn."""
    if not IntentDefinition.objects.filter(is_active=True).exists() or not IntentAlias.objects.exists():
        seed_canonical_intents()


def try_handle_chat_command(
    prompt: str,
    session: Optional[dict] = None,
    profile: str = "quality_first_free_first",
) -> Optional[Dict[str, Any]]:
    """Điều phối trạng thái chờ xác nhận, chuỗi multi-intent và lệnh đơn lẻ."""
    msg = normalize_vi_text(prompt)
    if not msg:
        return None

    ctx = get_env_context(session)
    active_env = ctx["active_env"]
    state = _get_or_init_state(active_env)
    _ensure_intents_ready()

    def _run_single(sub_prompt: str, _sub_session: Any = None, sub_profile: str = profile) -> Optional[Dict[str, Any]]:
        cur_ctx = get_env_context(session)
        cur_state = _get_or_init_state(cur_ctx["active_env"])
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

    edit_2a_msg = apply_2a_edit_if_any(prompt, state)
    if edit_2a_msg:
        return build_router_payload(edit_2a_msg, active_env, profile, mode="intent_new_proposal")

    choice = match_candidate_choice(prompt, state.last_candidates_json)
    if choice:
        return _run_single(prompt, session, profile)

    if looks_like_multi_intent(prompt):
        multi_res = run_multi_intent_command(
            prompt=prompt,
            session=session,
            profile=profile,
            single_runner=_run_single,
        )
        if multi_res is not None:
            multi_res.setdefault("active_env", get_env_context(session)["active_env"])
            return multi_res

    return _run_single(prompt, session, profile)