from __future__ import annotations
import json, logging, re
from dataclasses import dataclass, field
from pathlib import Path
from .normalizer import ScoredCandidate, strip_accents

logger = logging.getLogger(__name__)
LABELS = {"CODE_LIST_FILES": "Liet ke file", "CODE_FIND_SYMBOL": "Tim symbol", "CODE_FIND_CALLERS": "Tim caller", "CODE_READ_SNIPPET": "Doc snippet", "CODE_COMPARE_ROOTS": "So sanh MAIN/SANDBOX", "ENV_SWITCH": "Chuyen moi truong", "ZONE_SWITCH": "Chuyen phan khu", "CHECKPOINT_MANAGE": "Quan ly checkpoint", "KNOWLEDGE_QUERY": "Tra cuu nghiep vu/tai lieu", "VIBE_RULE_LOOKUP": "Tra cuu quy tac vibe"}

@dataclass
class ElicitationPrompt:
    needs_elicitation: bool
    mode: str = "none"
    options: list[str] = field(default_factory=list)
    message: str = ""
    resolved_intent: str | None = None
    learned_alias: str | None = None
    proposed_spec: dict[str, str] | None = None

def save_learned_alias(raw_text, intent_code, store_path=None):
    key = strip_accents((raw_text or "").lower()).strip()
    if not key or not intent_code: return ""
    path = store_path or Path("var/intent_learned_aliases.json")
    path.parent.mkdir(parents=True, exist_ok=True)
    data = {}
    if path.exists():
        try: data = json.loads(path.read_text(encoding="utf-8"))
        except Exception: data = {}
    data[key] = intent_code
    path.write_text(json.dumps(data, ensure_ascii=False, indent=2), encoding="utf-8")
    return key

def parse_2a_spec(text):
    body = re.sub(r"^2A\s*:\s*", "", (text or "").strip(), flags=re.IGNORECASE)
    slug = re.sub(r"[^A-Z0-9_]+", "_", strip_accents(body.upper())).strip("_")[:28] or "CUSTOM_VIBE_INTENT"
    code = slug if slug.startswith(("CODE_", "ENV_", "ZONE_", "VIBE_", "KNOWLEDGE_")) else f"VIBE_{slug}"
    return {"intent_code": code, "description": body, "suggested_file": "intent_router/normalizer.py"}

def handle_follow_up_reply(reply_text, top_candidates, pending_raw_text, alias_path=None):
    s = (reply_text or "").strip()
    if re.match(r"^2A\s*:\s*", s, flags=re.IGNORECASE):
        spec = parse_2a_spec(s)
        learned = save_learned_alias(pending_raw_text or spec["description"], spec["intent_code"], alias_path)
        return ElicitationPrompt(False, "2A", message="Da luu " + spec["intent_code"], resolved_intent=spec["intent_code"], learned_alias=learned, proposed_spec=spec)
    if s in {"1", "2", "3"} and (int(s) - 1) < len(top_candidates):
        chosen = top_candidates[int(s) - 1].intent_code
        learned = save_learned_alias(pending_raw_text, chosen, alias_path)
        return ElicitationPrompt(False, "1A", message="Da chon " + chosen, resolved_intent=chosen, learned_alias=learned)
    if s == "4":
        spec = parse_2a_spec("2A: " + pending_raw_text)
        return ElicitationPrompt(True, "2A_PROPOSE", message="De xuat " + spec["intent_code"] + " - nhap 2A: <mo ta>", proposed_spec=spec)
    return None

def build_elicitation(intent_code, confidence, raw_text, candidates, require_2c=False):
    if require_2c:
        return ElicitationPrompt(True, "2C", message="Xac nhan (2C): " + raw_text)
    if intent_code != "UNKNOWN_CODE_INTENT" and confidence >= 0.65:
        return ElicitationPrompt(False, "none")
    top3 = [c for c in candidates if c.intent_code != "UNKNOWN_CODE_INTENT"][:3]
    for fc in ("CODE_LIST_FILES", "CODE_FIND_SYMBOL", "CODE_READ_SNIPPET"):
        if len(top3) >= 3: break
        if all(x.intent_code != fc for x in top3): top3.append(ScoredCandidate(fc, "read", 0.2))
    opts = [f"{i+1}. {LABELS.get(c.intent_code, c.intent_code)} ({c.intent_code})" for i, c in enumerate(top3[:3])] + ["4. Khong phai cac y tren (go 2A: <y dinh moi>)"]
    return ElicitationPrompt(True, "1A", options=opts, message="Chua du tin cay cho " + raw_text + ". Chon 1-4 hoac 2A: ...")
