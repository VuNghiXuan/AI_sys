from __future__ import annotations
import json, logging, math, re, unicodedata
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

def _get_seed_mod():
 try:
  from core_policy import intent_seed as m
  return m
 except Exception:
  return None

logger = logging.getLogger(__name__)
ALIASES = {"gt": "ground truth", "cg": "call graph", "sb": "sandbox", "cp": "checkpoint", "vs": "vibe_sys", "vc": "vibe_customer"}
TYPOS = {"lietke": "liet ke", "timkiem": "tim kiem", "dinhnghia": "dinh nghia", "sosanh": "so sanh", "xemfile": "xem file", "docfile": "doc file"}
BUILTIN = [
    {"code": "CODE_LIST_FILES", "branch": "read", "zones": ["vibe_sys", "vibe_customer"], "phrases": ["liet ke file", "danh sach file", "cac file", "list files"]},
    {"code": "CODE_FIND_SYMBOL", "branch": "read", "zones": ["vibe_sys", "vibe_customer"], "phrases": ["tim symbol", "dinh nghia", "ham nao", "class nao", "symbol"]},
    {"code": "CODE_FIND_CALLERS", "branch": "read", "zones": ["vibe_sys", "vibe_customer"], "phrases": ["ai goi", "caller", "callers", "duoc goi o dau"]},
    {"code": "CODE_READ_SNIPPET", "branch": "read", "zones": ["vibe_sys", "vibe_customer"], "phrases": ["noi dung", "snippet", "xem file", "doc file"]},
    {"code": "CODE_COMPARE_ROOTS", "branch": "read", "zones": ["vibe_sys", "vibe_customer"], "phrases": ["so sanh", "lech", "diff", "compare"]},
    {"code": "ENV_STATUS", "branch": "read", "zones": ["vibe_sys", "vibe_customer"], "phrases": ["trang thai moi truong", "dang o main", "dang o sandbox"]},
    {"code": "ENV_SWITCH", "branch": "write", "zones": ["vibe_sys", "vibe_customer"], "phrases": ["chuyen sang sandbox", "chuyen ve main", "switch env", "mo sandbox"]},
    {"code": "ZONE_SWITCH", "branch": "write", "zones": ["vibe_sys", "vibe_customer"], "phrases": ["chuyen phan khu", "vibe_sys", "vibe_customer"]},
    {"code": "CHECKPOINT_MANAGE", "branch": "write", "zones": ["vibe_sys", "vibe_customer"], "phrases": ["checkpoint", "moc luu", "khoi phuc moc", "diem dung"]},
    {"code": "VIBE_EXEC_TC", "branch": "write", "zones": ["vibe_sys"], "phrases": ["viet test case", "viet tc", "test case", "kiem thu"]},
    {"code": "VIBE_EXEC_UPDATE", "branch": "write", "zones": ["vibe_sys"], "phrases": ["cap nhat he thong", "dua vao van hanh", "update system"]},
    {"code": "VIBE_EXEC_CODE", "branch": "write", "zones": ["vibe_sys", "vibe_customer"], "phrases": ["sua code", "them code", "viet code", "vibe code"]},
    {"code": "KNOWLEDGE_QUERY", "branch": "read", "zones": ["vibe_sys", "vibe_customer"], "phrases": ["nghiep vu", "tai lieu", "hoi dap", "kien thuc"]},
    {"code": "VIBE_RULE_LOOKUP", "branch": "read", "zones": ["vibe_sys", "vibe_customer"], "phrases": ["quy tac vibe", "chi dan vibe", "rule vibe"]},
]
def normalize_query(text: str, zone: str = "vibe_sys", context: dict[str, Any] | None = None, alias_path: Path | None = None) -> NormalizedIntent:
    ctx = context or {}
    az = str(ctx.get("zone") or zone or "vibe_sys")
    raw = (text or "").strip()
    base_txt = strip_accents(raw.lower())
    for k, v in TYPOS.items(): base_txt = re.sub(rf"\b{re.escape(k)}\b", v, base_txt)
    norm = " ".join(ALIASES.get(t, t) for t in re.findall(r"[\w./:-]+", base_txt)).strip()
    slots = extract_slots(raw, norm, az)
    learned = _load_learned(alias_path)
    items = _load_seed_items()
    df: dict[str, int] = {}
    for it in items:
        for ph in it["phrases"]:
            for tok in set(strip_accents(str(ph).lower()).split()): df[tok] = df.get(tok, 0) + 1
    n_docs = max(1, len(items) * 2)
    scored: list[ScoredCandidate] = []
    for it in items:
        bs, bph = 0.0, ""
        for ph in it["phrases"]:
            pn = strip_accents(str(ph).lower()).strip()
            if not pn: continue
            kw = 0.72 if pn in norm else 0.0
            na, nb = _ngrams(norm), _ngrams(pn)
            ng = (len(na & nb) / len(na | nb)) if (na and nb) else 0.0
            tf = _tfidf_sim(norm, pn, df, n_docs)
            zb = 0.06 if az in (it.get("zones") or []) else -0.05
            cb = 0.08 if ctx.get("last_intent") == (it.get("code") or it.get("intent_code") or "") and len(norm.split()) <= 3 else 0.0
            sc = min(0.99, kw + 0.22 * ng + 0.25 * tf + zb + cb)
            if sc > bs: bs, bph = sc, str(ph)
        if learned.get(norm) == (it.get("code") or it.get("intent_code") or "") and bs < 0.90: bs, bph = 0.90, f"learned:{norm}"
        scored.append(ScoredCandidate(intent_code=(it.get("code") or it.get("intent_code") or ""), branch=it.get("branch", "read"), score=round(bs, 4), matched_phrase=bph))
    scored.sort(key=lambda x: x.score, reverse=True)
    top = scored[0] if scored else ScoredCandidate("UNKNOWN_CODE_INTENT", "read", 0.1)
    code = top.intent_code if top.score >= 0.55 else "UNKNOWN_CODE_INTENT"
    conf = top.score if code != "UNKNOWN_CODE_INTENT" else round(max(0.15, top.score), 4)
    branch = top.branch if code != "UNKNOWN_CODE_INTENT" else "read"
    if code == "CODE_READ_SNIPPET" and not slots.get("path") and not slots.get("symbol"): conf = min(conf, 0.52)
    if code in ("CODE_FIND_SYMBOL", "CODE_FIND_CALLERS") and not slots.get("symbol"): conf = min(conf, 0.50)
    logger.debug("Norm code=%s conf=%.2f zone=%s", code, conf, az)
    return NormalizedIntent(raw_text=raw, norm_text=norm, intent_code=code, branch=branch, confidence=conf, slots=slots, candidates=scored[:4], sub_queries=split_sub_queries(raw))

