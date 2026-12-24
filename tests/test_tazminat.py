"""actuaryllm_mcp.tazminat: Yargıtay uygulamasına göre iş göremezlik ve destekten yoksun kalma (elle hesaplanan beklentiler)."""
import sys
import unittest
from datetime import date, timedelta
from decimal import Decimal
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "src"))
from actuaryllm.storage import InputError, http_url  # noqa: E402
from actuaryllm_mcp.tazminat import (  # noqa: E402
    bakiye_omur, destekten_yoksun_kalma, is_goremezlik, odeme_guncelle, police_teminat_limiti,
)

D = Decimal


def _regression_base():
    return dict(hesap_tarihi="2024-01-01",
                gelir_donemleri=[dict(baslangic="2023-01-01", bitis="2024-01-01", aylik_net="2000")],
                son_aylik_net="2000", pasif_aylik_net="1000", aktif_donem_sonu_yasi=34,
                bakiye_omur_yil="2", sorumlu_kusur_orani="0.5", hatir_indirimi="0.2",
                muterafik_kusur_indirimi="0.25")


def _regression_is_extras():
    return dict(cinsiyet="erkek", dogum_tarihi="1990-01-01", kaza_tarihi="2023-01-01",
                surekli_maluliyet_orani="0.1", sgk_pesin_sermaye_degeri="100",
                sgk_mahsup_orani="0.5", onceki_odemeler_guncel="70")


def _regression_support_extras():
    return dict(destek_cinsiyet="erkek", destek_dogum_tarihi="1990-01-01",
                olum_tarihi="2023-01-01", pasif_donem_destegi=True,
                hak_sahipleri=[dict(etiket="es", tip="es", cinsiyet="kadin",
                                    dogum_tarihi="1990-01-01", evlenme_ihtimali_orani=0)],
                sgk_pesin_sermaye_degeri={"es": "400"},
                onceki_odemeler_guncel={"es": "200"})


class TableTest(unittest.TestCase):
    def test_trh2010_interpolation_matches_yargitay_report(self):
        # 4. HD 2022/8265 E. (1172658100): 29,86 yaşında kadın, bakiye ömür 49,14 yıl
        self.assertEqual(bakiye_omur("29.86", "kadin").quantize(D("0.01")), D("49.14"))
        self.assertEqual(bakiye_omur(34, "erkek"), D("40.62"))
        self.assertEqual(bakiye_omur(110, "erkek"), D("1.23"))


class IsGoremezlikTest(unittest.TestCase):
    BASE = dict(cinsiyet="erkek", dogum_tarihi="1990-01-01", kaza_tarihi="2024-01-01", hesap_tarihi="2026-01-01",
                surekli_maluliyet_orani="0.10", son_aylik_net="22000", pasif_aylik_net="22000",
                gelir_donemleri=[{"baslangic": "2024-01-01", "bitis": "2026-01-01", "aylik_net": "20000"}])

    def test_periods_match_hand_calculation(self):
        r = is_goremezlik(**self.BASE)
        days = lambda a, b: D((date.fromisoformat(b) - date.fromisoformat(a)).days)
        known = D(20000) * 12 * days("2024-01-01", "2026-01-01") / 365 * D("0.10")
        aktif = D(22000) * 12 * 24 * D("0.10")  # 24 tam yıl (artık yıllar dahil 1 yıl), %10/%10 → katsayı 1
        self.assertEqual(r["bakiye_omur_yil"], "40.62")
        self.assertEqual(r["aktif_donem_sonu"], "2050-01-01")
        self.assertEqual(r["ozet"]["bilinen_donem"], str(known.quantize(D("0.01"))))
        self.assertEqual(r["ozet"]["bilinmeyen_aktif"], str(aktif.quantize(D("0.01"))))
        self.assertTrue(any("1229028600" in v for v in r["varsayimlar"]))

    def test_reductions_are_sequential_not_summed(self):
        r = is_goremezlik(**{**self.BASE, "sorumlu_kusur_orani": "0.5", "hatir_indirimi": "0.2", "muterafik_kusur_indirimi": "0.2"})
        gross = D(r["indirimler"][0]["tutar"])
        self.assertEqual(D(r["tazminat"]), (gross * D("0.5") * D("0.8") * D("0.8")).quantize(D("0.01")))

    def test_temporary_disability_at_full_rate(self):
        r = is_goremezlik(**{**self.BASE, "gecici_is_goremezlik_gun": 90})
        first = r["bilinen_donem"][0]
        self.assertEqual((first["donem"], first["oran"], first["bitis"]), ("geçici iş göremezlik (%100)", "1", "2024-03-31"))

    def test_progressive_factor_when_rates_differ(self):
        r = is_goremezlik(**{**self.BASE, "artis_orani": "0.05", "iskonto_orani": "0.10"})
        k = [D(x["progresif_katsayi"]) for x in r["bilinmeyen_donem"][:2]]
        self.assertEqual(k[0], (D("1.05") / D("1.10")).quantize(D("0.000001")))
        self.assertLess(k[1], k[0])

    def test_manual_life_expectancy_and_sgk_rate(self):
        r = is_goremezlik(**{**self.BASE, "bakiye_omur_yil": "30", "sgk_pesin_sermaye_degeri": "10000", "sgk_mahsup_orani": "0.5"})
        self.assertEqual(r["bakiye_omur_yil"], "30.00")
        self.assertEqual(D(r["indirimler"][-2]["tutar"]) - D(r["indirimler"][-1]["tutar"]), D("5000.00"))
        # Manual life label: yontem and bakiye_omur_kaynagi.
        self.assertEqual(r["bakiye_omur_kaynagi"], "girdi")
        self.assertIn("elle verilen bakiye ömür", r["yontem"])
        self.assertNotIn("TRH 2010 + progresif rant", r["yontem"])
        self.assertTrue(any("Bakiye ömür kullanıcı girdisinden alındı" in n for n in r["varsayimlar"]))
        # TRH source doc citation not listed as source for life assumption; fractional-age note retained.
        from actuaryllm_mcp.tazminat import SOURCES
        self.assertNotIn(SOURCES["trh2010"], r["varsayimlar"])
        self.assertNotIn(SOURCES["kaza_yasi"], r["varsayimlar"])
        self.assertTrue(any("TRH 2010 kesirli yaşı" in n for n in r["varsayimlar"]))
        # Default (table) life label.
        r2 = is_goremezlik(**self.BASE)
        self.assertEqual(r2["bakiye_omur_kaynagi"], "TRH 2010")
        self.assertIn("TRH 2010 + progresif rant", r2["yontem"])
        self.assertFalse(any("Bakiye ömür kullanıcı girdisinden alındı" in n for n in r2["varsayimlar"]))
        # Support manual life label.
        sup = destekten_yoksun_kalma(**{**DestekTest.BASE, "bakiye_omur_yil": "30"})
        self.assertEqual(sup["bakiye_omur_kaynagi"], "girdi")
        self.assertIn("elle verilen bakiye ömür", sup["yontem"])
        self.assertTrue(any("Bakiye ömür kullanıcı girdisinden alındı" in n for n in sup["varsayimlar"]))
        sup2 = destekten_yoksun_kalma(**DestekTest.BASE)
        self.assertEqual(sup2["bakiye_omur_kaynagi"], "TRH 2010")
        self.assertIn("TRH 2010 + progresif rant", sup2["yontem"])

    def test_minor_not_working_no_temporary_loss(self):
        args = {**self.BASE, "dogum_tarihi": "2010-01-01", "gecici_is_goremezlik_gun": 30}
        with self.assertRaises(InputError):
            is_goremezlik(**args)
        is_goremezlik(**{**args, "kaza_tarihinde_calisiyor": True})

    def test_invalid_inputs(self):
        bad = {k: v for k, v in self.BASE.items() if k != "pasif_aylik_net"}  # 2022 öncesi hesap: AGİ seçimi gerekir
        bad = {**bad, "kaza_tarihi": "2020-01-01", "hesap_tarihi": "2021-06-01",
               "gelir_donemleri": [{"baslangic": "2020-01-01", "bitis": "2021-06-01", "aylik_net": "2000"}]}
        for args in (bad, {**self.BASE, "surekli_maluliyet_orani": "1.5"}, {**self.BASE, "hesap_tarihi": "2023-01-01"},
                     {**self.BASE, "gelir_donemleri": [{"baslangic": "2024-02-01", "bitis": "2026-01-01", "aylik_net": "1"}]}):
            with self.assertRaises(InputError):
                is_goremezlik(**args)


