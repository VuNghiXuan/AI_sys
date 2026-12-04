from __future__ import annotations

import json
from typing import Any, Dict, Optional

from chat_ui.services.env_backup_service import (
    ui_copy_missing_files_from_main_to_sandbox,
    ui_inspect_sandbox_sync_state,
    ui_promote_sandbox_to_main,
    ui_set_active_env,
    sync_main_to_sandbox,
)
from chat_ui.services.router.checkpoint_flow import _resolve_pending_number, _sync_choice_list, handle_checkpoint_flow
from chat_ui.services.router.command_candidates import COPY_MISSING_KW, DONE_ITEMS_KW, ENV_CLARIFY_KW, LIST_FILES_PHRASES, TO_MAIN_KW, TO_SANDBOX_KW, _is_copy_missing_request, _is_list_files_request, build_main_vibe_guidance, build_top_candidates, format_elicitation_message, has_any, has_any_phrase, has_phrase, is_ambiguous_multi_intent, match_db_alias
from chat_ui.services.router.env_actions import build_router_payload, execute_core_intent
from core_policy.intent_seed import normalize_vi_text
from core_policy.models import ConversationState


def try_single_system_command(prompt: str, active_env: Any = "main", active_root: Any = "", ctx: Optional[Dict[str, Any]] = None, profile: str = "default", session: Any = None, state: Any = None) -> Optional[Dict[str, Any]]:
    if isinstance(active_env, dict) and ctx is None:
        state = active_root; ctx = active_env; active_env = str(ctx.get("active_env") or getattr(state, "active_env", "") or "main"); active_root = str(ctx.get("active_root") or getattr(state, "active_root", "") or ""); profile = str(ctx.get("profile") or "default"); session = ctx.get("session")
    ctx = ctx or {}; prompt = _resolve_pending_number(prompt, state)
    msg = normalize_vi_text(prompt)
    if not msg:
        return None
    if (state.pending_action == "awaiting_new_intent_approval" or state.last_intent_code == "intent_new_proposal") and msg.startswith(("2a:", "2a ")):
        raw_after = prompt.split(":", 1)[1].strip() if ":" in prompt else ""
        new_path = raw_after
        for _pfx in ("dat lai ten file la ", "đặt lại tên file là "):
            if new_path.lower().startswith(_pfx):
                new_path = new_path[len(_pfx):].strip(); break
        payload = json.loads(state.pending_payload_json or "{}")
        if new_path:
            payload["target_file"] = new_path; state.last_target_file = new_path
        state.pending_payload_json = json.dumps(payload, ensure_ascii=False)
        state.save(update_fields=["pending_payload_json", "last_target_file", "updated_at"])
        return build_router_payload(f"Đã cập nhật đường dẫn file mới: {payload.get('target_file', new_path)}. Gõ 'chốt thêm mới' để xác nhận.", active_env, profile, mode="intent_new_proposal")
    if state.pending_action == "awaiting_new_intent_approval" and has_any(msg, ("chot them moi", "chot moi", "xac nhan them moi")):
        payload = json.loads(state.pending_payload_json or "{}")
        target_file = payload.get("target_file") or state.last_target_file or "chat_ui/services/new_feature.py"
        state.clear_pending(); state.active_env = "sandbox"; state.last_intent_code = "intent_new_approved"; state.last_target_file = target_file
        state.save(update_fields=["active_env", "last_intent_code", "last_target_file", "pending_action", "pending_payload_json", "last_candidates_json", "updated_at"])
        return build_router_payload(f"Đã chốt ý định mới cho file {target_file} trên SANDBOX.", "sandbox", profile, mode="intent_new_approved")
    if (prompt or "").strip() == "4" and state.pending_action == "env_clarify":
        default_file = "chat_ui/services/new_feature.py"
        state.pending_action = "awaiting_new_intent_approval"; state.last_intent_code = "intent_new_proposal"
        state.pending_payload_json = json.dumps({"target_file": default_file}, ensure_ascii=False)
        state.save(update_fields=["pending_action", "last_intent_code", "pending_payload_json", "updated_at"])
        return build_router_payload(f"Đề xuất ý định mới. File mặc định: {default_file}. Dùng '2A: đặt lại tên file là ...' để đổi tên hoặc 'chốt thêm mới'.", active_env, profile, mode="intent_new_proposal")
    if state.pending_action == "confirm_promote_main" and has_any_phrase(msg, ("xac nhan", "dong y", "chot", "ok")):
        ok, detail = ui_promote_sandbox_to_main(skip_quality_gate=False)
        state.pending_action = ""
        if ok:
            updated = ui_set_active_env("main", session); state.active_env = "main"
            state.save(update_fields=["pending_action", "active_env", "updated_at"])
            return build_router_payload(f"{detail}\nĐã chuyển về MAIN: {updated['active_root']}", "main", profile)
        state.save(update_fields=["pending_action", "updated_at"])
        return build_router_payload(detail, active_env, profile)
    if state.pending_action == "confirm_sync_diverged_sandbox":
        if _is_copy_missing_request(msg):
            ok, copy_msg, _ = ui_copy_missing_files_from_main_to_sandbox(); state.pending_action = ""
            state.save(update_fields=["pending_action", "updated_at"])
            return build_router_payload(copy_msg if ok else f"Lỗi chép bù: {copy_msg}", "sandbox", profile)
        if has_any_phrase(msg, ("dong bo", "xac nhan", "dong y", "ok", "chot", "co")):
            ok, detail = sync_main_to_sandbox(include_snapshot=True); state.pending_action = ""
            state.save(update_fields=["pending_action", "updated_at"])
            return build_router_payload(detail, "sandbox", profile)
        if has_any_phrase(msg, ("khong", "giu nguyen", "bo qua", "huy")):
            state.pending_action = ""
            state.save(update_fields=["pending_action", "updated_at"])
            return build_router_payload("Giữ nguyên hiện trạng SANDBOX hiện tại, không đồng bộ ghi đè từ MAIN.", "sandbox", profile)
    ckpt_res = handle_checkpoint_flow(msg, active_env, profile, state)
    if ckpt_res is not None:
        return ckpt_res
    if _is_copy_missing_request(msg):
        ok, copy_msg, _ = ui_copy_missing_files_from_main_to_sandbox(); state.last_intent_code = "copy_missing_from_main"
        state.save(update_fields=["last_intent_code", "updated_at"])
        return build_router_payload(copy_msg if ok else f"Lỗi chép bù: {copy_msg}", active_env, profile, mode="sandbox_missing_copied")
    if has_any(msg, ("moi truong nao", "trang thai moi truong", "kiem tra moi truong", "dang o dau", "dang o moi truong")):
        label = "SANDBOX: AI_sys_sandbox" if active_env == "sandbox" else "MAIN: AI_sys"
        return build_router_payload(f"Môi trường hiện tại: {label}\n- Thư mục: {active_root}\n- Backup: {ctx['backup_root']}", active_env, profile)
    if has_any(msg, ("sandbox", "sanbox", "xanbox")) and has_any(msg, ("tao", "cap nhat", "dong bo", "sync", "copy", "chep")):
        ok, detail = sync_main_to_sandbox(include_snapshot=True); updated = ui_set_active_env("sandbox", session)
        state.active_env = "sandbox"; state.last_intent_code = "sync_sandbox"; state.pending_action = ""
        state.save(update_fields=["active_env", "last_intent_code", "pending_action", "updated_at"])
        return build_router_payload(f"{detail}\nMôi trường hiện tại: SANDBOX ({updated['active_root']})", "sandbox", profile)
    if is_ambiguous_multi_intent(prompt, msg):
        candidates = build_top_candidates(msg, limit=3); state.pending_action = "env_clarify"; state.last_candidates_json = json.dumps(candidates, ensure_ascii=False)
        state.save(update_fields=["pending_action", "last_candidates_json", "updated_at"])
        res_payload = build_router_payload(format_elicitation_message(prompt, candidates), active_env, profile, mode="env_clarify")
        res_payload["candidates"] = candidates
        return res_payload
    matched = match_db_alias(msg)
    if matched:
        intent_obj, _ = matched
        if intent_obj.action_type == "system_control":
            return execute_core_intent(intent_obj.code, active_env, profile, session, state)
        return None
    if has_any(msg, TO_MAIN_KW):
        return execute_core_intent("switch_env_main", active_env, profile, session, state)
    if has_any(msg, TO_SANDBOX_KW):
        return execute_core_intent("switch_env_sandbox", active_env, profile, session, state)
    raw_parts = [normalize_vi_text(x) for x in (prompt or "").split(",") if normalize_vi_text(x)]
    is_ambiguous = (not has_any(msg, TO_MAIN_KW + TO_SANDBOX_KW + COPY_MISSING_KW + DONE_ITEMS_KW)) and ((len(msg.split()) <= 5 and has_any(msg, ENV_CLARIFY_KW)) or (len(raw_parts) > 1 and any(not _is_list_files_request(pt) and not has_any_phrase(pt, TO_MAIN_KW + TO_SANDBOX_KW) for pt in raw_parts)))
    if is_ambiguous:
        candidates = build_top_candidates(msg, limit=3); state.pending_action = "env_clarify"; state.last_candidates_json = json.dumps(candidates, ensure_ascii=False)
        state.save(update_fields=["pending_action", "last_candidates_json", "updated_at"])
        res_payload = build_router_payload(format_elicitation_message(prompt, candidates), active_env, profile, mode="env_clarify")
        res_payload["candidates"] = candidates
        return res_payload
    return None
