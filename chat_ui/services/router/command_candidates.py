from __future__ import annotations

import re
from typing import Any, Dict, List, Optional, Tuple

from core_policy.models import IntentAlias

COPY_MISSING_KW = ("chep bu", "copy bu", "lay file thieu", "bo sung file thieu", "bo sung tu main", "file thieu tu main")
DONE_ITEMS_KW = ("muc da lam", "cac muc da lam", "da lam gi", "xem tien do", "file da lam", "da lam den dau")
LIST_FILES_PHRASES = ("liet ke file", "thong ke file", "dem file", "xem file", "danh sach file", "co cac file gi", "co nhung file gi", "file nao", "cay thu muc", "cau truc thu muc")
TO_MAIN_KW = ("chuyen sang main", "ve main", "chuyen main", "chuyen ve main", "doi sang main", "doi qua main", "doi main", "doi ve main")
TO_SANDBOX_KW = ("chuyen sang sandbox", "chuyen sang sanbox", "vao sandbox", "vao sanbox", "chuyen sandbox", "chuyen sanbox", "doi sang sandbox", "doi sang sanbox", "doi qua sandbox", "doi qua sanbox")
ENV_CLARIFY_KW = ("moi truong", "moi trg", "backup", "xoay vong", "day code", "env", "main", "sandbox", "sanbox")


def has_any(msg: str, keywords: Tuple[str, ...]) -> bool:
    return any(k in msg for k in keywords)


def has_phrase(msg: str, phrase: str) -> bool:
    return phrase in msg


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



def _is_list_files_request(msg: str) -> bool:
    if has_any(msg, LIST_FILES_PHRASES):
        return True
    tokens = set(msg.split())
    return bool(tokens & {"file", "files", "thumuc", "thu"})


def build_top_candidates(norm_msg: str, limit: int = 3) -> List[Dict[str, Any]]:
    pool: List[Dict[str, Any]] = []
    for alias in IntentAlias.objects.select_related("intent").filter(intent__is_active=True):
        phrase = (alias.normalized_phrase or "").strip()
        if not phrase:
            continue
        overlap = len(set(norm_msg.split()) & set(phrase.split()))
        sub = 1 if (phrase in norm_msg or norm_msg in phrase) else 0
        score = overlap * 2.0 + sub * 3.0 + float(alias.intent.priority or 0) * 0.01
        pool.append({"intent_code": alias.intent.code, "label": (getattr(alias.intent, "name", None) or getattr(alias.intent, "title", None) or getattr(alias.intent, "label", None) or alias.intent.code), "phrase": phrase, "score": score})
    pool.sort(key=lambda x: (-x["score"], x["intent_code"]))
    seen, out = set(), []
    for item in pool:
        code = item["intent_code"]
        if code not in seen:
            seen.add(code); out.append(item)
            if len(out) >= limit: break
    if not out:
        out = [{"intent_code": "sync_sandbox", "label": "Đồng bộ SANDBOX", "phrase": "dong bo sandbox", "score": 1.0}, {"intent_code": "switch_env_sandbox", "label": "Chuyển sang SANDBOX", "phrase": "chuyen sang sandbox", "score": 0.9}, {"intent_code": "list_files", "label": "Liệt kê file", "phrase": "liet ke file", "score": 0.8}]
    return out[:limit]


def format_elicitation_message(raw_prompt: str, candidates: List[Dict[str, Any]]) -> str:
    lines = [f"Chua ro y dinh cho yeu cau: {raw_prompt}", "Goi y y dinh gan nhat (hoac chon 4 de de xuat y dinh moi):", "Kiem tra file hien co nhu app.py truoc khi thao tac:"]
    for idx_i, c in enumerate(candidates, start=1):
        lines.append(f"{idx_i}. {c.get('label')} ({c.get('intent_code')})")
    lines.append("4. De xuat y dinh moi")
    return "\n".join(lines)


def build_main_vibe_guidance(task_desc: str) -> Dict[str, Any]:
    return {"task": task_desc, "steps": ["1. Chuyen sang moi truong SANDBOX de thao tac an toan", "2. Chon y dinh goi y hoac de xuat y dinh moi (chon 4, sua 2A:, chot them moi)", "3. Trien khai code va chay unit test tren SANDBOX", "4. Xac nhan day code da kiem thu sang AI_sys"], "starter_prompt": f"Chuyen sang SANDBOX va thuc hien: {task_desc}"}

def is_ambiguous_multi_intent(raw_prompt: str, norm_msg: str) -> bool:
    from core_policy.intent_seed import normalize_vi_text
    parts = [normalize_vi_text(x) for x in (raw_prompt or "").split(",") if normalize_vi_text(x)]
    if len(parts) <= 1 or has_any(norm_msg, TO_MAIN_KW + TO_SANDBOX_KW + COPY_MISSING_KW + DONE_ITEMS_KW):
        return False
    return any((not has_any(pt, LIST_FILES_PHRASES) and not bool(set(pt.split()) & {"file", "files", "thumuc"})) and not has_any_phrase(pt, TO_MAIN_KW + TO_SANDBOX_KW) for pt in parts)
