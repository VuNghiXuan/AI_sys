# ============================================================================
# File Path: chat_ui/services/services_index.py
# Module: Tang Dieu Phoi Nghiep Vu Cho Giao Dien Chat Va API Django
# Linked Files: chat_ui/services/prompt_metadata_helper.py,
#               core_policy/env_manager.py,
#               core_policy/loader.py,
#               core_policy/budget.py,
#               core_policy/gateway.py,
#               app_builder/executor.py,
#               app_builder/verifier.py
# Purpose: Xu ly prompt tu giao dien: bam theo moi truong main/sandbox, chan
#          ghi thang AI_sys va dieu phoi qua app_builder/gateway.
# ============================================================================

from __future__ import annotations

import logging
from pathlib import Path
from typing import Any

from django.conf import settings

from app_builder.executor import thuc_thi_yeu_cau
from app_builder.verifier import kiem_chung_tep_da_ghi
from chat_ui.services.prompt_metadata_helper import (
    MAU_YEU_CAU_GHI_CODE,
    chuan_hoa_yeu_cau_theo_intent,
    lay_phan_cung_dict,
    xu_ly_nhanh_metadata,
)
from core_policy.budget import BoKiemSoatNganSach
from core_policy.env_manager import get_active_env
from core_policy.gateway import BoDieuPhoiGateway, LoiHetNganSachHoacFallback
from core_policy.loader import tai_cau_hinh_chien_thuat

logger = logging.getLogger(__name__)


def _lay_ngu_canh_moi_truong() -> dict[str, Any]:
    """Lấy thông tin môi trường hiện hành (main / sandbox) an toàn nếu chưa cấu hình."""
    try:
        return get_active_env()
    except Exception:
        logger.debug("Dùng ngữ cảnh mặc định do chưa đọc được env_manager", exc_info=True)
        return {"active_env": "main", "active_root": str(getattr(settings, "BASE_DIR", Path.cwd()))}


def _lay_goc_du_an(goc_tuy_chon: str | Path | None = None, env_info: dict[str, Any] | None = None) -> Path:
    """Lấy thư mục gốc dự án theo tham số truyền vào, môi trường đang bật hoặc BASE_DIR."""
    if goc_tuy_chon:
        return Path(goc_tuy_chon).resolve()
    env_root = (env_info or {}).get("active_root")
    if env_root and Path(str(env_root)).exists():
        return Path(str(env_root)).resolve()
    return Path(getattr(settings, "BASE_DIR", Path.cwd())).resolve()


def xu_ly_prompt_chat(
    prompt: str,
    ghi_tep: bool = False,
    goc_du_an: str | Path | None = None,
    gateway: BoDieuPhoiGateway | None = None,
) -> dict[str, Any]:
    """Điều phối một lượt prompt từ UI/API và trả về kết quả kèm thống kê."""
    prompt_sach = (prompt or "").strip()
    policy = tai_cau_hinh_chien_thuat(bat_buoc_tai_lai=True)
    env_info = _lay_ngu_canh_moi_truong()
    active_env = str(env_info.get("active_env") or "main")
    goc = _lay_goc_du_an(goc_du_an, env_info)
    phan_cung = lay_phan_cung_dict(policy)

    if not prompt_sach:
        return {
            "che_do": "bo_trong",
            "provider": "-",
            "tier": "-",
            "noi_dung": "Vui lòng nhập yêu cầu.",
            "token": {"input": 0, "output": 0, "tong": 0},
            "canh_bao": [],
            "kiem_chung": None,
            "phan_cung": phan_cung,
            "env": env_info,
        }

    nhanh = xu_ly_nhanh_metadata(goc, prompt_sach, policy)
    if nhanh is not None:
        nhanh["profile"] = policy.active_profile
        nhanh["kiem_chung"] = None
        nhanh["phan_cung"] = phan_cung
        nhanh["env"] = env_info
        return nhanh

    muon_ghi = ghi_tep or bool(MAU_YEU_CAU_GHI_CODE.search(prompt_sach))
    if active_env == "main" and muon_ghi:
        return {
            "che_do": "main_write_guarded",
            "provider": "local_guard",
            "tier": "guardrail",
            "profile": policy.active_profile,
            "noi_dung": (
                "Đang ở bản chính MAIN (AI_sys) — không thực thi tạo/sửa/ghi tệp trực tiếp tại đây.\n"
                "Hãy chuyển sang SANDBOX (AI_sys_sandbox) trước rồi mới thực hiện."
            ),
            "token": {"input": 0, "output": 0, "tong": 0},
            "canh_bao": ["Chặn ghi/sửa trực tiếp trên MAIN (AI_sys)"],
            "kiem_chung": None,
            "phan_cung": phan_cung,
            "env": env_info,
        }

    budget = BoKiemSoatNganSach(policy.lay_ngan_sach_hieu_luc())
    yeu_cau_dieu_phoi = chuan_hoa_yeu_cau_theo_intent(goc, prompt_sach, ghi_tep, policy)
    try:
        kq = thuc_thi_yeu_cau(
            goc_du_an=goc,
            yeu_cau=yeu_cau_dieu_phoi,
            ghi_ra_dia=ghi_tep,
            policy=policy,
            gateway=gateway,
            ngan_sach=budget,
        )
    except LoiHetNganSachHoacFallback as exc:
        logger.warning("Không thể thực thi qua gateway: %s", exc)
        return {
            "che_do": "chan_ngan_sach_hoac_loi_nguon",
            "provider": "-",
            "tier": "-",
            "profile": policy.active_profile,
            "noi_dung": f"Không thể hoàn tất yêu cầu: {exc}",
            "token": budget.tom_tat(),
            "canh_bao": [str(exc)],
            "kiem_chung": None,
            "phan_cung": phan_cung,
            "env": env_info,
        }

    bao_cao_kc = None
    if kq.tep_da_ghi or kq.tep_bi_bo_qua_do_gioi_han:
        kc = kiem_chung_tep_da_ghi(
            goc_du_an=goc,
            danh_sach_tep=kq.tep_da_ghi,
            tep_bi_bo_qua=kq.tep_bi_bo_qua_do_gioi_han,
        )
        bao_cao_kc = {
            "dat_kiem_chung": kc.dat_kiem_chung,
            "so_tep_da_kiem_tra": kc.so_tep_da_kiem_tra,
            "thong_ke_tep": kc.thong_ke_tep,
            "cac_loi": [loi.__dict__ for loi in kc.cac_loi],
        }

    canh_bao_ds: list[str] = list(kq.nhat_ky_gateway)
    for b in budget.lich_su_buoc:
        canh_bao_ds.extend(b.canh_bao)

    return {
        "che_do": "app_builder_gateway",
        "provider": kq.provider_da_dung,
        "tier": kq.tier_da_dung,
        "profile": kq.ke_hoach.profile,
        "noi_dung": kq.phan_hoi_llm,
        "tep_dich": kq.ngu_canh.tep_dich,
        "tep_lien_quan": kq.ngu_canh.tep_lien_quan,
        "tep_da_ghi": kq.tep_da_ghi,
        "token": kq.tong_hop_ngan_sach,
        "canh_bao": list(dict.fromkeys(canh_bao_ds)),
        "kiem_chung": bao_cao_kc,
        "phan_cung": phan_cung,
        "env": env_info,
    }