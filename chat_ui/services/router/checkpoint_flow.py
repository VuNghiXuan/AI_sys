from __future__ import annotations

import re
from typing import Any, Dict, List, Optional

from chat_ui.services.checkpoint_service import (
    FINAL_CONFIRM_WORDS,
    clear_checkpoint,
    format_checkpoint_entry_prompt,
    format_completed_items,
    format_next_step_confirm,
    format_zone_checkpoints,
    normalize_zone,
    restore_checkpoint,
    load_checkpoint,
    set_checkpoint_stage,
)
from chat_ui.services.env_backup_service import (
    ui_copy_missing_files_from_main_to_sandbox,
    ui_inspect_sandbox_sync_state,
)
from chat_ui.services.router.command_candidates import (
    DONE_ITEMS_KW,
    _is_copy_missing_request,
    has_any,
    has_any_phrase,
)
from chat_ui.services.router.env_actions import build_router_payload
from core_policy.intent_seed import normalize_vi_text
from core_policy.models import ConversationState


def _sync_choice_list(include_continue: bool = False) -> List[str]:
    info = ui_inspect_sandbox_sync_state()
    opts: List[str] = ["Tiếp tục"] if include_continue else []
    if int(info.get("missing_in_sandbox_count", 0) or 0) > 0:
        opts.append("chép bù file thiếu từ main")
    if int(info.get("different_count", 0) or 0) > 0:
        opts.append("đồng bộ sandbox")
    opts.append("Hủy" if include_continue else "giữ nguyên")
    return opts


def _resolve_pending_number(prompt: str, state: ConversationState) -> str:
    raw = (prompt or "").strip()
    if not re.fullmatch(r"\d+", raw):
        return prompt
    idx, pending = int(raw), (state.pending_action or "").strip()
    if pending == "confirm_promote_main":
        return "xác nhận đẩy sang AI_sys" if idx == 1 else ("Hủy" if idx == 2 else prompt)
    if pending == "confirm_sync_diverged_sandbox":
        opts = _sync_choice_list(include_continue=False)
        return opts[idx - 1] if 1 <= idx <= len(opts) else prompt
    if pending == "checkpoint_choice":
        if not load_checkpoint():
            return prompt
        opts = _sync_choice_list(include_continue=True)
        return opts[idx - 1] if 1 <= idx <= len(opts) else prompt
    if pending == "checkpoint_final_confirm":
        return "chạy tiếp" if idx == 1 else ("Hủy" if idx == 2 else prompt)
    if pending == "awaiting_new_intent_approval" and idx == 1:
        return "chốt thêm mới"
    return prompt


def _zone_from_msg(msg, ckpt):
    n = normalize_vi_text(msg or '')
    if 'vibe_customer' in n or 'vibe customer' in n or 'khach hang' in n: return 'vibe_customer'
    if 'vibe_sys' in n or 'vibe sys' in n or 'he thong' in n: return 'vibe_sys'
    return normalize_zone(ckpt.get('zone')) if isinstance(ckpt, dict) else None

def _ckpt_id_from_msg(msg):
    m = re.search(r'\b[0-9a-fA-F]{6,12}\b', msg or '')
    return m.group(0) if m else None

def handle_checkpoint_flow(msg: str, active_env: str, profile: str, state: ConversationState) -> Optional[Dict[str, Any]]:
    ckpt = load_checkpoint()
    if not ckpt:
        if state.pending_action in ("checkpoint_choice", "checkpoint_final_confirm"):
            state.pending_action = ""
            state.save(update_fields=["pending_action", "updated_at"])
        return None
    in_ckpt = state.pending_action in ("checkpoint_choice", "checkpoint_final_confirm") or ckpt.get("status") == "awaiting_final_confirm"
    tz = _zone_from_msg(msg, ckpt)
    if has_any(msg, ('liet ke checkpoint', 'danh sach checkpoint', 'xem checkpoint', 'cac checkpoint')):
        return build_router_payload(format_zone_checkpoints(tz), active_env, profile, mode='checkpoint_zone_listed')
    if has_any(msg, ('khoi phuc checkpoint', 'restore checkpoint', 'mo checkpoint')):
        rc = restore_checkpoint(checkpoint_id=_ckpt_id_from_msg(msg), zone=tz)
        if not rc: return build_router_payload('Khong tim thay checkpoint phu hop de khoi phuc.', active_env, profile, mode='checkpoint_restore_empty')
        state.pending_action = 'checkpoint_final_confirm'; state.save(update_fields=['pending_action', 'updated_at'])
        return build_router_payload("Da khoi phuc [{rc.get('id')}] ({rc.get('zone')}).\n\n{format_checkpoint_entry_prompt(rc)}", 'sandbox', profile, mode='checkpoint_restored')
    if has_any(msg, DONE_ITEMS_KW):
        return build_router_payload(format_completed_items(ckpt), active_env, profile, mode="checkpoint_viewed_items")
    if in_ckpt and _is_copy_missing_request(msg):
        ok, copy_msg, _ = ui_copy_missing_files_from_main_to_sandbox()
        sync_info = ui_inspect_sandbox_sync_state()
        state.pending_action = "checkpoint_choice"
        state.save(update_fields=["pending_action", "updated_at"])
        body = f"{copy_msg if ok else f'Lỗi chép bù: {copy_msg}'}\n\n{format_checkpoint_entry_prompt(ckpt, sync_info)}"
        return build_router_payload(body, "sandbox", profile, mode="checkpoint_missing_copied")
    if has_any(msg, ("huy checkpoint", "xoa checkpoint", "huy bo")) or (in_ckpt and has_any_phrase(msg, ("huy",))):
        clear_checkpoint()
        state.pending_action = ""
        state.save(update_fields=["pending_action", "updated_at"])
        return build_router_payload("Đã hủy và xóa bản checkpoint dở dang trên SANDBOX.", active_env, profile, mode="checkpoint_discarded")
    confirm_words = tuple(normalize_vi_text(w) for w in FINAL_CONFIRM_WORDS)
    if (state.pending_action == "checkpoint_final_confirm" or ckpt.get("status") == "awaiting_final_confirm") and has_any_phrase(msg, confirm_words):
        resume_summary = ckpt.get("next_step_summary") or "Tiếp tục thực hiện bước tiếp theo trên SANDBOX."
        clear_checkpoint()
        state.pending_action = ""
        state.save(update_fields=["pending_action", "updated_at"])
        return build_router_payload(f"Đã xác nhận chạy tiếp trên SANDBOX.\nĐang thực hiện: {resume_summary}", active_env, profile, mode="checkpoint_resumed")
    if in_ckpt and has_any(msg, ("tiep tuc", "lam tiep", "di tiep")):
        set_checkpoint_stage("awaiting_final_confirm")
        state.pending_action = "checkpoint_final_confirm"
        state.save(update_fields=["pending_action", "updated_at"])
        return build_router_payload(format_next_step_confirm(ckpt), active_env, profile, mode="checkpoint_awaiting_final_confirm")
    return None
