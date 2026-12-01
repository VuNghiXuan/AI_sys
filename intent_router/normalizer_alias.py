# File Path: intent_router/normalizer_alias.py
# Module: Chuan hoa 1 cua, Action + Target, n-gram/TF-IDF nhe va alias tu hoc

from __future__ import annotations

import logging
import math
import re
import unicodedata
from collections import Counter
from dataclasses import dataclass, field
from typing import Any

logger = logging.getLogger(__name__)

ABBR_MAP: dict[str, str] = {
    "ds": "danh sach",
    "kt": "kiem tra",
    "mt": "moi truong",
    "fn": "ham",
    "func": "ham",
    "cls": "class",
    "tep": "file",
    "tap tin": "file",
    "so dong": "line_count",
    "dong lenh": "line_count",
    "diem goi": "usages",
    "tham chieu": "usages",
    "dinh nghia": "definition",
    "liet ke": "list",
    "chuyen sang": "switch_env",
    "doi sang": "switch_env",
}

ACTION_PATTERNS: dict[str, tuple[str, ...]] = {
    "list": ("liet ke", "danh sach", "xem", "co nhung", "co gi", "tim", "hien thi"),
    "count": ("dem", "so dong", "line_count", "bao nhieu dong"),
    "inspect": ("kiem tra", "soi", "phan tich", "thong tin", "trang thai", "dinh nghia", "definition"),
    "usages": ("usages", "goi o dau", "su dung o dau", "noi goi"),
    "compare": ("so sanh", "lap bang", "doi chieu"),
    "switch_env": ("switch_env", "chuyen", "doi", "mo", "ve main", "ve sandbox"),
    "write_code": ("sua code", "viet code", "tao file", "cap nhat code", "fix code"),
}

TARGET_PATTERNS: dict[str, tuple[str, ...]] = {
    "file": ("file", "he thong", "du an", "repo", "thu muc", "app"),
    "line_count": ("line_count", "dong", "so dong"),
    "symbol": ("symbol", "ham", "class", "bien", "method", "definition"),
    "usages": ("usages", "diem goi", "tham chieu"),
    "env": ("main", "ai_sys", "sandbox", "ai_sys_sandbox", "moi truong"),
    "code": ("code", "ma nguon", "logic"),
}

CONCEPT_TO_INTENT: list[tuple[str, str, str]] = [
    ("list", "file", "CODE_LIST_FILES"),
    ("inspect", "file", "CODE_LIST_FILES"),
    ("count", "line_count", "CODE_LINE_COUNT"),
    ("count", "file", "CODE_LINE_COUNT"),
    ("list", "symbol", "CODE_SYMBOLS_IN_FILE"),
    ("inspect", "symbol", "CODE_SYMBOL_DEF"),
    ("usages", "usages", "CODE_SYMBOL_USAGES"),
    ("usages", "symbol", "CODE_SYMBOL_USAGES"),
    ("compare", "file", "CODE_COMPARE_TABULATE"),
    ("compare", "symbol", "CODE_COMPARE_TABULATE"),
    ("switch_env", "env", "SWITCH_ENV"),
    ("write_code", "code", "WRITE_CODE"),
    ("inspect", "env", "ENV_STATUS"),
]

INTENT_SEEDS: dict[str, list[str]] = {
    "CODE_LIST_FILES": ["liet ke file trong he thong", "he thong co file gi", "danh sach tep"],
    "CODE_LINE_COUNT": ["dem so dong cac file", "so dong file nay la bao nhieu"],
    "CODE_SYMBOLS_IN_FILE": ["liet ke class va ham trong file", "cac symbol trong file"],
    "CODE_SYMBOL_DEF": ["tim dinh nghia ham hoac class", "class nay dinh nghia o dau"],
    "CODE_SYMBOL_USAGES": ["ham nay duoc goi o dau", "tim diem goi va tham chieu"],
    "CODE_COMPARE_TABULATE": ["so sanh cac file va lap bang", "thong ke so dong va symbol"],
    "SWITCH_ENV": ["chuyen sang sandbox", "ve moi truong main"],
    "ENV_STATUS": ["kiem tra trang thai moi truong", "dang o main hay sandbox"],
    "WRITE_CODE": ["sua code va toi uu ham", "viet them chuc nang moi"],
}


def strip_accents(text: str) -> str:
    norm = unicodedata.normalize("NFD", text or "")
    return "".join(ch for ch in norm if unicodedata.category(ch) != "Mn").replace("đ", "d").replace("Đ", "d")


def normalize_vi_text(text: str) -> str:
    """Chuan hoa 1 cua: bo dau, ha chu, thay viet tat pho bien, chuan khoang trang."""
    cleaned = strip_accents((text or "").lower())
    cleaned = re.sub(r"[^a-z0-9_./\-\s]", " ", cleaned)
    cleaned = re.sub(r"\s+", " ", cleaned).strip()
    for abbr, expanded in sorted(ABBR_MAP.items(), key=lambda item: -len(item[0])):
        cleaned = re.sub(rf"\b{re.escape(abbr)}\b", expanded, cleaned)
    return re.sub(r"\s+", " ", cleaned).strip()


def _char_ngrams(text: str, n: int = 3) -> Counter[str]:
    compact = re.sub(r"\s+", "", text)
    if not compact:
        return Counter()
    if len(compact) < n:
        return Counter({compact: 1})
    return Counter(compact[i : i + n] for i in range(len(compact) - n + 1))


