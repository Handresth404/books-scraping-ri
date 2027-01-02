"""M5: offline, paired evaluation of classical and LLM book extraction."""

from __future__ import annotations

import argparse
import csv
import hashlib
import html
import json
import math
import re
import statistics
import unicodedata
from decimal import Decimal, InvalidOperation
from html.parser import HTMLParser
from pathlib import Path
from typing import Any, Iterable
from urllib.parse import urlsplit

FIELDS = (
    "book_id", "title", "category", "description", "price", "currency",
    "rating", "available_stock", "number_of_reviews", "image_url", "source_url",
)
REQUIRED = frozenset(FIELDS) - {"description", "rating", "available_stock"}
INT_FIELDS = frozenset({"rating", "available_stock", "number_of_reviews"})
STATES = ("correct", "correct_absent", "omission", "error", "invention")


def text(value: Any) -> str:
    return " ".join(unicodedata.normalize("NFC", str(value)).split())


def absent(value: Any) -> bool:
    return value is None or isinstance(value, str) and (
        not value.strip() or value.strip().lower() == "null"
    )


def normalized(field: str, value: Any) -> Any:
    """Normalize representation only; reject invalid domain values."""
    if absent(value):
        return None
    if not isinstance(value, (str, int, float, Decimal)) or isinstance(value, bool):
        raise ValueError(f"invalid {field}: expected scalar")
    value = text(value)
    if field == "price":
        try:
            price = Decimal(value)
        except InvalidOperation as exc:
            raise ValueError(f"invalid decimal {field}: {value!r}") from exc
        if not price.is_finite() or price < 0:
            raise ValueError(f"invalid decimal {field}: {value!r}")
        return price
    if field in INT_FIELDS:
        if not re.fullmatch(r"\d+", value):
            raise ValueError(f"invalid integer {field}: {value!r}")
        n = int(value)
        if field == "rating" and not 1 <= n <= 5:
            raise ValueError(f"rating outside 1–5: {n}")
        return n
    if field == "currency":
        value = value.upper()
        if not re.fullmatch(r"[A-Z]{3}", value):
            raise ValueError(f"invalid currency: {value!r}")
    if field in {"image_url", "source_url"}:
        parsed = urlsplit(value)
        if parsed.scheme not in {"http", "https"} or not parsed.netloc:
            raise ValueError(f"invalid absolute {field}: {value!r}")
    return value


def read_csv(path: Path, required: Iterable[str] = ("doc_id",)) -> list[dict]:
    with path.open(encoding="utf-8-sig", newline="") as stream:
        reader = csv.DictReader(stream)
        headers = reader.fieldnames or []
        if len(set(headers)) != len(headers):
            raise ValueError(f"{path}: duplicate headers")
        missing = set(required) - set(headers)
        if missing:
            raise ValueError(f"{path}: missing columns: {sorted(missing)}")
        rows = []
        for i, row in enumerate(reader, 2):
            if None in row or any(v is None for v in row.values()):
                raise ValueError(f"{path}:{i}: malformed row")
            rows.append(row)
    return rows


def by_id(rows: Iterable[dict], name: str) -> dict[str, dict]:
    result = {}
    for row in rows:
        doc_id = row.get("doc_id")
        if not isinstance(doc_id, str) or not doc_id.strip() or doc_id != doc_id.strip():
            raise ValueError(f"{name}: invalid doc_id {doc_id!r}")
        if doc_id in result:
            raise ValueError(f"{name}: duplicate doc_id {doc_id!r}")
        result[doc_id] = row
    return result


def write_csv(path: Path, columns: Iterable[str], rows: Iterable[dict]) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    with path.open("w", encoding="utf-8", newline="") as stream:
        writer = csv.DictWriter(stream, fieldnames=list(columns))
        writer.writeheader()
        writer.writerows(rows)


def write_json(path: Path, value: Any) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(value, indent=2, ensure_ascii=False, allow_nan=False) + "\n",
                    encoding="utf-8")


def read_jsonl(path: Path) -> list[dict]:
    results = []
    with path.open(encoding="utf-8-sig") as stream:
        for i, line in enumerate(stream, 1):
            if not line.strip():
                continue
            item = json.loads(line)
            if not isinstance(item, dict):
                raise ValueError(f"{path}:{i}: expected JSON object")
            results.append(item)
    return results


