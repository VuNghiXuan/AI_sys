from __future__ import annotations
from pathlib import Path
from typing import Any, Dict, List, Optional

from core_policy.checkpoint_store import (
    FINAL_CONFIRM_WORDS as _FINAL_CONFIRM_WORDS,
    clear_checkpoint as _clear_checkpoint,
    get_checkpoint_file as _get_checkpoint_file,
    load_checkpoint as _load_checkpoint,
    list_zone_checkpoints as _list_zone_checkpoints,
    normalize_zone as _normalize_zone,
    resolve_zone_max_checkpoints as _resolve_zone_max_checkpoints,
    restore_checkpoint as _restore_checkpoint,
    save_checkpoint as _save_checkpoint,
    set_checkpoint_stage as _set_checkpoint_stage,
    should_save_checkpoint_on_leave as _should_save_checkpoint_on_leave,
)

FINAL_CONFIRM_WORDS = _FINAL_CONFIRM_WORDS
save_checkpoint = _save_checkpoint
load_checkpoint = _load_checkpoint
clear_checkpoint = _clear_checkpoint
set_checkpoint_stage = _set_checkpoint_stage
should_save_checkpoint_on_leave = _should_save_checkpoint_on_leave
get_checkpoint_file = _get_checkpoint_file
list_zone_checkpoints = _list_zone_checkpoints
restore_checkpoint = _restore_checkpoint
normalize_zone = _normalize_zone
resolve_zone_max_checkpoints = _resolve_zone_max_checkpoints

def format_checkpoint_entry_prompt(ckpt: Optional[Dict[str, Any]], sync_info: Optional[Dict[str, Any]] = None) -> str:
    if not ckpt or not isinstance(ckpt, dict):
        return ""
    reason = str(ckpt.get("reason") or "").strip()
    summary = str(ckpt.get("summary") or "").strip()
    next_step = str(ckpt.get("next_step_summary") or "").strip()
    parts = ["Checkpoint dở dang:"]
    if reason:
        parts.append(f"- Lý do: {reason}")
    if summary:
        parts.append(f"- Tóm tắt: {summary}")
    if next_step:
        parts.append(f"- Bước tiếp theo: {next_step}")
    if isinstance(sync_info, dict) and sync_info:
        drift = sync_info.get("has_drift")
        if drift is not None:
            parts.append(f"- Lệch đồng bộ: {drift}")
    return chr(10).join(parts)

def format_completed_items(ckpt: Optional[Dict[str, Any]]) -> str:
    if not ckpt or not isinstance(ckpt, dict):
        return "Chưa có mục hoàn tất trong checkpoint."
    items = ckpt.get("completed_items") or ckpt.get("done_items") or []
    if isinstance(items, list) and items:
        return "Các mục đã hoàn tất:" + chr(10) + chr(10).join(f"- {x}" for x in items)
    summary = str(ckpt.get("summary") or "").strip()
    return summary or "Đã ghi nhận trạng thái checkpoint."

def format_next_step_confirm(ckpt: Optional[Dict[str, Any]]) -> str:
    if not ckpt or not isinstance(ckpt, dict):
        return "Xác nhận chạy tiếp bước kế tiếp?"
    next_step = str(ckpt.get("next_step_summary") or ckpt.get("next_step") or "").strip()
    if next_step:
        return f"Xác nhận chạy tiếp bước: {next_step}?"
    return "Xác nhận chạy tiếp bước kế tiếp?"

def format_zone_checkpoints(zone=None, default_file=None, sandbox_root=None):
    z = _normalize_zone(zone)
    lim = _resolve_zone_max_checkpoints(z, sandbox_root)
    items = _list_zone_checkpoints(z, default_file)[-lim:]
    if not items: return f'Phan khu {z} (max {lim}) chua co checkpoint.'
    out = [f'Checkpoints [{z}] (max {lim}):']
    for i, ck in enumerate(items, 1):
        cid = str(ck.get('id') or '').strip() or f'#{i}'
        sp = str(ck.get('stopping_point') or ck.get('summary') or '-').strip()
        nx = str(ck.get('next_step_summary') or ck.get('next_step') or '-').strip()
        out.append(f'{i}. [{cid}] Stop: {sp} | Next: {nx}')
    return chr(10).join(out)