@dataclass
class LearnedAlias:
    intent: str
    raw_phrase: str
    norm_phrase: str
    weight: float = 1.0
    hit_count: int = 1
    excluded_intents: set[str] = field(default_factory=set)


@dataclass
class ClassificationResult:
    intent: str
    confidence: float
    action: str
    target: str
    normalized_text: str
    candidates: list[dict[str, Any]] = field(default_factory=list)


class ConceptClassifier:
    """Phan loai y dinh bang Action + Target, n-gram/TF-IDF nhe va alias tu hoc."""

    def __init__(self, seeds: dict[str, list[str]] | None = None) -> None:
        self.seeds: dict[str, list[str]] = {
            k: [normalize_vi_text(s) for s in v]
            for k, v in (seeds or INTENT_SEEDS).items()
        }
        self.aliases: list[LearnedAlias] = []
        self._idf: dict[str, float] = {}
        self._seed_vecs: dict[str, list[dict[str, float]]] = {}
        self._rebuild_tfidf_index()

    def _rebuild_tfidf_index(self) -> None:
        docs: list[tuple[str, Counter[str]]] = []
        for intent, phrases in self.seeds.items():
            for p in phrases:
                docs.append((intent, _char_ngrams(p, n=3)))
        total_docs = max(1, len(docs))
        df: Counter[str] = Counter()
        for _, vec in docs:
            for gram in vec:
                df[gram] += 1
        self._idf = {
            gram: math.log((total_docs + 1.0) / (count + 1.0)) + 1.0
            for gram, count in df.items()
        }
        self._seed_vecs = {intent: [] for intent in self.seeds}
        for intent, vec in docs:
            weights = {g: (cnt / max(1, sum(vec.values()))) * self._idf.get(g, 1.0) for g, cnt in vec.items()}
            self._seed_vecs[intent].append(weights)

    def _tfidf_similarity(self, norm_text: str, intent: str) -> float:
        q_vec = _char_ngrams(norm_text, n=3)
        if not q_vec:
            return 0.0
        q_total = max(1, sum(q_vec.values()))
        q_weights = {g: (c / q_total) * self._idf.get(g, 1.0) for g, c in q_vec.items()}
        q_norm = math.sqrt(sum(v * v for v in q_weights.values())) or 1.0
        best = 0.0
        for s_weights in self._seed_vecs.get(intent, []):
            dot = sum(q_weights.get(g, 0.0) * w for g, w in s_weights.items())
            s_norm = math.sqrt(sum(v * v for v in s_weights.values())) or 1.0
            best = max(best, dot / (q_norm * s_norm))
        return min(1.0, best)

    def detect_action_target(self, norm_text: str) -> tuple[str, str]:
        action = ""
        for act, phrases in ACTION_PATTERNS.items():
            if any(re.search(rf"\b{re.escape(p)}\b", norm_text) or p in norm_text for p in phrases):
                action = act
                break
        target = ""
        for tgt, phrases in TARGET_PATTERNS.items():
            if any(re.search(rf"\b{re.escape(p)}\b", norm_text) or p in norm_text for p in phrases):
                target = tgt
                break
        return action, target

    def save_learned_alias(self, phrase: str, intent: str, excluded_intent: str = "") -> LearnedAlias:
        norm = normalize_vi_text(phrase)
        for item in self.aliases:
            if item.norm_phrase == norm and item.intent == intent:
                item.hit_count += 1
                item.weight = min(2.0, item.weight + 0.15)
                if excluded_intent:
                    item.excluded_intents.add(excluded_intent)
                return item
        alias = LearnedAlias(
            intent=intent,
            raw_phrase=phrase,
            norm_phrase=norm,
            weight=1.1,
            hit_count=1,
            excluded_intents={excluded_intent} if excluded_intent else set(),
        )
        self.aliases.append(alias)
        return alias

    def classify(self, text: str) -> ClassificationResult:
        norm = normalize_vi_text(text)
        action, target = self.detect_action_target(norm)
        scores: dict[str, float] = {k: 0.0 for k in self.seeds}

        for act, tgt, intent in CONCEPT_TO_INTENT:
            if intent not in scores:
                continue
            if action == act and target == tgt:
                scores[intent] = max(scores[intent], 0.88)
            elif action == act or (target and target == tgt):
                scores[intent] = max(scores[intent], 0.52)

        for intent in scores:
            sim = self._tfidf_similarity(norm, intent)
            scores[intent] = max(scores[intent], round(sim * 0.92, 4))

        for alias in self.aliases:
            if alias.intent in scores and (alias.norm_phrase == norm or alias.norm_phrase in norm):
                bonus = min(0.99, 0.78 + 0.04 * min(alias.hit_count, 5)) * alias.weight
                scores[alias.intent] = max(scores[alias.intent], round(min(0.99, bonus), 4))
            for ex in alias.excluded_intents:
                if ex in scores and alias.norm_phrase in norm:
                    scores[ex] = max(0.0, scores[ex] - 0.35)

        ranked = sorted(
            [{"intent": k, "score": round(v, 4)} for k, v in scores.items()],
            key=lambda x: x["score"],
            reverse=True,
        )
        top = ranked[0] if ranked else {"intent": "UNKNOWN", "score": 0.0}
        return ClassificationResult(
            intent=top["intent"],
            confidence=top["score"],
            action=action,
            target=target,
            normalized_text=norm,
            candidates=ranked[:3],
        )


def build_default_classifier() -> ConceptClassifier:
    return ConceptClassifier()