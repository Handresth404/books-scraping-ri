"""Offline synthetic fixtures. They are not the project's human annotations."""

import csv
import json
from pathlib import Path

import pytest

from src import validation as m5


def synthetic_gold(doc_id, **changes):
    row = {
        "doc_id": doc_id, "book_id": "0001", "title": "A café book",
        "category": "Travel", "description": "A book about places.",
        "price": "12.50", "currency": "GBP", "rating": "4", "available_stock": "",
        "number_of_reviews": "0", "image_url": "https://books.toscrape.com/img.jpg",
        "source_url": f"https://books.toscrape.com/catalogue/{doc_id}/",
        "annotated_by": "SYNTHETIC TEST ONLY",
    }
    row.update(changes)
    return row


def sample_for(*ids):
    return {doc_id: {"doc_id": doc_id, "source_url": synthetic_gold(doc_id)["source_url"]}
            for doc_id in ids}


def predictions(*rows):
    return m5.by_id(rows, "fixture")


def test_representation_only_normalization():
    assert m5.classify("title", "A café book", " A cafe\u0301\n book ") == "correct"
    assert m5.classify("title", "A café book", "a café book") == "error"
    assert m5.classify("price", "12.50", "12.500") == "correct"
    assert m5.classify("price", "12.50", "£12.50") == "error"
    assert m5.classify("currency", "GBP", "gbp") == "correct"
    assert m5.classify("rating", "4", "4.0") == "error"


@pytest.mark.parametrize("field,expected,actual,state", [
    ("description", "Some text", "", "omission"),
    ("description", "", "invented fact", "invention"),
    ("rating", "2", "8", "error"),
    ("rating", "2", "", "omission"),
    ("available_stock", "", "0", "invention"),
    ("number_of_reviews", "0", "0", "correct"),
    ("price", "1", "NaN", "error"),
    ("source_url", "https://books.toscrape.com/a", "/a", "error"),
    ("description", "", "null", "correct_absent"),
])
def test_classifications(field, expected, actual, state):
    assert m5.classify(field, expected, actual) == state


def test_frozen_sample_and_gold_require_human_signoff():
    rows = [synthetic_gold("a"), synthetic_gold("b")]
    sample = sample_for("a", "b")
    assert set(m5.gold_for(sample, rows)) == set(sample)
    with pytest.raises(ValueError, match="missing human annotator"):
        m5.gold_for(sample, [dict(rows[0], annotated_by=""), rows[1]])
    with pytest.raises(ValueError, match="gold IDs"):
        m5.gold_for(sample, rows[:1])
    with pytest.raises(ValueError, match="required gold"):
        m5.gold_for(sample, [dict(rows[0], title=""), rows[1]])
    with pytest.raises(ValueError, match="source URL"):
        m5.gold_for(sample, [dict(rows[0], source_url="https://example.com/a"), rows[1]])
    with pytest.raises(ValueError, match="duplicate doc_id"):
        m5.frozen_sample([{"doc_id": "a"}, {"doc_id": "a"}], 2)
    with pytest.raises(ValueError, match="exactly 50"):
        m5.frozen_sample([{"doc_id": "a"}], 50)


def test_missing_prediction_is_not_excluded():
    a, b = synthetic_gold("a"), synthetic_gold("b")
    gold = m5.gold_for(sample_for("a", "b"), [a, b])
    original = predictions(dict(a, latency_ms="20"), dict(b, latency_ms="40"))
    llm = predictions(dict(a, title="different", available_stock="100", description=""),
                      synthetic_gold("extra"))
    report, details = m5.evaluate(gold, original, llm)
    assert len(details) == 2 * 2 * len(m5.FIELDS)
    assert report["classical"]["overall"]["exactness"] == 1
    assert report["classical"]["latency"]["median"] == 30
    assert report["llm"]["coverage"] == .5
    assert report["llm"]["out_of_sample_doc_ids"] == ["extra"]
    assert report["llm"]["by_field"]["title"]["error"] == 1
    assert report["llm"]["by_field"]["title"]["omission"] == 1
    assert report["llm"]["by_field"]["available_stock"]["invention"] == 1
    assert report["llm"]["latency"]["mean"] is None
    assert report["llm"]["latency"]["missing"] == 2
    assert report["llm"]["overall"]["comparisons"] == 2 * len(m5.FIELDS)
    assert report["llm"]["overall"]["exactness"] < 1


