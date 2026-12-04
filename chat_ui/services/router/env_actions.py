# File: chat_ui/services/router/env_actions.py | Linked: env_backup_service.py, checkpoint_service.py, core_policy/models.py
from __future__ import annotations

from typing import Any, Dict, List, Optional

from chat_ui.services.checkpoint_service import (
    format_checkpoint_entry_prompt,
    load_checkpoint,
    save_checkpoint,
    set_checkpoint_stage,
    should_save_checkpoint_on_leave,
)
from chat_ui.services.env_backup_service import (
    build_sandbox_evidence_report,
    format_quality_gate_blockers,
    format_sync_divergence_prompt,
    ui_inspect_sandbox_sync_state,
    ui_rotate_three_backups,
    ui_set_active_env,
    sync_main_to_sandbox,
)
from core_policy.models import ConversationState


def build_quick_options(items: List[tuple[str, str]]) -> List[Dict[str, Any]]:
    return [
        {"index": idx, "label": label, "command": cmd}
        for idx, (label, cmd) in enumerate(items, start=1)
    ]


def build_router_payload(
    noi_dung: str,
    active_env: str,
    profile: str,
    mode: str = "env_command_router",
    options: Optional[List[Dict[str, Any]]] = None,
) -> Dict[str, Any]:
    payload: Dict[str, Any] = {
        "noi_dung": noi_dung,
        "che_do": mode,
        "provider": "local_system_control",
        "profile": profile,
        "active_env": active_env,
    }
    if options:
        payload["options"] = options
    return payload


def _build_sync_options(sync_info: Dict[str, Any], include_cancel: bool = False) -> List[Dict[str, Any]]:
    pairs: List[tuple[str, str]] = []
    if int(sync_info.get("missing_in_sandbox_count", 0) or 0) > 0:
        pairs.append(("Chép bù file thiếu", "chép bù file thiếu từ main"))
    if int(sync_info.get("different_count", 0) or 0) > 0:
        pairs.append(("Đồng bộ sandbox", "đồng bộ sandbox"))
    if include_cancel:
        pairs.append(("Hủy", "Hủy"))
    else:
        pairs.append(("Giữ nguyên", "giữ nguyên"))
    return build_quick_options(pairs)


def _format_divergence_warning(sync_info: Dict[str, Any]) -> str:
    if sync_info.get("state") != "diverged":
        return ""
    return f"CẢNH BÁO LỆCH ĐỒNG BỘ:\n{format_sync_divergence_prompt(sync_info)}"


def handle_enter_sandbox(
    profile: str,
    session: Optional[dict],
    state: ConversationState,
) -> Dict[str, Any]:
    updated = ui_set_active_env("sandbox", session)
    state.active_env = "sandbox"
    state.last_intent_code = "switch_env_sandbox"
    state.last_candidates_json = ""

    sync_info = ui_inspect_sandbox_sync_state()
    ckpt = load_checkpoint()
    if ckpt:
        ckpt = set_checkpoint_stage("awaiting_choice") or ckpt
        state.pending_action = "checkpoint_choice"
        state.save(update_fields=["active_env", "last_intent_code", "last_candidates_json", "pending_action", "updated_at"])
        entry_prompt = format_checkpoint_entry_prompt(ckpt, sync_info)
        parts = [f"Đã chuyển => SANDBOX: {updated['active_root']}", entry_prompt]
        warn = _format_divergence_warning(sync_info)
        already_has_warning = ("LỆCH" in entry_prompt.upper()) or ("CẢNH BÁO" in entry_prompt.upper())
        if warn and not already_has_warning:
            parts.append(warn)
        ckpt_opts = [("Tiếp tục", "Tiếp tục")]
        if int(sync_info.get("missing_in_sandbox_count", 0) or 0) > 0:
            ckpt_opts.append(("Chép bù file thiếu", "chép bù file thiếu từ main"))
        if int(sync_info.get("different_count", 0) or 0) > 0:
            ckpt_opts.append(("Đồng bộ sandbox", "đồng bộ sandbox"))
        ckpt_opts.append(("Hủy", "Hủy"))
        return build_router_payload(
            "\n\n".join(parts),
            "sandbox",
            profile,
            mode="sandbox_checkpoint_pending",
            options=build_quick_options(ckpt_opts),
        )

    if sync_info["state"] == "missing_or_empty":
        ok_sync, sync_msg = sync_main_to_sandbox(include_snapshot=False)
        state.pending_action = ""
        state.save(update_fields=["active_env", "last_intent_code", "last_candidates_json", "pending_action", "updated_at"])
        prefix = f"Đã chuyển => SANDBOX: {updated['active_root']}\nSandbox chưa có dữ liệu nên đã tự động sao chép 100% từ MAIN:\n{sync_msg}"
        return build_router_payload(prefix if ok_sync else f"Đã chuyển => SANDBOX nhưng đồng bộ lỗi: {sync_msg}", "sandbox", profile)

    if sync_info["state"] == "diverged":
        state.pending_action = "confirm_sync_diverged_sandbox"
        state.save(update_fields=["active_env", "last_intent_code", "last_candidates_json", "pending_action", "updated_at"])
        msg = f"Đã chuyển => SANDBOX: {updated['active_root']}\n\n{format_sync_divergence_prompt(sync_info)}"
        return build_router_payload(
            msg,
            "sandbox",
            profile,
            mode="sandbox_sync_diverged",
            options=_build_sync_options(sync_info, include_cancel=False),
        )

    state.pending_action = ""
    state.save(update_fields=["active_env", "last_intent_code", "last_candidates_json", "pending_action", "updated_at"])
    return build_router_payload(f"Đã chuyển => SANDBOX: {updated['active_root']} (đang khớp với MAIN).", "sandbox", profile)


