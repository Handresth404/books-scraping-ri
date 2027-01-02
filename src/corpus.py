"""M6: build comparable information-retrieval corpora from local artifacts."""

from __future__ import annotations

import argparse
import csv
import hashlib
import json
import os
import re
import tempfile
from html.parser import HTMLParser
from pathlib import Path
from urllib.parse import urlsplit


class CorpusError(ValueError):
    """An invalid or incomplete upstream artifact."""


_VOID = frozenset("area base br col embed hr img input link meta param source track wbr".split())
_BLOCK = frozenset(
    "address article aside blockquote br dd details dialog div dl dt fieldset "
    "figcaption figure footer form h1 h2 h3 h4 h5 h6 header hgroup hr li main "
    "nav ol p pre section summary table tbody td th thead tfoot tr ul".split()
)
_INVISIBLE = frozenset("head script style template noscript title".split())
_HIDDEN_STYLE = re.compile(
    r"(?:^|;)\s*(?:display\s*:\s*none|visibility\s*:\s*(?:hidden|collapse))"
    r"\s*(?:!important\s*)?(?=;|$)",
    flags=re.IGNORECASE,
)
_META_CHARSET = re.compile(
    rb"<meta\b[^>]*\bcharset\s*=\s*['\"]?\s*([a-zA-Z0-9._-]+)",
    flags=re.IGNORECASE,
)
_PATH_COLUMNS = ("html_path", "local_path", "path", "file_path", "raw_path")
_STATUS_COLUMNS = ("status", "http_status", "status_code", "http_code", "success")
_SUCCESS = frozenset(
    ("200", "200 ok", "ok", "success", "true", "1", "downloaded", "complete",
     "completed", "saved", "cached", "reused", "already_downloaded")
)
CORPUS_FILES = {
    "A": "corpus_A.jsonl",
    "B": "corpus_B.jsonl",
    "A50": "corpus_A50.jsonl",
    "B50": "corpus_B50.jsonl",
    "C50": "corpus_C50.jsonl",
}
REPORT_NAME = "m6_corpus_report.json"


def normal_text(value: str) -> str:
    return " ".join(value.split())


class _VisibleText(HTMLParser):
    """Extract static text nodes; retain visible navigation as baseline noise."""

    def __init__(self) -> None:
        super().__init__(convert_charrefs=True)
        self.stack: list[tuple[str, bool]] = []
        self.body_seen = False
        self.body_parts: list[str] = []
        self.fragment_parts: list[str] = []

    def _append(self, value: str) -> None:
        if self.stack and self.stack[-1][1]:
            return
        if any(tag == "body" for tag, _ in self.stack):
            self.body_parts.append(value)
        elif not self.body_seen:
            self.fragment_parts.append(value)

    def handle_starttag(self, tag: str, attrs: list[tuple[str, str | None]]) -> None:
        if tag == "body":
            self.body_seen = True
            # HTML permits an omitted </head> before <body>.
            for i, (ancestor, _) in enumerate(self.stack):
                if ancestor == "head":
                    del self.stack[i:]
                    break
        attributes = dict(attrs)
        parent_hidden = bool(self.stack and self.stack[-1][1])
        hidden = (
            parent_hidden
            or tag in _INVISIBLE
            or "hidden" in attributes
            or bool(_HIDDEN_STYLE.search(attributes.get("style") or ""))
        )
        if tag in _BLOCK and not hidden:
            self._append(" ")
        if tag not in _VOID:
            self.stack.append((tag, hidden))

    def handle_startendtag(self, tag: str, attrs: list[tuple[str, str | None]]) -> None:
        self.handle_starttag(tag, attrs)
        self.handle_endtag(tag)

    def handle_endtag(self, tag: str) -> None:
        for i in range(len(self.stack) - 1, -1, -1):
            if self.stack[i][0] == tag:
                was_hidden = self.stack[i][1]
                del self.stack[i:]
                if tag in _BLOCK and not was_hidden:
                    self._append(" ")
                return

    def handle_data(self, data: str) -> None:
        self._append(data)

    def text(self) -> str:
        parts = self.body_parts if self.body_seen else self.fragment_parts
        return normal_text("".join(parts))


def visible_text(html: str) -> str:
    parser = _VisibleText()
    parser.feed(html)
    parser.close()
    return parser.text()


