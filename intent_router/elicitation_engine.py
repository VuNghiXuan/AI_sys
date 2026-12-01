from __future__ import annotations
from typing import Any
from intent_router.normalizer_alias import ConceptClassifier, normalize_vi_text

def build_top_candidates(candidates: list[dict[str, Any]], limit: int = 3) -> list[dict[str, Any]]:
    items = (candidates or [])[:limit]
    return [{'index': i + 1, 'intent': str(c.get('intent', 'UNKNOWN')), 'score': round(float(c.get('score', 0.0)), 3)} for i, c in enumerate(items)]

def format_elicitation_message(prompt: str, candidates: list[dict[str, Any]]) -> str:
    top3 = build_top_candidates(candidates, limit=3)
    lines = ['Chua du chac chan cho yeu cau: ' + prompt + '. Chon nhanh mot phuong an:']
    for it in top3:
        lines.append(f"{it['index']}. {it['intent']} (do khop {it['score']})")
    lines.append('4. Khong phai cac y tren (tach y / de xuat y dinh moi / luu alias)')
    return '\n'.join(lines)

def match_candidate_choice(choice_text: str, candidates: list[dict[str, Any]]) -> dict[str, Any]:
    raw = (choice_text or '').strip().lower()
    top3 = build_top_candidates(candidates, limit=3)
    for it in top3:
        idx_s = str(it['index'])
        if raw == idx_s or raw.startswith(idx_s + '.') or raw.startswith(idx_s + ' '):
            return {'mode': 'selected_candidate', 'selected': it}
    if raw in {'4', 'khong phai', 'khac'} or raw.startswith('4.'):
        return {'mode': 'new_or_other', 'selected': None}
    return {'mode': 'unresolved', 'selected': None}

def propose_new_intent_package(prompt: str, active_env: str = 'main') -> dict[str, Any]:
    norm = normalize_vi_text(prompt)
    tokens = [t for t in norm.split() if len(t) > 2][:4]
    suggested_intent = ('CUSTOM_' + '_'.join(t.upper() for t in tokens[:2])) if tokens else 'CUSTOM_TASK'
    need_sandbox = active_env != 'sandbox' and any(k in norm for k in ('sua', 'viet', 'tao', 'cap nhat', 'fix'))
    return {'suggested_intent': suggested_intent, 'suggested_keywords': tokens, 'suggested_module': 'intent_router/pipeline_order.py', 'suggest_open_sandbox': need_sandbox, 'confirm_hint': 'Xac nhan (2A: ...) de luu alias hoac mo SANDBOX neu can sua code.'}

def apply_2a_edit_if_any(classifier: ConceptClassifier, prompt: str, override_intent: str = '', excluded_intent: str = '') -> dict[str, Any]:
    if not override_intent:
        return {'applied': False}
    saved = classifier.save_learned_alias(phrase=prompt, intent=override_intent.strip(), excluded_intent=excluded_intent.strip())
    return {'applied': True, 'intent': saved.intent, 'norm_phrase': saved.norm_phrase, 'hit_count': saved.hit_count}
