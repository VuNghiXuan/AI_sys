# File Path: intent_router/tests.py
# Module: Bo unit test doc lap cho app intent_router

from __future__ import annotations

import unittest
from pathlib import Path
import json
import os
import tempfile
from unittest.mock import patch

import django
from django.test import RequestFactory

os.environ.setdefault("DJANGO_SETTINGS_MODULE", "config.settings")
if not django.apps.apps.ready:
    django.setup()

from chat_ui.views import views_index, views_vibe
from core_policy.env_manager import set_active_env
from intent_router.code_map_bridge import CodeMapBridge
from intent_router.normalizer_alias import build_default_classifier


from intent_router import (
    IntentPipelineRouter,
    RouterContext,
    apply_2a_edit_if_any,
    match_candidate_choice,
    route_prompt_for_view,
)


class IntentRouterTests(unittest.TestCase):
    def setUp(self) -> None:
        self.repo_root = Path(__file__).resolve().parent.parent
        self.router = IntentPipelineRouter(main_root=self.repo_root)

    def test_natural_and_unaccented_prompts(self) -> None:
        out = self.router.route("he thong co file gi", RouterContext(active_env="main"))
        self.assertEqual(out["steps"][0]["intent"], "CODE_LIST_FILES")
        self.assertGreaterEqual(out["steps"][0]["confidence"], 0.8)

    def test_switch_env_order_and_effective_env(self) -> None:
        out = self.router.route(
            "chuyen sang sandbox roi dem so dong",
            RouterContext(active_env="main"),
        )
        intents = [(s["step"], s["intent"], s["target_env"]) for s in out["steps"]]
        self.assertEqual(intents, [(1, "SWITCH_ENV", "sandbox"), (2, "CODE_LINE_COUNT", "sandbox")])

    def test_write_code_blocked_on_main(self) -> None:
        out = self.router.route("sua code toi uu ham", RouterContext(active_env="main"))
        self.assertEqual(out["steps"][0]["intent"], "WRITE_CODE")
        self.assertTrue(out["steps"][0]["blocked_on_main"])

    def test_elicitation_top3_option4_and_alias_learning(self) -> None:
        out = self.router.route("cai nay la gi nhi", RouterContext(active_env="main"))
        step = out["steps"][0]
        self.assertTrue(out["has_elicitation"])
        self.assertIn("4.", step["elicitation_message"])
        self.assertEqual(match_candidate_choice("4", step["candidates"])["mode"], "new_or_other")

        apply_2a_edit_if_any(self.router.classifier, "cai nay la gi nhi", "ENV_STATUS")
        again = self.router.route("cai nay la gi nhi", RouterContext(active_env="main"))
        self.assertEqual(again["steps"][0]["intent"], "ENV_STATUS")
        self.assertGreaterEqual(again["steps"][0]["confidence"], 0.85)



    def test_route_prompt_for_view_branches(self) -> None:
        switched = []
        out_switch = route_prompt_for_view(
            "chuyen sang sandbox roi dem so dong",
            active_env="main",
            router=self.router,
            switch_env_fn=switched.append,
        )
        self.assertEqual(switched, ["sandbox"])
        self.assertEqual(out_switch["effective_env"], "sandbox")
        self.assertFalse(out_switch["blocked_on_main"])

        out_blocked = route_prompt_for_view(
            "sua code toi uu ham",
            active_env="main",
            ghi_tep=True,
            router=self.router,
        )
        self.assertTrue(out_blocked["blocked_on_main"])

        out_elicit = route_prompt_for_view(
            "cai nay la gi nhi",
            active_env="main",
            router=self.router,
        )
        self.assertTrue(out_elicit["has_elicitation"])

        out_gt = route_prompt_for_view(
            "he thong co file gi",
            active_env="main",
            router=self.router,
        )
        self.assertGreaterEqual(len(out_gt["ground_truth_steps"]), 1)


if __name__ == "__main__":
    unittest.main()

class ChatEndpointRoutingTests(unittest.TestCase):
    """Kiem thu POST /api/chat/ dong nhat tren views_index va views_vibe voi reset ve main."""

    def setUp(self) -> None:
        set_active_env("main")
        self.rf = RequestFactory()
        self.tmp_dir = Path(tempfile.mkdtemp())
        (self.tmp_dir / "sample.py").write_text("x = 1\n", encoding="utf-8")

        def _fake_init(router_self, main_root=None, classifier=None, bridge=None):
            router_self.main_root = self.tmp_dir
            router_self.classifier = classifier or build_default_classifier()
            router_self.bridge = bridge or CodeMapBridge(self.tmp_dir)

        self._patcher = patch("intent_router.pipeline_order.IntentPipelineRouter.__init__", _fake_init)
        self._patcher.start()

    def tearDown(self) -> None:
        self._patcher.stop()
        set_active_env("main")

    def test_views_index_and_views_vibe_post_chat_routing(self) -> None:
        """Kiem tra tra_cuu, chuyen_env va sua_code_main khi reset moi truong main moi ca."""
        cases = [
            ("tra_cuu", "he thong co file gi", False, "code_map_ground_truth", "main"),
            ("chuyen_env", "chuyen sang sandbox", False, "sandbox_checkpoint_pending", "sandbox"),
            ("sua_code_main", "sua code toi uu ham", True, "main_write_guarded", "main"),
        ]
        endpoints = [
            ("views_index", views_index.api_chat),
            ("views_vibe", views_vibe.api_chat),
        ]
        for _, handler in endpoints:
            for _, prompt, ghi_tep, expected_mode, expected_env in cases:
                set_active_env("main")
                req = self.rf.post(
                    "/api/chat/",
                    data=json.dumps({"prompt": prompt, "ghi_tep": ghi_tep}),
                    content_type="application/json",
                )
                resp = handler(req)
                self.assertEqual(resp.status_code, 200)
                payload = json.loads(resp.content.decode("utf-8", errors="ignore"))
                self.assertEqual(payload.get("che_do"), expected_mode)
                self.assertEqual((payload.get("env") or {}).get("active_env"), expected_env)
