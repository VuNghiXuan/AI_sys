# ============================================================================
# File Path: chat_ui/services/checkpoint_service.py
# Module: Dich Vu Checkpoint An Toan & Phuc Hoi Tien Do Tren Sandbox
# Linked Files: chat_ui/services/env_backup_service.py,
#               chat_ui/services/chat_command_router.py,
#               chat_ui/views/views_vibe.py
# Purpose: Ghi checkpoint nguyen tu (ghi tam -> os.replace) khi roi Sandbox
#          hoac gian doan, ho tro xem muc da lam, Huy / Tiep tuc va xac nhan
#          lan cuoi truoc khi chay tiep.
# ============================================================================

from __future__ import annotations

import datetime
import json
import logging
import os
import tempfile
from pathlib import Path
from typing import Any, Dict, List, Optional

logger = logging.getLogger(__name__)

BASE_DIR = Path(__file__).resolve().parents[2]
DEFAULT_CHECKPOINT_FILE = BASE_DIR / "config" / "sandbox_checkpoint.json"

FINAL_CONFIRM_WORDS = (
    "chay tiep",
    "xac nhan",
    "dong y",
    "ok",
    "chot",
)


def _get_checkpoint_file() -> Path:
    """Lấy đường dẫn file checkpoint (ưu tiên VNX_CHECKPOINT_FILE)."""
    env_override = (os.environ.get("VNX_CHECKPOINT_FILE") or "").strip()
    if env_override:
        return Path(env_override)
    return DEFAULT_CHECKPOINT_FILE


def _atomic_write_json(target_file: Path, data: Dict[str, Any]) -> None:
    """Ghi JSON an toàn bằng file tạm cùng thư mục rồi đổi tên nguyên tử os.replace."""
    target_file.parent.mkdir(parents=True, exist_ok=True)
    serialized = json.dumps(data, ensure_ascii=False, indent=2)
    fd, tmp_name = tempfile.mkstemp(prefix=".ckpt_", suffix=".tmp", dir=str(target_file.parent))
    tmp_path = Path(tmp_name)
    try:
        with os.fdopen(fd, "w", encoding="utf-8") as handle:
            handle.write(serialized)
            handle.flush()
            os.fsync(handle.fileno())
        os.replace(str(tmp_path), str(target_file))
    except Exception:
        logger.error("Lỗi ghi nguyên tử file checkpoint %s", target_file, exc_info=True)
        if tmp_path.exists():
            try:
                tmp_path.unlink()
            except OSError:
                pass
        raise


def load_checkpoint() -> Optional[Dict[str, Any]]:
    """Đọc checkpoint hiện có; trả None nếu chưa có hoặc trạng thái không hợp lệ."""
    ckpt_file = _get_checkpoint_file()
    if not ckpt_file.exists():
        return None
    try:
        raw = json.loads(ckpt_file.read_text(encoding="utf-8"))
        if isinstance(raw, dict) and raw.get("status") in ("interrupted", "awaiting_choice", "awaiting_final_confirm"):
            return raw
        logger.warning(
            "Checkpoint %s có status không hợp lệ: %s",
            ckpt_file,
            raw.get("status") if isinstance(raw, dict) else type(raw),
        )
        return None
    except Exception:
        logger.warning("Không đọc được file checkpoint %s", ckpt_file, exc_info=True)
        return None


def clear_checkpoint() -> bool:
    """Xóa hẳn file checkpoint hiện tại nếu tồn tại."""
    ckpt_file = _get_checkpoint_file()
    if not ckpt_file.exists():
        return False
    try:
        ckpt_file.unlink()
        logger.info("Đã xóa checkpoint tại %s", ckpt_file)
        return True
    except Exception:
        logger.error("Lỗi khi xóa checkpoint %s", ckpt_file, exc_info=True)
        return False


def should_save_checkpoint_on_leave(
    has_sandbox_changes: bool = False,
    has_unfinished_work: bool = False,
) -> bool:
    """Chỉ lưu checkpoint khi rời SANDBOX nếu có lệch/thay đổi hoặc còn tác vụ/mục dở dang."""
    if has_sandbox_changes or has_unfinished_work:
        return True
    ckpt = load_checkpoint()
    if not ckpt:
        return False
    return bool(ckpt.get("next_step_summary") or ckpt.get("completed_items"))