def test_latency_external_missing_and_invalid():
    gold = m5.gold_for(sample_for("a"), [synthetic_gold("a")])
    predictions_a = predictions(synthetic_gold("a"))
    report, _ = m5.evaluate_extractor(gold, predictions_a, "llm", {"a": {"latency_ms": "10.5"}})
    assert report["latency"]["mean"] == 10.5
    with pytest.raises(ValueError, match="invalid latency"):
        m5.evaluate_extractor(gold, predictions_a, "llm", {"a": {"latency_ms": "-1"}})
    with pytest.raises(ValueError, match="invalid latency"):
        m5.evaluate_extractor(gold, predictions_a, "llm", {"a": {"latency_ms": "inf"}})


def test_enrichment_requires_explicit_human_review_and_matches_hash():
    sample = sample_for("a", "b", "c")
    rows = [
        {"doc_id": "a", "validated": True, "enrichment": {"summary": " A fact ", "keywords": ["one"]}},
        {"doc_id": "b", "enrichment": {"summary": "Other text"}},
        {"doc_id": "c", "validated": True, "enrichment": {"summary": "Without review"}},
    ]
    template = m5.enrichment_review_template(sample, rows)
    approved_a = dict(template[0], approved="true", annotated_by="SYNTHETIC TEST ONLY")
    rejected_b = dict(template[1], approved="false", annotated_by="SYNTHETIC TEST ONLY")
    result, report = m5.approved_enrichment(sample, rows, [approved_a, rejected_b, template[2]])
    assert result == [{"doc_id": "a", "validated": True,
                       "enrichment": {"summary": "A fact", "keywords": ["one"]}}]
    assert report["rejected_doc_ids"] == ["b"]
    assert report["pending_doc_ids"] == ["c"]
    with pytest.raises(ValueError, match="hash"):
        m5.approved_enrichment(sample, rows, [dict(approved_a, enrichment_sha256="old")])
    with pytest.raises(ValueError, match="signed"):
        m5.approved_enrichment(sample, rows, [dict(approved_a, annotated_by="")])
    with pytest.raises(ValueError, match="list of texts"):
        m5.validate_enrichment({"topics": [3]})


HTML_FIXTURE = """<!doctype html>
<html><head><title>A café book</title><script>const v='<h1>ignore</h1>';</script></head>
<body><article class="product_page"><h1>A café book</h1>
<p class="price_color">£12.50</p>
<p class="star-rating Four" id="rating">Four</p>
<p class="instock availability">In stock (4 available)</p>
<a href="/catalogue/category/books/travel_2/index.html">Travel</a>
<img src="cover.jpg" alt="A café book">
<table><tr><th>UPC</th><td>0001</td></tr></table>
</article></body></html>
"""


@pytest.mark.parametrize("variant", range(10))
def test_perturbations_preserve_literal_data_and_semantic_attributes(variant):
    modified, transform = m5.perturb_html(HTML_FIXTURE, variant)
    assert modified != HTML_FIXTURE
    assert transform
    before = m5.HTMLCapture(HTML_FIXTURE)
    after = m5.HTMLCapture(modified)
    assert m5.text("".join(before.visible_data)) == m5.text("".join(after.visible_data))
    assert m5.semantic_tags(before) == m5.semantic_tags(after)
    if variant == 5:
        assert transform == "title_text_wrapper"
        assert '<h1><span data-m5-wrapper="1">A café book</span></h1>' in modified