from dataclasses import dataclass
@dataclass
class ScoredCandidate:
    intent_code: str
    branch: str = "read"
    score: float = 0.0
    matched_phrase: str = ""
def strip_accents(text: str) -> str:
    return "".join(ch for ch in unicodedata.normalize("NFD", text or "") if unicodedata.category(ch) != "Mn")
def split_sub_queries(text: str) -> list[str]:
    parts = [x.strip() for x in (text or "").split(";") if x.strip()]
    return parts or ([text.strip()] if (text or "").strip() else [])

import re
def extract_slots(raw: str, norm: str, zone: str = "vibe_sys") -> dict[str, str]:
    txt = (raw or "").strip()
    slots: dict[str, str] = {"zone": (zone or "vibe_sys").strip()}
    m_path = re.search(r"([A-Za-z0-9_./\\-]+\.[A-Za-z0-9_]+)", txt)
    if m_path:
        slots["target"] = m_path.group(1)
    if any(k in (norm or "") for k in ("sandbox", " sb ")) or txt.lower().endswith((" sb", " sandbox")):
        slots.setdefault("env", "sandbox")
    elif "main" in (norm or "").split():
        slots.setdefault("env", "main")
    return slots

import json
from pathlib import Path as _Path
def _load_learned(alias_path=None) -> dict[str, str]:
    path = _Path(alias_path) if alias_path else _Path("var/intent_learned_aliases.json")
    if not path.exists():
        return {}
    try:
        data = json.loads(path.read_text(encoding="utf-8"))
        return {str(k): str(v) for k, v in data.items()} if isinstance(data, dict) else {}
    except Exception:
        return {}

