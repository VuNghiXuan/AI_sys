# ============================================================================
# File Path: core_policy/models.py
# Module: core_policy
# Linked Files: core_policy/intent_seed.py,
#               core_policy/env_manager.py,
#               chat_ui/services/chat_command_router.py
# Purpose: Define DB tables for canonical intents, aliases, conversation
#          context, and self-learning logs.
# ============================================================================

from __future__ import annotations

import logging
from django.db import models

logger = logging.getLogger(__name__)


class IntentDefinition(models.Model):
    """Bảng lưu 1 ý định chuẩn (ví dụ: chuyển môi trường, tạo backup, đẩy sang bản chính)."""

    code = models.CharField(max_length=80, unique=True)  # Mã định danh ý định (viết không dấu để code gọi)
    title_vi = models.CharField(max_length=160)  # Tên ý định tiếng Việt dễ đọc
    action_type = models.CharField(
        max_length=40, default="system_control"
    )  # Nhóm hành động: điều khiển hệ thống / đọc hỏi / sửa code
    handler_name = models.CharField(
        max_length=120, blank=True
    )  # Tên hàm hoặc luồng xử lý tương ứng
    target_file_hint = models.CharField(
        max_length=200, blank=True
    )  # Gợi ý vị trí file liên quan (nếu có)
    response_template_vi = models.TextField(
        blank=True
    )  # Mẫu câu trả lời chuẩn tiếng Việt khi chạy ý định này
    elicitation_prompt_vi = models.TextField(
        blank=True
    )  # Câu hỏi lại ngắn gọn khi còn thiếu thông tin
    priority = models.IntegerField(
        default=50
    )  # Độ ưu tiên (số càng lớn càng ưu tiên khi điểm sát nhau)
    requires_sandbox = models.BooleanField(
        default=False
    )  # Có bắt buộc chạy/sửa trên Sandbox trước không
    requires_confirmation = models.BooleanField(
        default=False
    )  # Có cần bạn xác nhận trước khi thực hiện hay không
    is_active = models.BooleanField(default=True)  # Đang bật hay tạm tắt ý định này
    updated_at = models.DateTimeField(auto_now=True)  # Thời điểm cập nhật gần nhất

    class Meta:
        ordering = ["-priority", "code"]

    def __str__(self) -> str:
        return f"{self.code} - {self.title_vi}"


class IntentAlias(models.Model):
    """Bảng lưu các cách gõ tắt, viết sai dấu hoặc câu mẫu gắn với 1 ý định để tự học dần."""

    intent = models.ForeignKey(
        IntentDefinition, on_delete=models.CASCADE, related_name="aliases"
    )  # Nối tới ý định nào
    raw_phrase = models.CharField(max_length=240)  # Cách gõ gốc người dùng từng dùng
    normalized_phrase = models.CharField(
        max_length=240, db_index=True
    )  # Bản đã bỏ dấu, viết thường, gom khoảng trắng để so khớp nhanh
    negative_keywords_csv = models.TextField(
        blank=True
    )  # Các từ loại trừ (cách nhau dấu phẩy) để tránh khớp nhầm
    weight = models.FloatField(
        default=1.0
    )  # Trọng số tự học (đúng nhiều thì tăng, bị sửa sai thì giảm)
    hit_count = models.IntegerField(default=0)  # Số lần khớp thành công
    source = models.CharField(
        max_length=32, default="seed_main"
    )  # Nguồn gốc: chuẩn gốc / tự học từ người dùng
    created_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        constraints = [
            models.UniqueConstraint(
                fields=["intent", "normalized_phrase"],
                name="uq_intent_alias_normalized",
            )
        ]
        indexes = [
            models.Index(fields=["normalized_phrase", "source"]),
            models.Index(fields=["-weight", "-hit_count"]),
        ]

    def __str__(self) -> str:
        return f"{self.normalized_phrase} -> {self.intent.code}"


class ConversationState(models.Model):
    """Bảng giữ ngữ cảnh giữa các lượt chat (đang ở môi trường nào, vừa làm gì, đang chờ chốt gì)."""

    session_key = models.CharField(
        max_length=120, unique=True, default="default_workbench"
    )  # Khóa phiên làm việc
    active_env = models.CharField(
        max_length=20, default="main"
    )  # Môi trường hiện tại: main (AI_sys) hoặc sandbox (AI_sys_sandbox)
    last_intent_code = models.CharField(
        max_length=80, blank=True
    )  # Mã ý định ở lượt chat ngay trước đó
    last_target_file = models.CharField(
        max_length=240, blank=True
    )  # Đường dẫn file đang nhắc tới gần nhất
    pending_action = models.CharField(
        max_length=80, blank=True
    )  # Hành động đang chờ bạn xác nhận (ví dụ: chờ duyệt đẩy sang AI_sys)
    pending_payload_json = models.TextField(
        blank=True
    )  # Dữ liệu tạm đi kèm hành động đang chờ (dạng chuỗi JSON)
    last_candidates_json = models.TextField(
        blank=True
    )  # Danh sách gợi ý theo số thứ tự (1, 2, 3...) để bạn chọn nhanh
    updated_at = models.DateTimeField(auto_now=True, db_index=True)

    class Meta:
        indexes = [models.Index(fields=["session_key", "-updated_at"])]

    def clear_pending(self) -> None:
        """Clear pending confirmation state or candidate list after selection is confirmed."""
        self.pending_action = ""
        self.pending_payload_json = ""
        self.last_candidates_json = ""

    def __str__(self) -> str:
        return f"{self.session_key} [{self.active_env}] -> {self.last_intent_code}"


class IntentLearningLog(models.Model):
    """Bảng nhật ký học & sửa sai để biết hệ thống đã học được gì và có bị học nhầm không."""

    session_key = models.CharField(max_length=120, default="default_workbench", db_index=True)
    raw_prompt = models.TextField()  # Câu gốc bạn đã nhập
    normalized_prompt = models.CharField(
        max_length=240, db_index=True
    )  # Câu đã chuẩn hóa
    predicted_intent_code = models.CharField(
        max_length=80, blank=True
    )  # Ý định hệ thống từng đoán/gợi ý
    resolved_intent_code = models.CharField(
        max_length=80, blank=True
    )  # Ý định cuối cùng được chốt (sau khi bạn chọn phương án hoặc tạo mới)
    feedback_type = models.CharField(
        max_length=32, default="auto", db_index=True
    )  # Loại phản hồi: chọn gợi ý / tạo ý định mới / sửa lại khi đoán sai
    note_vi = models.TextField(blank=True)  # Ghi chú tiếng Việt giải thích lần học này
    created_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        ordering = ["-created_at"]
        indexes = [models.Index(fields=["feedback_type", "-created_at"])]

    def __str__(self) -> str:
        return f"{self.feedback_type}: {self.normalized_prompt[:40]}"