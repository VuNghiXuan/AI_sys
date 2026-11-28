# ============================================================================
# File Path: chat_ui/services/chat_command_router.py
# Module: Bo Dinh Tuyen Lenh Dieu Khien Moi Truong / Sandbox / Backup Qua Chat
# Linked Files: chat_ui/services/env_backup_service.py,
#               chat_ui/views/views_vibe.py
# Purpose: Bat da dang cau lenh tu nhien (ke ca viet thieu tu), chuyen moi
#          truong, tao/cap nhat Sandbox, kiem tra trang thai, hoi lai khi
#          chua ro y dinh va xac nhan truoc khi xoay vong backup / day AI_sys.
# ============================================================================

from __future__ import annotations

import unicodedata
from typing import Any, Dict, Optional, Tuple

from chat_ui.services.env_backup_service import (
    get_env_context,
    promote_sandbox_to_main,
    rotate_three_backups,
    set_active_env,
    sync_main_to_sandbox,
)


def _strip_accents(text: str) -> str:
    """Chuyen tieng Viet co dau ve khong dau de bat tu khoa linh hoat."""
    norm = unicodedata.normalize("NFD", text or "")
    no_marks = "".join(ch for ch in norm if unicodedata.category(ch) != "Mn")
    return no_marks.replace("đ", "d").replace("Đ", "d")


def _normalize(text: str) -> str:
    cleaned = _strip_accents((text or "").strip().lower())
    return " ".join(cleaned.split())


def _has_any(msg: str, keywords: Tuple[str, ...]) -> bool:
    return any(kw in msg for kw in keywords)


def _ask_clarification(active_env: str, profile: str, hint: str) -> Dict[str, Any]:
    text = (
        f"Chua ro y dinh cu the ({hint}). Ban dang muon thao tac nao?\n"
        "1. 'chuyen sang sandbox' / 'chuyen sang main' — Doi moi truong lam viec\n"
        "2. 'tao sandbox' / 'cap nhat sandbox' — Chep/dong bo code tu AI_sys sang AI_sys_sandbox\n"
        "3. 'kiem tra moi truong' — Xem moi truong va duong dan hien tai\n"
        "4. 'day sang ai_sys' — Xoay vong 3 ban backup (03 xoa, 02->03, 01->02, AI_sys->01) roi day code"
    )
    return _payload(text, active_env, profile, mode="env_clarify")