class DestekTest(unittest.TestCase):
    BASE = dict(destek_cinsiyet="erkek", destek_dogum_tarihi="1990-01-01", olum_tarihi="2024-01-01", hesap_tarihi="2025-01-01",
                gelir_donemleri=[{"baslangic": "2024-01-01", "bitis": "2025-01-01", "aylik_net": "20000"}],
                son_aylik_net="20000", pasif_donem_destegi=False,
                hak_sahipleri=[{"etiket": "es", "tip": "es", "cinsiyet": "kadin", "dogum_tarihi": "1992-01-01"},
                               {"etiket": "cocuk", "tip": "cocuk", "cinsiyet": "erkek", "dogum_tarihi": "2020-01-01"}])

    def test_shares_change_when_child_leaves(self):
        r = destekten_yoksun_kalma(**self.BASE)
        es = {p["etiket"]: p for p in r["hak_sahipleri"]}
        self.assertEqual(es["cocuk"]["destek_bitis"], "2038-01-01")  # erkek çocuk 18 yaş
        shares = {(x["baslangic"] < "2038-01-01", D(x["pay"])) for x in es["es"]["dilimler"]}
        self.assertEqual(shares, {(True, D("0.4")), (False, D("0.5"))})  # 2/5 sonra 2/4
        self.assertTrue(all(D(x["pay"]) == D("0.2") for x in es["cocuk"]["dilimler"]))
        self.assertTrue(all(x["bitis"] <= r["aktif_donem_sonu"] for x in es["es"]["dilimler"]))  # pasif destek yok

    def test_parent_share_frozen_and_girl_until_22(self):
        args = {**self.BASE, "hak_sahipleri": self.BASE["hak_sahipleri"][:1] + [
            {"etiket": "kiz", "tip": "cocuk", "cinsiyet": "kadin", "dogum_tarihi": "2010-01-01"},
            {"etiket": "anne", "tip": "anne", "cinsiyet": "kadin", "dogum_tarihi": "1965-01-01"}]}
        r = destekten_yoksun_kalma(**args)
        p = {x["etiket"]: x for x in r["hak_sahipleri"]}
        self.assertEqual(p["kiz"]["destek_bitis"], "2032-01-01")
        self.assertEqual({x["pay"] for x in p["anne"]["dilimler"]}, {str((D(1) / 6).quantize(D("0.000001")))})  # 6 birim, sabit
        es_after = {x["pay"] for x in p["es"]["dilimler"] if "2032-01-01" <= x["baslangic"] < p["anne"]["destek_bitis"]}
        self.assertEqual(es_after, {str(((1 - D(1) / 6) * 2 / 4).quantize(D("0.000001")))})  # kız çıkınca pay ana-babaya gitmez

    def test_parent_share_passes_to_other_parent(self):
        args = {**self.BASE, "hak_sahipleri": self.BASE["hak_sahipleri"][:1] + [
            {"etiket": "anne", "tip": "anne", "cinsiyet": "kadin", "dogum_tarihi": "1960-01-01"},
            {"etiket": "baba", "tip": "baba", "cinsiyet": "erkek", "dogum_tarihi": "1955-01-01"}]}
        r = destekten_yoksun_kalma(**args)
        p = {x["etiket"]: x for x in r["hak_sahipleri"]}
        before = {x["pay"] for x in p["anne"]["dilimler"] if x["baslangic"] < p["baba"]["destek_bitis"]}
        after = {x["pay"] for x in p["anne"]["dilimler"] if x["baslangic"] >= p["baba"]["destek_bitis"]}
        self.assertEqual(before, {str((D(1) / 6).quantize(D("0.000001")))})
        self.assertEqual(after, {str((D(2) / 6).quantize(D("0.000001")))})  # babanın payı anneye geçer

    def test_hypothetical_spouse_reduces_parent_share(self):
        # 4. HD: genç/bekar desteğin ileride evlenme ihtimali → ana-baba payı yıllara göre azalır
        args = {**self.BASE, "destek_dogum_tarihi": "2000-01-01", "hak_sahipleri": [
            {"etiket": "anne", "tip": "anne", "cinsiyet": "kadin", "dogum_tarihi": "1975-01-01"},
            {"etiket": "es_v", "tip": "es", "cinsiyet": "kadin", "dogum_tarihi": "2002-01-01", "varsayimsal": True, "baslangic_tarihi": "2027-01-01"}]}
        r = destekten_yoksun_kalma(**args)
        self.assertEqual([p["etiket"] for p in r["hak_sahipleri"]], ["anne"])  # varsayımsal eş tazminat almaz
        pays = {(x["baslangic"] < "2027-01-01", x["pay"]) for x in r["hak_sahipleri"][0]["dilimler"]}
        self.assertEqual(pays, {(True, str((D(1) / 3).quantize(D("0.000001")))), (False, str((D(1) / 5).quantize(D("0.000001"))))})

    def test_minor_deceased_requires_income_start(self):
        args = {**self.BASE, "destek_dogum_tarihi": "2019-01-01", "hak_sahipleri": [
            {"etiket": "anne", "tip": "anne", "cinsiyet": "kadin", "dogum_tarihi": "1990-01-01"}]}
        with self.assertRaises(InputError):
            destekten_yoksun_kalma(**args)
        r = destekten_yoksun_kalma(**{**args, "destek_gelir_baslangic_yasi": 18, "yetistirme_gideri_indirimi": "0.05"})
        self.assertTrue(all(x["baslangic"] >= "2037-01-01" for x in r["hak_sahipleri"][0]["dilimler"]))
        self.assertIn("yetiştirme gideri", r["hak_sahipleri"][0]["indirimler"][1]["adim"])

    def test_marriage_reduction_and_required_inputs(self):
        r = destekten_yoksun_kalma(**{**self.BASE, "hak_sahipleri": [{**self.BASE["hak_sahipleri"][0], "evlenme_ihtimali_orani": "0.2"}]})
        steps = r["hak_sahipleri"][0]["indirimler"]
        self.assertLessEqual(abs(D(steps[1]["tutar"]) - D(steps[0]["tutar"]) * D("0.8")), D("0.01"))
        with self.assertRaises(InputError):
            destekten_yoksun_kalma(**{k: v for k, v in self.BASE.items() if k != "pasif_donem_destegi"})
        r = destekten_yoksun_kalma(**{**self.BASE, "pasif_donem_destegi": True})  # pasif_aylik_net eksik → tablo
        self.assertTrue(any("22104.67" in n for n in r["varsayimlar"]), r["varsayimlar"])  # hesap 2025-01-01