def _decode_html(raw: bytes, path: Path) -> str:
    try:
        if raw.startswith((b"\xff\xfe\x00\x00", b"\x00\x00\xfe\xff")):
            return raw.decode("utf-32")
        if raw.startswith((b"\xff\xfe", b"\xfe\xff")):
            return raw.decode("utf-16")
        if raw.startswith(b"\xef\xbb\xbf"):
            return raw.decode("utf-8-sig")
        match = _META_CHARSET.search(raw[:4096])
        encoding = match.group(1).decode("ascii") if match else "utf-8"
        return raw.decode(encoding)
    except (UnicodeError, LookupError) as exc:
        raise CorpusError(f"{path}: codificación HTML inválida: {exc}") from exc


def _csv_by_id(path: Path, required: set[str]) -> tuple[dict[str, dict[str, str]], set[str]]:
    rows: dict[str, dict[str, str]] = {}
    try:
        with path.open("r", encoding="utf-8-sig", newline="") as file:
            reader = csv.DictReader(file)
            fieldnames = reader.fieldnames or []
            headers = set(fieldnames)
            if len(headers) != len(fieldnames) or "" in headers:
                raise CorpusError(f"{path}: encabezados vacíos o duplicados")
            missing = required | {"doc_id"}
            missing -= headers
            if missing:
                raise CorpusError(f"{path}: faltan columnas {', '.join(sorted(missing))}")
            for row in reader:
                if None in row or any(value is None for value in row.values()):
                    raise CorpusError(f"{path}:{reader.line_num}: número de columnas incorrecto")
                doc_id = row["doc_id"]
                if not doc_id or any(char.isspace() for char in doc_id):
                    raise CorpusError(f"{path}:{reader.line_num}: doc_id vacío o con espacios")
                if doc_id in rows:
                    raise CorpusError(f"{path}:{reader.line_num}: doc_id duplicado {doc_id}")
                rows[doc_id] = row
    except (OSError, UnicodeError, csv.Error) as exc:
        raise CorpusError(f"No se pudo leer {path}: {exc}") from exc
    return rows, headers


def _read_urls(path: Path) -> dict[str, str]:
    rows, _ = _csv_by_id(path, {"source_url"})
    if not rows:
        raise CorpusError(f"{path}: universo vacío")
    result: dict[str, str] = {}
    seen_urls: set[str] = set()
    for doc_id, row in rows.items():
        url = row["source_url"]
        try:
            parsed = urlsplit(url)
            valid = (
                url == url.strip()
                and parsed.scheme in {"http", "https"}
                and parsed.hostname == "books.toscrape.com"
                and parsed.username is None
                and parsed.password is None
                and parsed.port in {None, 80, 443}
                and not parsed.fragment
                and bool(parsed.path)
            )
        except ValueError:
            valid = False
        if not valid:
            raise CorpusError(f"{path}: source_url inválida para {doc_id}: {url!r}")
        if url in seen_urls:
            raise CorpusError(f"{path}: source_url duplicada: {url}")
        result[doc_id] = url
        seen_urls.add(url)
    return result


def _validate_sample_size(size: int, catalog_size: int) -> None:
    if not 1 <= size <= catalog_size:
        raise CorpusError(f"Muestra de {size}: debe estar entre 1 y {catalog_size}")


def select_sample_ids(doc_ids: list[str], size: int = 50, seed: int = 2027) -> list[str]:
    """Stable seeded sample independent of CSV order and random-library version."""
    if len(doc_ids) != len(set(doc_ids)):
        raise CorpusError("No se puede muestrear un universo con IDs duplicados")
    _validate_sample_size(size, len(doc_ids))
    ranked = sorted(
        doc_ids,
        key=lambda doc_id: (
            hashlib.sha256(f"{seed}\0{doc_id}".encode("utf-8")).digest(),
            doc_id,
        ),
    )
    return sorted(ranked[:size])


def _load_sample(path: Path, urls: dict[str, str], sample_size: int) -> list[str]:
    _validate_sample_size(sample_size, len(urls))
    sample, headers = _csv_by_id(path, set())
    if len(sample) != sample_size:
        raise CorpusError(f"{path}: se requieren {sample_size} IDs, hay {len(sample)}")
    extras = sorted(sample.keys() - urls.keys())
    if extras:
        raise CorpusError(f"{path}: IDs ajenos al catálogo: {', '.join(extras[:5])}")
    if "source_url" in headers:
        for doc_id, row in sample.items():
            if row["source_url"] != urls[doc_id]:
                raise CorpusError(f"{path}: source_url no coincide con M1: {doc_id}")
    return sorted(sample)


