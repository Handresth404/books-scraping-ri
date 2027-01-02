"""Offline, synthetic tests for M6; none are corpus evaluation results."""

import contextlib
import csv
import hashlib
import io
import json
import tempfile
import unittest
from pathlib import Path

from src.corpus import (
    CORPUS_FILES,
    REPORT_NAME,
    CorpusError,
    build_corpora,
    freeze_sample,
    main,
    select_sample_ids,
    visible_text,
)


class CorpusM6Tests(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.addCleanup(self.temp.cleanup)
        self.root = Path(self.temp.name)
        self.processed = self.root / "data" / "processed"
        self.raw = self.root / "data" / "raw"
        self.processed.mkdir(parents=True)
        self.raw.mkdir()
        self.urls_path = self.processed / "urls.csv"
        self.log_path = self.processed / "crawl_log.csv"
        self.classical_path = self.processed / "books_classical.csv"
        self.sample_path = self.processed / "sample_ids.csv"
        self.enriched_path = self.processed / "validated_enrichment.jsonl"
        self.out = self.processed / "corpora"
        self.ids = ["c", "a", "b"]
        self.urls = [
            {"doc_id": doc_id, "source_url": f"https://books.toscrape.com/catalogue/{doc_id}/index.html"}
            for doc_id in self.ids
        ]
        self.log = [
            {"doc_id": doc_id, "html_path": f"data\\raw\\{doc_id}.html", "status": "200"}
            for doc_id in ["b", "c", "a"]
        ]
        self.classical = [
            {
                "doc_id": doc_id,
                "title": f"Título {doc_id}",
                "category": "Travel",
                "description": "Mountain trails" if doc_id != "b" else "",
                "price": "99.99",
            }
            for doc_id in ["c", "b", "a"]
        ]
        self.enriched = [
            {
                "doc_id": doc_id,
                "validated": True,
                "enrichment": {
                    "summary": f"Summary {doc_id}",
                    "topics": ["hiking"],
                    "keywords": ["mountains", "maps"],
                    "empty": None,
                },
            }
            for doc_id in ["c", "a"]
        ]
        for doc_id in self.ids:
            (self.raw / f"{doc_id}.html").write_bytes(
                f"<html><head><title>Hidden header</title></head>"
                f"<body><h1>Raw title {doc_id}</h1><nav>Visible navigation</nav>"
                f"<script>hidden_script()</script><style>.hidden{{display:none}}</style>"
                f"<p>Résumé &amp; trails</p></body></html>".encode("utf-8")
            )
        self._write_inputs()

    @staticmethod
    def _csv(path, rows, fields):
        with path.open("w", newline="", encoding="utf-8") as stream:
            writer = csv.DictWriter(stream, fieldnames=fields)
            writer.writeheader()
            writer.writerows(rows)

    def _write_inputs(self):
        self._csv(self.urls_path, self.urls, ["doc_id", "source_url"])
        self._csv(self.log_path, self.log, ["doc_id", "html_path", "status"])
        self._csv(self.classical_path, self.classical, ["doc_id", "title", "category", "description", "price"])
        self._csv(self.sample_path, [{"doc_id": "c"}, {"doc_id": "a"}], ["doc_id"])
        self._write_enriched()

    def _write_enriched(self):
        self.enriched_path.write_text(
            "".join(json.dumps(row, ensure_ascii=False) + "\n" for row in self.enriched),
            encoding="utf-8",
        )

    def _build(self, **options):
        return build_corpora(
            self.urls_path,
            self.log_path,
            self.classical_path,
            self.sample_path,
            self.enriched_path,
            self.out,
            root=self.root,
            sample_size=2,
            **options,
        )

    def _records(self, corpus):
        return [
            json.loads(line)
            for line in (self.out / CORPUS_FILES[corpus]).read_text(encoding="utf-8").splitlines()
        ]

    def _expect_invalid(self, regex):
        with self.assertRaisesRegex(CorpusError, regex):
            self._build()
        self.assertFalse(self.out.exists(), "Invalid upstream data must not publish artifacts")

    def test_visible_text_excludes_hidden_sections_and_decodes_entities(self):
        html = """
        <html><head><title>Head text</title><script>head data</script></head>
        <body>Visible <!-- comment --> <nav>navigation</nav>
        <div>Hello &amp; world</div>
        <script>script contents</script><style>style contents</style>
        <template>template contents</template><noscript>noscript contents</noscript>
        <span hidden><b>hidden subtree</b></span>
        <div style="color:red; DISPLAY: NONE !important;">concealed</div>
        <div style="visibility: hidden">concealed too</div>
        <p>in<span>line</span><br>text</p></body></html>
        """
        self.assertEqual(
            visible_text(html), "Visible navigation Hello & world inline text"
        )

    def test_visible_text_handles_fragments_and_omitted_head_end(self):
        self.assertEqual(visible_text("<p>One</p><p>Two</p>"), "One Two")
        self.assertEqual(
            visible_text("<html><head><title>Private</title><body><p>Content</p></body></html>"),
            "Content",
        )

    def test_sample_50_reproducible_independent_of_source_order(self):
        universe = [f"book-{i:04d}" for i in range(1000)]
        sample = select_sample_ids(universe)
        self.assertEqual(len(sample), 50)
        self.assertEqual(len(set(sample)), 50)
        self.assertEqual(sample, sorted(sample))
        self.assertEqual(sample, select_sample_ids(list(reversed(universe))))
        self.assertNotEqual(sample, select_sample_ids(universe, seed=2028))

    def test_sampling_rejects_duplicate_or_invalid_size(self):
        with self.assertRaisesRegex(CorpusError, "duplicados"):
            select_sample_ids(["a", "a"], size=1)
        with self.assertRaisesRegex(CorpusError, "entre"):
            select_sample_ids(["a", "b"], size=3)

    def test_sample_frozen_and_not_silently_changed(self):
        output = self.processed / "freeze.csv"
        ids = freeze_sample(self.urls_path, output, size=2, seed=2027)
        saved = output.read_bytes()
        self.assertEqual(ids, freeze_sample(self.urls_path, output, size=2, seed=2027))
        another_seed = next(
            seed for seed in range(1, 100)
            if select_sample_ids(self.ids, size=2, seed=seed) != ids
        )
        with self.assertRaisesRegex(CorpusError, "congelada difiere"):
            freeze_sample(self.urls_path, output, size=2, seed=another_seed)
        self.assertEqual(saved, output.read_bytes())

    def test_build_full_corpora_and_aligned_sample(self):
        report = self._build()
        a, b, a50, b50, c50 = (
            self._records(name) for name in ("A", "B", "A50", "B50", "C50")
        )
        self.assertEqual([row["doc_id"] for row in a], ["a", "b", "c"])
        self.assertEqual([row["doc_id"] for row in b], ["a", "b", "c"])
        self.assertEqual([row["doc_id"] for row in a50], ["a", "c"])
        self.assertEqual([row["doc_id"] for row in b50], ["a", "c"])
        self.assertEqual([row["doc_id"] for row in c50], ["a", "c"])
        self.assertEqual(a50, [a[0], a[2]])
        self.assertEqual(b50, [b[0], b[2]])
        self.assertEqual(a[0]["text"], "Raw title a Visible navigation Résumé & trails")
        self.assertEqual(b[0]["text"], "Título a Travel Mountain trails")
        self.assertEqual(b[1]["text"], "Título b Travel")
        self.assertEqual(c50[0]["text"], "Título a Travel Mountain trails mountains maps Summary a hiking")
        self.assertEqual(a[0]["source_url"], self.urls[1]["source_url"])
        self.assertTrue(report["enrichment_coverage_complete"])
        self.assertEqual(report["approved_enrichment_count"], 2)
        self.assertEqual(report["catalog_count"], 3)
        self.assertEqual(report["sample_count"], 2)
        persisted = json.loads((self.out / REPORT_NAME).read_text(encoding="utf-8"))
        self.assertEqual(report, persisted)
        self.assertEqual(report["corpora"]["A50"]["ids_sha256"], report["corpora"]["C50"]["ids_sha256"])
        for data in report["corpora"].values():
            calculated = hashlib.sha256((self.out / data["file"]).read_bytes()).hexdigest()
            self.assertEqual(calculated, data["sha256"])

    def test_deterministic_output_and_idempotent_rerun(self):
        self._build()
        original = {path.name: path.read_bytes() for path in self.out.iterdir()}
        self.urls.reverse()
        self.log.reverse()
        self.classical.reverse()
        self.enriched.reverse()
        self._write_inputs()
        self._build()
        self.assertEqual(original, {path.name: path.read_bytes() for path in self.out.iterdir()})

    def test_rejects_duplicate_id(self):
        self.urls.append(dict(self.urls[0]))
        self._write_inputs()
        self._expect_invalid("doc_id duplicado")

    def test_rejects_duplicate_source_url(self):
        self.urls[1]["source_url"] = self.urls[0]["source_url"]
        self._write_inputs()
        self._expect_invalid("source_url duplicada")

    def test_rejects_partial_classical_input(self):
        self.classical.pop()
        self._write_inputs()
        self._expect_invalid("faltan 1")

    def test_rejects_extra_crawl_id(self):
        self.log.append({"doc_id": "x", "html_path": "unused.html", "status": "ok"})
        self._write_inputs()
        self._expect_invalid("sobran 1")

    def test_rejects_failed_download(self):
        self.log[0]["status"] = "404"
        self._write_inputs()
        self._expect_invalid("descarga no exitosa")

    def test_status_present_but_contradictory(self):
        rows = [dict(row, http_status="200") for row in self.log]
        rows[0]["http_status"] = "503"
        self._csv(self.log_path, rows, ["doc_id", "html_path", "status", "http_status"])
        self._expect_invalid("descarga no exitosa")

    def test_rejects_nonexistent_html(self):
        (self.raw / "a.html").unlink()
        self._expect_invalid("falta HTML local")

    def test_rejects_html_outside_root(self):
        self.log[0]["html_path"] = "../outside.html"
        self._write_inputs()
        self._expect_invalid("ruta HTML fuera")

    def test_rejects_shared_html_path(self):
        self.log[1]["html_path"] = self.log[0]["html_path"]
        self._write_inputs()
        self._expect_invalid("ruta HTML usada por más de un ID")

    def test_rejects_empty_visible_text(self):
        (self.raw / "a.html").write_text("<html><body><script>hidden</script></body></html>", encoding="utf-8")
        self._expect_invalid("HTML sin texto visible")

    def test_supports_explicit_charset_in_html(self):
        (self.raw / "a.html").write_bytes(
            '<html><head><meta charset="windows-1252"></head><body>£20 café</body></html>'.encode("cp1252")
        )
        self._build()
        self.assertEqual(self._records("A")[0]["text"], "£20 café")

    def test_accepts_m2_path_and_status_aliases(self):
        rows = [
            {
                "doc_id": row["doc_id"],
                "local_path": row["html_path"],
                "status_code": "200",
            }
            for row in self.log
        ]
        self._csv(self.log_path, rows, ["doc_id", "local_path", "status_code"])
        self.assertEqual(self._build()["catalog_count"], 3)

    def test_rejects_missing_title(self):
        self.classical[0]["title"] = ""
        self._write_inputs()
        self._expect_invalid("título o categoría vacíos")

    def test_rejects_sample_id_outside_catalog(self):
        self._csv(self.sample_path, [{"doc_id": "a"}, {"doc_id": "x"}], ["doc_id"])
        self._expect_invalid("IDs ajenos al catálogo")

    def test_rejects_sample_url_mismatch(self):
        self._csv(
            self.sample_path,
            [{"doc_id": doc_id, "source_url": self.urls[0]["source_url"]} for doc_id in ["c", "a"]],
            ["doc_id", "source_url"],
        )
        self._expect_invalid("source_url no coincide")

    def test_rejects_unapproved_enrichment(self):
        self.enriched[0]["validated"] = "true"
        self._write_enriched()
        self._expect_invalid("sin aprobación")

    def test_rejects_enrichment_from_outside_sample(self):
        self.enriched[0]["doc_id"] = "b"
        self._write_enriched()
        self._expect_invalid("ajeno a la muestra")

    def test_rejects_duplicate_enrichment(self):
        self.enriched.append(self.enriched[0])
        self._write_enriched()
        self._expect_invalid("doc_id duplicado")

    def test_rejects_nontext_enrichment(self):
        self.enriched[0]["enrichment"]["keywords"] = ["valid", 2]
        self._write_enriched()
        self._expect_invalid("no es texto ni lista")

    def test_rejects_empty_approved_enrichment(self):
        self.enriched[0]["enrichment"] = {"empty": None, "keywords": []}
        self._write_enriched()
        self._expect_invalid("sin contenido indexable")

    def test_rejects_malformed_json(self):
        self.enriched_path.write_text('{"doc_id": ', encoding="utf-8")
        self._expect_invalid("Expecting value")

    def test_missing_enrichment_strict_or_explicit_fallback(self):
        self.enriched.pop()
        self._write_enriched()
        self._expect_invalid("faltan 1 enriquecimientos")
        report = self._build(allow_unenriched=True)
        self.assertFalse(report["enrichment_coverage_complete"])
        self.assertEqual(report["unenriched_ids"], ["a"])
        self.assertEqual(self._records("B50")[0], self._records("C50")[0])
        self.assertEqual([row["doc_id"] for row in self._records("C50")], ["a", "c"])

    def test_existing_changed_output_needs_explicit_overwrite(self):
        self.out.mkdir()
        target = self.out / CORPUS_FILES["B"]
        target.write_bytes(b"old corpus\n")
        with self.assertRaisesRegex(CorpusError, "Salida existente distinta"):
            self._build()
        self.assertEqual(target.read_bytes(), b"old corpus\n")
        self.assertFalse((self.out / CORPUS_FILES["A"]).exists())
        self._build(overwrite=True)
        self.assertEqual(len(self._records("B")), 3)

    def test_cli_build_and_sample(self):
        with contextlib.redirect_stdout(io.StringIO()) as buffer:
            result = main(["build", "--root", str(self.root), "--sample-size", "2"])
        self.assertEqual(result, 0)
        self.assertIn("3 libros", buffer.getvalue())
        frozen = self.processed / "separate_sample.csv"
        with contextlib.redirect_stdout(io.StringIO()) as buffer:
            result = main(["sample", "--root", str(self.root), "--size", "2", "--output", str(frozen)])
        self.assertEqual(result, 0)
        self.assertTrue(frozen.exists())
        self.assertIn("2 IDs", buffer.getvalue())


if __name__ == "__main__":
    unittest.main()