class TablesTest(unittest.TestCase):
    """data/tables: asgari ücret (ÇSGB) ve AYİM evlenme ihtimali; değerler kaynakla ve kararlarla bağlı."""

    def test_wage_table_is_contiguous_and_matches_tax_formula(self):
        from decimal import ROUND_DOWN, ROUND_HALF_UP
        from actuaryllm_mcp.tazminat import _json_table
        rows = _json_table("asgari_ucret.json")["rows"]
        self.assertTrue(rows)
        self.assertEqual(rows[0]['baslangic'], '2008-01-01')
        for a, b in zip(rows, rows[1:]):
            self.assertEqual(date.fromisoformat(a["bitis"]) + timedelta(days=1), date.fromisoformat(b["baslangic"]))
        for r in rows:
            self.assertLessEqual(date.fromisoformat(r['baslangic']), date.fromisoformat(r['bitis']))
            self.assertIsNotNone(http_url(r['kaynak_url'], field='kaynak_url'))
        cent = lambda x, m=ROUND_HALF_UP: x.quantize(D("0.01"), m)
        jan = {}
        for r in rows:
            b, y = D(r["brut"]), int(r["baslangic"][:4])
            jan.setdefault(y, b)
            if y >= 2022:
                self.assertIsNone(r["net_agi_dahil"])
                self.assertEqual(D(r["net_agi_haric"]), cent(b * D("0.85"), ROUND_DOWN), r)
                continue
            dv = D("0.006") if y <= 2009 else D("0.0066") if y <= 2012 else D("0.00759")  # damga vergisi oranı
            nets = set()  # ÇSGB tablolarında prim ve vergi yuvarlaması yıla göre değişiyor: iki yöntem de denenir
            for m1 in (ROUND_HALF_UP, ROUND_DOWN):
                for m2 in (ROUND_HALF_UP, ROUND_DOWN):
                    sgk, iss = cent(b * D("0.14"), m1), cent(b * D("0.01"), m1)
                    nets.add(b - sgk - iss - cent((b - sgk - iss) * D("0.15"), m2) - cent(b * dv, m2))
            self.assertIn(D(r["net_agi_haric"]), nets, r)
            self.assertEqual(D(r["net_agi_haric"]) + cent(jan[y] * D("0.075")), D(r["net_agi_dahil"]), r)  # bekar AGİ

    def test_asgari_ucret_periods(self):
        from actuaryllm_mcp.tazminat import asgari_ucret, _wage_rows
        r = asgari_ucret(baslangic="2023-05-01", bitis="2024-02-01")
        self.assertEqual([(p["baslangic"], p["bitis"], p["aylik_net"]) for p in r["gelir_donemleri"]],
                         [("2023-05-01", "2023-07-01", "8506.80"), ("2023-07-01", "2024-01-01", "11402.32"),
                          ("2024-01-01", "2024-02-01", "17002.12")])
        self.assertEqual(asgari_ucret(baslangic="2026-03-01")["gelir_donemleri"][0]["aylik_net"], "28075.50")
        self.assertEqual(asgari_ucret(baslangic="2016-05-01", agi_dahil=True)["gelir_donemleri"][0]["aylik_net"], "1300.99")
        self.assertEqual(asgari_ucret(baslangic="2016-05-01", agi_dahil=False)["gelir_donemleri"][0]["aylik_net"], "1177.46")
        after_last = _wage_rows()[-1]['_b'] + timedelta(days=1)
        for bad in ({"baslangic": "2016-05-01"}, {"baslangic": "2007-12-01", "agi_dahil": False},
                    {"baslangic": after_last.isoformat(), "bitis": (after_last + timedelta(days=30)).isoformat()},
                    {"baslangic": "2024-02-01", "bitis": "2024-01-01"}):
            with self.assertRaises(InputError):
                asgari_ucret(**bad)

    def test_asgari_ucret_2027(self):
        from actuaryllm_mcp.tazminat import asgari_ucret
        result = asgari_ucret(baslangic="2026-12-31", bitis="2028-01-01")
        self.assertEqual(result["gelir_donemleri"], [
            {"baslangic": "2026-12-31", "bitis": "2027-01-01", "aylik_net": "28075.50", "aylik_brut": "33030.00"},
            {"baslangic": "2027-01-01", "bitis": "2028-01-01", "aylik_net": "36521.10", "aylik_brut": "42966.00"},
        ])
        self.assertTrue(result["kaynaklar"][0]["url"].endswith("2026.pdf"))
        self.assertTrue(result["kaynaklar"][1]["url"].endswith("2027.pdf"))

    def test_ayim_matches_court_data_points(self):
        from actuaryllm_mcp.tazminat import evlenme_ihtimali
        self.assertEqual(evlenme_ihtimali(31, 1), D("0.12"))  # 17. HD 470876100: 31 yaş, 1 çocuk → %12
        self.assertEqual(evlenme_ihtimali(31, 2), D("0.07"))  # 17. HD 453879800: 31 yaş, 2 çocuk → %7
        self.assertEqual(evlenme_ihtimali(34, 2), D("0.07"))  # aynı kararda rapor tarihindeki yaş 34 → %7
        self.assertEqual(evlenme_ihtimali(20, 0), D("0.52"))
        self.assertEqual(evlenme_ihtimali("45.6", 0), D("0.02"))
        self.assertEqual(evlenme_ihtimali(40, 3), D("0"))  # sıfırın altına inmez
        self.assertEqual(evlenme_ihtimali(56, 0), D("0"))  # tablo 55'te biter
        with self.assertRaises(InputError):
            evlenme_ihtimali(16, 0)

    def test_dyk_marriage_default_from_ayim(self):
        base = dict(destek_cinsiyet="erkek", destek_dogum_tarihi="1985-01-01", olum_tarihi="2020-06-01", hesap_tarihi="2025-06-01",
                    gelir_donemleri=[{"baslangic": "2020-06-01", "bitis": "2025-06-01", "aylik_net": "20000"}],
                    son_aylik_net="22104.67", pasif_donem_destegi=False,
                    hak_sahipleri=[{"etiket": "es", "tip": "es", "cinsiyet": "kadin", "dogum_tarihi": "1990-03-01"},
                                   {"etiket": "cocuk", "tip": "cocuk", "cinsiyet": "kadin", "dogum_tarihi": "2015-01-01"}])
        r = destekten_yoksun_kalma(**base)  # hesap tarihinde eş 35 yaş (31–35: %17), 1 çocuk → %12
        es = next(p for p in r["hak_sahipleri"] if p["etiket"] == "es")
        self.assertEqual(es["indirimler"][1]["adim"], "evlenme ihtimali indirimi (0.12)")
        self.assertTrue(any("AYİM" in n and "0.12" in n for n in r["varsayimlar"]))
        r = destekten_yoksun_kalma(**{**base, "evlenme_yas_tarihi": "olum"})  # ölümde 30 yaş (26–30: %27) − 5 → %22
        es = next(p for p in r["hak_sahipleri"] if p["etiket"] == "es")
        self.assertEqual(es["indirimler"][1]["adim"], "evlenme ihtimali indirimi (0.22)")
        explicit = destekten_yoksun_kalma(**{**base, "hak_sahipleri": [{**base["hak_sahipleri"][0], "evlenme_ihtimali_orani": 0},
                                                                         base["hak_sahipleri"][1]]})
        self.assertFalse(any("AYİM" in n for n in explicit["varsayimlar"]))  # açıkça 0 verilince tablo kullanılmaz
        with self.assertRaises(InputError):  # erkek eş: tablo yok, oran zorunlu
            destekten_yoksun_kalma(**{**base, "destek_cinsiyet": "kadin", "hak_sahipleri": [
                {"etiket": "es", "tip": "es", "cinsiyet": "erkek", "dogum_tarihi": "1990-03-01"}]})
        with self.assertRaises(InputError):
            destekten_yoksun_kalma(**{**base, "evlenme_yas_tarihi": "karar"})

    def test_marriage_default_uses_calendar_age_at_boundaries(self):
        def run(es_birth, kids, ref="hesap", hesap="2032-01-01"):
            r = destekten_yoksun_kalma(
                destek_cinsiyet="erkek", destek_dogum_tarihi="1995-01-01", olum_tarihi="2030-01-01", hesap_tarihi=hesap,
                gelir_donemleri=[{"baslangic": "2030-01-01", "bitis": hesap, "aylik_net": "30000"}], son_aylik_net="30000",
                pasif_donem_destegi=False, evlenme_yas_tarihi=ref,
                hak_sahipleri=[{"etiket": "es", "tip": "es", "cinsiyet": "kadin", "dogum_tarihi": es_birth}] +
                              [{"etiket": f"c{i}", "tip": "cocuk", "cinsiyet": "erkek", "dogum_tarihi": b} for i, b in enumerate(kids)])
            return next(p for p in r["hak_sahipleri"] if p["etiket"] == "es")["indirimler"][1]["adim"]
        # Hesap gününde 31. doğum günü: 31–35 bandı (%17), gün/365,25 ile 30 çıkıp %27 olmamalı
        self.assertEqual(run("2001-01-01", []), "evlenme ihtimali indirimi (0.17)")
        # Çocuğun 18. doğum günü hesap tarihinde: artık 18 yaş altı sayılmaz
        self.assertEqual(run("2001-01-01", ["2014-01-01"]), "evlenme ihtimali indirimi (0.17)")
        self.assertEqual(run("2001-01-01", ["2014-01-02"]), "evlenme ihtimali indirimi (0.12)")
        # Ölüm tarihi esas: ölümden sonra doğan (ana rahmindeki) çocuk sayılır; eş ölümde 29 yaş → 26–30 bandı %27 − 5
        self.assertEqual(run("2001-01-01", ["2030-05-01"], ref="olum"), "evlenme ihtimali indirimi (0.22)")
        # Hesap tarihi esas: hesap tarihinden sonra doğan çocuk sayılmaz
        self.assertEqual(run("2001-01-01", ["2030-05-01", "2032-06-01"]), "evlenme ihtimali indirimi (0.12)")

    def test_null_optional_inputs_use_defaults(self):
        from actuaryllm_mcp.tazminat import asgari_ucret
        args = dict(cinsiyet="erkek", dogum_tarihi="1990-01-01", kaza_tarihi="2024-01-01", hesap_tarihi="2026-01-01",
                    surekli_maluliyet_orani="0.10", son_aylik_net="28075.50", pasif_aylik_net=None,
                    gelir_donemleri=[{"baslangic": "2024-01-01", "bitis": "2026-01-01", "aylik_net": "20000"}])
        self.assertTrue(any("28075.50" in n for n in is_goremezlik(**args)["varsayimlar"]))
        with self.assertRaises(InputError):
            asgari_ucret(baslangic="2024-01-01", bitis="")
        r = asgari_ucret(baslangic="2021-12-01", bitis="2022-02-01", agi_dahil=True)
        self.assertEqual([p["aylik_net"] for p in r["gelir_donemleri"]], ["2825.90", "4253.40"])
        self.assertIn("2022'den beri AGİ yok", r["agi"])

    def test_is_goremezlik_pasif_default_equals_explicit_wage(self):
        args = dict(cinsiyet="erkek", dogum_tarihi="1990-01-01", kaza_tarihi="2024-01-01", hesap_tarihi="2026-01-01",
                    surekli_maluliyet_orani="0.10", son_aylik_net="28075.50",
                    gelir_donemleri=[{"baslangic": "2024-01-01", "bitis": "2026-01-01", "aylik_net": "20000"}])
        auto = is_goremezlik(**args)
        self.assertEqual(auto["tazminat"], is_goremezlik(**args, pasif_aylik_net="28075.50")["tazminat"])
        self.assertTrue(any("28075.50" in n for n in auto["varsayimlar"]))