def _atomic_write(path: Path, content: bytes) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    temporary: Path | None = None
    try:
        with tempfile.NamedTemporaryFile(dir=path.parent, prefix=f".{path.name}.", delete=False) as file:
            temporary = Path(file.name)
            file.write(content)
        os.replace(temporary, path)
    finally:
        if temporary is not None:
            temporary.unlink(missing_ok=True)


def freeze_sample(urls_path: Path, output_path: Path, size: int = 50, seed: int = 2027) -> list[str]:
    urls = _read_urls(urls_path)
    chosen = select_sample_ids(list(urls), size=size, seed=seed)
    if output_path.exists():
        existing = _load_sample(output_path, urls, size)
        if existing != chosen:
            raise CorpusError(
                f"{output_path}: la muestra congelada difiere. Conservarla y coordinar "
                "con el equipo; no se sobrescribe."
            )
        return existing
    _atomic_write(output_path, ("doc_id\n" + "\n".join(chosen) + "\n").encode("utf-8"))
    return chosen


def _check_exact_ids(artifact: Path, expected: set[str], actual: set[str]) -> None:
    missing, extra = sorted(expected - actual), sorted(actual - expected)
    if missing or extra:
        raise CorpusError(
            f"{artifact}: IDs incompatibles con el universo: faltan {len(missing)} "
            f"({', '.join(missing[:5])}); sobran {len(extra)} ({', '.join(extra[:5])})"
        )


def _resolve_html_path(root: Path, row: dict[str, str], doc_id: str) -> Path:
    raw_paths = [row[key].strip() for key in _PATH_COLUMNS if row.get(key, "").strip()]
    if not raw_paths:
        raise CorpusError(f"M2: falta ruta HTML para {doc_id}")
    resolved: set[Path] = set()
    for raw in raw_paths:
        # M2 may write Windows separators; files must still be under this checkout.
        path = Path(raw.replace("\\", "/"))
        candidate = (root / path).resolve()
        if not candidate.is_relative_to(root):
            raise CorpusError(f"M2: ruta HTML fuera de la raíz para {doc_id}: {raw}")
        resolved.add(candidate)
    if len(resolved) != 1:
        raise CorpusError(f"M2: rutas HTML contradictorias para {doc_id}")
    path = resolved.pop()
    if not path.is_file():
        raise CorpusError(f"M2: falta HTML local para {doc_id}: {path}")
    return path


def _read_html(root: Path, crawl_log: Path, urls: dict[str, str]) -> dict[str, str]:
    rows, headers = _csv_by_id(crawl_log, set())
    if not set(_PATH_COLUMNS) & headers:
        raise CorpusError(f"{crawl_log}: falta columna de ruta HTML")
    if not set(_STATUS_COLUMNS) & headers:
        raise CorpusError(f"{crawl_log}: falta columna de estado de descarga")
    _check_exact_ids(crawl_log, set(urls), set(rows))
    docs: dict[str, str] = {}
    seen_paths: set[Path] = set()
    for doc_id in sorted(urls):
        row = rows[doc_id]
        statuses = [row[key].strip().casefold() for key in _STATUS_COLUMNS if row.get(key, "").strip()]
        if not statuses or any(value not in _SUCCESS for value in statuses):
            raise CorpusError(f"{crawl_log}: descarga no exitosa para {doc_id}: {statuses}")
        if "source_url" in headers and row["source_url"] != urls[doc_id]:
            raise CorpusError(f"{crawl_log}: source_url no coincide con M1: {doc_id}")
        path = _resolve_html_path(root, row, doc_id)
        if path in seen_paths:
            raise CorpusError(f"{crawl_log}: ruta HTML usada por más de un ID: {path}")
        seen_paths.add(path)
        try:
            text = visible_text(_decode_html(path.read_bytes(), path))
        except OSError as exc:
            raise CorpusError(f"No se pudo leer HTML para {doc_id}: {exc}") from exc
        if not text:
            raise CorpusError(f"HTML sin texto visible para {doc_id}: {path}")
        docs[doc_id] = text
    return docs


