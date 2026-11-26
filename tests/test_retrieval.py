"""Public BM25 regression cases written from the exported corpus, not private evaluation data."""

import sys
import unittest
from collections import Counter
from fractions import Fraction
from pathlib import Path
from unittest.mock import patch

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "src"))

from actuaryllm.storage import read_jsonl  # noqa: E402
from actuaryllm_mcp.server import Server  # noqa: E402

AS_OF = "2026-11-26"
# Per-query Recall@4 on public b92263e. A gain on one query cannot hide a loss on another.
BASELINE_EXCEPTIONS = {"law-01": Fraction(0), "law-04": Fraction(1, 2)}
SOURCE_TYPES = ("official_consolidated_legislation", "official_court_decisions", "project_original")


class PublicRetrievalTest(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.cases = list(read_jsonl(ROOT / "tests/fixtures/retrieval_gold.jsonl"))
        with patch.dict("os.environ", {"ACTUARYLLM_SEARCH": "v2"}):
            cls.server = Server(ROOT)
        cls.docs = {d.cite_id: d for d in cls.server.index.corpus.documents}

    def test_fixture_cases_reference_public_chunks(self):
        self.assertEqual(len(self.cases), 24)
        self.assertEqual(len({r["id"] for r in self.cases}), 24)
        self.assertEqual(len({r["query"] for r in self.cases}), 24)
        self.assertEqual(Counter(r["source_type"] for r in self.cases), {s: 8 for s in SOURCE_TYPES})
        self.assertLessEqual(BASELINE_EXCEPTIONS.keys(), {r["id"] for r in self.cases})
        for row in self.cases:
            with self.subTest(case=row["id"]):
                self.assertTrue(row["query"].strip())
                references = row["relevant"]
                self.assertGreater(len(references), 0)
                self.assertEqual(len(references), len(set(references)))
                for ref in references:
                    self.assertEqual(self.docs[ref].source_type, row["source_type"])

    def test_bm25_recall_at_four_does_not_regress(self):
        for row in self.cases:
            with self.subTest(case=row["id"]):
                result = self.server.call("mevzuat_ara", {"sorgu": row["query"], "adet": 4, "tarih": AS_OF})
                self.assertEqual(result["profil"], "v2")
                hits = {h["id"] for h in result["parcalar"]}
                gold = set(row["relevant"])
                recall = Fraction(len(hits & gold), len(gold))
                self.assertGreaterEqual(recall, BASELINE_EXCEPTIONS.get(row["id"], Fraction(1)))


if __name__ == "__main__":
    unittest.main()