class ApprovedBoundaryTest(unittest.TestCase):
    """P0B: onaylı sınır testleri — takvim yaşı, gelir örtüşmesi, tam sayı/bool, etiket, pasif ücret, varsayım."""

    def test_age_boundary_calendar_and_leap_day(self):
        # is_goremezlik: 18 yaş eşiği tamamlanmış takvim yaşıyla. Çalışan reşit değilse geçici dilim %100.
        is_base = dict(cinsiyet="erkek", dogum_tarihi="2001-01-01", kaza_tarihi="2018-12-31",
                       hesap_tarihi="2019-06-01", surekli_maluliyet_orani="0.1", son_aylik_net="2000",
                       pasif_aylik_net="1000", aktif_donem_sonu_yasi=60, bakiye_omur_yil="2",
                       gelir_donemleri=[dict(baslangic="2018-12-31", bitis="2019-06-01", aylik_net="2000")],
                       gecici_is_goremezlik_gun=1)
        with self.assertRaisesRegex(InputError, "18 yaşından küçük"):
            is_goremezlik(**is_base)
        ok = is_goremezlik(**{**is_base, "kaza_tarihi": "2019-01-01",
                              "gelir_donemleri": [dict(baslangic="2019-01-01", bitis="2019-06-01", aylik_net="2000")]})
        # Reşit (18): geçici dilim %100 etiketi görünür (calisiyor varsayılan false).
        self.assertEqual(ok["bilinen_donem"][0]["donem"], "geçici iş göremezlik (%100)")
        # 17 yaş çalışan: geçici dilim yine %100 (kaza_tarihinde_calisiyor=true).
        ok_minor = is_goremezlik(**{**is_base, "kaza_tarihinde_calisiyor": True})
        self.assertEqual(ok_minor["bilinen_donem"][0]["donem"], "geçici iş göremezlik (%100)")
        # Artık gün doğumlu: 2004-02-29, kaza 2022-02-28 → 17 yaş (fail), 2022-03-01 → 18 yaş (pass).
        leap_base = dict(cinsiyet="erkek", dogum_tarihi="2004-02-29", kaza_tarihi="2022-02-28",
                        hesap_tarihi="2023-01-01", surekli_maluliyet_orani="0.1", son_aylik_net="2000",
                        pasif_aylik_net="1000", aktif_donem_sonu_yasi=60, bakiye_omur_yil="2",
                        gelir_donemleri=[dict(baslangic="2022-02-28", bitis="2023-01-01", aylik_net="2000")],
                        gecici_is_goremezlik_gun=1)
        with self.assertRaisesRegex(InputError, "18 yaşından küçük"):
            is_goremezlik(**leap_base)
        ok2 = is_goremezlik(**{**leap_base, "kaza_tarihi": "2022-03-01",
                               "gelir_donemleri": [dict(baslangic="2022-03-01", bitis="2023-01-01", aylik_net="2000")]})
        self.assertEqual(ok2["bilinen_donem"][0]["donem"], "geçici iş göremezlik (%100)")
        # Artık gün doğumlu aktif dönem sonu 19 yaş: 2004-02-29 + 19 = 2023-02-28 (artık olmayan yılda 28).
        leap_active = is_goremezlik(cinsiyet="erkek", dogum_tarihi="2004-02-29", kaza_tarihi="2023-03-01",
                                    hesap_tarihi="2024-01-01", surekli_maluliyet_orani="0.1", son_aylik_net="2000",
                                    pasif_aylik_net="1000", aktif_donem_sonu_yasi=19, bakiye_omur_yil="2",
                                    gelir_donemleri=[dict(baslangic="2023-03-01", bitis="2024-01-01", aylik_net="2000")])
        self.assertEqual(leap_active["aktif_donem_sonu"], "2023-02-28")
        # destekten_yoksun_kalma: 18 yaş eşiği; destek_gelir_baslangic_yasi yoksa fail.
        sup_minor = dict(destek_cinsiyet="erkek", destek_dogum_tarihi="2001-01-01", olum_tarihi="2018-12-31",
                         hesap_tarihi="2019-06-01", son_aylik_net="2000", pasif_donem_destegi=False,
                         gelir_donemleri=[dict(baslangic="2018-12-31", bitis="2019-06-01", aylik_net="2000")],
                         hak_sahipleri=[dict(etiket="anne", tip="anne", cinsiyet="kadin", dogum_tarihi="1970-01-01")])
        with self.assertRaisesRegex(InputError, "18 yaşından küçük"):
            destekten_yoksun_kalma(**sup_minor)
        ok3 = destekten_yoksun_kalma(**{**sup_minor, "olum_tarihi": "2019-01-01", "destek_gelir_baslangic_yasi": 18,
                                        "gelir_donemleri": [dict(baslangic="2019-01-01", bitis="2019-06-01", aylik_net="2000")]})
        self.assertTrue(ok3["hak_sahipleri"])
        # Destek artık gün eşiği: 2004-02-29 doğum, ölüm 2022-02-28 → 17 (fail), 2022-03-01 → 18 (pass).
        sup_leap = dict(destek_cinsiyet="erkek", destek_dogum_tarihi="2004-02-29", olum_tarihi="2022-02-28",
                        hesap_tarihi="2023-01-01", son_aylik_net="2000", pasif_donem_destegi=False,
                        gelir_donemleri=[dict(baslangic="2022-02-28", bitis="2023-01-01", aylik_net="2000")],
                        hak_sahipleri=[dict(etiket="anne", tip="anne", cinsiyet="kadin", dogum_tarihi="1970-01-01")])
        with self.assertRaisesRegex(InputError, "18 yaşından küçük"):
            destekten_yoksun_kalma(**sup_leap)
        ok4 = destekten_yoksun_kalma(**{**sup_leap, "olum_tarihi": "2022-03-01",
                                        "gelir_donemleri": [dict(baslangic="2022-03-01", bitis="2023-01-01", aylik_net="2000")]})
        self.assertTrue(ok4["hak_sahipleri"])

    def test_income_overlap_and_adjacent_boundaries(self):
        # İki bitişik yarı-açık dönem + dış kırpma; alanları kırpılmamış girdiyle karşılaştır.
        base = dict(cinsiyet="erkek", dogum_tarihi="1990-01-01", kaza_tarihi="2023-01-01",
                    hesap_tarihi="2025-01-01", surekli_maluliyet_orani="0.1", son_aylik_net="2000",
                    pasif_aylik_net="1000", aktif_donem_sonu_yasi=60, bakiye_omur_yil="2")
        adjacent = [dict(baslangic="2023-01-01", bitis="2024-01-01", aylik_net="2000"),
                    dict(baslangic="2024-01-01", bitis="2025-01-01", aylik_net="3000")]
        r = is_goremezlik(**{**base, "gelir_donemleri": adjacent})
        self.assertEqual(len(r["bilinen_donem"]), 2)
        # Alanlar kırpılmamış girdiyle birebir (tutar hariç, para hesabı değil).
        for got, inp in zip(r["bilinen_donem"], adjacent):
            self.assertEqual(got["baslangic"], inp["baslangic"])
            self.assertEqual(got["bitis"], inp["bitis"])
            self.assertEqual(got["aylik_net"], inp["aylik_net"])
        # Dış kırpma: hesap 2024-06-01, ikinci dönem kırpılır; ilk dönem tam.
        r2 = is_goremezlik(**{**base, "hesap_tarihi": "2024-06-01", "bakiye_omur_yil": "1",
                              "gelir_donemleri": [dict(baslangic="2023-01-01", bitis="2024-01-01", aylik_net="2000"),
                                                  dict(baslangic="2024-01-01", bitis="2025-01-01", aylik_net="3000")]})
        self.assertEqual(r2["bilinen_donem"][0]["baslangic"], "2023-01-01")
        self.assertEqual(r2["bilinen_donem"][0]["bitis"], "2024-01-01")
        self.assertEqual(r2["bilinen_donem"][1]["baslangic"], "2024-01-01")
        self.assertEqual(r2["bilinen_donem"][1]["bitis"], "2024-06-01")  # kırpılmış bitiş
        # Destek: aynı bitişik dönemler.
        sup = dict(destek_cinsiyet="erkek", destek_dogum_tarihi="1990-01-01", olum_tarihi="2023-01-01",
                   hesap_tarihi="2025-01-01", son_aylik_net="2000", pasif_donem_destegi=False,
                   aktif_donem_sonu_yasi=60, bakiye_omur_yil="2",
                   hak_sahipleri=[dict(etiket="es", tip="es", cinsiyet="kadin", dogum_tarihi="1990-01-01",
                                       evlenme_ihtimali_orani=0)])
        rs = destekten_yoksun_kalma(**{**sup, "gelir_donemleri": adjacent})
        known = [d for d in rs["hak_sahipleri"][0]["dilimler"] if d["donem"] == "bilinen dönem"]
        self.assertEqual(len(known), 2)
        # Boşluk, örtüşme, yinelenen, ters sıra, sıfır uzunluk — her biri tam girdi ve kesin neden.
        for bad, reason in [
            ([dict(baslangic="2023-06-01", bitis="2025-01-01", aylik_net="2000")], "boşluk bırakıyor"),
            ([dict(baslangic="2023-01-01", bitis="2024-06-01", aylik_net="2000"),
              dict(baslangic="2024-01-01", bitis="2025-01-01", aylik_net="3000")], "çakışan"),
            ([dict(baslangic="2023-01-01", bitis="2024-01-01", aylik_net="2000"),
              dict(baslangic="2023-01-01", bitis="2024-01-01", aylik_net="3000")], "çakışan"),
            ([dict(baslangic="2024-01-01", bitis="2023-01-01", aylik_net="2000")], "başlangıcından sonra"),
            ([dict(baslangic="2023-01-01", bitis="2023-01-01", aylik_net="2000")], "başlangıcından sonra"),
        ]:
            with self.subTest(reason=reason):
                with self.assertRaisesRegex(InputError, reason):
                    is_goremezlik(**{**base, "gelir_donemleri": bad})

    def test_zero_length_known_period(self):
        # Aynı gün [] → hesap=kaza → boş liste geçerli.
        base = dict(cinsiyet="erkek", dogum_tarihi="1990-01-01", kaza_tarihi="2024-01-01",
                    hesap_tarihi="2024-01-01", surekli_maluliyet_orani="0.1", son_aylik_net="2000",
                    pasif_aylik_net="1000", aktif_donem_sonu_yasi=60, bakiye_omur_yil="2")
        r = is_goremezlik(**{**base, "gelir_donemleri": []})
        self.assertEqual(r["bilinen_donem"], [])
        with self.assertRaises(InputError):
            is_goremezlik(**{**base, "hesap_tarihi": "2024-01-02", "gelir_donemleri": []})
        sup = dict(destek_cinsiyet="erkek", destek_dogum_tarihi="1990-01-01", olum_tarihi="2024-01-01",
                   hesap_tarihi="2024-01-01", son_aylik_net="2000", pasif_donem_destegi=False,
                   hak_sahipleri=[dict(etiket="es", tip="es", cinsiyet="kadin", dogum_tarihi="1990-01-01")])
        r2 = destekten_yoksun_kalma(**{**sup, "gelir_donemleri": []})
        self.assertTrue(r2["hak_sahipleri"])
        with self.assertRaises(InputError):
            destekten_yoksun_kalma(**{**sup, "hesap_tarihi": "2024-01-02", "gelir_donemleri": []})

    def test_integer_boolean_and_null_boundaries(self):
        base = dict(cinsiyet="erkek", dogum_tarihi="1990-01-01", kaza_tarihi="2024-01-01",
                    hesap_tarihi="2026-01-01", surekli_maluliyet_orani="0.1", son_aylik_net="2000",
                    pasif_aylik_net="1000", aktif_donem_sonu_yasi=60, bakiye_omur_yil="2",
                    gelir_donemleri=[dict(baslangic="2024-01-01", bitis="2026-01-01", aylik_net="2000")])
        # Dört tam-sayı alanı: gecici_is_goremezlik_gun, aktif_donem_sonu_yasi, destek_gelir_baslangic_yasi, destek_bitis_yasi.
        for field, bad, fixture in [
            ("gecici_is_goremezlik_gun", "1.5", {**base}),
            ("aktif_donem_sonu_yasi", "60.5", {**base}),
        ]:
            with self.subTest(field=field):
                with self.assertRaisesRegex(InputError, f"{field} tam sayı olmalı"):
                    is_goremezlik(**{**fixture, field: bad})
        # destek_gelir_baslangic_yasi (yetişkin destek: kullanılmayan tam sayı doğrulaması).
        sup_adult = dict(destek_cinsiyet="erkek", destek_dogum_tarihi="1990-01-01", olum_tarihi="2024-01-01",
                         hesap_tarihi="2025-01-01", son_aylik_net="2000", pasif_donem_destegi=False,
                         gelir_donemleri=[dict(baslangic="2024-01-01", bitis="2025-01-01", aylik_net="2000")],
                         hak_sahipleri=[dict(etiket="es", tip="es", cinsiyet="kadin", dogum_tarihi="1990-01-01",
                                             evlenme_ihtimali_orani=0)])
        with self.assertRaisesRegex(InputError, "destek_gelir_baslangic_yasi tam sayı olmalı"):
            destekten_yoksun_kalma(**{**sup_adult, "destek_gelir_baslangic_yasi": "18.5"})
        # destek_bitis_yasi (yetişkin eş: kullanılmayan tam sayı doğrulaması; üst düzeyde değil).
        with self.assertRaisesRegex(InputError, "destek_bitis_yasi tam sayı olmalı"):
            destekten_yoksun_kalma(**{**sup_adult, "hak_sahipleri": [{**sup_adult["hak_sahipleri"][0], "destek_bitis_yasi": "60.5"}]})
        # destek_bitis_yasi (çocuk): kullanılan tam sayı.
        sup_child = {**sup_adult, "hak_sahipleri": [dict(etiket="cocuk", tip="cocuk", cinsiyet="erkek",
                                                         dogum_tarihi="2010-01-01", destek_bitis_yasi="18.5")]}
        with self.assertRaisesRegex(InputError, "destek_bitis_yasi tam sayı olmalı"):
            destekten_yoksun_kalma(**sup_child)
        # Bool alanları: string → InputError; gerçek bool → çalışır.
        for field, fixture, kwargs in [
            ("kaza_tarihinde_calisiyor", base, {}),
            ("varsayimsal", sup_adult, {"hak_sahipleri": sup_adult["hak_sahipleri"] + [
                dict(etiket="es_v", tip="es", cinsiyet="kadin", dogum_tarihi="1990-01-01",
                     varsayimsal="true", baslangic_tarihi="2026-01-01")]}),
            ("yuksek_ogrenim", sup_adult, {"hak_sahipleri": [dict(etiket="cocuk", tip="cocuk", cinsiyet="erkek",
                                                                  dogum_tarihi="2010-01-01", yuksek_ogrenim="true")]}),
            ("pasif_donem_destegi", sup_adult, {}),
        ]:
            with self.subTest(field=field):
                with self.assertRaisesRegex(InputError, f"{field} (true ya da false|zorunlu)"):
                    if field == "pasif_donem_destegi":
                        destekten_yoksun_kalma(**{**fixture, **kwargs, field: "true"})
                    else:
                        destekten_yoksun_kalma(**{**fixture, **kwargs}) if field != "kaza_tarihinde_calisiyor" else is_goremezlik(**{**fixture, **kwargs, field: "true"})
        # Varsayımsal gerçek bool ile baslangic_tarihi verilince çalışır (yalnız varsayımsal eş, gerçek eş yok).
        ok_hyp = destekten_yoksun_kalma(**{**sup_adult, "hak_sahipleri": [
            dict(etiket="es_v", tip="es", cinsiyet="kadin", dogum_tarihi="1990-01-01",
                 varsayimsal=True, baslangic_tarihi="2026-01-01")]})
        self.assertEqual(ok_hyp["hak_sahipleri"], [])  # yalnız varsayımsal → gerçek hak sahibi yok
        # pasif_donem_destegi verilmezse InputError (zorunlu).
        with self.assertRaisesRegex(InputError, "pasif_donem_destegi zorunlu"):
            destekten_yoksun_kalma(**{k: v for k, v in sup_adult.items() if k != "pasif_donem_destegi"})
        # Geçerli bool: kaza_tarihinde_calisiyor=True çalışır.
        self.assertTrue(is_goremezlik(**{**base, "kaza_tarihinde_calisiyor": True})["tazminat"])
        # Atlanan (verilmemiş) null pasif default aynı.
        args_null = dict(cinsiyet="erkek", dogum_tarihi="1990-01-01", kaza_tarihi="2024-01-01",
                         hesap_tarihi="2026-01-01", surekli_maluliyet_orani="0.10", son_aylik_net="28075.50",
                         pasif_aylik_net=None,
                         gelir_donemleri=[dict(baslangic="2024-01-01", bitis="2026-01-01", aylik_net="20000")])
        auto = is_goremezlik(**args_null)
        self.assertEqual(auto["tazminat"], is_goremezlik(**{**args_null, "pasif_aylik_net": "28075.50"})["tazminat"])

    def test_optional_boolean_null_defaults(self):
        def disability(**fields):
            return is_goremezlik(**{**IsGoremezlikTest.BASE, **fields})

        def support(**fields):
            spouse, child = DestekTest.BASE["hak_sahipleri"]
            return destekten_yoksun_kalma(**{**DestekTest.BASE, "hak_sahipleri": [spouse, {**child, **fields}]})

        for calculate, field in ((disability, "kaza_tarihinde_calisiyor"),
                                 (support, "varsayimsal"), (support, "yuksek_ogrenim")):
            expected = calculate()
            for value in (None, False, "true", 1, 0, ""):
                with self.subTest(field=field, value=value):
                    if value is None or value is False:
                        self.assertEqual(calculate(**{field: value}), expected)
                    else:
                        with self.assertRaisesRegex(InputError, f"{field} true ya da false"):
                            calculate(**{field: value})

    def test_deduction_label_boundaries(self):
        base = dict(destek_cinsiyet="erkek", destek_dogum_tarihi="1990-01-01", olum_tarihi="2024-01-01",
                    hesap_tarihi="2025-01-01", son_aylik_net="2000", pasif_donem_destegi=False,
                    gelir_donemleri=[dict(baslangic="2024-01-01", bitis="2025-01-01", aylik_net="2000")],
                    hak_sahipleri=[dict(etiket="es", tip="es", cinsiyet="kadin", dogum_tarihi="1990-01-01",
                                        evlenme_ihtimali_orani=0)])
        # Her iki harita için bilinmeyen etiket → InputError.
        for field in ("sgk_pesin_sermaye_degeri", "onceki_odemeler_guncel"):
            with self.subTest(field=field):
                with self.assertRaisesRegex(InputError, f"{field}: yalnız gerçek hak sahibi etiketleri"):
                    destekten_yoksun_kalma(**{**base, field: {"yok": "100"}})
        # Bozuk (bool değerli) harita → InputError (nesne değil).
        for field in ("sgk_pesin_sermaye_degeri", "onceki_odemeler_guncel"):
            with self.subTest(field=field, bad="bool"):
                with self.assertRaisesRegex(InputError, "nesnesi olmalı"):
                    destekten_yoksun_kalma(**{**base, field: False})
        # None default → boş harita gibi davranır (hata yok).
        ok_none = destekten_yoksun_kalma(**{**base, "sgk_pesin_sermaye_degeri": None, "onceki_odemeler_guncel": None})
        self.assertTrue(ok_none["hak_sahipleri"])
        # Varsayımsal çocuk eklemeden önce geçerli hyp success.
        sup_hyp = {**base, "hak_sahipleri": base["hak_sahipleri"] + [
            dict(etiket="cocuk_v", tip="cocuk", cinsiyet="erkek", dogum_tarihi="2010-01-01",
                 varsayimsal=True, baslangic_tarihi="2026-01-01")]}
        r = destekten_yoksun_kalma(**sup_hyp)
        self.assertEqual([p["etiket"] for p in r["hak_sahipleri"]], ["es"])
        # Varsayımsal etiketle sgk → InputError (yalnız gerçek etiket).
        with self.assertRaisesRegex(InputError, "yalnız gerçek hak sahibi etiketleri"):
            destekten_yoksun_kalma(**{**sup_hyp, "sgk_pesin_sermaye_degeri": {"cocuk_v": "50"}})
        # Varsayımsal etiketle onceki_odemeler → InputError (SGK ile aynı kural).
        with self.assertRaisesRegex(InputError, "yalnız gerçek hak sahibi etiketleri"):
            destekten_yoksun_kalma(**{**sup_hyp, "onceki_odemeler_guncel": {"cocuk_v": "50"}})
        # Geçerli gerçek etiketle kesin indirim uygulanır.
        r2 = destekten_yoksun_kalma(**{**base, "sgk_pesin_sermaye_degeri": {"es": "100"},
                                       "onceki_odemeler_guncel": {"es": "50"}})
        steps = r2["hak_sahipleri"][0]["indirimler"]
        self.assertLess(D(steps[-1]["tutar"]), D(steps[0]["tutar"]))

    def test_passive_wage_lookup_boundaries(self):
        from unittest.mock import patch
        from actuaryllm_mcp.tazminat import _wage_rows, asgari_ucret
        last_day = _wage_rows()[-1]["_b"]
        after_last = (last_day + timedelta(days=1)).isoformat()
        # Tablo dışı hesap tarihi, pasif segment yok (kısa ömür) → tablo aranmaz.
        base = dict(cinsiyet="erkek", dogum_tarihi="1990-01-01", kaza_tarihi=last_day.isoformat(),
                    hesap_tarihi=after_last, surekli_maluliyet_orani="0.1", son_aylik_net="2000",
                    aktif_donem_sonu_yasi=60, bakiye_omur_yil="1",
                    gelir_donemleri=[dict(baslangic=last_day.isoformat(), bitis=after_last, aylik_net="2000")])
        with patch("actuaryllm_mcp.tazminat._wage_at", side_effect=AssertionError("passive wage lookup")):
            r = is_goremezlik(**{**base, "pasif_aylik_net": None})
            self.assertFalse(any("asgari ücret" in n for n in r["varsayimlar"]))
        # Pasif gerekli ama tablo dışı → InputError (aktif yaş 60, uzun ömür).
        with self.assertRaises(InputError):
            is_goremezlik(**{**base, "bakiye_omur_yil": "40", "pasif_aylik_net": None})
        # 2021 pasif AGİ hatası.
        with self.assertRaises(InputError):
            is_goremezlik(cinsiyet="erkek", dogum_tarihi="1990-01-01", kaza_tarihi="2020-01-01",
                          hesap_tarihi="2021-06-01", surekli_maluliyet_orani="0.1", son_aylik_net="2000",
                          aktif_donem_sonu_yasi=60, bakiye_omur_yil="40",
                          gelir_donemleri=[dict(baslangic="2020-01-01", bitis="2021-06-01", aylik_net="2000")],
                          pasif_aylik_net=None)
        # 2026: pasif null vs açık mevcut ücret aynı.
        args = dict(cinsiyet="erkek", dogum_tarihi="1990-01-01", kaza_tarihi="2024-01-01",
                    hesap_tarihi="2026-01-01", surekli_maluliyet_orani="0.10", son_aylik_net="28075.50",
                    gelir_donemleri=[dict(baslangic="2024-01-01", bitis="2026-01-01", aylik_net="20000")])
        auto = is_goremezlik(**args)
        self.assertEqual(auto["tazminat"], is_goremezlik(**{**args, "pasif_aylik_net": "28075.50"})["tazminat"])
        # Destek: pasif false → tablo aranmaz (uzun ömür olsa bile).
        sup = dict(destek_cinsiyet="erkek", destek_dogum_tarihi="1990-01-01", olum_tarihi="2024-01-01",
                   hesap_tarihi="2025-01-01", son_aylik_net="2000", pasif_donem_destegi=False,
                   aktif_donem_sonu_yasi=60, bakiye_omur_yil="40",
                   gelir_donemleri=[dict(baslangic="2024-01-01", bitis="2025-01-01", aylik_net="2000")],
                   hak_sahipleri=[dict(etiket="es", tip="es", cinsiyet="kadin", dogum_tarihi="1990-01-01",
                                       evlenme_ihtimali_orani=0)])
        with patch("actuaryllm_mcp.tazminat._wage_at", side_effect=AssertionError("passive wage lookup")):
            r2 = destekten_yoksun_kalma(**sup)
            self.assertFalse(any("asgari ücret" in n for n in r2["varsayimlar"]))
        # Destek: pasif true + kısa ömür → gerçek hak sahibi pasif dilimi yok → tablo aranmaz.
        sup_short = {**sup, "pasif_donem_destegi": True, "bakiye_omur_yil": "1"}
        with patch("actuaryllm_mcp.tazminat._wage_at", side_effect=AssertionError("passive wage lookup")):
            r3 = destekten_yoksun_kalma(**sup_short)
            self.assertFalse(any("asgari ücret" in n for n in r3["varsayimlar"]))
        # Destek: pasif true + yalnız gerçek çocuk (genç yetişkin, aktif öncesi biter) → tablo aranmaz.
        sup_child_only = {**sup, "pasif_donem_destegi": True, "bakiye_omur_yil": "40",
                          "hak_sahipleri": [dict(etiket="cocuk", tip="cocuk", cinsiyet="erkek",
                                                 dogum_tarihi="2010-01-01")]}
        with patch("actuaryllm_mcp.tazminat._wage_at", side_effect=AssertionError("passive wage lookup")):
            r4 = destekten_yoksun_kalma(**sup_child_only)
            self.assertFalse(any("asgari ücret" in n for n in r4["varsayimlar"]))
        # Destek: uzun ömür ve eş için pasif dönem geliri gerekli.
        sup_long = {**sup, "pasif_donem_destegi": True, "bakiye_omur_yil": "40"}
        with self.assertRaises(InputError):
            destekten_yoksun_kalma(**{**sup_long, "hesap_tarihi": after_last,
                                      "gelir_donemleri": [dict(baslangic="2024-01-01", bitis=after_last, aylik_net="2000")]})

        # Hesap günü 2027'ye geçince bilinen dönemin son ücreti 2026'da kalır.
        periods = asgari_ucret(baslangic="2024-01-01", bitis="2027-01-01")["gelir_donemleri"]
        for calculate, inputs, field in ((is_goremezlik, args, "tazminat"),
                                         (destekten_yoksun_kalma, sup_long, "toplam_tazminat")):
            with self.subTest(tool=calculate.__name__):
                case = {**inputs, "hesap_tarihi": "2027-01-01", "gelir_donemleri": periods}
                auto = calculate(**case)
                explicit = calculate(**case, pasif_aylik_net="36521.10")
                self.assertTrue(any("36521.10" in note for note in auto["varsayimlar"]))
                self.assertEqual(auto[field], explicit[field])

    def test_assumptions_distinguish_calendar_age_and_trh_year(self):
        is_r = is_goremezlik(cinsiyet="erkek", dogum_tarihi="1990-01-01", kaza_tarihi="2024-01-01",
                             hesap_tarihi="2026-01-01", surekli_maluliyet_orani="0.10", son_aylik_net="22000",
                             pasif_aylik_net="22000",
                             gelir_donemleri=[dict(baslangic="2024-01-01", bitis="2026-01-01", aylik_net="20000")])
        notes = is_r["varsayimlar"]
        self.assertTrue(any("18 yaş eşiği tamamlanmış takvim yaşıyla" in n for n in notes))
        self.assertTrue(any("TRH 2010 kesirli yaşı için yıl 365,25" in n for n in notes))
        self.assertTrue(any("Süre hesabında yıl 365 gün" in n for n in notes))
        self.assertFalse(any("Yıl 365 gün, yaş 365,25 gün kabul edildi" in n for n in notes))
        sup_r = destekten_yoksun_kalma(destek_cinsiyet="erkek", destek_dogum_tarihi="1990-01-01",
                                       olum_tarihi="2024-01-01", hesap_tarihi="2025-01-01",
                                       son_aylik_net="20000", pasif_donem_destegi=False,
                                       gelir_donemleri=[dict(baslangic="2024-01-01", bitis="2025-01-01", aylik_net="20000")],
                                       hak_sahipleri=[dict(etiket="es", tip="es", cinsiyet="kadin",
                                                           dogum_tarihi="1990-01-01", evlenme_ihtimali_orani=0)])
        sup_notes = sup_r["varsayimlar"]
        self.assertTrue(any("18 yaş eşiği tamamlanmış takvim yaşıyla" in n for n in sup_notes))
        self.assertTrue(any("TRH 2010 kesirli yaşı için yıl 365,25" in n for n in sup_notes))

    def test_existing_synthetic_amounts_and_reductions_unchanged(self):
        r = is_goremezlik(**{**_regression_base(), **_regression_is_extras()})
        steps = [s["tutar"] for s in r["indirimler"]]
        self.assertEqual(steps, ["3600.00", "1800.00", "1440.00", "1080.00", "1030.00", "960.00"])
        self.assertEqual(r["tazminat"], "960.00")
        self.assertEqual([s["adim"] for s in r["indirimler"]],
                         ["gerçek zarar", "sorumlu tarafın kusur oranı (0.5)", "hatır taşıması indirimi (0.2)",
                          "müterafik kusur indirimi (0.25)", "− rücuya tabi SGK peşin sermaye değeri",
                          "− güncellenmiş önceki ödemeler"])
        r2 = destekten_yoksun_kalma(**{**_regression_base(), **_regression_support_extras()})
        spouse = r2["hak_sahipleri"][0]
        steps2 = [s["tutar"] for s in spouse["indirimler"]]
        self.assertEqual(steps2, ["18000.00", "9000.00", "7200.00", "5400.00", "5000.00", "4800.00"])
        self.assertEqual(r2["toplam_tazminat"], "4800.00")

    def test_date_replace_overflow_raises_input_error(self):
        # date.replace yıl taşması → OverflowError → InputError (decorator).
        # 9950-01-01 doğum, 9985-01-01 kaza, 9986-01-01 hesap; aktif 60 → 10010 > 9999.
        with self.assertRaisesRegex(InputError, "aralığının dışında"):
            is_goremezlik(cinsiyet="erkek", dogum_tarihi="9950-01-01", kaza_tarihi="9985-01-01",
                          hesap_tarihi="9986-01-01", surekli_maluliyet_orani="0.1", son_aylik_net="2000",
                          pasif_aylik_net="1000", aktif_donem_sonu_yasi=60, bakiye_omur_yil="2",
                          gelir_donemleri=[dict(baslangic="9985-01-01", bitis="9986-01-01", aylik_net="2000")])


