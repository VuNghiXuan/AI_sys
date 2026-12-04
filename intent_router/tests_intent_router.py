from __future__ import annotations
import tempfile
from pathlib import Path
from unittest.mock import patch
from django.test import SimpleTestCase
from intent_router.bridge import execute_write_branch, query_knowledge_hook
from intent_router.elicitation import build_elicitation, handle_follow_up_reply, parse_2a_spec
from intent_router.normalizer import ScoredCandidate, normalize_query, split_sub_queries
from intent_router.pipeline import route_intent_query

class IntentRouterStep3BTests(SimpleTestCase):
 def setUp(self):
  self.tmp=tempfile.TemporaryDirectory(); self.ap=Path(self.tmp.name)/"aliases.json"
 def tearDown(self):
  self.tmp.cleanup()
 def test_normalize_typos_and_zones(self):
  r=normalize_query("lietke file trong sb",zone="vibe_sys",alias_path=self.ap)
  self.assertEqual(r.intent_code,"CODE_LIST_FILES"); self.assertEqual(r.branch,"read")

 def test_elicitation_and_alias_learning(self):
  c=[ScoredCandidate("CODE_LIST_FILES","read",0.4),ScoredCandidate("CODE_FIND_SYMBOL","read",0.35),ScoredCandidate("CODE_READ_SNIPPET","read",0.3)]
  p1=build_elicitation("UNKNOWN_CODE_INTENT",0.3,"mo ho",c)
  self.assertEqual(p1.mode,"1A"); self.assertEqual(len(p1.options),4)
  p2=build_elicitation("ENV_SWITCH",0.9,"chuyen sandbox",c,require_2c=True)
  self.assertEqual(p2.mode,"2C")
  f1=handle_follow_up_reply("1",c,"cum tu rieng",alias_path=self.ap)
  self.assertEqual(f1.resolved_intent,"CODE_LIST_FILES")
  f2=handle_follow_up_reply("2A: quy tac moi",c,"lenh 2a",alias_path=self.ap)
  self.assertEqual(f2.resolved_intent,parse_2a_spec("2A: quy tac moi")["intent_code"])
 def test_dag_locks_hook_and_budget(self):
  self.assertEqual(len(split_sub_queries("liet ke file; sua code")),2)
  env_m={"active_env":"main","main_root":str(Path.cwd()),"sandbox_root":str(Path.cwd())}
  with patch("intent_router.bridge.get_env_snapshot",return_value=env_m):
   self.assertTrue(execute_write_branch("VIBE_EXEC_CODE",{},zone="vibe_sys")["blocked"])
  env_s={"active_env":"sandbox","main_root":str(Path.cwd()),"sandbox_root":str(Path.cwd())}
  with patch("intent_router.bridge.get_env_snapshot",return_value=env_s):
   self.assertTrue(execute_write_branch("VIBE_EXEC_TC",{},zone="vibe_customer")["blocked"])
   self.assertFalse(query_knowledge_hook("quy tac",kind="vibe_rule",zone="vibe_sys")["available"])
   res=route_intent_query("liet ke file",zone="vibe_sys",root_path=Path.cwd(),token_budget=250,alias_path=self.ap)
   self.assertLessEqual(len(res.context_summary),1000)
 def test_load_seed_items_from_core_policy(self):
     from intent_router.normalizer import _load_seed_items
     self.assertTrue(len(_load_seed_items())>=1)
 def test_route_intent_query_flow_1_to_4(self):
     from intent_router.pipeline import route_intent_query
     r=route_intent_query("kiem tra cau hinh",zone="vibe_sys",root_path=Path.cwd(),token_budget=250,alias_path=self.ap)
     self.assertIsNotNone(r)