def save_checkpoint(
    reason: str = "leave_sandbox",
    summary: str = "",
    completed_items: Optional[List[str]] = None,
    next_step_summary: str = "",
    touched_files: Optional[List[str]] = None,
    extra_context: Optional[Dict[str, Any]] = None,
) -> Dict[str, Any]:
    """Lưu checkpoint + bản tóm tắt tiến độ ngay khi rời Sandbox hoặc gián đoạn."""
    existing = load_checkpoint() or {}
    now_iso = datetime.datetime.now().isoformat(timespec="seconds")

    merged_completed = list(dict.fromkeys((existing.get("completed_items") or []) + (completed_items or [])))
    merged_files = list(dict.fromkeys((existing.get("touched_files") or []) + (touched_files or [])))

    payload: Dict[str, Any] = {
        "status": "awaiting_choice",
        "reason": reason,
        "created_at": existing.get("created_at") or now_iso,
        "updated_at": now_iso,
        "summary": summary.strip() or existing.get("summary") or "Đang làm dở trên AI_sys_sandbox.",
        "completed_items": merged_completed,
        "next_step_summary": next_step_summary.strip()
        or existing.get("next_step_summary")
        or "Tiếp tục thực hiện phần việc còn lại trên AI_sys_sandbox.",
        "touched_files": merged_files,
        "extra_context": extra_context if extra_context is not None else (existing.get("extra_context") or {}),
    }
    _atomic_write_json(_get_checkpoint_file(), payload)
    logger.info("Đã lưu checkpoint (%s) lúc %s", reason, now_iso)
    return payload


def set_checkpoint_stage(stage: str) -> Optional[Dict[str, Any]]:
    """Cập nhật giai đoạn chờ của checkpoint ('awaiting_choice' hoặc 'awaiting_final_confirm')."""
    ckpt = load_checkpoint()
    if not ckpt:
        return None
    ckpt["status"] = stage
    ckpt["updated_at"] = datetime.datetime.now().isoformat(timespec="seconds")
    _atomic_write_json(_get_checkpoint_file(), ckpt)
    return ckpt


def format_completed_items(ckpt: Dict[str, Any]) -> str:
    """Hiển thị các mục/file đã làm mà vẫn giữ nguyên trạng thái chờ quyết định."""
    lines: List[str] = [
        f"Tóm tắt tiến độ dở dang: {ckpt.get('summary', 'Chưa có mô tả')}",
        f"Lý do lưu gần nhất: {ckpt.get('reason', 'leave_sandbox')} ({ckpt.get('updated_at', '')})",
    ]
    completed = ckpt.get("completed_items") or []
    if completed:
        lines.append("Các mục đã làm:")
        for idx, item in enumerate(completed, start=1):
            lines.append(f"  {idx}. {item}")
    else:
        lines.append("Các mục đã làm: Chưa ghi nhận mục chi tiết, giữ nguyên hiện trạng file/code trên Sandbox.")

    touched = ckpt.get("touched_files") or []
    if touched:
        lines.append("File liên quan đã chạm tới:")
        for rel in touched:
            lines.append(f"  - {rel}")

    lines.append("Bạn chọn 'Tiếp tục' hay 'Hủy' checkpoint này?")
    return "\n".join(lines)


def format_checkpoint_entry_prompt(
    ckpt: Dict[str, Any],
    sync_info: Optional[Dict[str, Any]] = None,
) -> str:
    """Thông báo khi quay lại Sandbox và có checkpoint dở dang (+ cảnh báo nếu lệch MAIN)."""
    summary = ckpt.get("summary", "Đang làm dở trên AI_sys_sandbox.")
    reason = ckpt.get("reason", "leave_sandbox")
    updated_at = ckpt.get("updated_at", "")
    lines = [
        f"Phát hiện checkpoint dở dang trên SANDBOX ({reason} lúc {updated_at}):",
        f"- Tóm tắt: {summary}",
        "- Có thể hỏi xem các mục đã làm trước khi quyết định.",
        "Chọn 'Tiếp tục' để xem bước tiếp theo, hoặc 'Hủy' để xóa checkpoint này.",
    ]
    if sync_info and sync_info.get("state") == "diverged":
        lines.extend([
            "",
            "CẢNH BÁO LỆCH ĐỒNG BỘ:",
            f"- File khác nội dung: {sync_info.get('different_count', 0)}",
            f"- File thiếu ở Sandbox (có ở main): {sync_info.get('missing_in_sandbox_count', 0)}",
            f"- File/mục thêm ở Sandbox (chưa có ở main): {sync_info.get('extra_in_sandbox_count', 0)}",
            "Có thể gõ 'chép bù file thiếu từ main' để lấy file còn thiếu mà vẫn giữ file đang sửa.",
        ])
    return "\n".join(lines)


def format_next_step_confirm(ckpt: Dict[str, Any]) -> str:
    """Hiển thị tóm tắt bước tiếp theo sau khi chọn 'Tiếp tục' và chờ xác nhận lần cuối."""
    next_step = ckpt.get("next_step_summary") or "Tiếp tục thực hiện bước tiếp theo trên AI_sys_sandbox."
    return (
        f"Tóm tắt bước tiếp theo:\n{next_step}\n\n"
        "Xác nhận lần cuối để chạy tiếp (gõ: 'chạy tiếp', 'xác nhận', 'đồng ý', 'ok' hoặc 'chốt')."
    )