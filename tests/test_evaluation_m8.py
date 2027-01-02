"""Casos sintéticos M8: ninguna anotación o ranking real se inventa."""
import csv
import json
import math
import tempfile
import unittest
from pathlib import Path

from src.evaluation import (
    SAMPLE_RUNS, FULL_RUNS, dcg, evaluate_query, evaluate_rankings,
    freeze, verify_freeze, read_queries, read_qrels, read_ids, read_rankings, main,
)


class TestMetrics(unittest.TestCase):
    def setUp(self):
        self.universe = {"a", "b", "c", "d", "e"}
        self.judgments = {"a": 2, "b": 1, "c": 1, "d": 0, "e": 0}

    def test_perfect_ranking(self):
        result = evaluate_query(["a", "b", "c", "d", "e"], self.judgments, self.universe)
        self.assertEqual(result["precision_at_5"], 0.6)
        self.assertEqual(result["ndcg_at_10"], 1.0)

    def test_graded_discount(self):
        result = evaluate_query(["d", "a", "c"], self.judgments, self.universe)
        actual = 3 / math.log2(3) + 1 / math.log2(4)
        ideal = 3 + 1 / math.log2(3) + 1 / math.log2(4)
        self.assertAlmostEqual(result["ndcg_at_10"], actual / ideal)
        self.assertEqual(result["precision_at_5"], 0.4)

    def test_wrong_and_empty_ranking(self):
        for ranked in (["d", "e"], []):
            result = evaluate_query(ranked, self.judgments, self.universe)
            self.assertEqual(result["precision_at_5"], 0)
            self.assertEqual(result["ndcg_at_10"], 0)

    def test_no_positives(self):
        result = evaluate_query(["d"], {"d": 0}, {"d"})
        self.assertEqual(result["ndcg_at_10"], 0)
        self.assertTrue(result["no_positive_judgments"])

    def test_idcg_uses_unretrieved_judgments(self):
        result = evaluate_query(["b"], self.judgments, self.universe)
        self.assertEqual(result["idcg_at_10"], dcg([2, 1, 1, 0, 0]))
        self.assertLess(result["ndcg_at_10"], 1)

    def test_ideal_restricted_to_universe(self):
        result = evaluate_query(["b"], self.judgments, {"b", "d"})
        self.assertEqual(result["ndcg_at_10"], 1.0)
        self.assertEqual(result["idcg_at_10"], 1.0)

    def test_unjudged_strict_even_if_unretrieved(self):
        with self.assertRaisesRegex(ValueError, "no tienen juicio"):
            evaluate_query(["a"], {"a": 2}, self.universe)

    def test_unjudged_explicit_zero_and_coverage(self):
        result = evaluate_query(["a", "b"], {"a": 2}, self.universe, "zero")
        self.assertEqual(result["precision_at_5"], .2)
        self.assertEqual(result["unjudged_universe"], 4)
        self.assertEqual(result["unjudged_retrieved_at_5"], 1)

    def test_duplicates_or_outside(self):
        for ranked in (["a", "a"], ["unknown"]):
            with self.assertRaises(ValueError):
                evaluate_query(ranked, self.judgments, self.universe)