def write_jsonl(path: Path, rows: Iterable[dict]) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    with path.open("w", encoding="utf-8", newline="\n") as stream:
        for item in rows:
            stream.write(json.dumps(item, ensure_ascii=False, allow_nan=False) + "\n")


def stable_order(ids: Iterable[str], seed: str) -> list[str]:
    # Hash ordering is independent of CSV row order and PRNG version.
    return sorted(ids, key=lambda x: (hashlib.sha256((seed + "\0" + x).encode()).hexdigest(), x))


def frozen_sample(rows: list[dict], count: int) -> dict[str, dict]:
    sample = by_id(rows, "sample")
    if count <= 0 or len(sample) != count:
        raise ValueError(f"expected exactly {count} sample IDs; got {len(sample)}")
    return sample


def annotation_template(sample: dict[str, dict]) -> list[dict]:
    return [
        {"doc_id": doc_id, **{field: "" for field in FIELDS},
         "source_url": row.get("source_url", ""), "annotated_by": ""}
        for doc_id, row in sample.items()
    ]


def gold_for(sample: dict[str, dict], rows: list[dict]) -> dict[str, dict]:
    gold = by_id(rows, "human gold")
    if set(gold) != set(sample):
        raise ValueError("gold IDs must match frozen sample exactly")
    for doc_id, row in gold.items():
        if absent(row.get("annotated_by")):
            raise ValueError(f"{doc_id}: missing human annotator")
        for field in FIELDS:
            if field not in row:
                raise ValueError(f"{doc_id}: missing gold field {field}")
            val = normalized(field, row[field])
            if field in REQUIRED and val is None:
                raise ValueError(f"{doc_id}: required gold field {field} is null")
        url = sample[doc_id].get("source_url")
        if url and normalized("source_url", url) != normalized("source_url", row["source_url"]):
            raise ValueError(f"{doc_id}: source URL disagrees with frozen sample")
    return gold


def classify(field: str, expected: Any, actual: Any) -> str:
    expected = normalized(field, expected)
    if absent(actual):
        return "correct_absent" if expected is None else "omission"
    if expected is None:
        return "invention"
    try:
        actual = normalized(field, actual)
    except ValueError:
        return "error"
    return "correct" if actual == expected else "error"


def empty_counts() -> dict[str, int]:
    return dict.fromkeys(STATES, 0)


def summary(counts: dict[str, int]) -> dict:
    total = sum(counts.values())
    expected_present = counts["correct"] + counts["omission"] + counts["error"]
    expected_absent = counts["correct_absent"] + counts["invention"]
    return {
        **counts,
        "comparisons": total,
        "expected_present": expected_present,
        "expected_absent": expected_absent,
        "exactness": (counts["correct"] + counts["correct_absent"]) / total if total else None,
        "accuracy_nonnull": counts["correct"] / expected_present if expected_present else None,
        "omission_rate": counts["omission"] / expected_present if expected_present else None,
        "error_rate": counts["error"] / expected_present if expected_present else None,
        "invention_rate": counts["invention"] / expected_absent if expected_absent else None,
    }


def latency_stats(rows: dict[str, dict], ids: Iterable[str]) -> dict:
    values, missing = [], 0
    for doc_id in ids:
        value = rows.get(doc_id, {}).get("latency_ms")
        if absent(value):
            missing += 1
            continue
        try:
            n = float(value)
        except (TypeError, ValueError) as exc:
            raise ValueError(f"{doc_id}: invalid latency_ms {value!r}") from exc
        if not math.isfinite(n) or n < 0:
            raise ValueError(f"{doc_id}: invalid latency_ms {value!r}")
        values.append(n)
    values.sort()
    return {
        "measured": len(values), "missing": missing, "units": "ms",
        "mean": statistics.mean(values) if values else None,
        "median": statistics.median(values) if values else None,
        "p95_nearest_rank": values[math.ceil(.95 * len(values)) - 1] if values else None,
    }