def test_create_ten_distinct_modified_copies_without_overwriting(tmp_path):
    ids = [f"book-{x}" for x in range(12)]
    sample = sample_for(*ids)
    manifest = {}
    src = tmp_path / "html"
    src.mkdir()
    for doc_id in ids:
        (src / (doc_id + ".html")).write_text(HTML_FIXTURE, encoding="utf-8")
        manifest[doc_id] = {"html_path": doc_id + ".html"}
    variants = m5.make_perturbations(sample, manifest, src, tmp_path / "modified")
    assert len(variants) == 10
    assert len({row["doc_id"] for row in variants}) == 10
    assert all(row["original_sha256"] != row["modified_sha256"] for row in variants)
    assert all(Path(row["original_html_path"]).read_text(encoding="utf-8") == HTML_FIXTURE
               for row in variants)
    observed = m5.make_perturbations(dict(reversed(list(sample.items()))),
                                     manifest, src, tmp_path / "modified_again")
    assert [x["doc_id"] for x in variants] == [x["doc_id"] for x in observed]
    with pytest.raises(ValueError, match="unavailable"):
        m5.make_perturbations(sample, {}, src, tmp_path / "missing")


def test_robustness_paired_comparison():
    sample = sample_for("a", "b")
    a, b = synthetic_gold("a"), synthetic_gold("b")
    gold = m5.gold_for(sample, [a, b])
    original = predictions(a, b)
    changed = predictions(dict(a, title="Wrong"), b)
    report, transitions = m5.evaluate_robustness(
        gold, [{"doc_id": "a"}], original, original, changed, original, 1)
    assert report["sample_ids"] == ["a"]
    assert report["delta_modified_minus_original"]["classical"] == pytest.approx(-1 / len(m5.FIELDS))
    assert report["delta_modified_minus_original"]["llm"] == 0
    assert any(row["field"] == "title" and row["modified_result"] == "error"
               for row in transitions)
    with pytest.raises(ValueError, match="subset"):
        m5.evaluate_robustness(gold, [{"doc_id": "x"}], original, original, changed, original, 1)


def test_cli_generates_real_files_from_synthetic_input(tmp_path):
    sample = tmp_path / "sample.csv"
    gold = tmp_path / "gold.csv"
    classical = tmp_path / "classical.csv"
    llm = tmp_path / "llm.csv"
    report = tmp_path / "report.json"
    details = tmp_path / "details.csv"
    template = tmp_path / "template.csv"
    row = synthetic_gold("a")
    fields = ("doc_id", "source_url")
    m5.write_csv(sample, fields, [{k: row[k] for k in fields}])
    columns = ("doc_id",) + m5.FIELDS + ("annotated_by",)
    m5.write_csv(gold, columns, [row])
    m5.write_csv(classical, columns, [row])
    m5.write_csv(llm, columns, [row])
    common = ["--sample", str(sample), "--sample-count", "1"]
    assert m5.main(["annotation-template", *common, "--out", str(template)]) == 0
    assert m5.read_csv(template)[0]["annotated_by"] == ""
    with pytest.raises(SystemExit) as failure:
        m5.main(["annotation-template", *common, "--out", str(template)])
    assert failure.value.code == 2
    with pytest.raises(SystemExit) as failure:
        m5.main(["annotation-template", *common, "--out", str(sample)])
    assert failure.value.code == 2
    assert m5.main(["evaluate", *common, "--gold", str(gold), "--classical", str(classical),
                    "--llm", str(llm), "--report", str(report), "--details", str(details)]) == 0
    assert json.loads(report.read_text(encoding="utf-8"))["classical"]["overall"]["exactness"] == 1
    with details.open(encoding="utf-8", newline="") as stream:
        assert len(list(csv.DictReader(stream))) == 2 * len(m5.FIELDS)


def test_csv_duplicate_and_malformed_rows_are_errors(tmp_path):
    path = tmp_path / "bad.csv"
    path.write_text("doc_id,title\na\n", encoding="utf-8")
    with pytest.raises(ValueError, match="malformed row"):
        m5.read_csv(path)
    path.write_text("doc_id,doc_id\na,b\n", encoding="utf-8")
    with pytest.raises(ValueError, match="duplicate headers"):
        m5.read_csv(path)
