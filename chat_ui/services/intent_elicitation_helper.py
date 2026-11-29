# ============================================================================
# File Path: chat_ui/services/intent_elicitation_helper.py
# Module: Bo Ho Tro Hoi Lai Y Dinh Va De Xuat Y Dinh Moi
# Linked Files: core_policy/models.py,
#               core_policy/intent_seed.py,
#               chat_ui/services/chat_command_router.py
# Purpose: Xu ly chon nhanh theo so thu tu (1, 2, 3... va so tiep theo cho
#          "Khong co y nao o tren"), tu de xuat tron goi y dinh moi va nhan
#          chinh sua theo mau "2A: ...".
# ============================================================================

from __future__ import annotations

import json
import logging
import re
from typing import Any, Dict, List, Optional, Tuple

from core_policy.intent_seed import normalize_vi_text
from core_policy.models import ConversationState, IntentAlias, IntentDefinition, IntentLearningLog

logger = logging.getLogger(__name__)


def build_top_candidates(norm_msg: str, limit: int = 3) -> List[Dict[str, Any]]:
    """Chấm điểm nhanh các ý định đang bật trong DB để trả Top 2-3 ý định sát nhất."""
    tokens = set(norm_msg.split())
    scored: List[Tuple[float, IntentDefinition]] = []

    for intent in IntentDefinition.objects.filter(is_active=True):
        score = float(intent.priority) * 0.05
        for alias in intent.aliases.all():
            neg_list = [x.strip() for x in (alias.negative_keywords_csv or "").split(",") if x.strip()]
            if any(neg in norm_msg for neg in neg_list):
                score -= 2.0
                continue
            if alias.normalized_phrase and alias.normalized_phrase in norm_msg:
                score += 4.0 * max(alias.weight, 0.2)
            alias_tokens = set(alias.normalized_phrase.split())
            if tokens and alias_tokens:
                overlap = len(tokens & alias_tokens) / max(len(alias_tokens), 1)
                score += overlap * 2.5 * max(alias.weight, 0.2)
        scored.append((score, intent))

    scored.sort(key=lambda pair: pair[0], reverse=True)
    top_items: List[Dict[str, Any]] = []
    for idx, (score, intent) in enumerate(scored[:limit], start=1):
        top_items.append(
            {
                "slot": str(idx),
                "code": intent.code,
                "title_vi": intent.title_vi,
                "action_type": intent.action_type,
                "target_file_hint": intent.target_file_hint,
                "score": round(score, 2),
            }
        )
    return top_items


def format_elicitation_message(prompt_text: str, candidates: List[Dict[str, Any]]) -> str:
    """Tạo câu hỏi chọn nhanh Top ứng viên (1, 2, 3...) + số kế tiếp cho 'Không có ý nào ở trên'."""
    lines = [
        f'Chưa chắc chắn ý định cho câu: "{prompt_text.strip()}". Bạn chọn phương án nào?',
    ]
    for idx, item in enumerate(candidates, start=1):
        slot = str(item.get("slot") or idx)
        lines.append(f"- {slot}: {item['title_vi']} (mã: {item['code']})")
    none_slot = len(candidates) + 1
    sample_nums = ", ".join(str(i) for i in range(1, none_slot + 1))
    lines.append(f"- {none_slot}: Không có ý nào ở trên (tách toàn bộ ý định từ câu này để xử lý/thêm mới)")
    lines.append(f"Trả lời nhanh theo số (ví dụ: {sample_nums}).")
    return "\n".join(lines)


def match_candidate_choice(prompt: str, candidates_json: str) -> Optional[Dict[str, Any]]:
    """Khớp lựa chọn theo số thứ tự (1, 2, 3... và số kế tiếp cho 'Không có ý nào ở trên')."""
    raw = (prompt or "").strip().lower()
    if not raw or not candidates_json:
        return None
    try:
        candidates = json.loads(candidates_json)
    except Exception:
        return None
    if not isinstance(candidates, list) or not candidates:
        return None

    none_slot = len(candidates) + 1
    if raw in (str(none_slot), "0", "khong", "không", "khong co y nao o tren", "không có ý nào ở trên"):
        return {"choice_type": "none_of_above", "candidate": None}

    if raw.isdigit():
        idx = int(raw) - 1
        if 0 <= idx < len(candidates):
            return {"choice_type": "candidate", "candidate": candidates[idx]}

    for idx, item in enumerate(candidates):
        slot_tag = str(item.get("slot") or (idx + 1)).strip().lower()
        option_tag = str(item.get("option") or "").strip().lower()
        code_tag = str(item.get("code") or "").strip().lower()
        if raw in (slot_tag, option_tag, code_tag):
            return {"choice_type": "candidate", "candidate": candidates[idx]}

    return None