def evaluate_extractor(
    gold: dict[str, dict], predictions: dict[str, dict], extractor: str,
    latency: dict[str, dict] | None = None,
) -> tuple[dict, list[dict]]:
    fields = {field: empty_counts() for field in FIELDS}
    totals = empty_counts()
    details = []
    fully_correct = 0
    for doc_id, reference in gold.items():
        output = predictions.get(doc_id, {})
        all_exact = True
        for field in FIELDS:
            state = classify(field, reference[field], output.get(field))
            fields[field][state] += 1
            totals[state] += 1
            all_exact &= state in {"correct", "correct_absent"}
            details.append({
                "extractor": extractor, "doc_id": doc_id, "field": field,
                "expected": reference[field], "actual": output.get(field),
                "result": state, "prediction_row_present": doc_id in predictions,
            })
        fully_correct += int(all_exact)
    expected = len(gold)
    missing = sorted(set(gold) - set(predictions))
    extras = sorted(set(predictions) - set(gold))
    return {
        "extractor": extractor,
        "sample_documents": expected, "predicted_documents": expected - len(missing),
        "coverage": (expected - len(missing)) / expected if expected else None,
        "missing_doc_ids": missing, "out_of_sample_doc_ids": extras,
        "fully_correct_documents": fully_correct,
        "overall": summary(totals),
        "by_field": {field: summary(counts) for field, counts in fields.items()},
        "latency": latency_stats(predictions if latency is None else latency, gold),
    }, details


DETAIL_COLUMNS = ("extractor", "doc_id", "field", "expected", "actual", "result",
                  "prediction_row_present")


def evaluate(gold: dict[str, dict], classical: dict[str, dict], llm: dict[str, dict],
             classical_latency: dict[str, dict] | None = None,
             llm_latency: dict[str, dict] | None = None) -> tuple[dict, list[dict]]:
    m3, d3 = evaluate_extractor(gold, classical, "classical", classical_latency)
    m4, d4 = evaluate_extractor(gold, llm, "llm", llm_latency)
    return {
        "sample_size": len(gold), "fields": list(FIELDS),
        "classical": m3, "llm": m4,
        "delta_llm_minus_classical_exactness": (
            m4["overall"]["exactness"] - m3["overall"]["exactness"] if gold else None
        ),
    }, d3 + d4


def validate_enrichment(enrichment: Any) -> dict:
    if not isinstance(enrichment, dict) or not enrichment:
        raise ValueError("enrichment must be a nonempty object")
    clean = {}
    for key, value in enrichment.items():
        if not isinstance(key, str) or not key.strip() or key != key.strip():
            raise ValueError("invalid enrichment key")
        if value is None:
            clean[key] = None
        elif isinstance(value, str):
            clean[key] = text(value)
        elif isinstance(value, list) and all(isinstance(v, str) for v in value):
            clean[key] = [text(v) for v in value if text(v)]
        else:
            raise ValueError(f"enrichment field {key}: expected text, list of texts or null")
    if not any(value for value in clean.values()):
        raise ValueError("empty enrichment")
    return clean


def approved_enrichment(sample: dict[str, dict], rows: list[dict], reviews: list[dict]) -> tuple[list[dict], dict]:
    data = by_id(rows, "enrichments")
    decisions = by_id(reviews, "human enrichment reviews")
    extra = (set(data) | set(decisions)) - set(sample)
    if extra:
        raise ValueError(f"enrichment IDs outside frozen sample: {sorted(extra)}")
    output, rejected, pending = [], [], []
    for doc_id in sample:
        review = decisions.get(doc_id)
        if review is None:
            pending.append(doc_id)
            continue
        approval = str(review.get("approved", "")).strip().lower()
        if not approval:
            pending.append(doc_id)
            continue
        if approval not in {"true", "false"} or absent(review.get("annotated_by")):
            raise ValueError(f"{doc_id}: human enrichment approval must be true/false and signed")
        if approval == "false":
            rejected.append(doc_id)
            continue
        if doc_id not in data:
            raise ValueError(f"{doc_id}: cannot approve missing enrichment")
        item = data[doc_id]
        clean = validate_enrichment(item.get("enrichment"))
        # The input 'validated' marker is deliberately ignored.
        # Approval must come from the independent manual review file.
        expected_hash = enrichment_sha256(clean)
        if review.get("enrichment_sha256") != expected_hash:
            raise ValueError(f"{doc_id}: review hash does not match current enrichment")
        output.append({"doc_id": doc_id, "validated": True, "enrichment": clean})
    return output, {"approved": len(output), "rejected_doc_ids": rejected,
                    "pending_doc_ids": pending}


def enrichment_sha256(enrichment: dict) -> str:
    payload = json.dumps(enrichment, sort_keys=True, ensure_ascii=False, separators=(",", ":"))
    return hashlib.sha256(payload.encode("utf-8")).hexdigest()