def _read_classical(path: Path, urls: dict[str, str]) -> dict[str, str]:
    rows, headers = _csv_by_id(path, {"title", "category", "description"})
    _check_exact_ids(path, set(urls), set(rows))
    docs: dict[str, str] = {}
    for doc_id in sorted(urls):
        row = rows[doc_id]
        title = normal_text(row["title"])
        category = normal_text(row["category"])
        description = normal_text(row["description"])
        if not title or not category:
            raise CorpusError(f"{path}: título o categoría vacíos para {doc_id}")
        if "source_url" in headers and row["source_url"] != urls[doc_id]:
            raise CorpusError(f"{path}: source_url no coincide con M1: {doc_id}")
        docs[doc_id] = " ".join(part for part in (title, category, description) if part)
    return docs


def _unique_json_object(pairs: list[tuple[str, object]]) -> dict[str, object]:
    result = {}
    for key, value in pairs:
        if key in result:
            raise CorpusError(f"JSON con clave duplicada: {key}")
        result[key] = value
    return result


def _enriched_text(enrichment: object, reference: str) -> str:
    if not isinstance(enrichment, dict):
        raise CorpusError(f"{reference}: enrichment debe ser un objeto JSON")
    parts: list[str] = []
    for key in sorted(enrichment):
        value = enrichment[key]
        if value is None:
            continue
        if isinstance(value, str):
            parts.append(normal_text(value))
        elif isinstance(value, list) and all(isinstance(item, str) for item in value):
            parts.extend(normal_text(item) for item in value)
        else:
            raise CorpusError(f"{reference}: enriquecimiento {key!r} no es texto ni lista de textos")
    result = " ".join(part for part in parts if part)
    if not result:
        raise CorpusError(f"{reference}: enriquecimiento aprobado sin contenido indexable")
    return result


def _read_validated_enrichments(path: Path, sample_ids: set[str]) -> dict[str, str]:
    docs: dict[str, str] = {}
    try:
        with path.open("r", encoding="utf-8-sig") as file:
            for number, line in enumerate(file, 1):
                if not line.strip():
                    raise CorpusError(f"{path}:{number}: línea JSONL vacía")
                reference = f"{path}:{number}"
                try:
                    record = json.loads(line, object_pairs_hook=_unique_json_object)
                except (json.JSONDecodeError, CorpusError) as exc:
                    raise CorpusError(f"{reference}: {exc}") from exc
                if not isinstance(record, dict):
                    raise CorpusError(f"{reference}: registro debe ser un objeto")
                doc_id = record.get("doc_id")
                if not isinstance(doc_id, str) or doc_id not in sample_ids:
                    raise CorpusError(f"{reference}: doc_id ajeno a la muestra: {doc_id!r}")
                if doc_id in docs:
                    raise CorpusError(f"{reference}: doc_id duplicado: {doc_id}")
                if record.get("validated") is not True:
                    raise CorpusError(f"{reference}: enriquecimiento sin aprobación de M5: {doc_id}")
                docs[doc_id] = _enriched_text(record.get("enrichment"), reference)
    except (OSError, UnicodeError) as exc:
        raise CorpusError(f"No se pudo leer {path}: {exc}") from exc
    return docs


def _jsonl(ids: list[str], urls: dict[str, str], docs: dict[str, str]) -> bytes:
    return "".join(
        json.dumps(
            {"doc_id": doc_id, "source_url": urls[doc_id], "text": docs[doc_id]},
            ensure_ascii=False,
            separators=(",", ":"),
        ) + "\n"
        for doc_id in ids
    ).encode("utf-8")


def _sha(content: bytes) -> str:
    return hashlib.sha256(content).hexdigest()


def _ids_sha(ids: list[str]) -> str:
    return _sha(("\n".join(ids) + "\n").encode("utf-8"))