class TestMacro(unittest.TestCase):
    def setUp(self):
        self.queries = {"q1": "Travel", "q2": "Science"}
        self.qrels = {"q1": {"a": 2, "b": 0}, "q2": {"a": 0, "b": 2}}
        self.rankings = {run: {"q1": ["a", "b"], "q2": ["a", "b"]}
                         for run in SAMPLE_RUNS}

    def test_macro_and_complete_comparison(self):
        result = evaluate_rankings(self.queries, self.qrels, self.rankings, {"a", "b"})
        self.assertEqual(len(result["runs"]), 6)
        self.assertTrue(result["sample_comparison_complete"])
        self.assertFalse(result["full_comparison_complete"])
        for run in result["runs"]:
            self.assertAlmostEqual(run["macro"]["ndcg_at_10"],
                                   (1 + 1 / math.log2(3)) / 2)
            self.assertEqual(run["macro"]["precision_at_5"], 0.2)

    def test_full_scope_separate(self):
        rankings = {**self.rankings,
                    **{run: {"q1": ["c"], "q2": ["b"]} for run in FULL_RUNS}}
        qrels = {"q1": {"a": 2, "b": 0, "c": 2},
                 "q2": {"a": 0, "b": 2, "c": 0}}
        result = evaluate_rankings(self.queries, qrels, rankings, {"a", "b"},
                                   {"a", "b", "c"})
        self.assertTrue(result["full_comparison_complete"])
        self.assertEqual(len(result["runs"]), 8)
        self.assertEqual({r["universe_size"] for r in result["runs"]}, {2, 3})

    def test_partial_only_explicit(self):
        one = {("bm25", "A50"): self.rankings[("bm25", "A50")]}
        with self.assertRaisesRegex(ValueError, "Faltan corridas"):
            evaluate_rankings(self.queries, self.qrels, one, {"a", "b"})
        result = evaluate_rankings(self.queries, self.qrels, one, {"a", "b"},
                                   allow_partial=True)
        self.assertFalse(result["sample_comparison_complete"])
        self.assertTrue(result["warnings"])

    def test_unjudged_provisional(self):
        result = evaluate_rankings(self.queries, self.qrels, self.rankings,
                                   {"a", "b", "c"}, unjudged="zero")
        self.assertTrue(all(r["provisional"] for r in result["runs"]))

    def test_one_full_corpus_warning(self):
        one = {**self.rankings, ("bm25", "A"): self.rankings[("bm25", "A50")]}
        result = evaluate_rankings(self.queries, self.qrels, one, {"a", "b"}, {"a", "b"})
        self.assertFalse(result["full_comparison_complete"])
        self.assertTrue(any("par comparable" in w for w in result["warnings"]))