def enrichment_review_template(sample: dict[str, dict], rows: list[dict]) -> list[dict]:
    data = by_id(rows, "enrichments")
    if set(data) - set(sample):
        raise ValueError("enrichment IDs outside frozen sample")
    return [{
        "doc_id": doc_id, "annotated_by": "", "approved": "",
        "enrichment_sha256": enrichment_sha256(validate_enrichment(data[doc_id]["enrichment"])),
        "notes": "",
    } for doc_id in sample if doc_id in data]


class HTMLCapture(HTMLParser):
    """Track actual HTML tags by positions without modifying text or attributes."""

    def __init__(self, content: str):
        super().__init__(convert_charrefs=True)
        self.content = content
        self.line_starts = [0] + [m.end() for m in re.finditer("\n", content)]
        self.starts = []
        self.ends = []
        self.visible_data = []
        self.hidden = 0
        self.feed(content)
        self.close()

    def source_offset(self) -> int:
        line, col = self.getpos()
        return self.line_starts[line - 1] + col

    def handle_starttag(self, tag, attrs):
        start = self.source_offset()
        raw = self.get_starttag_text()
        self.starts.append((tag, attrs, start, start + len(raw)))
        if tag in {"script", "style"}:
            self.hidden += 1

    def handle_endtag(self, tag):
        self.ends.append((tag, self.source_offset()))
        if tag in {"script", "style"} and self.hidden:
            self.hidden -= 1

    def handle_data(self, data):
        if not self.hidden:
            self.visible_data.append(data)


def perturb_html(content: str, variant: int) -> tuple[str, str]:
    """Perturb markup, never literal text, links, pricing or rating classes."""
    parsed = HTMLCapture(content)
    if not parsed.starts:
        raise ValueError("no HTML start tags to modify")
    targets = [entry for entry in parsed.starts if entry[0] == "h1" or
               entry[0] == "p" and any(
                   k == "class" and v and set(v.split()) & {"price_color", "star-rating", "availability"}
                   for k, v in entry[1])]
    targets += [entry for entry in parsed.starts if entry[0] in {"body", "main", "article", "div", "section"}]
    if not targets:
        raise ValueError("no safe HTML content tags found")
    tag, attrs, start, end = targets[variant % len(targets)]
    original = content[start:end]
    mode = variant % 6
    if mode == 0:
        replacement, name = original[:-1] + ' data-m5-perturbed="true">', "inert_data_attribute"
    elif mode == 1:
        replacement, name = original + "<!-- m5 robustness: irrelevant comment -->", "insert_comment"
    elif mode == 2:
        # Change spacing between tag name and attributes; if no attrs, add trailing whitespace.
        replacement = re.sub(r"^<([a-zA-Z][\w:-]*)\s*", r"<\1  \n  ", original, count=1)
        name = "start_tag_whitespace"
    elif mode == 3:
        # HTML tags are ASCII case-insensitive; attributes and all facts are unchanged.
        replacement, name = re.sub(r"^<([a-zA-Z][\w:-]*)",
                                   lambda m: "<" + m.group(1).upper(), original, count=1), "tag_name_case"
    elif mode == 4:
        # Re-order attributes only when unique, serializing their exact values safely.
        # Fallback preserves facts and still changes markup if no suitable multi-attribute tag.
        if len(attrs) >= 2 and len(dict(attrs)) == len(attrs):
            parts = [f' {key}="{html.escape(value, quote=True)}"' if value is not None else f" {key}"
                     for key, value in reversed(attrs)]
            replacement, name = "<" + tag + "".join(parts) + ">", "attribute_order"
        else:
            replacement, name = original[:-1] + ' data-m5-test="1">', "inert_data_attribute_fallback"
    else:
        # A harmless wrapper changes structure without changing the title fact.
        title = next((entry for entry in parsed.starts if entry[0] == "h1"), None)
        title_end = next((pos for t, pos in parsed.ends if title and t == "h1" and pos >= title[3]), None)
        if title is not None and title_end is not None:
            inside = content[title[3]:title_end]
        else:
            inside = ""
        if inside.strip() and "<" not in inside:
            start, end = title[3], title_end
            replacement = '<span data-m5-wrapper="1">' + inside + '</span>'
            name = "title_text_wrapper"
        else:
            replacement, name = original + "<!-- m5 safe fallback -->", "insert_comment_fallback"
    changed = content[:start] + replacement + content[end:]
    if changed == content:
        raise ValueError("perturbation did not change HTML")
    after = HTMLCapture(changed)
    if text("".join(parsed.visible_data)) != text("".join(after.visible_data)):
        raise ValueError("perturbation unexpectedly changed visible text")
    if semantic_tags(parsed) != semantic_tags(after):
        raise ValueError("perturbation unexpectedly changed semantic HTML attributes")
    return changed, name


