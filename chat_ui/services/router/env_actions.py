# ============================================================================
# File Path: chat_ui/services/router/env_actions.py
# Module: Dieu Khien Moi Truong MAIN / SANDBOX & 3 Backup
# Linked Files: chat_ui/services/env_backup_service.py,
#               chat_ui/services/checkpoint_service.py,
#               core_policy/models.py
# Purpose: Xu ly vao/roi SANDBOX va MAIN, kiem tra lech dong bo, xoay vong
#          3 ban backup va day code sang AI_sys.
# ============================================================================

from __future__ import annotations

from typing import Any, Dict, Optional

from chat_ui.services.checkpoint_service import (
    format_checkpoint_entry_prompt,
    load_checkpoint,
    save_checkpoint,
    set_checkpoint_stage,
)
from chat_ui.services.env_backup_service import (
    format_sync_divergence_prompt,
    inspect_sandbox_sync_state,
    rotate_three_backups,
    set_active_env,
    sync_main_to_sandbox,
)
from core_policy.models import ConversationState


def build_router_payload(
    noi_dung: str,
    active_env: str,
    profile: str,
    mode: str = "env_command_router",
) -> Dict[str, Any]:
    """Tạo cấu trúc dữ liệu chuẩn trả về cho API chat."""
    return {
        "noi_dung": noi_dung,
        "che_do": mode,
        "provider": "local_system_control",
        "profile": profile,
        "active_env": active_env,
    }


def handle_enter_sandbox(
    profile: str,
    session: Optional[dict],
    state: ConversationState,
) -> Dict[str, Any]:
    """Chuyển sang SANDBOX: ưu tiên checkpoint dở dang, sau đó kiểm tra lệch đồng bộ MAIN."""
    updated = set_active_env("sandbox", session)
    state.active_env = "sandbox"
    state.last_intent_code = "switch_env_sandbox"
    state.last_candidates_json = ""

    ckpt = load_checkpoint()
    if ckpt:
        ckpt = set_checkpoint_stage("awaiting_choice") or ckpt
        state.pending_action = "checkpoint_choice"
        state.save(update_fields=["active_env", "last_intent_code", "last_candidates_json", "pending_action", "updated_at"])
        msg = f"Đã chuyển => SANDBOX: {updated['active_root']}\n\n{format_checkpoint_entry_prompt(ckpt)}"
        return build_router_payload(msg, "sandbox", profile, mode="sandbox_checkpoint_pending")

    sync_info = inspect_sandbox_sync_state()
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
        return build_router_payload(msg, "sandbox", profile, mode="sandbox_sync_diverged")

    state.pending_action = ""
    state.save(update_fields=["active_env", "last_intent_code", "last_candidates_json", "pending_action", "updated_at"])
    return build_router_payload(f"Đã chuyển => SANDBOX: {updated['active_root']} (đang khớp với MAIN).", "sandbox", profile)


def handle_enter_main(
    active_env: str,
    profile: str,
    session: Optional[dict],
    state: ConversationState,
) -> Dict[str, Any]:
    """Chuyển về MAIN; nếu đang rời SANDBOX thì tự lưu checkpoint an toàn trước."""
    saved_note = ""
    if active_env == "sandbox" or state.active_env == "sandbox":
        save_checkpoint(
            reason="leave_sandbox_to_main",
            summary=f"Rời SANDBOX sang MAIN (ý định gần nhất: {state.last_intent_code or 'chưa rõ'}).",
            next_step_summary="Quay lại SANDBOX và xác nhận chạy tiếp phần việc đang làm dở.",
        )
        saved_note = "\nĐã tự động lưu checkpoint tiến độ trước khi rời SANDBOX."

    updated = set_active_env("main", session)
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
    """Thực thi các ý định điều khiển hệ thống cốt lõi và cập nhật trạng thái liên turn."""
    state.last_intent_code = intent_code
    state.last_candidates_json = ""

    if intent_code == "switch_env_sandbox":
        return handle_enter_sandbox(profile, session, state)

    if intent_code == "switch_env_main":
        return handle_enter_main(active_env, profile, session, state)

    if intent_code == "backup_and_promote_main":
        state.pending_action = "confirm_promote_main"
        state.save(update_fields=["pending_action", "last_intent_code", "last_candidates_json", "updated_at"])
        text = (
            "Cần xác nhận trước khi xoay vòng 3 bản backup và đẩy sang AI_sys:\n"
            "1) Xóa backup_03 (nếu có)\n2) Chuyển backup_02 -> backup_03, backup_01 -> backup_02\n"
            "3) Lưu AI_sys hiện tại -> backup_01\n4) Chép 100% file đã kiểm tra từ AI_sys_sandbox -> AI_sys\n\n"
            "Gõ 'xác nhận đẩy sang AI_sys' để thực hiện."
        )
        return build_router_payload(text, active_env, profile, mode="env_confirm_promote")

    if intent_code == "create_backup_snapshot":
        ok, logs = rotate_three_backups()
        state.save(update_fields=["last_intent_code", "last_candidates_json", "updated_at"])
        return build_router_payload("\n".join(logs) if ok else "\n".join(logs), active_env, profile)

    state.save(update_fields=["last_intent_code", "last_candidates_json", "updated_at"])
    return build_router_payload(
        f"Đã ghi nhận ý định '{intent_code}' trên môi trường {active_env}.",
        active_env,
        profile,
        mode="intent_acknowledged",
    )