def try_handle_chat_command(
    prompt: str,
    session: Optional[dict] = None,
    profile: str = "quality_first_free_first",
) -> Optional[Dict[str, Any]]:
    """Tra ve dict phan hoi cho lenh/hoi lai he thong; tra None de goi LLM binh thuong."""
    msg = _normalize(prompt)
    if not msg:
        return None

    ctx = get_env_context(session)
    active_env = ctx["active_env"]

    # 1. Xac nhan day code sang AI_sys (sau khi xoay vong 3 ban backup)
    if _has_any(msg, ("xac nhan day", "dong y day", "chot day")) and _has_any(
        msg, ("ai_sys", "main", "ban chinh", "sandbox")
    ):
        ok, detail = promote_sandbox_to_main()
        if ok:
            updated = set_active_env("main", session)
            return _payload(
                f"{detail}\nDa chuyen moi truong ve MAIN: {updated['active_root']}",
                updated["active_env"],
                profile,
            )
        return _payload(detail, active_env, profile)

    # 2. Xac nhan xoay vong 3 ban backup rieng le
    if _has_any(msg, ("xac nhan backup", "xac nhan xoay vong", "dong y backup")):
        ok, logs = rotate_three_backups()
        return _payload("\n".join(logs), active_env, profile)

    # 3. Kiem tra trang thai moi truong / duong dan / backup
    if _has_any(
        msg,
        (
            "moi truong nao",
            "trang thai moi truong",
            "kiem tra moi truong",
            "xem moi truong",
            "dang o dau",
            "dang o moi truong",
            "duong dan hien tai",
            "thong tin moi truong",
        ),
    ):
        label = "SANDBOX: AI_sys_sandbox" if active_env == "sandbox" else "MAIN: AI_sys"
        text = (
            f"Moi truong hien tai: {label}\n"
            f"- Thu muc dang chay: {ctx['active_root']}\n"
            f"- Thu muc backup: {ctx['backup_root']}"
        )
        return _payload(text, active_env, profile)

    # 4. Yeu cau day code sang AI_sys -> luon hoi xac nhan truoc
    if _has_any(
        msg,
        (
            "day sang ai_sys",
            "day len ai_sys",
            "day ve ai_sys",
            "day ve ban chinh",
            "day code sang main",
            "day sang main",
            "promote",
        ),
    ):
        text = (
            "Can xac nhan truoc khi xoay vong 3 ban backup va ghi de AI_sys:\n"
            "1) Xoa backup_03 (neu co)\n"
            "2) Chuyen backup_02 -> backup_03, backup_01 -> backup_02\n"
            "3) Luu AI_sys hien tai -> backup_01\n"
            "4) Chep code tu AI_sys_sandbox -> AI_sys\n\n"
            "Hay go: 'xac nhan day sang AI_sys' de thuc hien."
        )
        return _payload(text, active_env, profile)

    # 5. Tao hoac cap nhat / dong bo Sandbox tu AI_sys
    has_sandbox_word = _has_any(msg, ("sandbox", "sanbox", "xanbox", "sand box"))
    has_sync_word = _has_any(msg, ("tao", "cap nhat", "dong bo", "sync", "lam moi", "copy", "chep"))
    if has_sandbox_word and has_sync_word:
        ok, detail = sync_main_to_sandbox()
        updated = set_active_env("sandbox", session)
        return _payload(
            f"{detail}\nMoi truong hien tai: SANDBOX ({updated['active_root']})",
            updated["active_env"],
            profile,
        )

    # 6. Chuyen moi truong sang SANDBOX (bat ca truong hop viet thieu chu 'd': sanbox)
    has_switch_word = _has_any(msg, ("chuyen", "doi", "vao", "sang", "qua", "ve", "bat", "dung"))
    if has_sandbox_word and (has_switch_word or msg in ("sandbox", "sanbox", "xanbox")):
        updated = set_active_env("sandbox", session)
        return _payload(f"Da chuyen sang SANDBOX: {updated['active_root']}", updated["active_env"], profile)

    # 7. Chuyen moi truong sang MAIN / AI_sys
    has_main_word = _has_any(msg, ("ai_sys", "main", "ban chinh", "goc"))
    if has_main_word and (has_switch_word or msg in ("main", "ai_sys", "ban chinh")):
        updated = set_active_env("main", session)
        return _payload(f"Da chuyen sang MAIN: {updated['active_root']}", updated["active_env"], profile)

    # 8. Doi moi truong chung chung (vd: "doi moi truong", "chuyen env") -> dao qua lai hoac hoi ro
    if _has_any(msg, ("doi moi truong", "chuyen moi truong", "doi env", "chuyen env")):
        target = "main" if active_env == "sandbox" else "sandbox"
        updated = set_active_env(target, session)
        name = "SANDBOX: AI_sys_sandbox" if updated["active_env"] == "sandbox" else "MAIN: AI_sys"
        return _payload(
            f"Da chuyen sang {name}\nDuong dan: {updated['active_root']}",
            updated["active_env"],
            profile,
        )

    # 9. Viet thieu tu / mơ ho ve moi truong hoac backup -> hoi lai ngan gon thay vi goi LLM
    if _has_any(msg, ("moi truong", "backup", "xoay vong", "day code", "ban sao luu")):
        return _ask_clarification(active_env, profile, f"nhap '{prompt.strip()}'")

    return None


def _payload(
    noi_dung: str,
    active_env: str,
    profile: str,
    mode: str = "env_command_router",
) -> Dict[str, Any]:
    return {
        "noi_dung": noi_dung,
        "che_do": mode,
        "provider": "local_system_control",
        "profile": profile,
        "active_env": active_env,
    }