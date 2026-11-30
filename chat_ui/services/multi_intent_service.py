# ============================================================================
# File Path: chat_ui/services/multi_intent_service.py
# Module: Xu Ly Da Y Dinh (Liet Ke/Thong Ke File, App/Module, Hoi Lai Khi Mo Ho)
# Linked Files: chat_ui/services/chat_command_router.py,
#               chat_ui/services/intent_elicitation_helper.py,
#               core_policy/models.py,
#               core_policy/env_manager.py
# Purpose: Tach va thuc thi prompt nhieu y dinh thuc te (khong dau, sai chinh
#          ta nhe, viet tat, dung dau phay/tu noi), dong thoi hoi lai + liet ke
#          goi y khi gap ve chua ro rang cho ca MAIN va SANDBOX.
# ============================================================================

from __future__ import annotations

import json
import logging
import os
import re
from pathlib import Path
from typing import Any, Callable, Dict, List, Optional

from chat_ui.services.intent_elicitation_helper import build_top_candidates, format_elicitation_message
from core_policy.env_manager import get_active_env
from core_policy.intent_seed import normalize_vi_text
from core_policy.models import ConversationState

logger = logging.getLogger(__name__)

_SKIP_DIRS = {
    ".git", "__pycache__", ".venv", "venv",
    "node_modules", ".pytest_cache", ".mypy_cache", "backups",
}

_SPLIT_PATTERN = re.compile(
    r"(?:\n+|;+|,+|\b(?:sau do thi|sau do|tien the|dong thoi|xong thi|xong|roi thi|roi|va)\b)",
    flags=re.IGNORECASE,
)

_ACTION_HINTS = (
    "liet ke", "thong ke", "dem", "xem", "kiem tra", "kt", "ls", "ds",
    "chuyen", "doi", "mo", "vao", "ve", "dong bo", "sync", "backup", "day code",
    "sua", "viet", "them", "tao", "fix", "code",
    "file", "tep", "app", "ung dung", "module", "package",
    "sandbox", "sanbox", "snbox", "xanbox", "main", "ai_sys", "moi truong", "env",
)

_WRITE_HINTS = (
    "sua code", "sua ham", "sua file", "viet code", "them tinh nang", "tao file", "fix bug",
)

_SWITCH_VERBS = ("chuyen", "doi", "mo", "vao", "ve")
_SWITCH_TARGETS = ("sandbox", "sanbox", "snbox", "xanbox", "main", "ai_sys", "moi truong", "env")
_AMBIGUOUS_HINTS = ("moi truong", "moi trg", "backup", "xoay vong", "day code", "env", "doi", "chuyen")


def _is_switch_clause(norm_clause: str) -> bool:
    """Kiểm tra vế chuyển/đổi môi trường (kể cả viết tắt/sai chính tả)."""
    return any(v in norm_clause for v in _SWITCH_VERBS) and any(t in norm_clause for t in _SWITCH_TARGETS)


def _is_clear_switch_clause(norm_clause: str) -> bool:
    """Chỉ nhận diện lệnh chuyển môi trường rõ ràng khi đã nêu đích main/sandbox/moi truong."""
    return any(v in norm_clause for v in _SWITCH_VERBS) and any(
        t in norm_clause for t in ("sandbox", "sanbox", "snbox", "xanbox", "main", "ai_sys", "moi truong", "env")
    )


def split_multi_intents(prompt: str) -> List[str]:
    """Tách câu thành các vế hành động thực tế (dấu phẩy, từ nối, cụm chuyển ý)."""
    raw = (prompt or "").strip()
    if not raw:
        return []

    parts = [p.strip(" .-\t") for p in _SPLIT_PATTERN.split(raw) if p.strip(" .-\t")]
    if len(parts) <= 1:
        return [raw]

    merged: List[str] = []
    for part in parts:
        cleaned = re.sub(r"^(?:di|nha|nhe|luon|thu|cai|thi)\b\s*", "", part.strip(), flags=re.IGNORECASE).strip()
        norm = normalize_vi_text(cleaned or part)
        if not norm:
            continue

        has_intent = any(h in norm for h in _ACTION_HINTS) or _is_switch_clause(norm)
        if not merged or has_intent:
            merged.append(cleaned or part)
        else:
            merged[-1] = f"{merged[-1]} {cleaned or part}".strip()

    return merged if len(merged) > 1 else [raw]


