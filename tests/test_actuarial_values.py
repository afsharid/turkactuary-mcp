"""12 aktüerya aracının sayısal sonuç testleri.

Beklenen değerler araç kodundan değil, her testin yorumundaki elle hesaptan gelir. Girdiler, ara adımlar elle
izlenebilsin diye seçilmiştir (ör. 1,1² = 1,21 olduğundan 1210 tutarı iki dönem iskontoyla 1000 olur).
"""
import sys
import unittest
from decimal import Decimal
from math import log
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "src"))
from actuaryllm.tools import invoke_tool  # noqa: E402


class ValueTestCase(unittest.TestCase):
    def call(self, name, **arguments):
        return invoke_tool(name, arguments, include_extended=True)

    def near(self, actual, expected, tolerance="1e-9"):
        """Ondalık metin sonucu, elle bulunan değerle karşılaştırır (liste ve sözlük iç içe olabilir)."""
        if isinstance(expected, dict):
            self.assertEqual(set(actual), set(expected))
            for key in expected:
                with self.subTest(key=key):
                    self.near(actual[key], expected[key], tolerance)
        elif isinstance(expected, list):
            self.assertEqual(len(actual), len(expected))
            for index, (a, e) in enumerate(zip(actual, expected)):
                with self.subTest(index=index):
                    self.near(a, e, tolerance)
        else:
            self.assertLessEqual(abs(Decimal(actual) - Decimal(expected)), Decimal(tolerance), f"{actual} != {expected}")


class LifeAndAnnuityValueTest(ValueTestCase):
    def test_annuity(self):
        # i = 0,10; ödeme 1331 = 1000 × 1,1³.
        # Dönem sonu: 1331/1,1 + 1331/1,21 + 1331/1,331 = 1210 + 1100 + 1000 = 3310.
        # Dönem başı: 1331 + 1210 + 1100 = 3641 (= 3310 × 1,1).
        self.near(self.call("annuity", payment="1331", rate="0.10", periods=3)["present_value"], "3310")
        self.near(self.call("annuity", payment="1331", rate="0.10", periods=3, timing="due")["present_value"], "3641")
        # i = 0: iskonto yok, 5 × 100 = 500.
        self.near(self.call("annuity", payment="100", rate="0", periods=5)["present_value"], "500")

    def test_life_insurance_pv(self):
        # 1. dönem ölümü: 0,1 × 1210/1,1 = 110. 2. dönem ölümü: 0,9 × 0,2 × 1210/1,21 = 180. Toplam 290.
        # Dönem sonunda yaşama olasılığı: 0,9 × 0,8 = 0,72; hayatta kalana ödeme yok.
        out = self.call("life_insurance_pv", qx=["0.1", "0.2"], benefit="1210", rate="0.10")
        self.near(out["present_value"], "290")
        self.near(out["terminal_survival_probability"], "0.72")

    def test_life_annuity_pv(self):
        # Dönem sonu: 0,9 × 1210/1,1 + 0,72 × 1210/1,21 = 990 + 720 = 1710; beklenen ödeme 0,9 + 0,72 = 1,62.
        # Dönem başı: 1210 + 0,9 × 1210/1,1 = 1210 + 990 = 2200; beklenen ödeme 1 + 0,9 = 1,9.
        # Sağlama, A = v·ä − a: 2200/1,1 − 1710 = 290; test_life_insurance_pv sonucuyla aynı.
        for timing, value, count in (("immediate", "1710", "1.62"), ("due", "2200", "1.9")):
            with self.subTest(timing=timing):
                out = self.call("life_annuity_pv", qx=["0.1", "0.2"], payment="1210", rate="0.10", timing=timing)
                self.near(out["present_value"], value)
                self.near(out["expected_payment_count"], count)
                self.near(out["terminal_survival_probability"], "0.72")

    def test_life_cashflow_projection(self):
        # Dönem 1: başta 1; ölüm 0,1; iptal (1 − 0,1) × 0,1 = 0,09; kalan 0,81.
        # Dönem 2: başta 0,81; ölüm 0,81 × 0,2 = 0,162; iptal (0,81 − 0,162) × 0,5 = 0,324; kalan 0,324.
        out = self.call("life_cashflow_projection", qx=["0.1", "0.2"], lapse=["0.1", "0.5"], rate="0.10",
                        premium="121", expense_per_policy="11", death_benefit="1210",
                        surrender_value=["110", "242"], maturity_benefit="2420")
        self.near(out["periods"], [
            {"period": 1, "in_force_start": "1", "premium": "121", "expense": "11", "deaths": "0.1",
             "death_outgo": "121", "lapses": "0.09", "surrender_outgo": "9.9"},
            {"period": 2, "in_force_start": "0.81", "premium": "98.01", "expense": "8.91", "deaths": "0.162",
             "death_outgo": "196.02", "lapses": "0.324", "surrender_outgo": "78.408", "maturity_outgo": "784.08"},
        ])
        self.near(out["terminal_in_force"], "0.324")
        self.near(out["present_values"], {
            "premiums": "210.1",        # 121 + 98,01/1,1 = 121 + 89,1
            "expenses": "19.1",         # 11 + 8,91/1,1 = 11 + 8,1
            "death_benefits": "272",    # 121/1,1 + 196,02/1,21 = 110 + 162
            "surrenders": "73.8",       # 9,9/1,1 + 78,408/1,21 = 9 + 64,8
            "maturity": "648",          # 784,08/1,21
        })
        # Çıkışlar 19,1 + 272 + 73,8 + 648 = 1012,9; prim düşülünce 1012,9 − 210,1 = 802,8.
        self.near(out["net_present_value"], "802.8")