def handle_enter_main(
    active_env: str,
    profile: str,
    session: Optional[dict],
    state: ConversationState,
) -> Dict[str, Any]:
    saved_note = ""
    if active_env == "sandbox" or state.active_env == "sandbox":
        sync_info = ui_inspect_sandbox_sync_state()
        has_changes = sync_info.get("state") == "diverged"
        existing_ckpt = load_checkpoint() or {}
        has_unfinished = bool(
            state.pending_action
            or existing_ckpt.get("status") in ("in_progress", "awaiting_choice", "awaiting_confirm")
            or existing_ckpt.get("next_step_summary")
        )
        if should_save_checkpoint_on_leave(has_sandbox_changes=has_changes, has_unfinished_work=has_unfinished):
            preserved_summary = (existing_ckpt.get("summary") or "").strip()
            preserved_next_step = (existing_ckpt.get("next_step_summary") or "").strip()
            save_checkpoint(
                reason="leave_sandbox_to_main",
                summary=preserved_summary or f"Rời SANDBOX sang MAIN (ý định gần nhất: {state.last_intent_code or 'chưa rõ'}).",
                next_step_summary=preserved_next_step or "Quay lại SANDBOX và xác nhận chạy tiếp phần việc đang làm dở.",
            )
            saved_note = "\nĐã tự động lưu checkpoint tiến độ trước khi rời SANDBOX."

    updated = ui_set_active_env("main", session)
    state.active_env = "main"
    state.last_intent_code = "switch_env_main"
    state.last_candidates_json = ""
    state.pending_action = ""
    state.save(update_fields=["active_env", "last_intent_code", "last_candidates_json", "pending_action", "updated_at"])
    return build_router_payload(f"Đã chuyển => MAIN: {updated['active_root']}{saved_note}", "main", profile)


def execute_core_intent(
    intent_code: str,
    active_env: str,
    profile: str,
    session: Optional[dict],
    state: ConversationState,
) -> Dict[str, Any]:
    state.last_intent_code = intent_code
    state.last_candidates_json = ""

    if intent_code == "switch_env_sandbox":
        return handle_enter_sandbox(profile, session, state)

    if intent_code == "switch_env_main":
        return handle_enter_main(active_env, profile, session, state)

    if intent_code == "backup_and_promote_main":
        report = build_sandbox_evidence_report()
        if not report.get("passed_quality_gate"):
            state.pending_action = ""
            state.save(update_fields=["pending_action", "last_intent_code", "last_candidates_json", "updated_at"])
            return build_router_payload(format_quality_gate_blockers(report), active_env, profile, mode="promote_blocked_quality_gate")
        state.pending_action = "confirm_promote_main"
        state.save(update_fields=["pending_action", "last_intent_code", "last_candidates_json", "updated_at"])
        text = (
            "Đã qua kiểm tra AST và giới hạn < 300 dòng. Cần xác nhận trước khi xoay vòng 3 bản backup và đẩy sang AI_sys:\n"
            "1) Xóa backup_03 (nếu có)\n2) Chuyển backup_02 -> backup_03, backup_01 -> backup_02\n"
            "3) Lưu AI_sys hiện tại -> backup_01\n4) Chép file đã kiểm tra từ AI_sys_sandbox -> AI_sys\n\n"
            "Gõ 'xác nhận đẩy sang AI_sys' (hoặc số 1) để thực hiện."
        )
        opts = build_quick_options([("Xác nhận đẩy sang AI_sys", "xác nhận đẩy sang AI_sys"), ("Hủy", "Hủy")])
        return build_router_payload(text, active_env, profile, mode="env_confirm_promote", options=opts)

    if intent_code == "create_backup_snapshot":
        ok, logs = ui_rotate_three_backups()
        state.save(update_fields=["last_intent_code", "last_candidates_json", "updated_at"])
        return build_router_payload("\n".join(logs) if ok else "\n".join(logs), active_env, profile)

    state.save(update_fields=["last_intent_code", "last_candidates_json", "updated_at"])
    return build_router_payload(
        f"Đã ghi nhận ý định '{intent_code}' trên môi trường {active_env}.",
        active_env,
        profile,
        mode="intent_acknowledged",
    )