class OdemeGuncelleTest(unittest.TestCase):
    def test_single_and_piecewise_rates_and_compensation_chaining(self):
        # 2024-01-01 -> 2024-06-01 (152 gün @ %9) + 2024-06-01 -> 2025-01-01 (214 gün @ %24), toplam 366 gün (2024 artık yıl)
        periods = [
            {"baslangic": "2020-01-01", "bitis": "2024-06-01", "yillik_faiz_orani": "0.09"},
            {"baslangic": "2024-06-01", "bitis": "2026-01-01", "yillik_faiz_orani": "0.24"},
        ]
        r = odeme_guncelle(
            hesap_tarihi="2025-01-01",
            odemeler=[
                {"etiket": "es", "odeme_tarihi": "2024-01-01", "tutar": "100000", "oran_donemleri": periods},
                {"etiket": "cocuk1", "odeme_tarihi": "2024-07-04", "tutar": "50000", "yillik_faiz_orani": "0.24"},
            ],
        )
        expected_es_int = (D("100000") * (D("0.09") * 152 + D("0.24") * 214) / 365).quantize(D("0.01"))
        expected_kid_int = (D("50000") * D("0.24") * 181 / 365).quantize(D("0.01"))
        self.assertEqual(r["odemeler"][0]["faiz"], str(expected_es_int))
        self.assertEqual(r["odemeler"][1]["faiz"], str(expected_kid_int))
        self.assertEqual(r["toplam_anapara"], "150000.00")
        self.assertEqual(r["toplam_faiz"], str(expected_es_int + expected_kid_int))
        self.assertEqual(r["etiket_toplamlari"]["es"], str(D("100000.00") + expected_es_int))
        # Çıktı doğrudan destekten_yoksun_kalma.onceki_odemeler_guncel alanına beslenebilir.
        sup = destekten_yoksun_kalma(
            destek_cinsiyet="erkek", destek_dogum_tarihi="1990-01-01", olum_tarihi="2024-01-01",
            hesap_tarihi="2025-01-01", son_aylik_net="40000", pasif_donem_destegi=False,
            gelir_donemleri=[{"baslangic": "2024-01-01", "bitis": "2025-01-01", "aylik_net": "40000"}],
            hak_sahipleri=[
                {"etiket": "es", "tip": "es", "cinsiyet": "kadin", "dogum_tarihi": "1992-01-01"},
                {"etiket": "cocuk1", "tip": "cocuk", "cinsiyet": "erkek", "dogum_tarihi": "2018-01-01"},
            ],
            onceki_odemeler_guncel=r["etiket_toplamlari"],
        )
        self.assertIn("toplam_tazminat", sup)

    def test_invalid_odeme_guncelle_inputs_rejected(self):
        base = {"hesap_tarihi": "2025-01-01"}
        for bad in (
            {**base, "odemeler": []},
            {**base, "yillik_gun": 362, "odemeler": [{"odeme_tarihi": "2024-01-01", "tutar": "100", "yillik_faiz_orani": "0.1"}]},
            {**base, "odemeler": [{"odeme_tarihi": "2025-01-02", "tutar": "100", "yillik_faiz_orani": "0.1"}]},
            {**base, "odemeler": [{"odeme_tarihi": "2024-01-01", "tutar": "0", "yillik_faiz_orani": "0.1"}]},
            {**base, "odemeler": [{"odeme_tarihi": "2024-01-01", "tutar": "100"}]},  # ne oran ne dönem
            {**base, "odemeler": [{"odeme_tarihi": "2024-01-01", "tutar": "100", "yillik_faiz_orani": "0.1",
                                   "oran_donemleri": [{"baslangic": "2024-01-01", "bitis": "2025-01-01", "yillik_faiz_orani": "0.1"}]}]},
            {**base, "odemeler": [{"odeme_tarihi": "2024-01-01", "tutar": "100",
                                   "oran_donemleri": [{"baslangic": "2024-02-01", "bitis": "2025-01-01", "yillik_faiz_orani": "0.1"}]}]},
        ):
            with self.assertRaises(InputError):
                odeme_guncelle(**bad)