class NonLifeValueTest(ValueTestCase):
    def test_bornhuetter_ferguson(self):
        # Faktörler: (150+180)/(100+120) = 1,5 ve 180/150 = 1,2. Beklenen nihai hasar: 300×0,6 = 180, 400×0,6 = 240,
        # 450×0,8 = 360. Rezerv = beklenen × (1 − 1/CDF); nihai = son gözlem + rezerv.
        args = {"triangle": [["100", "150", "180"], ["120", "180"], ["210"]], "basis": "paid",
                "earned_premiums": ["300", "400", "450"], "expected_loss_ratios": ["0.6", "0.6", "0.8"]}
        out = self.call("bornhuetter_ferguson", **args)
        self.near(out["development_factors"], ["1.5", "1.2"])
        self.near(out["expected_ultimate_by_origin"], ["180", "240", "360"])
        # CDF gelişim yaşına göre 1,8 / 1,2 / 1; en eski yıl son yaştadır (CDF 1). Yıla göre rezerv: 0; 240 × 0,2/1,2 = 40; 360 × 0,8/1,8 = 160.
        self.near(out["age_to_ultimate"], ["1.8", "1.2", "1"])
        self.near(out["reserve_by_origin"], ["0", "40", "160"])
        self.near(out["ultimate_by_origin"], ["180", "220", "370"])
        self.near(out["total_reserve"], "200")
        self.near(out["total_ultimate"], "770")
        # Kuyruk 1,25: yaşa göre CDF 2,25 / 1,5 / 1,25. Yıla göre gelişmemiş pay 0,2 / 1/3 / 5/9; rezerv 36 / 80 / 200.
        out = self.call("bornhuetter_ferguson", **args, tail_factor="1.25")
        self.near(out["age_to_ultimate"], ["2.25", "1.5", "1.25"])
        self.near(out["unemerged_fraction_by_origin"], ["0.2", "0.3333333333", "0.5555555556"])
        self.near(out["reserve_by_origin"], ["36", "80", "200"])
        self.near(out["ultimate_by_origin"], ["216", "260", "410"])
        self.near(out["total_reserve"], "316")
        self.near(out["total_ultimate"], "886")

    def test_portfolio_metrics(self):
        # Frekans 10/200 = 0,05; şiddet 50000/10 = 5000; saf prim 50000/200 = 250 (= 0,05 × 5000); H/P 50000/80000 = 0,625.
        out = self.call("portfolio_metrics", exposure="200", claim_count=10, total_loss="50000", earned_premium="80000")
        self.near(out, {"frequency": "0.05", "average_severity": "5000", "pure_premium": "250", "loss_ratio": "0.625"})
        # Hasar yoksa ortalama şiddet tanımsızdır.
        out = self.call("portfolio_metrics", exposure="200", claim_count=0, total_loss="0", earned_premium="80000")
        self.assertIsNone(out["average_severity"])
        self.near(out["pure_premium"], "0")

    def test_combined_ratio(self):
        # Hasar (600 + 50)/1000 = 0,65; gider (150 + 100)/1000 = 0,25; bileşik 0,90.
        out = self.call("combined_ratio", incurred_losses="600", loss_adjustment_expenses="50", acquisition_costs="150",
                        other_expenses="100", earned_premium="1000")
        self.near(out, {"loss_ratio_incl_lae": "0.65", "expense_ratio": "0.25", "combined_ratio": "0.9"})

    def test_xl_layer_recovery(self):
        # 200 xs 100. 80 → 0 (saklama altı); 150 → 50; 400 → 300, limitle 200; 350 → 200; 300 → 200. Toplam 650.
        # Brüt 80 + 150 + 400 + 350 + 300 = 1280; net 1280 − 650 = 630.
        args = {"losses": ["80", "150", "400", "350", "300"], "retention": "100", "limit": "200"}
        out = self.call("xl_layer_recovery", **args)
        self.near(out["recovery_by_loss"], ["0", "50", "200", "200", "200"])
        self.near([out["total_recovery"], out["gross_losses"], out["net_retained"]], ["650", "1280", "630"])
        self.assertIsNone(out["aggregate_cover"])
        # 1 yenileme: yıllık teminat 200 × 2 = 400. 0 + 50 + 200 = 250; dördüncü olaya 150 kalır, beşinciye 0.
        out = self.call("xl_layer_recovery", **args, reinstatements=1)
        self.near(out["recovery_by_loss"], ["0", "50", "200", "150", "0"])
        self.near([out["total_recovery"], out["net_retained"]], ["400", "880"])
        self.near([out["aggregate_cover"], out["aggregate_remaining"]], ["400", "0"])
        # 3 yenileme: teminat 800, tahsilat 650, kalan 150.
        out = self.call("xl_layer_recovery", **args, reinstatements=3)
        self.near([out["total_recovery"], out["aggregate_remaining"]], ["650", "150"])

    def test_credibility_estimate(self):
        # Z = 300/(300 + 100) = 0,75; tahmin 0,75 × 120 + 0,25 × 80 = 90 + 20 = 110.
        out = self.call("credibility_estimate", observed_mean="120", exposure_units="300", prior_mean="80", k="100")
        self.near([out["credibility_factor"], out["estimate"]], ["0.75", "110"])
        # Deneyim yoksa Z = 0 ve tahmin önsel ortalamadır.
        out = self.call("credibility_estimate", observed_mean="120", exposure_units="0", prior_mean="80", k="100")
        self.near([out["credibility_factor"], out["estimate"]], ["0", "80"])

    def test_earned_exposure(self):
        # Dönem 2026 (bitiş günü hariç). Tam yıl 365; Oca–Haz 31+28+31+30+31+30 = 181; Eki–Ara 31+30+31 = 92;
        # 1 Mart'ta başlayıp 20 Mart'ta iptal 19; 2025'te biten poliçe 0. Toplam 657 gün = 657/365 = 1,8 yıl.
        out = self.call("earned_exposure", period_start="2026-01-01", period_end="2027-01-01", days_per_year=365, policies=[
            {"start": "2026-01-01", "end": "2027-01-01"}, {"start": "2025-07-01", "end": "2026-07-01"},
            {"start": "2026-10-01", "end": "2027-10-01"}, {"start": "2026-03-01", "end": "2026-03-20"},
            {"start": "2025-01-01", "end": "2026-01-01"}])
        self.assertEqual(out["days_by_policy"], [365, 181, 92, 19, 0])
        self.assertEqual(out["earned_days"], 657)
        self.near(out["earned_exposure_years"], "1.8")
        # Artık yıl: Şubat 2028, 29 gündür.
        out = self.call("earned_exposure", period_start="2028-02-01", period_end="2028-03-01", days_per_year=366,
                        policies=[{"start": "2028-01-01", "end": "2029-01-01"}])
        self.assertEqual(out["earned_days"], 29)