def build_corpora(
    urls_path: Path,
    crawl_log: Path,
    classical_path: Path,
    sample_path: Path,
    enriched_path: Path,
    output_dir: Path,
    *,
    root: Path,
    sample_size: int = 50,
    allow_unenriched: bool = False,
    overwrite: bool = False,
) -> dict:
    root = root.resolve()
    urls = _read_urls(urls_path)
    sample_ids = _load_sample(sample_path, urls, sample_size)
    ordered_ids = sorted(urls)
    a = _read_html(root, crawl_log, urls)
    b = _read_classical(classical_path, urls)
    enrichments = _read_validated_enrichments(enriched_path, set(sample_ids))
    missing = sorted(set(sample_ids) - enrichments.keys())
    if missing and not allow_unenriched:
        raise CorpusError(
            f"{enriched_path}: faltan {len(missing)} enriquecimientos aprobados "
            f"({', '.join(missing[:5])}). No descartar IDs; coordinar revisión M5 "
            "o usar --allow-unenriched conscientemente."
        )
    c = {
        doc_id: f"{b[doc_id]} {enrichments[doc_id]}" if doc_id in enrichments else b[doc_id]
        for doc_id in sample_ids
    }
    corpus_data = {
        "A": (ordered_ids, a),
        "B": (ordered_ids, b),
        "A50": (sample_ids, a),
        "B50": (sample_ids, b),
        "C50": (sample_ids, c),
    }
    contents: dict[str, bytes] = {}
    report: dict = {
        "catalog_count": len(ordered_ids),
        "sample_count": len(sample_ids),
        "catalog_ids_sha256": _ids_sha(ordered_ids),
        "sample_ids_sha256": _ids_sha(sample_ids),
        "approved_enrichment_count": len(enrichments),
        "enrichment_coverage_complete": not missing,
        "unenriched_ids": missing,
        "corpora": {},
    }
    for name, (ids, docs) in corpus_data.items():
        filename = CORPUS_FILES[name]
        content = _jsonl(ids, urls, docs)
        contents[filename] = content
        report["corpora"][name] = {
            "file": filename,
            "count": len(ids),
            "ids_sha256": _ids_sha(ids),
            "sha256": _sha(content),
        }
    contents[REPORT_NAME] = (json.dumps(report, ensure_ascii=False, indent=2) + "\n").encode("utf-8")

    # Validate every destination before publishing any changed file.
    to_write: list[tuple[Path, bytes]] = []
    for filename, content in contents.items():
        path = output_dir / filename
        if path.exists():
            try:
                if path.read_bytes() == content:
                    continue
            except OSError as exc:
                raise CorpusError(f"No se pudo comprobar salida {path}: {exc}") from exc
            if not overwrite:
                raise CorpusError(f"Salida existente distinta: {path}; confirmar --overwrite")
        to_write.append((path, content))
    for path, content in to_write:
        _atomic_write(path, content)
    return report


def _under(root: Path, path: str) -> Path:
    return root / Path(path)


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    commands = parser.add_subparsers(dest="command", required=True)
    sample = commands.add_parser("sample", help="Congelar muestra reproducible antes de M4")
    sample.add_argument("--root", default=".")
    sample.add_argument("--urls", default="data/processed/urls.csv")
    sample.add_argument("--output", default="data/processed/sample_ids.csv")
    sample.add_argument("--size", type=int, default=50)
    sample.add_argument("--seed", type=int, default=2027)
    build = commands.add_parser("build", help="Construir A, B, A50, B50 y C50 desde datos locales")
    build.add_argument("--root", default=".")
    build.add_argument("--urls", default="data/processed/urls.csv")
    build.add_argument("--crawl-log", default="data/processed/crawl_log.csv")
    build.add_argument("--classical", default="data/processed/books_classical.csv")
    build.add_argument("--sample", default="data/processed/sample_ids.csv")
    build.add_argument("--enriched", default="data/processed/validated_enrichment.jsonl")
    build.add_argument("--output-dir", default="data/processed/corpora")
    build.add_argument("--sample-size", type=int, default=50)
    build.add_argument("--allow-unenriched", action="store_true")
    build.add_argument("--overwrite", action="store_true")
    args = parser.parse_args(argv)
    root = Path(args.root).resolve()
    try:
        if args.command == "sample":
            output = _under(root, args.output)
            ids = freeze_sample(_under(root, args.urls), output, args.size, args.seed)
            print(f"Muestra congelada: {len(ids)} IDs en {output}")
        else:
            output_dir = _under(root, args.output_dir)
            report = build_corpora(
                _under(root, args.urls),
                _under(root, args.crawl_log),
                _under(root, args.classical),
                _under(root, args.sample),
                _under(root, args.enriched),
                output_dir,
                root=root,
                sample_size=args.sample_size,
                allow_unenriched=args.allow_unenriched,
                overwrite=args.overwrite,
            )
            print(f"Corpus construidos: {report['catalog_count']} libros, "
                  f"{report['sample_count']} en muestra, "
                  f"{report['approved_enrichment_count']} enriquecidos.")
            print(f"Reporte: {output_dir / REPORT_NAME}")
    except (CorpusError, OSError, UnicodeError) as exc:
        parser.error(str(exc))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