def semantic_tags(parsed: HTMLCapture) -> list:
    result = []
    for tag, attrs, *_ in parsed.starts:
        if tag == "span" and ("data-m5-wrapper", "1") in attrs:
            continue
        result.append((tag, sorted((key, value or "") for key, value in attrs
                                  if not key.startswith("data-m5-"))))
    return result


def sha_file(path: Path) -> str:
    return hashlib.sha256(path.read_bytes()).hexdigest()


def make_perturbations(sample: dict[str, dict], html_manifest: dict[str, dict],
                       html_root: Path, target: Path, count: int = 10,
                       seed: str = "books-m5-robustness-v1",
                       path_column: str = "html_path") -> list[dict]:
    if not 0 < count <= len(sample):
        raise ValueError(f"invalid robustness count {count}")
    missing = set(sample) - set(html_manifest)
    if missing:
        raise ValueError(f"HTML unavailable for frozen sample: {sorted(missing)}")
    chosen = stable_order(sample, seed)[:count]
    target.mkdir(parents=True, exist_ok=True)
    root = html_root.resolve()
    result = []
    for variant, doc_id in enumerate(chosen):
        source_name = html_manifest[doc_id].get(path_column)
        if not source_name:
            raise ValueError(f"{doc_id}: no HTML path in manifest")
        source = (root / str(source_name).replace("\\", "/")).resolve()
        if not source.is_relative_to(root):
            raise ValueError(f"{doc_id}: HTML path outside html root")
        if not source.is_file():
            raise ValueError(f"{doc_id}: HTML not found: {source}")
        original = source.read_text(encoding="utf-8-sig")
        changed, transform = perturb_html(original, variant)
        # Filename doesn't interpolate untrusted IDs; all records have stable hashes.
        destination = (target / (hashlib.sha256(doc_id.encode()).hexdigest() + ".html")).resolve()
        if destination == source:
            raise ValueError("perturbations must not overwrite original HTML")
        destination.write_text(changed, encoding="utf-8", newline="")
        result.append({"doc_id": doc_id, "original_html_path": str(source),
                       "html_path": str(destination),
                       "original_sha256": sha_file(source), "modified_sha256": sha_file(destination),
                       "transformation": transform})
    return result


def evaluate_robustness(gold: dict[str, dict], manifest: list[dict],
                        classical_original: dict[str, dict], llm_original: dict[str, dict],
                        classical_changed: dict[str, dict], llm_changed: dict[str, dict],
                        count: int = 10) -> tuple[dict, list[dict]]:
    variants = frozen_sample(manifest, count)
    if not set(variants) <= set(gold):
        raise ValueError("robustness IDs must be a subset of human gold")
    subset = {doc_id: gold[doc_id] for doc_id in variants}
    original, _ = evaluate(subset, classical_original, llm_original)
    changed, _ = evaluate(subset, classical_changed, llm_changed)
    transitions = []
    for name, before, after in (
        ("classical", classical_original, classical_changed), ("llm", llm_original, llm_changed),
    ):
        for doc_id, row in subset.items():
            for field in FIELDS:
                b = classify(field, row[field], before.get(doc_id, {}).get(field))
                a = classify(field, row[field], after.get(doc_id, {}).get(field))
                transitions.append({"extractor": name, "doc_id": doc_id, "field": field,
                                    "original_result": b, "modified_result": a})
    return {
        "sample_ids": list(variants),
        "original": original, "modified": changed,
        "delta_modified_minus_original": {
            name: changed[name]["overall"]["exactness"] - original[name]["overall"]["exactness"]
            for name in ("classical", "llm")
        },
    }, transitions


def table(path: Path, label: str, columns: Iterable[str] = ("doc_id",)) -> dict[str, dict]:
    return by_id(read_csv(path, columns), label)


def optional_latency(path: Path | None, label: str) -> dict[str, dict] | None:
    return None if path is None else table(path, label, ("doc_id", "latency_ms"))


