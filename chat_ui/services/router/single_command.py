from __future__ import annotations

import json
import re
from typing import Any, Dict, List, Optional, Tuple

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

COPY_MISSING_KW = ("chep bu", "copy bu", "lay file thieu", "bo sung file thieu", "bo sung tu main", "file thieu tu main")
DONE_ITEMS_KW = ("muc da lam", "cac muc da lam", "da lam gi", "xem tien do", "file da lam", "da lam den dau")
LIST_FILES_PHRASES = ("liet ke file", "thong ke file", "dem file", "xem file", "danh sach file", "co cac file gi", "co nhung file gi", "file nao", "cay thu muc", "cau truc thu muc")
TO_MAIN_KW = ("chuyen sang main", "ve main", "chuyen main", "chuyen ve main", "doi sang main", "doi qua main", "doi main", "doi ve main")
TO_SANDBOX_KW = ("chuyen sang sandbox", "chuyen sang sanbox", "vao sandbox", "vao sanbox", "chuyen sandbox", "chuyen sanbox", "doi sang sandbox", "doi sang sanbox", "doi qua sandbox", "doi qua sanbox")
ENV_CLARIFY_KW = ("moi truong", "moi trg", "backup", "xoay vong", "day code", "env", "main", "sandbox", "sanbox")


def has_any(msg: str, keywords: Tuple[str, ...]) -> bool:
    return any(kw in msg for kw in keywords)


def has_phrase(msg: str, phrase: str) -> bool:
    return bool(msg and phrase and re.search(r"(?<![a-z0-9_])" + re.escape(phrase) + r"(?![a-z0-9_])", msg))


def has_any_phrase(msg: str, phrases: Tuple[str, ...]) -> bool:
    return any(has_phrase(msg, p) for p in phrases)


def match_db_alias(norm_msg: str) -> Optional[Tuple[Any, float]]:
    best: Optional[Tuple[float, IntentAlias]] = None
    for alias in IntentAlias.objects.select_related("intent").filter(intent__is_active=True):
        neg_list = [x.strip() for x in (alias.negative_keywords_csv or "").split(",") if x.strip()]
        if any(neg in norm_msg for neg in neg_list) or not alias.normalized_phrase:
            continue
        phrase = alias.normalized_phrase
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
    return has_any(msg, COPY_MISSING_KW)


def _sync_choice_list(include_continue: bool = False) -> List[str]:
    info = inspect_sandbox_sync_state()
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


def handle_checkpoint_flow(msg: str, active_env: str, profile: str, state: ConversationState) -> Optional[Dict[str, Any]]:
    ckpt = load_checkpoint()
    if not ckpt:
        if state.pending_action in ("checkpoint_choice", "checkpoint_final_confirm"):
            state.pending_action = ""
            state.save(update_fields=["pending_action", "updated_at"])
        return None

    in_ckpt = state.pending_action in ("checkpoint_choice", "checkpoint_final_confirm") or ckpt.get("status") == "awaiting_final_confirm"
    if has_any(msg, DONE_ITEMS_KW):
        return build_router_payload(format_completed_items(ckpt), active_env, profile, mode="checkpoint_viewed_items")

    if in_ckpt and _is_copy_missing_request(msg):
        ok, copy_msg, _ = copy_missing_files_from_main_to_sandbox()
        sync_info = inspect_sandbox_sync_state()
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


def _is_list_files_request(msg: str) -> bool:
    if has_any(msg, LIST_FILES_PHRASES):
        return True
    has_verb = has_any(msg, ("liet ke", "thong ke", "dem", "danh sach", "xem tat ca", "xem toan bo", "hien thi"))
    has_noun = has_any_phrase(msg, ("file", "tep")) or has_any(msg, ("cac file", "nhung file", "cac tep", "nhung tep"))
    return has_verb and has_noun


def try_single_system_command(
    prompt: str,
    ctx: Dict[str, Any],
    state: ConversationState,
    session: Optional[dict] = None,
    profile: str = "quality_first_free_first",
) -> Optional[Dict[str, Any]]:
    resolved_prompt = _resolve_pending_number(prompt, state)
    msg = normalize_vi_text(resolved_prompt)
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

    edit_2a_msg = apply_2a_edit_if_any(resolved_prompt, state)
    if edit_2a_msg:
        return build_router_payload(edit_2a_msg, active_env, profile, mode="intent_new_proposal")

    if state.pending_action == "awaiting_new_intent_approval" and has_any(msg, ("chot them moi", "dong y them", "xac nhan them")):
        updated = set_active_env("sandbox", session)
        state.pending_action = ""
        state.active_env = "sandbox"
        state.save(update_fields=["pending_action", "active_env", "updated_at"])
        save_learned_alias("vibe_code_feature", resolved_prompt, source="new_intent_sandbox_ready")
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

    if has_any(msg, TO_MAIN_KW):
        return execute_core_intent("switch_env_main", active_env, profile, session, state)

    if has_any(msg, TO_SANDBOX_KW):
        return execute_core_intent("switch_env_sandbox", active_env, profile, session, state)

    if len(msg.split()) <= 5 and has_any(msg, ENV_CLARIFY_KW):
        candidates = build_top_candidates(msg, limit=3)
        state.last_candidates_json = json.dumps(candidates, ensure_ascii=False)
        state.save(update_fields=["last_candidates_json", "updated_at"])
        return build_router_payload(format_elicitation_message(prompt, candidates), active_env, profile, mode="env_clarify")

    return None