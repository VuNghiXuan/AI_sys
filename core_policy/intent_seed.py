# ============================================================================
# File Path: core_policy/intent_seed.py
# Module: core_policy
# Linked Files: core_policy/models.py,
#               core_policy/loader.py,
#               chat_ui/services/chat_command_router.py
# Purpose: Normalize Vietnamese text, seed standard intents/templates
#          from AI_sys into DB, and record learned keywords safely.
# ============================================================================

from __future__ import annotations

import logging
import re
import unicodedata
from typing import Any

from core_policy.models import IntentAlias, IntentDefinition

logger = logging.getLogger(__name__)

# Bộ ý định & mẫu trả lời chuẩn lấy làm gốc trên AI_sys trước khi đồng bộ sang AI_sys_sandbox
from core_policy.intent_seed_data import CANONICAL_INTENTS_VI



def normalize_vi_text(text: str) -> str:
    """Chuẩn hóa câu tiếng Việt: bỏ dấu, chuyển chữ thường, đổi đ/Đ thành d, gom khoảng trắng."""
    if not text:
        return ""
    # Đổi chữ đ/Đ trước khi tách dấu Unicode để không bị mất chữ 'd'
    replaced = text.replace("đ", "d").replace("Đ", "d")
    decomposed = unicodedata.normalize("NFD", replaced.lower())
    without_marks = "".join(ch for ch in decomposed if unicodedata.category(ch) != "Mn")
    cleaned = re.sub(r"[^a-z0-9_.\-\s]", " ", without_marks)
    return re.sub(r"\s+", " ", cleaned).strip()


def seed_canonical_intents(source_tag: str = "seed_ai_sys_canonical") -> dict[str, int]:
    """Seed or sync standard intents and sample prompts from AI_sys into the DB (safe and idempotent)."""
    created_intents = 0
    created_aliases = 0

    try:
        for item in CANONICAL_INTENTS_VI:
            # Tìm theo mã ý định; nếu chưa có thì tạo mới, nếu có thì cập nhật mẫu chuẩn
            intent_obj, is_created = IntentDefinition.objects.update_or_create(
                code=item["code"],
                defaults={
                    "title_vi": item["title_vi"],
                    "action_type": item["action_type"],
                    "handler_name": item["handler_name"],
                    "target_file_hint": item.get("target_file_hint", ""),
                    "response_template_vi": item["response_template_vi"],
                    "elicitation_prompt_vi": item["elicitation_prompt_vi"],
                    "priority": item["priority"],
                    "requires_sandbox": item["requires_sandbox"],
                    "requires_confirmation": item["requires_confirmation"],
                    "is_active": True,
                },
            )
            if is_created:
                created_intents += 1

            for raw_phrase, neg_csv in item.get("aliases", []):
                norm_phrase = normalize_vi_text(raw_phrase)
                if not norm_phrase:
                    continue
                _, alias_created = IntentAlias.objects.get_or_create(
                    intent=intent_obj,
                    normalized_phrase=norm_phrase,
                    defaults={
                        "raw_phrase": raw_phrase,
                        "negative_keywords_csv": normalize_vi_text(neg_csv),
                        "weight": 1.0,
                        "hit_count": 0,
                        "source": source_tag,
                    },
                )
                if alias_created:
                    created_aliases += 1

        logger.info(
            "Seeded canonical intents from AI_sys: new_intents=%d, new_aliases=%d",
            created_intents,
            created_aliases,
        )
        return {"created_intents": created_intents, "created_aliases": created_aliases}
    except Exception:
        logger.error("Failed to seed canonical intents into DB", exc_info=True)
        raise


def record_learned_alias(
    intent_code: str,
    raw_phrase: str,
    source_tag: str = "user_learned",
    weight_delta: float = 0.25,
) -> IntentAlias | None:
    """Lưu hoặc tăng trọng số từ khóa/cách gõ mới cho một ý định chuẩn trong DB."""
    clean_raw = (raw_phrase or "").strip()
    norm_phrase = normalize_vi_text(clean_raw)
    if not intent_code or not norm_phrase:
        return None

    intent_obj = IntentDefinition.objects.filter(code=intent_code, is_active=True).first()
    if intent_obj is None:
        return None

    alias_obj, created = IntentAlias.objects.get_or_create(
        intent=intent_obj,
        normalized_phrase=norm_phrase,
        defaults={
            "raw_phrase": clean_raw[:240],
            "negative_keywords_csv": "",
            "weight": 1.0 + max(0.0, weight_delta),
            "hit_count": 1,
            "source": source_tag,
        },
    )
    if not created:
        alias_obj.weight = round(min(5.0, float(alias_obj.weight or 1.0) + weight_delta), 3)
        alias_obj.hit_count = int(alias_obj.hit_count or 0) + 1
        if not alias_obj.raw_phrase and clean_raw:
            alias_obj.raw_phrase = clean_raw[:240]
        alias_obj.save(update_fields=["weight", "hit_count", "raw_phrase"])
    return alias_obj

def get_or_init_conversation_state(active_env: str, session_key: str = "default_workbench"):
    from core_policy.models import ConversationState
    state, _ = ConversationState.objects.get_or_create(session_key=session_key, defaults={"active_env": active_env})
    if active_env and state.active_env != active_env:
        state.active_env = active_env
        state.save(update_fields=["active_env", "updated_at"])
    return state


def ensure_intents_ready() -> None:
    from core_policy.models import IntentAlias, IntentDefinition
    if not IntentDefinition.objects.filter(is_active=True).exists() or not IntentAlias.objects.exists():
        seed_canonical_intents()