def _norm_seed_item(x):
    c = str(x.get("code") or x.get("intent_code") or "UNKNOWN_CODE_INTENT").strip()
    b = str(x.get("branch") or ("write" if "EXEC" in c or "WRITE" in c else "read")).strip()
    ph = x.get("phrases")
    if isinstance(ph, (list, tuple)): ph = " ".join(str(t) for t in ph)
    elif not ph: ph = str(x.get("description") or c).lower().replace("_"," ")
    return dict(code=c, intent_code=c, branch=b, phrases=str(ph))
def _default_seeds():
    raw = [
        dict(intent_code="CODE_LIST_FILES",branch="read",phrases="liet ke file danh sach file"),
        dict(intent_code="CODE_FIND_SYMBOL",branch="read",phrases="tim symbol ham class"),
        dict(intent_code="CODE_READ_SNIPPET",branch="read",phrases="doc file snippet noi dung"),
        dict(intent_code="VIBE_EXEC_CODE",branch="write",phrases="sua code viet code"),
        dict(intent_code="VIBE_EXEC_TC",branch="write",phrases="viet test case"),
        dict(intent_code="KNOWLEDGE_QUERY",branch="read",phrases="tra cuu tai lieu nghiep vu"),
        dict(intent_code="VIBE_RULE_LOOKUP",branch="read",phrases="quy tac vibe rule"),
    ]
    return [_norm_seed_item(x) for x in raw]
def _load_seed_items():
    mod = _get_seed_mod() if "_get_seed_mod" in globals() else None
    if mod is not None:
        for attr in ("SEED_INTENTS","INTENT_SEEDS","DEFAULT_INTENTS","INTENTS"):
            val = getattr(mod, attr, None)
            if isinstance(val, (list, tuple)) and val:
                return [_norm_seed_item(x) for x in val if isinstance(x, dict)]
    return _default_seeds()

def _ngrams(text, n=3):
    t = " ".join((text or "").lower().split())
    if not t: return set()
    if len(t) < n: return {t}
    return {t[i:i+n] for i in range(len(t)-n+1)}
def _tfidf_sim(a, b, df=None, n_docs=1):
    ta = (a or "").lower().split(); tb = (b or "").lower().split()
    if not ta or not tb: return 0.0
    nd = max(1, int(n_docs or 1)); dfm = df if isinstance(df, dict) else {}
    wa = {t: (1.0 + math.log(ta.count(t))) * (1.0 + math.log((nd + 1.0) / (1.0 + float(dfm.get(t, 0))))) for t in set(ta)}
    wb = {t: (1.0 + math.log(tb.count(t))) * (1.0 + math.log((nd + 1.0) / (1.0 + float(dfm.get(t, 0))))) for t in set(tb)}
    dot = sum(wa[t] * wb[t] for t in wa if t in wb)
    na = math.sqrt(sum(v * v for v in wa.values())); nb = math.sqrt(sum(v * v for v in wb.values()))
    return (dot / (na * nb)) if (na and nb) else 0.0
from dataclasses import dataclass,field
@dataclass
class NormalizedIntent:
    raw_text:str=""
    norm_text:str=""
    intent_code:str=""
    branch:str="read"
    confidence:float=0.0
    slots:dict=field(default_factory=dict)
    candidates:list=field(default_factory=list)
    sub_queries:list=field(default_factory=list)

def split_sub_queries(raw):
    t=(raw or "").strip(); return [x.strip() for x in re.split(r"[;\n]+",t) if x.strip()] or ([t] if t else [])
