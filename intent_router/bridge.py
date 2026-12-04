from __future__ import annotations
import logging
from pathlib import Path
from typing import Any
from code_map import call_graph as _cg, context_builder as _cb, ground_truth as _gt
from core_policy.env_manager import get_active_env

logger = logging.getLogger(__name__)

def _pick_fn(mod,names):
 for n in names:
  fn=getattr(mod,n,None)
  if callable(fn): return fn
 return None

def get_env_snapshot():
 info=dict(get_active_env() or {})
 info["active_env"]=str(info.get("active_env") or "sandbox").lower()
 return info

def is_main_write_locked(env_info=None):
 info=env_info or get_env_snapshot()
 return str(info.get("active_env") or "sandbox").lower()=="main"

def resolve_active_root(root_override=None,env_info=None):
 if root_override: return Path(root_override).resolve()
 info=env_info or get_env_snapshot()
 key="main_root" if info.get("active_env")=="main" else "sandbox_root"
 return Path(str(info.get(key) or Path.cwd())).resolve()

def query_knowledge_hook(query,kind="business",zone="vibe_sys",max_chars=800):
 logger.debug("Knowledge hook stub kind=%s zone=%s",kind,zone)
 return {"available":False,"kind":kind,"zone":zone,"query":query,"items":[],"text":"","max_chars":max_chars}

def execute_read_branch(intent_code,slots,root_path=None,zone="vibe_sys",max_chars=1200):
 env_info=get_env_snapshot(); root=resolve_active_root(root_path,env_info)
 if intent_code=="CODE_LIST_FILES":
  fn=_pick_fn(_gt,("list_ground_truth_files","list_files"))
  rows=fn(root,limit=int(slots.get("limit") or 30)) if fn else []
  names=[getattr(r,"rel_path",getattr(r,"path",str(r))) for r in (rows or [])]
  return {"ok":True,"branch":"read","root":str(root),"files":names,"count":len(names)}
 if intent_code=="CODE_FIND_SYMBOL":
  fn=_pick_fn(_gt,("find_ground_truth_symbols","find_symbols"))
  syms=fn(root,symbol_name=str(slots.get("symbol") or "")) if fn else []
  names=[getattr(s,"name",getattr(s,"symbol_name",str(s))) for s in (syms or [])]
  return {"ok":True,"branch":"read","root":str(root),"symbols":names,"count":len(names)}
 return {"ok":False,"branch":"read","error":f"Unsupported:{intent_code}"}

def execute_write_branch(intent_code,slots,zone="vibe_sys",allow_main_override=False):
 env_info=get_env_snapshot()
 if is_main_write_locked(env_info) and not allow_main_override:
  return {"ok":False,"branch":"write","blocked":True,"reason":"MAIN_WRITE_LOCKED"}
 if zone=="vibe_customer" and intent_code in ("VIBE_EXEC_TC","VIBE_EXEC_UPDATE"):
  return {"ok":False,"branch":"write","blocked":True,"reason":"ZONE_SCOPE_MISMATCH"}
 return {"ok":True,"branch":"write","blocked":False,"intent_code":intent_code,"zone":zone,"slots":slots}

def build_context_packet(root_path,token_budget=800):
 fn=_pick_fn(_cb,("build_code_context",))
 res=fn(Path(root_path),"",max_chars=max(200,int(token_budget)*4)) if fn else ""
 return getattr(res,"text",str(res or ""))