def looks_like_multi_intent(prompt: str) -> bool:
    """Nhận diện prompt nhiều ý định để chuyển qua luồng multi-intent."""
    return len(split_multi_intents(prompt)) >= 2


def list_project_files(root_path: str, sub_filter: str = "", limit: int = 80) -> List[str]:
    """Liệt kê danh sách file tương đối trong thư mục dự án hiện tại."""
    base = Path(root_path)
    if not base.exists() or not base.is_dir():
        return []

    flt = normalize_vi_text(sub_filter).strip()
    results: List[str] = []

    for current_root, dirs, files in os.walk(base):
        dirs[:] = [d for d in sorted(dirs) if d not in _SKIP_DIRS]
        for fname in sorted(files):
            if fname == "db.sqlite3":
                continue
            rel_str = (Path(current_root) / fname).relative_to(base).as_posix()
            if flt and flt not in normalize_vi_text(rel_str):
                continue
            results.append(rel_str)
            if len(results) >= limit:
                return results
    return results


def list_project_apps(root_path: str) -> List[str]:
    """Liệt kê các app / gói module cấp 1 có apps.py hoặc __init__.py."""
    base = Path(root_path)
    if not base.exists() or not base.is_dir():
        return []

    apps: List[str] = []
    for entry in sorted(base.iterdir(), key=lambda p: p.name.lower()):
        if not entry.is_dir() or entry.name in _SKIP_DIRS:
            continue
        if (entry / "apps.py").exists() or (entry / "__init__.py").exists():
            kind = "Django app" if (entry / "apps.py").exists() else "Package"
            apps.append(f"{entry.name} ({kind})")
    return apps


def _extract_filter_term(norm_clause: str) -> str:
    """Rút gọn từ khóa lọc thư mục/file nếu người dùng có chỉ định."""
    for token in ("app_builder", "chat_ui", "code_map", "core_policy", "tests", "config"):
        if token.replace("_", " ") in norm_clause or token in norm_clause:
            return token
    m = re.search(r"(?:trong|thu muc|o)\s+([a-z0-9_.-]+)", norm_clause)
    if m:
        candidate = m.group(1)
        if candidate not in ("sandbox", "sanbox", "snbox", "xanbox", "main", "ai", "sys", "ai_sys", "ai_sys_sandbox", "moi", "truong"):
            return candidate
    return ""


def _build_clarify_for_clause(clause: str, norm: str) -> Dict[str, Any]:
    """Tạo danh sách gợi ý ý định và lưu vào ConversationState khi vế chưa đủ rõ."""
    candidates = build_top_candidates(norm, limit=3)
    state = ConversationState.objects.filter(session_key="default_workbench").first()
    if state:
        state.last_candidates_json = json.dumps(candidates, ensure_ascii=False)
        state.save(update_fields=["last_candidates_json", "updated_at"])
    return {
        "text": format_elicitation_message(clause, candidates),
        "candidates": candidates,
    }


