# ============================================================================
# File Path: chat_ui/services/prompt_metadata_helper.py
# Module: Ho Tro Tra Cuu Metadata Tep, Phan Cung Va Chuan Hoa Intent
# Linked Files: chat_ui/services/services_index.py,
#               code_map/scanner.py,
#               core_policy/hardware.py,
#               core_policy/budget.py
# Purpose: Tach cac ham quet metadata/phan cung va chuan hoa intent khoi
#          services_index.py de giu kich thuoc moi file duoi 300 dong.
# ============================================================================

from __future__ import annotations

import logging
import re
from pathlib import Path
from typing import Any

from code_map.scanner import quet_danh_sach_tep, tim_tep_vuot_nguong_dong
from core_policy.budget import uoc_luong_token
from core_policy.hardware import nhan_dien_phan_cung

logger = logging.getLogger(__name__)

MAU_NGUONG_DONG = re.compile(r"(?:>|>=|trên|quá|vượt|hơn)\s*(\d+)\s*dòng", re.I)
MAU_DUOI_TEP = re.compile(
    r"(?:\.|^|\s)(html|htm|css|js|jsx|ts|tsx|py|json|sql|md|txt|csv)(?=$|\s|,|;)",
    re.I,
)
MAU_LIET_KE_TEP = re.compile(
    r"(liệt\s*kê|danh\s*sách|có\s+(?:những\s+)?(?:file|tệp)|(?:những\s+|các\s+)?(?:file|tệp)\s+(?:nào|có\s+(?:trong|liên\s+quan)))",
    re.I,
)
MAU_THONG_SO_MAY = re.compile(
    r"(cấu\s*hình\s*máy|phần\s*cứng|\bcpu\b|\bram\b|\bvram\b|\bgpu\b)",
    re.I,
)
MAU_YEU_CAU_GHI_CODE = re.compile(
    r"(tạo\s+(?:file|tệp|module|code|mã)|viết\s+(?:file|tệp|module|code|mã)|sửa\s+(?:file|tệp|code)|chỉnh\s*sửa|cập\s*nhật\s+(?:file|tệp|code)|thêm\s+(?:file|tệp|hàm|class)|xóa\s+(?:file|tệp)|refactor|\bgenerate\b|\bcreate\b)",
    re.I,
)
MAU_CO_YEU_CAU_PHAN_TICH = re.compile(
    r"(phân\s*tích|mô\s*tả\s*chức\s*năng|giải\s*thích|đánh\s*giá)",
    re.I,
)


def _goi_nhanh_payload(che_do: str, provider: str, tier: str, prompt: str, noi_dung: str) -> dict[str, Any]:
    t_in = uoc_luong_token(prompt)
    t_out = uoc_luong_token(noi_dung)
    return {
        "che_do": che_do,
        "provider": provider,
        "tier": tier,
        "noi_dung": noi_dung,
        "token": {"input": t_in, "output": t_out, "tong": t_in + t_out},
        "canh_bao": [],
    }


def lay_phan_cung_dict(policy) -> dict[str, Any] | None:
    """Lấy thông tin phần cứng hiện tại để hiển thị trên bảng theo dõi."""
    try:
        ho_so = nhan_dien_phan_cung(policy.hardware)
        if hasattr(ho_so, "sang_dict"):
            return ho_so.sang_dict()
        return {
            "he_dieu_hanh": ho_so.he_dieu_hanh,
            "cpu_logic": ho_so.cpu_logic,
            "cpu_vat_ly": ho_so.cpu_vat_ly,
            "tong_ram_mb": ho_so.tong_ram_mb,
            "ram_kha_dung_mb": ho_so.ram_kha_dung_mb,
            "ram_su_dung_phan_tram": ho_so.ram_su_dung_phan_tram,
            "goi_y_num_thread": ho_so.goi_y_num_thread,
            "goi_y_num_ctx": ho_so.goi_y_num_ctx,
            "gpus": [g.__dict__ for g in getattr(ho_so, "gpu_ds", [])],
        }
    except Exception as exc:
        logger.debug("Bỏ qua lỗi lấy phần cứng: %s", exc)
        return None


