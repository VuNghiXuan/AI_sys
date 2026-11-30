# ============================================================================
# File Path: chat_ui/services/router/single_command.py
# Module: Xu Ly Lenh Don Le, Thong Ke File/App, Checkpoint & Hoi Lai
# Linked Files: chat_ui/services/router/env_actions.py,
#               chat_ui/services/checkpoint_service.py,
#               chat_ui/services/env_backup_service.py,
#               chat_ui/services/intent_elicitation_helper.py,
#               chat_ui/services/multi_intent_service.py,
#               core_policy/models.py
# Purpose: Dinh tuyen lenh don le, chep bu file thieu, luong checkpoint
#          (Tiep tuc / Chep bu file thieu tu MAIN / Huy) va hoi lai.
# ============================================================================

from __future__ import annotations

import json
import re
from typing import Any, Dict, Optional, Tuple

from chat_ui.services.checkpoint_service import (
    FINAL_CONFIRM_WORDS,
    clear_checkpoint,
    format_checkpoint_entry_prompt,
    format_completed_items,
    format_next_step_confirm,
    load_checkpoint,
    set_checkpoint_stage,
)
from chat_ui.services.env_backup_service import (
    copy_missing_files_from_main_to_sandbox,
    inspect_sandbox_sync_state,
    promote_sandbox_to_main,
    set_active_env,
    sync_main_to_sandbox,
)
from chat_ui.services.intent_elicitation_helper import (
    apply_2a_edit_if_any,
    build_top_candidates,
    format_elicitation_message,
    match_candidate_choice,
    propose_new_intent_package,
    save_learned_alias,
)
from chat_ui.services.multi_intent_service import list_project_apps, list_project_files
from chat_ui.services.router.env_actions import build_router_payload, execute_core_intent
from core_policy.intent_seed import normalize_vi_text
from core_policy.models import ConversationState, IntentAlias


def has_any(msg: str, keywords: Tuple[str, ...]) -> bool:
    """Kiểm tra câu đã chuẩn hóa có chứa ít nhất một từ khóa trong danh sách hay không."""
    return any(kw in msg for kw in keywords)


def has_phrase(msg: str, phrase: str) -> bool:
    """Kiểm tra cụm từ xuất hiện theo ranh giới từ độc lập để tránh khớp nhầm."""
    if not msg or not phrase:
        return False
    pattern = r"(?<![a-z0-9_])" + re.escape(phrase) + r"(?![a-z0-9_])"
    return re.search(pattern, msg) is not None


def has_any_phrase(msg: str, phrases: Tuple[str, ...]) -> bool:
    """Kiểm tra câu đã chuẩn hóa có chứa ít nhất một cụm từ độc lập hay không."""
    return any(has_phrase(msg, p) for p in phrases)


def match_db_alias(norm_msg: str) -> Optional[Tuple[Any, float]]:
    """Tầng 1/2: So khớp câu đã chuẩn hóa với bảng từ khóa/alias đã lưu trên DB."""
    best: Optional[Tuple[float, IntentAlias]] = None
    aliases = IntentAlias.objects.select_related("intent").filter(intent__is_active=True)

    for alias in aliases:
        neg_list = [x.strip() for x in (alias.negative_keywords_csv or "").split(",") if x.strip()]
        if any(neg in norm_msg for neg in neg_list):
            continue
        phrase = alias.normalized_phrase
        if not phrase:
            continue
        if norm_msg == phrase:
            score = 10.0 * max(alias.weight, 0.2) + alias.intent.priority * 0.01
        elif phrase in norm_msg:
            score = 6.0 * max(alias.weight, 0.2) + alias.intent.priority * 0.01
        else:
            continue
        if best is None or score > best[0]:
            best = (score, alias)

    if best and best[0] >= 5.5:
        matched_alias = best[1]
        matched_alias.hit_count = int(matched_alias.hit_count or 0) + 1
        matched_alias.save(update_fields=["hit_count"])
        return matched_alias.intent, best[0]
    return None


