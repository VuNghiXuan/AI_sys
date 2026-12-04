# ============================================================================
# File Path: core_policy/budget.py
# Module: Token And Call Budget Controller Per Step, Turn, And Task
# Linked Files: core_policy/loader.py,
#               core_policy/gateway.py
# Purpose: Estimate and track input_tokens, output_tokens, total_tokens,
#          LLM call counts, near-limit warnings, and budget enforcement.
# ============================================================================

from __future__ import annotations

import logging
from dataclasses import dataclass, field
from typing import Any

from .loader import BudgetConfig

logger = logging.getLogger(__name__)


def estimate_tokens(van_ban: str | None) -> int:
    """Conservative token estimate for Vietnamese text, JSON, and source code."""
    if not van_ban:
        return 0
    return max(1, int(len(van_ban) / 3.3))


@dataclass
class StepStats:
    """Token budget check result for a single model call step."""

    buoc: str
    provider: str
    input_tokens: int
    output_tokens: int
    total_tokens: int
    canh_bao: list[str] = field(default_factory=list)
    vuot_nguong: bool = False


@dataclass
class BudgetController:
    """Track token and call budgets across a turn or task."""

    cau_hinh: BudgetConfig
    total_input_tokens: int = 0
    total_output_tokens: int = 0
    total_tokens: int = 0
    llm_calls: int = 0
    turns_executed: int = 0
    step_history: list[StepStats] = field(default_factory=list)

    def start_new_turn(self) -> tuple[bool, str | None]:
        """Increment turn counter and check task call limit."""
        self.turns_executed += 1
        if self.turns_executed > self.cau_hinh.max_turns_per_task:
            msg = (
                f"Vuot gioi han so luot cua nhiem vu: "
                f"{self.turns_executed}/{self.cau_hinh.max_turns_per_task}"
            )
            logger.warning(msg)
            return False, msg
        return True, None

    def can_call_llm(self) -> tuple[bool, str | None]:
        """Check remaining LLM call count and turn total token budget."""
        if self.llm_calls >= self.cau_hinh.max_llm_calls_per_turn:
            return False, (
                f"Da cham gioi han so lan goi LLM trong luot: "
                f"{self.llm_calls}/{self.cau_hinh.max_llm_calls_per_turn}"
            )
        if self.total_tokens >= self.cau_hinh.max_total_tokens_per_turn:
            return False, (
                f"Da cham gioi han tong token cua luot: "
                f"{self.total_tokens}/{self.cau_hinh.max_total_tokens_per_turn}"
            )
        return True, None

    def check_step_input(self, input_tokens: int) -> tuple[bool, list[str]]:
        """Check step input_tokens before calling a model."""
        canh_bao: list[str] = []
        nguong_canh_bao = int(self.cau_hinh.max_input_tokens_per_step * self.cau_hinh.warn_ratio)
        if input_tokens > self.cau_hinh.max_input_tokens_per_step:
            canh_bao.append(
                f"input_tokens buoc ({input_tokens}) > gioi han ({self.cau_hinh.max_input_tokens_per_step})"
            )
            return False, canh_bao
        if input_tokens >= nguong_canh_bao:
            canh_bao.append(
                f"input_tokens buoc ({input_tokens}) sap cham nguong ({self.cau_hinh.max_input_tokens_per_step})"
            )
        return True, canh_bao

    def record_step(
        self,
        buoc: str,
        provider: str,
        input_tokens: int,
        output_tokens: int,
        canh_bao_dau_vao: list[str] | None = None,
    ) -> StepStats:
        """Accumulate tokens and call counts after a step completes."""
        self.llm_calls += 1
        tong_buoc = input_tokens + output_tokens
        self.total_input_tokens += input_tokens
        self.total_output_tokens += output_tokens
        self.total_tokens += tong_buoc

        canh_bao = list(canh_bao_dau_vao or [])
        vuot = False

        if output_tokens > self.cau_hinh.max_output_tokens_per_step:
            canh_bao.append(
                f"output_tokens ({output_tokens}) > max_output ({self.cau_hinh.max_output_tokens_per_step})"
            )
            vuot = True

        nguong_buoc = int(self.cau_hinh.max_total_tokens_per_step * self.cau_hinh.warn_ratio)
        if tong_buoc > self.cau_hinh.max_total_tokens_per_step:
            canh_bao.append(
                f"total_tokens buoc ({tong_buoc}) > max_step ({self.cau_hinh.max_total_tokens_per_step})"
            )
            vuot = True
        elif tong_buoc >= nguong_buoc:
            canh_bao.append(f"total_tokens buoc ({tong_buoc}) >= nguong canh bao ({nguong_buoc})")

        nguong_luot = int(self.cau_hinh.max_total_tokens_per_turn * self.cau_hinh.warn_ratio)
        if self.total_tokens > self.cau_hinh.max_total_tokens_per_turn:
            canh_bao.append(
                f"total_tokens luot ({self.total_tokens}) > max_turn ({self.cau_hinh.max_total_tokens_per_turn})"
            )
            vuot = True
        elif self.total_tokens >= nguong_luot:
            canh_bao.append(f"total_tokens luot ({self.total_tokens}) >= nguong canh bao ({nguong_luot})")

        ban_ghi = StepStats(
            buoc=buoc,
            provider=provider,
            input_tokens=input_tokens,
            output_tokens=output_tokens,
            total_tokens=tong_buoc,
            canh_bao=canh_bao,
            vuot_nguong=vuot,
        )
        self.step_history.append(ban_ghi)

        if canh_bao:
            logger.warning("Canh bao ngan sach [%s/%s]: %s", buoc, provider, " | ".join(canh_bao))
        else:
            logger.info(
                "Token [%s/%s]: in=%d, out=%d, step_total=%d, turn_total=%d, calls=%d",
                buoc,
                provider,
                input_tokens,
                output_tokens,
                tong_buoc,
                self.total_tokens,
                self.llm_calls,
            )
        return ban_ghi

    def tom_tat(self) -> dict[str, Any]:
        """Return budget summary for the current turn or task."""
        return {
            "turns_executed": self.turns_executed,
            "max_turns_per_task": self.cau_hinh.max_turns_per_task,
            "llm_calls": self.llm_calls,
            "max_llm_calls_per_turn": self.cau_hinh.max_llm_calls_per_turn,
            "total_input_tokens": self.total_input_tokens,
            "total_output_tokens": self.total_output_tokens,
            "total_tokens": self.total_tokens,
            "max_total_tokens_per_turn": self.cau_hinh.max_total_tokens_per_turn,
            "warning_steps": sum(1 for b in self.step_history if b.canh_bao),
        }