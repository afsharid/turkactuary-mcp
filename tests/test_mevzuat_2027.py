"""2027 başı mevzuat güncellemesi: değişen hükümler RG kaynağı ve yürürlük tarihiyle döner."""

import sys
import unittest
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
            cls.docs = Server(ROOT).index.corpus.documents

    def text(self, source):
        parts = sorted((int(d.cite_id.rpartition(":")[2]), d.text) for d in self.docs if d.source_id == source)
        return " ".join("".join(t for _, t in parts).split())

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