class KanuniFaizTest(unittest.TestCase):
    # TCMB "Reeskont ve Avans Faiz Oranları" tablosu (yürürlük günü, reeskont %), 2026-12-24'te okundu.
    TCMB = [("1999-12-30", "60"), ("2002-05-17", "55"), ("2003-06-14", "50"), ("2003-10-08", "43"), ("2004-06-15", "38"),
            ("2005-01-13", "32"), ("2025-09-17", "41.25"), ("2025-12-20", "38.75"), ("2026-12-17", "36.75")]

    def _reeskont(self, day):
        return D([rate for start, rate in self.TCMB if start <= day][-1])

    def test_table_is_contiguous_sourced_and_follows_the_reeskont_rule(self):
        from actuaryllm_mcp.tazminat import _json_table
        rows = _json_table("kanuni_faiz.json")["rows"]
        self.assertEqual((rows[0]["baslangic"], rows[-1]["bitis"]), ("2000-01-01", "2026-12-31"))
        for a, b in zip(rows, rows[1:]):
            self.assertEqual(date.fromisoformat(a["bitis"]) + timedelta(days=1), date.fromisoformat(b["baslangic"]))
        for r in rows:
            self.assertTrue(r["dayanak"])
            self.assertTrue(r["kaynak_url"].startswith("https://www.resmigazete.gov.tr/"))
            if r["reeskont_tarihi"] is None:
                continue
            year = int(r["baslangic"][:4])
            december, june = self._reeskont(f"{year - 1}-12-31"), self._reeskont(f"{year}-06-30")
            second_half = r["baslangic"][5:] >= "07-01"
            base = june if second_half and abs(june - december) >= 5 else december
            factor = D("0.8") if r["baslangic"] >= "2026-07-31" else D(1)
            self.assertEqual(D(r["reeskont_orani"]) * 100, base, r["baslangic"])
            self.assertEqual(D(r["yillik_faiz_orani"]) * 100, base * factor, r["baslangic"])

    def test_statutory_rates_split_at_change_dates_and_match_manual_periods(self):
        pay = {"odeme_tarihi": "2024-01-01", "tutar": "100000"}
        auto = odeme_guncelle(hesap_tarihi="2027-01-01", odemeler=[{**pay, "kanuni_faiz": True}])
        manual = odeme_guncelle(hesap_tarihi="2027-01-01", odemeler=[{**pay, "kanuni_faiz": False, "oran_donemleri": [
            {"baslangic": "2024-01-01", "bitis": "2024-06-01", "yillik_faiz_orani": "0.09"},
            {"baslangic": "2024-06-01", "bitis": "2026-07-31", "yillik_faiz_orani": "0.24"},
            {"baslangic": "2026-07-31", "bitis": "2027-01-01", "yillik_faiz_orani": "0.31"}]}])
        # 152 gün %9 + 790 gün %24 + 154 gün %31 = 68772,60 (toplam bir kez yuvarlanır; dilimlerin yuvarlanmış toplamı 1 kuruş fazladır)
        self.assertEqual(auto["toplam_faiz"], "68772.60")
        self.assertEqual(auto["toplam_faiz"], manual["toplam_faiz"])
        self.assertEqual([(s["baslangic"], s["gun"], s["yillik_faiz_orani"]) for s in auto["odemeler"][0]["dilimler"]],
                         [("2024-01-01", 152, "0.09"), ("2024-06-01", 790, "0.24"), ("2026-07-31", 154, "0.31")])
        self.assertTrue(all("dayanak" in s for s in auto["odemeler"][0]["dilimler"]))
        self.assertFalse(any("dayanak" in s for s in manual["odemeler"][0]["dilimler"]))
        self.assertFalse(any("kullanıcı girdisidir" in n for n in auto["varsayimlar"]))
        self.assertTrue(any("kullanıcı girdisidir" in n for n in manual["varsayimlar"]))

    def test_uncovered_dates_and_mixed_options_are_rejected(self):
        for hesap, item in (
            ("2027-01-02", {"odeme_tarihi": "2026-12-01", "kanuni_faiz": True}),   # 2027 oranı açıklanmadı
            ("2001-01-01", {"odeme_tarihi": "1999-12-31", "kanuni_faiz": True}),
            ("2026-01-01", {"odeme_tarihi": "2025-01-01", "kanuni_faiz": True, "yillik_faiz_orani": "0.24"}),
            ("2026-01-01", {"odeme_tarihi": "2025-01-01", "kanuni_faiz": False}),
            ("2026-01-01", {"odeme_tarihi": "2025-01-01", "kanuni_faiz": "true"}),
        ):
            with self.assertRaises(InputError):
                odeme_guncelle(hesap_tarihi=hesap, odemeler=[{**item, "tutar": "100"}])