class TestContracts(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.addCleanup(self.temp.cleanup)
        self.root = Path(self.temp.name)
        self.queries = self.write("queries.csv", ["query_id", "query"],
                                  [[f"q{i}", f"Query {i}"] for i in range(1, 6)])
        self.qrels = self.write("qrels.csv", ["query_id", "doc_id", "relevance"],
                                [[f"q{i}", f"d{j}", "2" if j == 1 else "0"]
                                 for i in range(1, 6) for j in range(1, 51)])
        self.ids = self.write("ids.csv", ["doc_id"], [[f"d{j}"] for j in range(1, 51)])
        self.manifest = self.root / "freeze.json"
        self.rank_header = ["method", "corpus", "query_id", "doc_id", "rank"]

    def write(self, name, header, rows):
        path = self.root / name
        with path.open("w", newline="", encoding="utf-8") as f:
            writer = csv.writer(f)
            writer.writerow(header)
            writer.writerows(rows)
        return path

    def test_freeze_tamper_and_no_override(self):
        with self.assertRaises(ValueError):
            freeze(self.queries, self.qrels, self.manifest, self.ids)
        freeze(self.queries, self.qrels, self.manifest, self.ids, True)
        verify_freeze(self.queries, self.qrels, self.manifest, self.ids)
        with self.assertRaises(ValueError):
            freeze(self.queries, self.qrels, self.manifest, self.ids, True)
        self.queries.write_text("query_id,query\nq1,Changed\n", encoding="utf-8")
        with self.assertRaisesRegex(ValueError, "modificados"):
            verify_freeze(self.queries, self.qrels, self.manifest, self.ids)

    def test_sample_id_tamper(self):
        freeze(self.queries, self.qrels, self.manifest, self.ids, True)
        alternate = self.write("other.csv", ["doc_id"], [[f"d{j}"] for j in range(2, 52)])
        with self.assertRaisesRegex(ValueError, "muestra modificados"):
            verify_freeze(self.queries, self.qrels, self.manifest, alternate)

    def test_unfrozen_full_catalog_rejected(self):
        freeze(self.queries, self.qrels, self.manifest, self.ids, True)
        with self.assertRaisesRegex(ValueError, "no fue congelado"):
            verify_freeze(self.queries, self.qrels, self.manifest, self.ids, self.ids)

    def test_full_ids_frozen_and_verified(self):
        # All 50 sample docs are fully judged; add one full catalog ID,
        # deliberately not judged in this synthetic fixture.
        full = self.write("full.csv", ["doc_id"], [[f"d{j}"] for j in range(1, 52)])
        with self.assertRaisesRegex(ValueError, "sin juicio humano"):
            freeze(self.queries, self.qrels, self.manifest, self.ids, True, full)
        payload = freeze(self.queries, self.qrels, self.manifest, self.ids,
                         True, full, unjudged="zero")
        verified = verify_freeze(self.queries, self.qrels, self.manifest, self.ids, full)
        self.assertEqual(payload, verified)
        self.assertEqual(verified["unjudged_counts_by_query"]["q1"]["full"], 1)
        with self.assertRaisesRegex(ValueError, "catálogo ausentes"):
            verify_freeze(self.queries, self.qrels, self.manifest, self.ids)
        alternate = self.write("alternate.csv", ["doc_id"], [[f"d{j}"] for j in range(1, 53)])
        with self.assertRaisesRegex(ValueError, "catálogo ausentes o modificados"):
            verify_freeze(self.queries, self.qrels, self.manifest, self.ids, alternate)

    def test_strict_freeze_rejects_incomplete_sample_qrels(self):
        qrel = self.write("smaller.csv", ["query_id", "doc_id", "relevance"],
                          [[f"q{i}", "d1", "1"] for i in range(1, 6)])
        with self.assertRaisesRegex(ValueError, "sin juicio humano"):
            freeze(self.queries, qrel, self.manifest, self.ids, True)
        payload = freeze(self.queries, qrel, self.manifest,
                         self.ids, True, unjudged="zero")
        self.assertEqual(payload["unjudged_counts_by_query"]["q1"]["sample"], 49)
        self.assertEqual(payload["unjudged_policy_at_freeze"], "zero")

    def test_invalid_queries_and_qrels(self):
        q = self.write("badq.csv", ["query_id", "query"], [["q1", "Travel"]])
        with self.assertRaises(ValueError):
            read_queries(q)
        qrel = self.write("badr.csv", ["query_id", "doc_id", "relevance"],
                          [["q1", "d1", "3"]])
        with self.assertRaises(ValueError):
            read_qrels(qrel, read_queries(self.queries))
        qrel = self.write("badr.csv", ["query_id", "doc_id", "relevance"],
                          [["q1", "d1", "1"], ["q1", "d1", "1"]])
        with self.assertRaisesRegex(ValueError, "duplicado"):
            read_qrels(qrel, read_queries(self.queries))

    def test_sample_count(self):
        self.assertEqual(len(read_ids(self.ids, exact=50)), 50)
        with self.assertRaises(ValueError):
            read_ids(self.ids, exact=49)

    def test_rank_rejects_corruption(self):
        queries = read_queries(self.queries)
        sample = read_ids(self.ids)
        base = [["bm25", "A50", f"q{i}", "d1", 1] for i in range(1, 6)]
        for bad in (base + [["bm25", "A50", "q1", "d1", 2]],
                    base + [["bm25", "A50", "q1", "d2", 1]],
                    base + [["bm25", "A50", "q1", "bad", 2]],
                    base + [["bm25", "A50", "q1", "d2", 3]],
                    base[:-1],
                    base + [["bm25", "A50", "q1", "", ""]]):
            ranks = self.write("rank.csv", self.rank_header, bad)
            with self.assertRaises(ValueError):
                read_rankings([ranks], queries, sample)

    def test_empty_rank_marker_and_unsorted_rows(self):
        rows = [["bm25", "A50", f"q{i}", "", ""] for i in range(2, 6)]
        rows += [["bm25", "A50", "q1", "d2", 2], ["bm25", "A50", "q1", "d1", 1]]
        ranks = self.write("rank.csv", self.rank_header, rows)
        data = read_rankings([ranks], read_queries(self.queries), read_ids(self.ids))
        self.assertEqual(data[("bm25", "A50")]["q1"], ["d1", "d2"])
        self.assertEqual(data[("bm25", "A50")]["q2"], [])

    def test_cli_end_to_end_synthetic(self):
        args = ["--queries", str(self.queries), "--qrels", str(self.qrels),
                "--manifest", str(self.manifest), "--sample-ids", str(self.ids)]
        self.assertEqual(main(["freeze", *args, "--confirm-human-review"]), 0)
        rows = [[method, corpus, f"q{i}", "d1", 1]
                for method, corpus in SAMPLE_RUNS for i in range(1, 6)]
        ranks = self.write("rank.csv", self.rank_header, rows)
        output = self.root / "metrics.json"
        self.assertEqual(main(["evaluate", *args,
                               "--rankings", str(ranks), "--output", str(output)]), 0)
        result = json.loads(output.read_text(encoding="utf-8"))
        self.assertEqual(result["query_count"], 5)
        self.assertEqual(result["runs"][0]["macro"]["precision_at_5"], .2)
        self.assertEqual(result["runs"][0]["macro"]["ndcg_at_10"], 1.0)
        self.assertIn("freeze", result)


if __name__ == "__main__":
    unittest.main()