def propose_new_intent_package(raw_prompt: str, state: ConversationState) -> Dict[str, Any]:
    """Tự bóc tách các ý định trong prompt và đề xuất trọn gói ý định mới khi chưa tồn tại."""
    norm = normalize_vi_text(raw_prompt)
    parts = [p.strip() for p in re.split(r"[.;\n]+|\b(?:va|roi|sau do|tien the|nhung)\b", norm) if p.strip()]
    extracted_intents = parts if parts else [norm]

    slug_base = re.sub(r"[^a-z0-9]+", "_", norm[:36]).strip("_") or "custom_intent"
    suggested_code = f"custom_{slug_base}"
    suggested_fn = f"handle_{slug_base}"
    suggested_file = state.last_target_file or "chat_ui/services/custom_intent_handler.py"

    package = {
        "extracted_intents": extracted_intents,
        "new_intent_code": suggested_code,
        "title_vi": f"Ý định mới: {raw_prompt.strip()[:80]}",
        "suggested_keywords": [norm] if norm else [],
        "suggested_function": suggested_fn,
        "suggested_file": suggested_file,
    }
    state.pending_action = "awaiting_new_intent_approval"
    state.pending_payload_json = json.dumps(package, ensure_ascii=False)
    state.save(update_fields=["pending_action", "pending_payload_json", "updated_at"])

    msg = (
        "Đã liệt kê các ý định bóc tách được từ prompt:\n"
        + "\n".join(f"  • {idx}. {txt}" for idx, txt in enumerate(extracted_intents, start=1))
        + "\n\nNếu xác nhận chưa tồn tại ý định này, hệ thống đề xuất trọn gói:\n"
        + f"- Mã ý định: {package['new_intent_code']}\n"
        + f"- Từ khóa/mẫu gợi ý: {', '.join(package['suggested_keywords'])}\n"
        + f"- Hàm & vị trí file dự kiến: {package['suggested_function']}() tại {package['suggested_file']}\n\n"
        + "Gõ 'chot them moi' để áp dụng & chuyển Sandbox, hoặc sửa theo mẫu:\n"
        + "2A: cần đặt lại tên file là ... hoặc tên file có từ ..."
    )
    return {"package": package, "message": msg}


def apply_2a_edit_if_any(raw_prompt: str, state: ConversationState) -> Optional[str]:
    """Nhận phản hồi chỉnh sửa theo mẫu '2A: ...' để cập nhật đề xuất gói ý định mới."""
    if state.pending_action != "awaiting_new_intent_approval" or not state.pending_payload_json:
        return None
    text = (raw_prompt or "").strip()
    m = re.match(r"^2\s*A\s*:\s*(.+)$", text, flags=re.IGNORECASE)
    if not m:
        return None

    detail = m.group(1).strip()
    try:
        payload = json.loads(state.pending_payload_json)
        if not isinstance(payload, dict):
            payload = {}
    except Exception:
        logger.warning("Invalid pending_payload_json when applying 2A edit", exc_info=True)
        payload = {}

    payload.setdefault("new_intent_code", "custom_intent")
    payload.setdefault("suggested_function", "handle_custom_intent")
    payload.setdefault("suggested_file", "chat_ui/services/custom_intent_handler.py")

    norm_detail = normalize_vi_text(detail)
    file_match = re.search(
        r"(?:ten file la|dat lai ten file la|file la)\s+([a-zA-Z0-9_./\\-]+)",
        detail,
        flags=re.IGNORECASE,
    )
    if file_match:
        payload["suggested_file"] = file_match.group(1).strip()
    elif "chua tu" in norm_detail or "co tu" in norm_detail:
        kw_m = re.search(r"(?:chua tu|co tu)\s+([a-zA-Z0-9_-]+)", norm_detail)
        if kw_m:
            kw = kw_m.group(1).strip()
            cur_file = payload.get("suggested_file", "custom_handler.py")
            if "/" in cur_file or "\\" in cur_file:
                sep = "\\" if "\\" in cur_file else "/"
                head, tail = cur_file.rsplit(sep, 1)
                if kw not in tail:
                    payload["suggested_file"] = f"{head}{sep}{kw}_{tail}"
            elif kw not in cur_file:
                payload["suggested_file"] = f"{kw}_{cur_file}"
    else:
        payload["edit_note_vi"] = detail

    state.pending_payload_json = json.dumps(payload, ensure_ascii=False)
    state.save(update_fields=["pending_payload_json", "updated_at"])
    logger.info("Updated pending intent package via 2A edit: %s", detail)
    return (
        f"Đã cập nhật theo 2A ({detail}):\n"
        f"- Mã ý định: {payload['new_intent_code']}\n"
        f"- Hàm & file dự kiến: {payload['suggested_function']}() tại {payload['suggested_file']}\n"
        "Gõ 'chot them moi' để lưu vào DB và chuyển sang môi trường Sandbox."
    )


def save_learned_alias(intent_code: str, raw_prompt: str, source: str = "user_elicitation") -> None:
    """Lưu từ khóa/mẫu câu vào DB để tự học cho các lượt sau."""
    norm = normalize_vi_text(raw_prompt)
    if not norm:
        return
    intent_obj = IntentDefinition.objects.filter(code=intent_code, is_active=True).first()
    if not intent_obj:
        return
    alias_obj, created = IntentAlias.objects.get_or_create(
        intent=intent_obj,
        normalized_phrase=norm,
        defaults={
            "raw_phrase": raw_prompt.strip(),
            "weight": 1.2,
            "hit_count": 1,
            "source": source,
        },
    )
    if not created:
        alias_obj.hit_count += 1
        alias_obj.weight = round(min(alias_obj.weight + 0.25, 5.0), 2)
        alias_obj.save(update_fields=["hit_count", "weight"])

    IntentLearningLog.objects.create(
        raw_prompt=raw_prompt.strip(),
        normalized_prompt=norm,
        resolved_intent_code=intent_code,
        feedback_type=source,
        note_vi=f"Đã học mẫu '{norm}' cho ý định {intent_code}",
    )