def guard_outputs(args: argparse.Namespace) -> None:
    inputs = {
        value.resolve() for name, value in vars(args).items()
        if name in {"sample", "gold", "classical", "llm", "classical_latency", "llm_latency",
                    "enriched", "reviews", "manifest", "classical_modified", "llm_modified"}
        and isinstance(value, Path)
    }
    outputs = [value.resolve() for name, value in vars(args).items()
               if name in {"out", "report", "details"} and isinstance(value, Path)]
    if len(outputs) != len(set(outputs)) or inputs.intersection(outputs):
        raise ValueError("input/output paths must be different")
    if args.command in {"annotation-template", "enrichment-review-template"} and args.out.exists():
        raise ValueError("template already exists; choose another output to preserve human work")


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    sub = parser.add_subparsers(dest="command", required=True)
    for name in ("annotation-template", "evaluate", "enrichment-review-template",
                 "approve-enrichment", "perturb", "robustness"):
        command = sub.add_parser(name)
        command.add_argument("--sample", type=Path, required=True)
        command.add_argument("--sample-count", type=int, default=50)
        if name in {"annotation-template", "enrichment-review-template", "approve-enrichment",
                    "perturb"}:
            command.add_argument("--out", type=Path, required=True)
        if name in {"evaluate", "robustness"}:
            for col in ("gold", "classical", "llm", "report", "details"):
                command.add_argument("--" + col, type=Path, required=True)
        if name == "evaluate":
            command.add_argument("--classical-latency", type=Path)
            command.add_argument("--llm-latency", type=Path)
        if name in {"enrichment-review-template", "approve-enrichment"}:
            command.add_argument("--enriched", type=Path, required=True)
        if name == "approve-enrichment":
            command.add_argument("--reviews", type=Path, required=True)
            command.add_argument("--report", type=Path, required=True)
        if name == "perturb":
            command.add_argument("--manifest", type=Path, required=True)
            command.add_argument("--html-root", type=Path, required=True)
            command.add_argument("--html-path-column", default="html_path")
            command.add_argument("--directory", type=Path, required=True)
            command.add_argument("--seed", default="books-m5-robustness-v1")
            command.add_argument("--count", type=int, default=10)
        if name == "robustness":
            for col in ("manifest", "classical-modified", "llm-modified"):
                command.add_argument("--" + col, type=Path, required=True)
            command.add_argument("--count", type=int, default=10)
    args = parser.parse_args(argv)
    try:
        guard_outputs(args)
        sample = frozen_sample(read_csv(args.sample), args.sample_count)
        if args.command == "annotation-template":
            write_csv(args.out, ("doc_id",) + FIELDS + ("annotated_by",), annotation_template(sample))
        elif args.command in {"enrichment-review-template", "approve-enrichment"}:
            rows = read_jsonl(args.enriched)
            columns = ("doc_id", "annotated_by", "approved", "enrichment_sha256", "notes")
            if args.command == "enrichment-review-template":
                write_csv(args.out, columns, enrichment_review_template(sample, rows))
            else:
                approved, report = approved_enrichment(sample, rows,
                    read_csv(args.reviews, columns))
                write_jsonl(args.out, approved)
                write_json(args.report, report)
        elif args.command == "perturb":
            rows = table(args.manifest, "HTML manifest", ("doc_id", args.html_path_column))
            manifest = make_perturbations(sample, rows, args.html_root, args.directory,
                                          args.count, args.seed, args.html_path_column)
            write_csv(args.out, (
                "doc_id", "original_html_path", "html_path", "original_sha256", "modified_sha256",
                "transformation",
            ), manifest)
        else:
            gold = gold_for(sample, read_csv(args.gold, ("doc_id",) + FIELDS + ("annotated_by",)))
            classical, llm = table(args.classical, "classical"), table(args.llm, "llm")
            if args.command == "evaluate":
                report, rows = evaluate(gold, classical, llm,
                    optional_latency(args.classical_latency, "classical latency"),
                    optional_latency(args.llm_latency, "llm latency"))
                columns = DETAIL_COLUMNS
            else:
                report, rows = evaluate_robustness(gold, read_csv(args.manifest, ("doc_id", "original_html_path",
                    "html_path", "original_sha256", "modified_sha256", "transformation")), classical, llm,
                    table(args.classical_modified, "classical modified"),
                    table(args.llm_modified, "llm modified"), args.count)
                columns = ("extractor", "doc_id", "field", "original_result", "modified_result")
            write_json(args.report, report)
            write_csv(args.details, columns, rows)
        return 0
    except (OSError, ValueError, KeyError, TypeError) as exc:
        parser.exit(2, f"M5: {exc}\n")


if __name__ == "__main__":
    raise SystemExit(main())
