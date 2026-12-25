"""2027 başı mevzuat güncellemesi: değişen hükümler RG kaynağı ve yürürlük tarihiyle döner."""

import json
import sys
import unittest
from datetime import date
from pathlib import Path
from unittest.mock import patch

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "src"))

from actuaryllm_mcp.server import Server  # noqa: E402

RG = "RG-15/12/2026-33461"
YURURLUK = "(Yürürlük: 1/1/2027)"


class Mevzuat2027Test(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        with patch.dict("os.environ", {"ACTUARYLLM_SEARCH": "v2"}):
            cls.server = Server(ROOT)
            cls.docs = cls.server.index.corpus.documents

    def text(self, source):
        parts = sorted((int(d.cite_id.rpartition(":")[2]), d.text) for d in self.docs
                       if d.source_id == source and d.valid_on(date(2027, 1, 1)))
        return " ".join("".join(t for _, t in parts).split())

    def test_search_selects_one_edition_per_source(self):
        for suffix in ("reg_11443", "reg_11444", "reg_11493", "reg_21069", "teb_20752"):
            switch = "2026-12-24" if suffix in ("reg_11443", "reg_11444") else "2027-01-01"
            for day in ("2026-12-23", "2026-12-24", "2026-12-31", "2027-01-01"):
                with self.subTest(source=suffix, day=day):
                    result = self.server.call("mevzuat_ara", {
                        "kaynak": "mevzuat_" + suffix, "tur": "mevzuat", "tarih": day,
                        "sorgu": "sigorta", "adet": 10,
                    })
                    base = "mevzuat-" + suffix + ("-20261224" if day >= switch else "")
                    self.assertEqual({h["id"].partition(":")[0] for h in result["parcalar"]}, {base})
                    if day >= switch:
                        hit = result["parcalar"][0]
                        self.assertFalse(hit["official"])
                        self.assertIn("resmî konsolide metinle karşılaştırılmadı", hit["kaynak_notu"])
                        self.assertEqual(hit["erisim_tarihi"], "2026-12-24")

    def test_capital_table_and_citations_at_year_boundary(self):
        args = {"kaynak": "mevzuat_reg_21069", "madde": 8}
        old = self.server.call("madde_getir", {**args, "tarih": "2026-12-31"})
        new = self.server.call("madde_getir", {**args, "tarih": "2027-01-01"})
        self.assertRegex(old["metin"], r"BIST’te işlem görmeyen pay senetleri\s+0,250")
        self.assertNotIn("BIST 100 endeksindeki", old["metin"])
        self.assertRegex(new["metin"], r"BIST 100 endeksindeki pay senetleri\s+0,075")
        self.assertIn("çalışma kopyası", new["not"])
        self.assertTrue(set(old["atiflar"]).isdisjoint(new["atiflar"]))
        for article in (old, new):
            full = self.server.call("belge_getir", {"kimlik": article["atiflar"][0], "tam_belge": True})
            self.assertEqual(full["source_type"], article["source_type"])
            self.assertEqual(full["erisim_tarihi"], article["erisim_tarihi"])
            self.assertTrue(set(article["atiflar"]).issubset(full["atiflar"]))
        self.assertIn("çalışma kopyası", full["kaynak_notu"])
        self.assertNotIn("BIST’te işlem görmeyen", full["excerpt"])

    def test_delayed_commencement_in_one_hit_and_first_publication(self):
        source = "mevzuat_rg_33457_hasar_tazminat"
        result = self.server.call("mevzuat_ara", {
            "kaynak": source, "tarih": "2026-12-24", "tur": "mevzuat",
            "sorgu": "bilgi ve belge talepleri", "adet": 1,
        })
        hit, = result["parcalar"]
        self.assertIn("Bilgi ve belge taleplerinin zamana yayılması", hit["excerpt"])
        self.assertIn("Madde 10: 2. ve 4. fıkralar 11 Haziran 2027", hit["excerpt"])
        self.assertEqual(hit["source_type"], "official_gazette")
        doc = self.server.call("belge_getir", {"kimlik": hit["id"], "komsu": 1})
        self.assertIn("11 Haziran 2027", doc["excerpt"])
        self.assertIn("ilk yayım", doc["kaynak_notu"])
        article = self.server.call("madde_getir", {"kaynak": source, "madde": 10, "tarih": "2026-12-24"})
        self.assertIn("Resmî Gazete ilk yayım metni", article["not"])
        self.assertIn("11 Haziran 2027", article["not"])
        self.assertNotIn("Konsolide", article["not"])

    def test_resources_distinguish_editions(self):
        catalog = json.loads(self.server.read_resource("turkactuary://katalog")["contents"][0]["text"])
        editions = [e for e in catalog["kaynaklar"] if e["source_id"] == "mevzuat_reg_21069"]
        self.assertEqual({e["parca_sayisi"] for e in editions}, {14, 17})
        for source, note in (("mevzuat_rg_33457_hasar_tazminat", "ilk yayım"),
                             ("mevzuat_reg_11444", "çalışma kopyası")):
            uri = "turkactuary://mevzuat/" + source
            resource, = [r for r in self.server.resources_list() if r["uri"] == uri]
            self.assertIn(note, resource["description"])
            text = self.server.read_resource(uri)["contents"][0]["text"]
            self.assertIn(note, text)
            self.assertEqual(text.count("\nMADDE 1 –"), 1)

    def test_amended_provisions_carry_source_and_effective_date(self):
        cases = {
            "mevzuat_reg_11443": ["(Değişik ibare:RG-16/12/2026-33462) 1/1/2028 tarihine kadar uygulanmaz"],
            "mevzuat_reg_11444": [f"(11) (Ek:{RG}) Kurum, ilgili mevzuat kapsamında sürücü takip",
                                  f"(18) (Ek:{RG}) (21) {YURURLUK} Motorlu bisiklet"],
            "mevzuat_reg_11493": [f"i) (Ek:{RG}) (8) {YURURLUK} Kamu borçlanma", f"GEÇİCİ MADDE 5 – (Ek:{RG}) (8) {YURURLUK}"],
            "mevzuat_reg_21069": [f"MADDE 8/A – (Ek:{RG}) (4) {YURURLUK}", "BIST 100 endeksindeki pay senetleri 0,075",
                                  "2027 yılı için %25, 2028 yılı için %33, 2029 yılı ve sonrası için %50"],
            "mevzuat_teb_20752": [f"ı) (Mülga:{RG}) (5) {YURURLUK}",
                                  "izin verilmeyen karayolunda kullanılması, yolcu taşımaya ruhsatlı"],
        }
        for source, phrases in cases.items():
            text = self.text(source)
            for phrase in phrases:
                with self.subTest(source=source, phrase=phrase):
                    self.assertIn(phrase, text)

    def test_superseded_text_is_gone(self):
        self.assertNotIn("1/1/2027 tarihine kadar uygulanmaz", self.text("mevzuat_reg_11443"))
        self.assertNotIn("BIST’te işlem görmeyen pay senetleri", self.text("mevzuat_reg_21069"))

    def test_new_claims_regulation_is_complete(self):
        text = self.text("mevzuat_rg_33457_hasar_tazminat")
        for number in range(1, 30):
            self.assertIn(f"MADDE {number} –", text)
        self.assertIn("yayımı tarihinden 6 ay sonra", text)


if __name__ == "__main__":
    unittest.main()
