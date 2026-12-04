# ============================================================================
# File Path: core_policy/gateway.py
# Module: Model Call Coordinator And Automatic Fallback Gateway
# Linked Files: core_policy/loader.py,
#               core_policy/hardware.py,
#               core_policy/budget.py
# Purpose: Execute model calls by configured tier/profile order,
#          checking RAM/budget/RPM and failing over on HTTP 429,
#          timeout, daily quota exhaustion, or connection errors.
# ============================================================================

from __future__ import annotations

import logging
import time
from dataclasses import dataclass, field
from typing import Any

import requests

from .budget import BudgetController, StepStats, estimate_tokens
from .hardware import HardwareProfile, detect_hardware
from .loader import ProviderConfig, RoutingPolicy, load_routing_policy

logger = logging.getLogger(__name__)

PAID_TIERS = frozenset({"paid_low_cost", "paid_reasoning"})


@dataclass
class ModelCallResult:
    """Result returned after a successful gateway call."""

    noi_dung: str
    provider_name: str
    tier: str
    model: str
    step_stats: StepStats
    fallback_log: list[str] = field(default_factory=list)


class BudgetOrFallbackError(RuntimeError):
    """Raised when no provider is available or budget is exceeded."""


class GatewayCoordinator:
    """Track RPM, daily token usage, and cooldowns while applying fallback policy."""

    def __init__(self, policy: RoutingPolicy | None = None) -> None:
        self.policy = policy or load_routing_policy()
        self._thoi_gian_goi: dict[str, list[float]] = {}
        self._token_trong_ngay: dict[str, int] = {}
        self._ngay_theo_doi: str = time.strftime("%Y-%m-%d")
        self._tam_ngung_den: dict[str, float] = {}

    def _lam_moi_theo_ngay(self) -> None:
        """Reset daily token counters when a new day starts."""
        hom_nay = time.strftime("%Y-%m-%d")
        if hom_nay != self._ngay_theo_doi:
            self._ngay_theo_doi = hom_nay
            self._token_trong_ngay.clear()

    def _dang_tam_ngung(self, ten_provider: str) -> bool:
        """Check if a provider is in cooldown from errors or HTTP 429."""
        moc = self._tam_ngung_den.get(ten_provider, 0.0)
        if moc <= 0.0:
            return False
        if time.monotonic() >= moc:
            self._tam_ngung_den.pop(ten_provider, None)
            return False
        return True

    def _dat_tam_ngung(self, ten_provider: str, giay: float = 45.0) -> None:
        """Set cooldown period for a provider after 429 or repeated errors."""
        self._tam_ngung_den[ten_provider] = time.monotonic() + giay

    def _cho_rpm_neu_can(self, cfg: ProviderConfig) -> None:
        """Enforce rolling 60-second call count against rpm_limit."""
        moc_hien_tai = time.monotonic()
        ds = [t for t in self._thoi_gian_goi.get(cfg.name, []) if moc_hien_tai - t < 60.0]
        if len(ds) >= cfg.rpm_limit:
            thoi_gian_cho = max(0.05, 60.0 - (moc_hien_tai - ds[0]))
            time.sleep(min(thoi_gian_cho, 5.0))
            moc_hien_tai = time.monotonic()
            ds = [t for t in ds if moc_hien_tai - t < 60.0]
        ds.append(moc_hien_tai)
        self._thoi_gian_goi[cfg.name] = ds

    def _build_candidate_chain(self, profile_may: HardwareProfile) -> list[tuple[str, ProviderConfig]]:
        """Build valid (tier, provider) pairs for the profile and hardware state."""
        self.policy = load_routing_policy()
        prof = self.policy.get_active_profile()
        ung_vien: list[tuple[str, ProviderConfig]] = []

        for tier in prof.tier_order:
            if tier in PAID_TIERS and not prof.allow_paid_fallback:
                continue
            for prov in self.policy.providers.get(tier, []):
                if self._dang_tam_ngung(prov.name):
                    continue
                if prov.kind == "openai_compatible" and prov.api_key_env and not prov.get_api_key():
                    continue
                nguong_ram = max(prov.min_free_ram_mb, self.policy.hardware.min_free_ram_mb)
                if prov.kind == "ollama" and not profile_may.has_enough_ram(nguong_ram):
                    continue
                ung_vien.append((tier, prov))
        return ung_vien

    def _call_ollama(
        self,
        cfg: ProviderConfig,
        prompt: str,
        system_prompt: str,
        profile_may: HardwareProfile,
        max_tokens: int,
    ) -> str:
        from .gateway_providers import call_ollama

        return call_ollama(cfg, prompt, system_prompt, profile_may, max_tokens)

    def _call_openai_compatible(
        self,
        cfg: ProviderConfig,
        prompt: str,
        system_prompt: str,
        max_tokens: int,
    ) -> str:
        from .gateway_providers import call_openai_compatible

        return call_openai_compatible(cfg, prompt, system_prompt, max_tokens)

    def goi(
        self,
        buoc: str,
        prompt: str,
        system_prompt: str = "",
        budget: BudgetController | None = None,
    ) -> ModelCallResult:
        """Call models by priority; fail over immediately on 429, timeout, error, or quota."""
        self._lam_moi_theo_ngay()
        budget = budget or BudgetController(self.policy.get_effective_budget())
        ok_goi, ly_do_chan = budget.can_call_llm()
        if not ok_goi:
            raise BudgetOrFallbackError(ly_do_chan or "Het ngan sach luot goi LLM.")

        input_tokens = estimate_tokens(system_prompt) + estimate_tokens(prompt)
        ok_in, canh_bao_in = budget.check_step_input(input_tokens)
        if not ok_in:
            raise BudgetOrFallbackError("; ".join(canh_bao_in))

        profile_may = detect_hardware(self.policy.hardware)
        ung_vien = self._build_candidate_chain(profile_may)
        if not ung_vien:
            raise BudgetOrFallbackError("Khong co provider nao kha dung theo profile va tai nguyen hien tai.")

        nhat_ky: list[str] = []
        max_out = budget.config.max_output_tokens_per_step

        for tier, prov in ung_vien:
            da_dung_ngay = self._token_trong_ngay.get(prov.name, 0)
            if da_dung_ngay + input_tokens > prov.daily_token_budget:
                nhat_ky.append(f"{prov.name}: vuot han muc token ngay ({da_dung_ngay}/{prov.daily_token_budget})")
                continue

            self._cho_rpm_neu_can(prov)
            try:
                if prov.kind == "ollama":
                    noi_dung = self._call_ollama(prov, prompt, system_prompt, profile_may, max_out)
                else:
                    noi_dung = self._call_openai_compatible(prov, prompt, system_prompt, max_out)

                out_tokens = estimate_tokens(noi_dung)
                self._token_trong_ngay[prov.name] = da_dung_ngay + input_tokens + out_tokens
                thong_ke = budget.record_step(
                    buoc=buoc,
                    provider=prov.name,
                    input_tokens=input_tokens,
                    output_tokens=out_tokens,
                    canh_bao_dau_vao=canh_bao_in,
                )
                return ModelCallResult(
                    noi_dung=noi_dung,
                    provider_name=prov.name,
                    tier=tier,
                    model=prov.model,
                    step_stats=thong_ke,
                    fallback_log=nhat_ky,
                )
            except requests.HTTPError as exc:
                status = exc.response.status_code if exc.response is not None else 0
                if status == 429:
                    self._dat_tam_ngung(prov.name, giay=60.0)
                nhat_ky.append(f"{prov.name}: HTTP {status or exc}")
                logger.warning("Fallback tu %s (%s): HTTP %s", prov.name, tier, status or exc)
            except requests.RequestException as exc:
                self._dat_tam_ngung(prov.name, giay=30.0)
                nhat_ky.append(f"{prov.name}: loi ket noi/timeout ({exc})")
                logger.warning("Fallback tu %s (%s): %s", prov.name, tier, exc)

        raise BudgetOrFallbackError("Tat ca provider kha dung deu that bai: " + " | ".join(nhat_ky))