def _run_single_clause(
    clause: str,
    profile: str,
    single_runner: Optional[Callable[[str, Any, str], Optional[Dict[str, Any]]]],
) -> Dict[str, Any]:
    """Thực thi 1 vế ý định; nếu mơ hồ thì trả về gợi ý ý định để hỏi lại."""
    norm = normalize_vi_text(clause)
    env_info = get_active_env()
    active_env = str(env_info.get("active_env") or "main")
    active_root = str(env_info.get("active_root") or "")

    if _is_clear_switch_clause(norm):
        if single_runner:
            res = single_runner(clause, None, profile)
            if isinstance(res, dict) and res.get("noi_dung"):
                return {"text": str(res["noi_dung"]), "clarify": False, "candidates": []}
        return {"text": f"Đã ghi nhận yêu cầu chuyển môi trường: {clause}", "clarify": False, "candidates": []}

    if active_env == "main" and any(w in norm for w in _WRITE_HINTS):
        return {
            "text": f"[{active_env.upper()}] Yêu cầu ghi/sửa code ('{clause}') đang bị khóa trên bản chính. Hãy chuyển sang SANDBOX trước.",
            "clarify": False,
            "candidates": [],
        }

    if any(k in norm for k in ("app", "ung dung", "module", "package")) and any(
        k in norm for k in ("liet ke", "thong ke", "dem", "xem", "danh sach", "co nhung", "kiem tra", "ds", "ls")
    ):
        apps = list_project_apps(active_root)
        txt = (
            f"[{active_env.upper()}] Không tìm thấy app/package nào tại {active_root}."
            if not apps
            else f"[{active_env.upper()}] Các app/package ({len(apps)}): " + ", ".join(apps)
        )
        return {"text": txt, "clarify": False, "candidates": []}

    if any(k in norm for k in ("file", "tep", "cay thu muc", "cau truc", "thong ke", "liet ke", "ls", "ds")):
        flt = _extract_filter_term(norm)
        files = list_project_files(active_root, sub_filter=flt)
        scope = f" (lọc '{flt}')" if flt else ""
        if not files:
            txt = f"[{active_env.upper()}] Không tìm thấy file nào{scope} tại {active_root}."
        else:
            preview = "\n  - ".join(files[:40])
            more = f"\n  ... (còn thêm {len(files) - 40} file)" if len(files) > 40 else ""
            txt = f"[{active_env.upper()}] Thống kê/danh sách file ({len(files)}){scope}:\n  - {preview}{more}"
        return {"text": txt, "clarify": False, "candidates": []}

    if single_runner:
        res = single_runner(clause, None, profile)
        if isinstance(res, dict) and res.get("noi_dung"):
            return {"text": str(res["noi_dung"]), "clarify": False, "candidates": []}

    if any(h in norm for h in _AMBIGUOUS_HINTS) or len(norm.split()) <= 3:
        info = _build_clarify_for_clause(clause, norm)
        return {"text": info["text"], "clarify": True, "candidates": info["candidates"]}

    return {"text": f"[{active_env.upper()}] Chưa có bộ xử lý riêng cho vế: '{clause}'.", "clarify": False, "candidates": []}


def run_multi_intent_command(
    prompt: str,
    session: Any = None,
    profile: str = "quality_first_free_first",
    single_runner: Optional[Callable[[str, Any, str], Optional[Dict[str, Any]]]] = None,
) -> Optional[Dict[str, Any]]:
    """Chạy lần lượt các ý định trong prompt nhiều vế và hỏi lại gợi ý nếu có vế mơ hồ."""
    clauses = split_multi_intents(prompt)
    if len(clauses) < 2:
        return None

    read_clauses = [c for c in clauses if not _is_clear_switch_clause(normalize_vi_text(c))]
    switch_clauses = [c for c in clauses if _is_clear_switch_clause(normalize_vi_text(c))]
    ordered_clauses = read_clauses + switch_clauses

    step_outputs: List[str] = []
    collected_candidates: List[Dict[str, Any]] = []
    has_clarify = False

    for idx, clause in enumerate(ordered_clauses, start=1):
        step_res = _run_single_clause(clause, profile=profile, single_runner=single_runner)
        step_outputs.append(f"Bước {idx} ({clause}):\n{step_res['text']}")
        if step_res.get("clarify"):
            has_clarify = True
            collected_candidates = step_res.get("candidates") or collected_candidates

    env_after = get_active_env()
    logger.info("Executed multi-intent (%d steps, clarify=%s) on env=%s", len(ordered_clauses), has_clarify, env_after.get("active_env"))
    payload: Dict[str, Any] = {
        "noi_dung": "\n\n".join(step_outputs),
        "che_do": "env_clarify" if has_clarify else "multi_intent",
        "provider": "local_multi_intent",
        "profile": profile,
        "steps_count": len(ordered_clauses),
    }
    if collected_candidates:
        payload["candidates"] = collected_candidates
    return payload