def _is_copy_missing_request(msg: str) -> bool:
    """Nhận diện yêu cầu chép bù file thiếu từ MAIN sang SANDBOX."""
    return has_any(
        msg,
        (
            "chep bu",
            "copy bu",
            "lay file thieu",
            "bo sung file thieu",
            "bo sung tu main",
            "file thieu tu main",
        ),
    )


def handle_checkpoint_flow(
    msg: str,
    active_env: str,
    profile: str,
    state: ConversationState,
) -> Optional[Dict[str, Any]]:
    """Xử lý checkpoint trên SANDBOX: xem mục đã làm, chép bù file thiếu, Hủy, Tiếp tục."""
    ckpt = load_checkpoint()
    if not ckpt:
        if state.pending_action in ("checkpoint_choice", "checkpoint_final_confirm"):
            state.pending_action = ""
            state.save(update_fields=["pending_action", "updated_at"])
        return None

    in_ckpt_context = (
        state.pending_action in ("checkpoint_choice", "checkpoint_final_confirm")
        or ckpt.get("status") == "awaiting_final_confirm"
    )

    if has_any(msg, ("muc da lam", "cac muc da lam", "da lam gi", "xem tien do", "file da lam", "da lam den dau")):
        return build_router_payload(format_completed_items(ckpt), active_env, profile, mode="checkpoint_viewed_items")

    if in_ckpt_context and _is_copy_missing_request(msg):
        ok, copy_msg, _ = copy_missing_files_from_main_to_sandbox()
        sync_info = inspect_sandbox_sync_state()
        state.pending_action = "checkpoint_choice"
        state.save(update_fields=["pending_action", "updated_at"])
        prefix = copy_msg if ok else f"Lỗi chép bù: {copy_msg}"
        body = f"{prefix}\n\n{format_checkpoint_entry_prompt(ckpt, sync_info)}"
        return build_router_payload(body, "sandbox", profile, mode="checkpoint_missing_copied")

    if has_any(msg, ("huy checkpoint", "xoa checkpoint", "huy bo")) or (in_ckpt_context and has_any_phrase(msg, ("huy",))):
        clear_checkpoint()
        state.pending_action = ""
        state.save(update_fields=["pending_action", "updated_at"])
        return build_router_payload("Đã hủy và xóa bản checkpoint dở dang trên SANDBOX.", active_env, profile, mode="checkpoint_discarded")

    norm_confirm_words = tuple(normalize_vi_text(w) for w in FINAL_CONFIRM_WORDS)
    if (state.pending_action == "checkpoint_final_confirm" or ckpt.get("status") == "awaiting_final_confirm") and has_any_phrase(
        msg, norm_confirm_words
    ):
        resume_summary = ckpt.get("next_step_summary") or "Tiếp tục thực hiện bước tiếp theo trên SANDBOX."
        clear_checkpoint()
        state.pending_action = ""
        state.save(update_fields=["pending_action", "updated_at"])
        return build_router_payload(f"Đã xác nhận chạy tiếp trên SANDBOX.\nĐang thực hiện: {resume_summary}", active_env, profile, mode="checkpoint_resumed")

    if in_ckpt_context and has_any(msg, ("tiep tuc", "lam tiep", "di tiep")):
        set_checkpoint_stage("awaiting_final_confirm")
        state.pending_action = "checkpoint_final_confirm"
        state.save(update_fields=["pending_action", "updated_at"])
        return build_router_payload(format_next_step_confirm(ckpt), active_env, profile, mode="checkpoint_awaiting_final_confirm")

    return None


