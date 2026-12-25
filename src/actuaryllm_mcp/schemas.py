"""MCP 2025-06-18 ve 2025-11-25 protokolleri için 22 aracın tamamına ait JSON çıktı şemaları (outputSchema / structuredContent)."""
from __future__ import annotations

from typing import Any


def _obj(properties: dict[str, Any], *, optional: tuple[str, ...] = ()) -> dict[str, Any]:
    return {
        "type": "object",
        "properties": properties,
        "required": [k for k in properties if k not in optional],
        "additionalProperties": False,
    }


_STR = {"type": "string"}
_NSTR = {"type": ["string", "null"]}
_INT = {"type": "integer"}
_BOOL = {"type": "boolean"}
_NUM = {"type": "number"}
_STR_LIST = {"type": "array", "items": _STR}
_INT_LIST = {"type": "array", "items": _INT}
_STR_MAP = {"type": "object", "additionalProperties": _STR}

EVIDENCE_ITEM_SCHEMA = _obj({
    "id": _STR,
    "title": _STR,
    "excerpt": _STR,
    "source_id": _STR,
    "domain": _STR,
    "kind": _STR,
    "source_type": _STR,
    "kaynak_notu": _STR,
    "degisiklik_url": _STR,
    "official": _BOOL,
    "score": _NUM,
    "url": _NSTR,
    "erisim_tarihi": _NSTR,
    "karar_tarihi": _NSTR,
    "kopya_gecerlilik_sonu": _STR,
    "maddeler": _STR_LIST,
}, optional=("karar_tarihi", "kopya_gecerlilik_sonu", "maddeler", "kaynak_notu", "degisiklik_url"))

BELGE_OUTPUT_SCHEMA = _obj({
    **EVIDENCE_ITEM_SCHEMA["properties"],
    "komsular": {"type": "array", "items": EVIDENCE_ITEM_SCHEMA},
    "parca_sayisi": _INT,
    "atiflar": _STR_LIST,
}, optional=("karar_tarihi", "kopya_gecerlilik_sonu", "maddeler", "kaynak_notu", "degisiklik_url",
             "komsular", "parca_sayisi", "atiflar"))

_SEGMENT_SCHEMA = _obj({
    "baslangic": _STR,
    "bitis": _STR,
    "donem": _STR,
    "aylik_net": _STR,
    "tutar": _STR,
    "progresif_katsayi": _STR,
    "oran": _STR,
    "pay": _STR,
}, optional=("progresif_katsayi", "oran", "pay"))

_STEP_SCHEMA = _obj({"adim": _STR, "tutar": _STR})