class GlmValueTest(ValueTestCase):
    def test_poisson_glm_one_factor(self):
        # Tek faktörde en çok olabilirlik tahmini, seviyenin toplam hasar / toplam maruziyetidir.
        # A: (8 + 22)/(100 + 200) = 0,10. B: (30 + 50)/(100 + 300) = 0,20. Göreli katsayı 2.
        # (Satır frekanslarının düz ortalaması A için 0,095 verirdi; maruziyet ofseti böylece sınanır.)
        rows = [{"levels": {"bolge": level}, "exposure": e, "claims": y}
                for level, e, y in (("A", "100", 8), ("A", "200", 22), ("B", "100", 30), ("B", "300", 50))]
        out = self.call("poisson_glm", rows=rows, factors=["bolge"])
        self.near(out["base_frequency"], "0.1")
        self.near(out["relativities"], {"bolge=B": "2"})
        self.near(out["coefficients"], {"(intercept)": log(0.1), "bolge=B": log(2)})
        # Uyum değerleri 10, 20, 20, 60. Sapma = 2 Σ y·ln(y/μ), çünkü Σ(y − μ) = 0. Serbestlik 4 − 2 = 2.
        self.near(out["deviance"], 2 * (8 * log(8 / 10) + 22 * log(22 / 20) + 30 * log(30 / 20) + 50 * log(50 / 60)))
        self.assertEqual(out["degrees_of_freedom"], 2)
        # Taban B seçilirse taban frekans 0,20 ve göreli katsayı 1/2 olur.
        out = self.call("poisson_glm", rows=rows, factors=["bolge"], base_levels={"bolge": "B"})
        self.near(out["base_frequency"], "0.2")
        self.near(out["relativities"], {"bolge=A": "0.5"})

    def test_poisson_glm_two_factors(self):
        # Eşit maruziyetli 2×2 tabloda ana etki modeli bağımsızlık modelidir: μ = satır toplamı × sütun toplamı / genel.
        # Hasar [[10, 30], [20, 40]]; satır 40, 60; sütun 30, 70; genel 100 → μ = [[12, 28], [18, 42]].
        # Maruziyet 100: taban 12/100 = 0,12; satır etkisi 18/12 = 1,5; sütun etkisi 28/12 = 7/3.
        rows = [{"levels": {"arac": a, "bolge": b}, "exposure": "100", "claims": y}
                for a, b, y in (("a1", "b1", 10), ("a1", "b2", 30), ("a2", "b1", 20), ("a2", "b2", 40))]
        out = self.call("poisson_glm", rows=rows, factors=["arac", "bolge"])
        self.near(out["base_frequency"], "0.12")
        self.near(out["relativities"], {"arac=a2": "1.5", "bolge=b2": "2.33333333333"})
        self.near(out["deviance"], 2 * (10 * log(10 / 12) + 30 * log(30 / 28) + 20 * log(20 / 18) + 40 * log(40 / 42)))
        self.assertEqual(out["degrees_of_freedom"], 1)

    def test_gamma_severity_glm_one_factor(self):
        # Tek faktörde tahmin, adet ağırlıklı ortalama hasardır (toplam tutar / toplam adet).
        # A: (2000 + 12000)/(2 + 6) = 1750. B: (9000 + 5000)/(3 + 1) = 3500. Göreli katsayı 2.
        # (Ağırlıksız satır ortalaması A için (1000 + 2000)/2 = 1500 verirdi; ağırlık böylece sınanır.)
        rows = [{"levels": {"bolge": level}, "claims": n, "total_loss": loss}
                for level, n, loss in (("A", 2, "2000"), ("A", 6, "12000"), ("B", 3, "9000"), ("B", 1, "5000"))]
        out = self.call("gamma_severity_glm", rows=rows, factors=["bolge"])
        self.near(out["base_severity"], "1750", "1e-6")
        self.near(out["relativities"], {"bolge=B": "2"})
        self.near(out["coefficients"], {"(intercept)": log(1750), "bolge=B": log(2)})
        # Sapma = −2 Σ n·ln(ȳ/μ), çünkü Σ n(ȳ − μ)/μ her seviyede 0'dır. Serbestlik 4 − 2 = 2.
        self.near(out["deviance"], -2 * (2 * log(1000 / 1750) + 6 * log(2000 / 1750)
                                         + 3 * log(3000 / 3500) + 1 * log(5000 / 3500)))
        self.assertEqual(out["degrees_of_freedom"], 2)

    def test_gamma_severity_glm_two_factors(self):
        # Çözümü bilinen veri kurulur: taban 1000, arac 2, bolge 3 → μ = [[1000, 3000], [2000, 6000]].
        # ȳ/μ oranları [[1,2; 0,8], [0,8; 1,2]]: her satır ve sütunda Σ(ȳ/μ − 1) = 0. Eşit adette (5) gamma olabilirlik
        # denklemleri tam bunlardır; öyleyse μ, en çok olabilirlik çözümüdür. ȳ = 1200, 2400, 1600, 7200.
        rows = [{"levels": {"arac": a, "bolge": b}, "claims": 5, "total_loss": str(5 * mean)}
                for a, b, mean in (("a1", "b1", 1200), ("a1", "b2", 2400), ("a2", "b1", 1600), ("a2", "b2", 7200))]
        out = self.call("gamma_severity_glm", rows=rows, factors=["arac", "bolge"])
        self.near(out["base_severity"], "1000", "1e-6")
        self.near(out["relativities"], {"arac=a2": "2", "bolge=b2": "3"})
        # Sapma = −2 × 5 × (2 ln 1,2 + 2 ln 0,8) = −20 ln 0,96. Serbestlik 4 − 3 = 1.
        self.near(out["deviance"], -20 * log(0.96))
        self.assertEqual(out["degrees_of_freedom"], 1)


if __name__ == "__main__":
    unittest.main()