class PoliceTeminatLimitiTest(unittest.TestCase):
    def test_per_person_cap_and_exact_cent_garame_allocation(self):
        # 3 eşit hak sahibi, kalan kaza limiti 100.00 TL → 33.34 + 33.33 + 33.33 = 100.00 (kuruş farkı yok)
        r = police_teminat_limiti(
            talepler=[
                {"etiket": "es", "tutar": "100"},
                {"etiket": "cocuk1", "tutar": "100"},
                {"etiket": "cocuk2", "tutar": "100"},
            ],
            kisi_basi_limit="80",
            kaza_basi_limit="120",
            onceki_limit_kullanim="20",
        )
        self.assertTrue(r["garame_uygulandi"])
        self.assertEqual(r["kalan_kaza_limiti"], "100.00")
        self.assertEqual(r["toplam_sigortaci_odemesi"], "100.00")
        self.assertEqual(r["toplam_asan_bakiye"], "200.00")
        pays = [D(h["sigortaci_odemesi"]) for h in r["hak_sahipleri"]]
        self.assertEqual(sum(pays), D("100.00"))
        self.assertEqual(sorted(pays), [D("33.33"), D("33.33"), D("33.34")])

    def test_no_garame_when_within_aggregate_and_deductible_applied(self):
        r = police_teminat_limiti(
            talepler=[{"etiket": "zarar_goren", "tutar": "250000"}],
            kisi_basi_limit="500000",
            muafiyet="10000",
        )
        self.assertFalse(r["garame_uygulandi"])
        self.assertIsNone(r["kalan_kaza_limiti"])
        self.assertEqual(r["toplam_sigortaci_odemesi"], "240000.00")
        self.assertEqual(r["toplam_asan_bakiye"], "10000.00")

    def test_invalid_limit_inputs_rejected(self):
        for bad in (
            {"talepler": []},
            {"talepler": [{"etiket": "a", "tutar": "100"}]},  # limit yok
            {"talepler": [{"etiket": "a", "tutar": "100"}, {"etiket": "a", "tutar": "50"}], "kisi_basi_limit": "100"},
            {"talepler": [{"etiket": "a", "tutar": "100"}], "kisi_basi_limit": "100", "onceki_limit_kullanim": "10"},
        ):
            with self.assertRaises(InputError):
                police_teminat_limiti(**bad)


if __name__ == "__main__":
    unittest.main()