OUTPUT_SCHEMAS: dict[str, dict[str, Any]] = {
    "mevzuat_ara": _obj({
        "profil": _STR,
        "v5_durumu": _STR,
        "not": _STR,
        "parcalar": {"type": "array", "items": EVIDENCE_ITEM_SCHEMA},
        "tarih_kapsami": _obj({
            "istenen_tarih": _NSTR,
            "mevzuat_kopya_tarihleri": _STR_LIST,
            "mevzuat_uygun_parca_sayisi": _INT,
            "mevzuat_toplam_parca_sayisi": _INT,
            "yururluk_dogrulandi": _BOOL,
        }),
        "filtreler": _obj({
            "tur": _NSTR,
            "kaynak": _NSTR,
            "alan": _NSTR,
        }),
    }, optional=("filtreler",)),
    "belge_getir": BELGE_OUTPUT_SCHEMA,
    "madde_getir": _obj({
        "source_id": _STR,
        "source_type": _STR,
        "degisiklik_url": _STR,
        "madde": _STR,
        "title": _STR,
        "metin": _STR,
        "atiflar": _STR_LIST,
        "url": _NSTR,
        "erisim_tarihi": _NSTR,
        "not": _STR,
    }, optional=("degisiklik_url",)),
    "asgari_ucret": _obj({
        "gelir_donemleri": {"type": "array", "items": _obj({
            "baslangic": _STR, "bitis": _STR, "aylik_net": _STR, "aylik_brut": _STR,
        })},
        "kaynaklar": {"type": "array", "items": _obj({
            "baslangic": _STR, "bitis": _STR, "url": _STR,
        })},
        "agi": _STR,
        "kaynak": _STR,
        "erisim": _STR,
        "not": _STR,
    }),
    "is_goremezlik": _obj({
        "yontem": _STR,
        "kaza_tarihindeki_yas": _STR,
        "bakiye_omur_yil": _STR,
        "bakiye_omur_kaynagi": _STR,
        "omur_sonu": _STR,
        "aktif_donem_sonu": _STR,
        "bilinen_donem": {"type": "array", "items": _SEGMENT_SCHEMA},
        "bilinmeyen_donem": {"type": "array", "items": _SEGMENT_SCHEMA},
        "ozet": _obj({
            "bilinen_donem": _STR,
            "bilinmeyen_aktif": _STR,
            "bilinmeyen_pasif": _STR,
        }),
        "indirimler": {"type": "array", "items": _STEP_SCHEMA},
        "tazminat": _STR,
        "varsayimlar": _STR_LIST,
    }),
    "destekten_yoksun_kalma": _obj({
        "yontem": _STR,
        "olum_tarihindeki_yas": _STR,
        "bakiye_omur_yil": _STR,
        "bakiye_omur_kaynagi": _STR,
        "omur_sonu": _STR,
        "aktif_donem_sonu": _STR,
        "hak_sahipleri": {"type": "array", "items": _obj({
            "etiket": _STR,
            "tip": _STR,
            "destek_bitis": _STR,
            "dilimler": {"type": "array", "items": _SEGMENT_SCHEMA},
            "indirimler": {"type": "array", "items": _STEP_SCHEMA},
            "tazminat": _STR,
        })},
        "toplam_tazminat": _STR,
        "varsayimlar": _STR_LIST,
    }),
    "odeme_guncelle": _obj({
        "hesap_tarihi": _STR,
        "yillik_gun": _INT,
        "odemeler": {"type": "array", "items": _obj({
            "etiket": _NSTR,
            "odeme_tarihi": _STR,
            "gun": _INT,
            "anapara": _STR,
            "faiz": _STR,
            "guncel_tutar": _STR,
            "dilimler": {"type": "array", "items": _obj({
                "baslangic": _STR,
                "bitis": _STR,
                "gun": _INT,
                "yillik_faiz_orani": _STR,
                "faiz": _STR,
                "dayanak": _STR,
            }, optional=("dayanak",))},
        })},
        "toplam_anapara": _STR,
        "toplam_faiz": _STR,
        "toplam_guncel": _STR,
        "etiket_toplamlari": _STR_MAP,
        "varsayimlar": _STR_LIST,
    }),
    "police_teminat_limiti": _obj({
        "garame_uygulandi": _BOOL,
        "garame_orani": _STR,
        "kalan_kaza_limiti": _NSTR,
        "toplam_talep": _STR,
        "toplam_sigortaci_odemesi": _STR,
        "toplam_asan_bakiye": _STR,
        "hak_sahipleri": {"type": "array", "items": _obj({
            "etiket": _STR,
            "talep": _STR,
            "kisi_limiti_sonrasi": _STR,
            "sigortaci_odemesi": _STR,
            "asan_bakiye": _STR,
        })},
        "varsayimlar": _STR_LIST,
    }),
    "present_value": _obj({"present_value": _STR, "period_rate": _STR}),
    "annuity": _obj({"present_value": _STR, "period_rate": _STR, "periods": _INT, "timing": _STR}),
    "life_insurance_pv": _obj({
        "present_value": _STR,
        "terminal_survival_probability": _STR,
        "benefit_timing": _STR,
    }),
    "chain_ladder": _obj({
        "method": _STR,
        "basis": _STR,
        "reserve_interpretation": _STR,
        "development_factors": _STR_LIST,
        "age_to_ultimate": _STR_LIST,
        "ultimate_by_origin": _STR_LIST,
        "reserve_by_origin": _STR_LIST,
        "total_ultimate": _STR,
        "total_reserve": _STR,
        "tail_factor": _STR,
    }),
    "bornhuetter_ferguson": _obj({
        "method": _STR,
        "basis": _STR,
        "reserve_interpretation": _STR,
        "development_factors": _STR_LIST,
        "age_to_ultimate": _STR_LIST,
        "expected_ultimate_by_origin": _STR_LIST,
        "unemerged_fraction_by_origin": _STR_LIST,
        "ultimate_by_origin": _STR_LIST,
        "reserve_by_origin": _STR_LIST,
        "total_ultimate": _STR,
        "total_reserve": _STR,
        "tail_factor": _STR,
    }),
    "portfolio_metrics": _obj({
        "frequency": _STR,
        "average_severity": _NSTR,
        "pure_premium": _STR,
        "loss_ratio": _STR,
    }),
    "life_annuity_pv": _obj({
        "present_value": _STR,
        "expected_payment_count": _STR,
        "terminal_survival_probability": _STR,
        "timing": _STR,
    }),
    "xl_layer_recovery": _obj({
        "recovery_by_loss": _STR_LIST,
        "total_recovery": _STR,
        "gross_losses": _STR,
        "net_retained": _STR,
        "aggregate_cover": _NSTR,
        "aggregate_remaining": _NSTR,
    }),
    "credibility_estimate": _obj({
        "credibility_factor": _STR,
        "estimate": _STR,
        "observed_mean": _STR,
        "prior_mean": _STR,
    }),
    "earned_exposure": _obj({
        "earned_exposure_years": _STR,
        "earned_days": _INT,
        "days_by_policy": _INT_LIST,
        "days_per_year": _INT,
    }),
    "combined_ratio": _obj({
        "loss_ratio_incl_lae": _STR,
        "expense_ratio": _STR,
        "combined_ratio": _STR,
    }),
    "life_cashflow_projection": _obj({
        "periods": {"type": "array", "items": _obj({
            "period": _INT,
            "in_force_start": _STR,
            "premium": _STR,
            "expense": _STR,
            "deaths": _STR,
            "death_outgo": _STR,
            "lapses": _STR,
            "surrender_outgo": _STR,
            "maturity_outgo": _STR,
        }, optional=("maturity_outgo",))},
        "present_values": _obj({
            "premiums": _STR,
            "expenses": _STR,
            "death_benefits": _STR,
            "surrenders": _STR,
            "maturity": _STR,
        }),
        "net_present_value": _STR,
        "terminal_in_force": _STR,
        "timing": _STR,
    }),
    "poisson_glm": _obj({
        "base_levels": _STR_MAP,
        "coefficients": _STR_MAP,
        "relativities": _STR_MAP,
        "base_frequency": _STR,
        "deviance": _STR,
        "degrees_of_freedom": _INT,
        "iterations": _INT,
        "notes": _STR,
    }),
    "gamma_severity_glm": _obj({
        "base_levels": _STR_MAP,
        "coefficients": _STR_MAP,
        "relativities": _STR_MAP,
        "base_severity": _STR,
        "deviance": _STR,
        "degrees_of_freedom": _INT,
        "iterations": _INT,
        "notes": _STR,
    }),
}