def _is_list_files_request(msg: str) -> bool:
    """Nhận diện yêu cầu liệt kê/thống kê file kể cả khi có từ đệm xen giữa."""
    if has_any(msg, ("liet ke file", "thong ke file", "dem file", "xem file", "danh sach file", "co cac file gi", "co nhung file gi", "file nao", "cay thu muc", "cau truc thu muc")):
        return True
    has_list_verb = has_any(msg, ("liet ke", "thong ke", "dem", "danh sach", "xem tat ca", "xem toan bo", "hien thi"))
    has_file_noun = has_any_phrase(msg, ("file", "tep")) or has_any(msg, ("cac file", "nhung file", "cac tep", "nhung tep"))
    return has_list_verb and has_file_noun


def try_single_system_command(
    prompt: str,
    ctx: Dict[str, Any],
    state: ConversationState,
    session: Optional[dict] = None,
    profile: str = "quality_first_free_first",
) -> Optional[Dict[str, Any]]:
    """Khớp và thực thi 1 lệnh hệ thống đơn lẻ hoặc lựa chọn hỏi lại theo số thứ tự."""
    msg = normalize_vi_text(prompt)
    if not msg:
        return None

    active_env, active_root = ctx["active_env"], ctx["active_root"]

    if state.pending_action == "confirm_promote_main" and has_any_phrase(msg, ("xac nhan", "dong y", "chot", "ok")):
        ok, detail = promote_sandbox_to_main(skip_quality_gate=False)
        state.pending_action = ""
        if ok:
            updated = set_active_env("main", session)
            state.active_env = "main"
            state.save(update_fields=["pending_action", "active_env", "updated_at"])
            return build_router_payload(f"{detail}\nĐã chuyển về MAIN: {updated['active_root']}", "main", profile)
        state.save(update_fields=["pending_action", "updated_at"])
        return build_router_payload(detail, active_env, profile)

    if state.pending_action == "confirm_sync_diverged_sandbox":
        if _is_copy_missing_request(msg):
            ok, copy_msg, _ = copy_missing_files_from_main_to_sandbox()
            state.pending_action = ""
            state.save(update_fields=["pending_action", "updated_at"])
            return build_router_payload(copy_msg if ok else f"Lỗi chép bù: {copy_msg}", "sandbox", profile)
        if has_any_phrase(msg, ("dong bo", "xac nhan", "dong y", "ok", "chot", "co")):
            ok, detail = sync_main_to_sandbox(include_snapshot=True)
            state.pending_action = ""
            state.save(update_fields=["pending_action", "updated_at"])
            return build_router_payload(detail, "sandbox", profile)
        if has_any_phrase(msg, ("khong", "giu nguyen", "bo qua", "huy")):
            state.pending_action = ""
            state.save(update_fields=["pending_action", "updated_at"])
            return build_router_payload("Giữ nguyên hiện trạng SANDBOX hiện tại, không đồng bộ ghi đè từ MAIN.", "sandbox", profile)

    ckpt_res = handle_checkpoint_flow(msg, active_env, profile, state)
    if ckpt_res is not None:
        return ckpt_res

    edit_2a_msg = apply_2a_edit_if_any(prompt, state)
    if edit_2a_msg:
        return build_router_payload(edit_2a_msg, active_env, profile, mode="intent_new_proposal")

    if state.pending_action == "awaiting_new_intent_approval" and has_any(msg, ("chot them moi", "dong y them", "xac nhan them")):
        updated = set_active_env("sandbox", session)
        state.pending_action = ""
        state.active_env = "sandbox"
        state.save(update_fields=["pending_action", "active_env", "updated_at"])
        save_learned_alias("vibe_code_feature", prompt, source="new_intent_sandbox_ready")
        return build_router_payload(f"Đã ghi nhận gói ý định mới và chuyển sang SANDBOX ({updated['active_root']}) để thực thi.", "sandbox", profile, mode="intent_new_approved")

    choice = match_candidate_choice(prompt, state.last_candidates_json)
    if choice:
        if choice["choice_type"] == "none_of_above":
            proposal = propose_new_intent_package(prompt, state)
            return build_router_payload(proposal["message"], active_env, profile, mode="intent_new_proposal")
        picked = choice["candidate"]
        save_learned_alias(picked["code"], prompt, source="elicitation_choice")
        return execute_core_intent(picked["code"], active_env, profile, session, state)

    if _is_copy_missing_request(msg):
        ok, copy_msg, _ = copy_missing_files_from_main_to_sandbox()
        state.last_intent_code = "copy_missing_from_main"
        state.save(update_fields=["last_intent_code", "updated_at"])
        return build_router_payload(copy_msg if ok else f"Lỗi chép bù: {copy_msg}", active_env, profile, mode="sandbox_missing_copied")

    if has_any(msg, ("moi truong nao", "trang thai moi truong", "kiem tra moi truong", "dang o dau", "dang o moi truong")):
        label = "SANDBOX: AI_sys_sandbox" if active_env == "sandbox" else "MAIN: AI_sys"
        return build_router_payload(f"Môi trường hiện tại: {label}\n- Thư mục: {active_root}\n- Backup: {ctx['backup_root']}", active_env, profile)

    if has_any(msg, ("sandbox", "sanbox", "xanbox")) and has_any(msg, ("tao", "cap nhat", "dong bo", "sync", "copy", "chep")):
        ok, detail = sync_main_to_sandbox(include_snapshot=True)
        updated = set_active_env("sandbox", session)
        state.active_env = "sandbox"
        state.last_intent_code = "sync_sandbox"
        state.pending_action = ""
        state.save(update_fields=["active_env", "last_intent_code", "pending_action", "updated_at"])
        return build_router_payload(f"{detail}\nMôi trường hiện tại: SANDBOX ({updated['active_root']})", "sandbox", profile)

    if has_any(msg, ("app", "ung dung", "module", "package")) and has_any(msg, ("liet ke", "thong ke", "dem", "xem", "danh sach", "co nhung", "kiem tra")):
        apps = list_project_apps(active_root)
        text = f"[{active_env.upper()}] Không tìm thấy app/package nào tại {active_root}." if not apps else f"[{active_env.upper()}] Các app/package ({len(apps)}): " + ", ".join(apps)
        return build_router_payload(text, active_env, profile, mode="project_inventory")

    if _is_list_files_request(msg):
        files = list_project_files(active_root)
        if not files:
            text = f"[{active_env.upper()}] Không tìm thấy file nào tại {active_root}."
        else:
            preview = "\n  - ".join(files[:40])
            more = f"\n  ... (còn thêm {len(files) - 40} file)" if len(files) > 40 else ""
            text = f"[{active_env.upper()}] Thống kê/danh sách file ({len(files)}):\n  - {preview}{more}"
        return build_router_payload(text, active_env, profile, mode="project_inventory")

    matched = match_db_alias(msg)
    if matched:
        intent_obj, _ = matched
        if intent_obj.action_type == "system_control":
            return execute_core_intent(intent_obj.code, active_env, profile, session, state)
        return None

    if has_any(msg, ("chuyen sang main", "ve main", "chuyen main", "chuyen ve main", "doi sang main", "doi qua main", "doi main", "doi ve main")):
        return execute_core_intent("switch_env_main", active_env, profile, session, state)

    if has_any(msg, ("chuyen sang sandbox", "chuyen sang sanbox", "vao sandbox", "vao sanbox", "chuyen sandbox", "chuyen sanbox", "doi sang sandbox", "doi sang sanbox", "doi qua sandbox", "doi qua sanbox")):
        return execute_core_intent("switch_env_sandbox", active_env, profile, session, state)

    if len(msg.split()) <= 5 and has_any(msg, ("moi truong", "moi trg", "backup", "xoay vong", "day code", "env", "main", "sandbox", "sanbox")):
        candidates = build_top_candidates(msg, limit=3)
        state.last_candidates_json = json.dumps(candidates, ensure_ascii=False)
        state.save(update_fields=["last_candidates_json", "updated_at"])
        return build_router_payload(format_elicitation_message(prompt, candidates), active_env, profile, mode="env_clarify")

    return None