def lay_danh_sach_tep_thuc_te(goc: Path, prompt: str, policy) -> tuple[list[str], str]:
    """Quét danh sách tệp thực tế theo đuôi nếu người dùng có chỉ định."""
    cac_duoi = [
        ("html" if m.group(1).lower() == "htm" else m.group(1).lower())
        for m in MAU_DUOI_TEP.finditer(prompt)
    ]
    duoi_duy_nhat = list(dict.fromkeys(cac_duoi))
    ds_tep = quet_danh_sach_tep(
        goc,
        duoi_file=duoi_duy_nhat or None,
        gioi_han_tep=120,
        file_limits=policy.file_limits,
    )
    if not ds_tep:
        mo_ta_duoi = ", ".join(f".{d}" for d in duoi_duy_nhat) if duoi_duy_nhat else "phù hợp"
        return [], f"Không tìm thấy tệp nào thuộc loại {mo_ta_duoi} trong dự án."

    tieu_de = (
        f"Danh sách tệp ({', '.join('.' + d for d in duoi_duy_nhat)}) — {len(ds_tep)} tệp:"
        if duoi_duy_nhat
        else f"Danh sách tệp trong dự án — {len(ds_tep)} tệp:"
    )
    ds_rel = [item.duong_dan_tuong_doi for item in ds_tep]
    noi_dung = tieu_de + "\n" + "\n".join(
        f"- `{item.duong_dan_tuong_doi}` ({item.so_dong} dòng)" for item in ds_tep
    )
    return ds_rel, noi_dung


def xu_ly_nhanh_metadata(goc: Path, prompt: str, policy) -> dict[str, Any] | None:
    """Trả lời trực tiếp từ metadata tệp thực tế hoặc phần cứng nếu khớp mẫu."""
    m_dong = MAU_NGUONG_DONG.search(prompt)
    if m_dong:
        nguong = int(m_dong.group(1))
        ds_vuot = tim_tep_vuot_nguong_dong(goc, nguong_dong=nguong, file_limits=policy.file_limits)
        if not ds_vuot:
            noi_dung = f"Không có tệp `.py` nào vượt quá {nguong} dòng."
        else:
            dong_kq = [f"Các tệp có số dòng lớn hơn {nguong} ({len(ds_vuot)} tệp):"]
            dong_kq.extend(f"- `{item.duong_dan_tuong_doi}`: {item.so_dong} dòng" for item in ds_vuot)
            noi_dung = "\n".join(dong_kq)
        return _goi_nhanh_payload("scanner_truc_tiep", "local_scanner", "deterministic", prompt, noi_dung)

    if MAU_LIET_KE_TEP.search(prompt) and not MAU_CO_YEU_CAU_PHAN_TICH.search(prompt):
        _, noi_dung = lay_danh_sach_tep_thuc_te(goc, prompt, policy)
        return _goi_nhanh_payload("scanner_truc_tiep", "local_scanner", "deterministic", prompt, noi_dung)

    if MAU_THONG_SO_MAY.search(prompt) and "file" not in prompt.lower() and "tệp" not in prompt.lower():
        ho_so = nhan_dien_phan_cung(policy.hardware)
        dong_may = [
            "Thông số phần cứng & cấu hình đề xuất:",
            f"- Hệ điều hành: {ho_so.he_dieu_hanh}",
            f"- CPU: {ho_so.cpu_logic} luồng ({ho_so.cpu_vat_ly} nhân vật lý)",
            f"- RAM: trống {ho_so.ram_kha_dung_mb} MB / tổng {ho_so.tong_ram_mb} MB ({ho_so.ram_su_dung_phan_tram}%)",
            f"- Đề xuất local: `num_thread={ho_so.goi_y_num_thread}`, `num_ctx={ho_so.goi_y_num_ctx}`",
        ]
        for gpu in ho_so.gpu_ds:
            dong_may.append(f"- GPU: {gpu.ten} (VRAM trống/tổng: {gpu.trong_vram_mb}/{gpu.tong_vram_mb} MB)")
        return _goi_nhanh_payload("hardware_probe", "local_hardware", "deterministic", prompt, "\n".join(dong_may))

    return None


def chuan_hoa_yeu_cau_theo_intent(goc: Path, prompt: str, ghi_tep: bool, policy) -> str:
    """Nêu rõ phạm vi chỉ đọc/phân tích và bơm danh sách tệp thật nếu có hỏi liệt kê."""
    bo_sung: list[str] = []
    if MAU_LIET_KE_TEP.search(prompt):
        ds_rel, _ = lay_danh_sach_tep_thuc_te(goc, prompt, policy)
        if ds_rel:
            ds_gon = "\n".join(f"- {p}" for p in ds_rel[:60])
            bo_sung.append(f"Danh sach tep thuc te trong repo:\n{ds_gon}")

    if not ghi_tep and not MAU_YEU_CAU_GHI_CODE.search(prompt):
        bo_sung.append(
            "[Intent: CHI DOC / PHAN TICH / TRA LOI — Khong tao file moi, khong sua file, "
            "khong tu bia ten file hoac ham khong co trong ngu canh. Tra loi ngan gon, ro rang.]"
        )

    if not bo_sung:
        return prompt
    return f"{prompt}\n\n" + "\n\n".join(bo_sung)