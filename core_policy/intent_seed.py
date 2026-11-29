# ============================================================================
# File Path: core_policy/intent_seed.py
# Module: core_policy
# Linked Files: core_policy/models.py,
#               core_policy/loader.py,
#               chat_ui/services/chat_command_router.py
# Purpose: Chuan hoa van ban tieng Viet, nap bo y dinh/mau cau tra loi chuan
#          tu AI_sys vao DB va ghi nhan tu khoa tu hoc an toan.
# ============================================================================

from __future__ import annotations

import logging
import re
import unicodedata
from typing import Any

from core_policy.models import IntentAlias, IntentDefinition

logger = logging.getLogger(__name__)

# Bộ ý định & mẫu trả lời chuẩn lấy làm gốc trên AI_sys trước khi đồng bộ sang AI_sys_sandbox
CANONICAL_INTENTS_VI: list[dict[str, Any]] = [
    {
        "code": "check_env_status",
        "title_vi": "Kiểm tra môi trường đang hoạt động (AI_sys / AI_sys_sandbox)",
        "action_type": "system_control",
        "handler_name": "check_environment_status",
        "target_file_hint": "config/env_state.json",
        "response_template_vi": "Đang hiển thị trạng thái môi trường hiện tại và đường dẫn thư mục làm việc.",
        "elicitation_prompt_vi": "Bạn muốn kiểm tra trạng thái môi trường hiện tại hay chuyển sang Sandbox?",
        "priority": 75,
        "requires_sandbox": False,
        "requires_confirmation": False,
        "aliases": [
            ("kiểm tra môi trường", ""),
            ("kiem tra moi truong", ""),
            ("đang ở môi trường nào", ""),
            ("trang thai env", ""),
        ],
    },
    {
        "code": "switch_env_sandbox",
        "title_vi": "Chuyển sang môi trường Sandbox (AI_sys_sandbox)",
        "action_type": "system_control",
        "handler_name": "switch_environment",
        "target_file_hint": "config/env_state.json",
        "response_template_vi": "Đã chuyển sang môi trường Sandbox (AI_sys_sandbox) để thử nghiệm an toàn.",
        "elicitation_prompt_vi": "Bạn muốn chuyển sang môi trường Sandbox (AI_sys_sandbox) hay bản chính (AI_sys)?",
        "priority": 80,
        "requires_sandbox": False,
        "requires_confirmation": False,
        "aliases": [
            ("chuyển sang sandbox", ""),
            ("chuyen sang sandbox", ""),
            ("chyen moi trg sandbox", ""),
            ("đổi qua sanbox", ""),
            ("vao moi truong sandbox", ""),
        ],
    },
    {
        "code": "switch_env_main",
        "title_vi": "Chuyển về bản chính (AI_sys)",
        "action_type": "system_control",
        "handler_name": "switch_environment",
        "target_file_hint": "config/env_state.json",
        "response_template_vi": "Đã chuyển về bản chính (AI_sys). Luồng ghi/sửa code trực tiếp đang được khóa an toàn.",
        "elicitation_prompt_vi": "Xác nhận chuyển về bản chính (AI_sys) nhé?",
        "priority": 80,
        "requires_sandbox": False,
        "requires_confirmation": False,
        "aliases": [
            ("chuyển về main", "sandbox"),
            ("chuyen ve ai_sys", "sandbox"),
            ("về bản chính", "sandbox"),
            ("doi ve moi truong chinh", "sandbox"),
        ],
    },
    {
        "code": "backup_and_promote_main",
        "title_vi": "Xoay vòng 3 bản backup và đẩy code từ Sandbox sang AI_sys",
        "action_type": "system_control",
        "handler_name": "backup_and_promote",
        "target_file_hint": "chat_ui/services/env_backup_service.py",
        "response_template_vi": "Đã xoay vòng 3 bản backup và đẩy phần đã xác nhận từ AI_sys_sandbox sang AI_sys.",
        "elicitation_prompt_vi": "Bạn đã kiểm tra trên AI_sys_sandbox và xác nhận xoay vòng 3 bản backup để đẩy sang AI_sys chưa?",
        "priority": 90,
        "requires_sandbox": True,
        "requires_confirmation": True,
        "aliases": [
            ("đẩy sang main", ""),
            ("đẩy sang ai_sys", ""),
            ("day code sang ai_sys", ""),
            ("xoay vong backup va day main", ""),
            ("chốt đẩy bản chính", ""),
        ],
    },
    {
        "code": "create_backup_snapshot",
        "title_vi": "Tạo bản sao lưu / chụp ảnh nhanh hiện trạng",
        "action_type": "system_control",
        "handler_name": "create_backup_snapshot",
        "target_file_hint": "chat_ui/services/env_backup_service.py",
        "response_template_vi": "Đã tạo bản lưu/chụp ảnh nhanh hiện trạng kèm mốc đối chiếu an toàn.",
        "elicitation_prompt_vi": "Bạn muốn tạo bản backup xoay vòng của AI_sys hay chụp ảnh nhanh (snapshot) trên AI_sys_sandbox?",
        "priority": 70,
        "requires_sandbox": False,
        "requires_confirmation": False,
        "aliases": [
            ("tạo backup", ""),
            ("tao ban sao luu", ""),
            ("chup anh nhanh", ""),
            ("tạo snapshot", ""),
            ("backup đi", ""),
        ],
    },
    {
        "code": "vibe_code_feature",
        "title_vi": "Viết/sửa code tính năng trên Sandbox (kèm kiểm tra trùng lặp & < 300 dòng)",
        "action_type": "vibe_code",
        "handler_name": "run_sandbox_vibe_code",
        "target_file_hint": "app_builder/executor.py",
        "response_template_vi": "Đã áp dụng trên AI_sys_sandbox kèm snapshot hoàn nguyên, diff và kết quả kiểm tra.",
        "elicitation_prompt_vi": "Yêu cầu sửa code này đang có điểm chưa rõ/mâu thuẫn. Bạn muốn làm theo phương án nào?",
        "priority": 60,
        "requires_sandbox": True,
        "requires_confirmation": False,
        "aliases": [
            ("sửa code", ""),
            ("sua ham nay", ""),
            ("sửa file này", ""),
            ("viết thêm tính năng", ""),
            ("toi uu code", ""),
        ],
    },
]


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
    """Nạp hoặc đồng bộ bộ ý định & câu mẫu chuẩn từ AI_sys vào DB (an toàn, chạy lặp lại được)."""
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
                    "target_file_hint": item["target_file_hint"],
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