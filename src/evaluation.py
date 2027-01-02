"""M8: evaluación reproducible de rankings de recuperación de información."""
from __future__ import annotations

import argparse
import csv
import hashlib
import json
import math
from collections import defaultdict
from datetime import datetime, timezone
from pathlib import Path

SAMPLE_RUNS = {(m, c) for m in ("bm25", "dense")
               for c in ("A50", "B50", "C50")}
FULL_RUNS = {("bm25", "A"), ("bm25", "B")}
ALLOWED_RUNS = SAMPLE_RUNS | FULL_RUNS


def csv_rows(path, required):
    with Path(path).open(encoding="utf-8-sig", newline="") as fh:
        reader = csv.DictReader(fh)
        if not reader.fieldnames or not set(required) <= set(reader.fieldnames):
            raise ValueError(f"{path}: faltan columnas {required}")
        if len(reader.fieldnames) != len(set(reader.fieldnames)):
            raise ValueError(f"{path}: columnas duplicadas")
        for n, row in enumerate(reader, 2):
            if None in row or any(v is None for v in row.values()):
                raise ValueError(f"{path}:{n}: número incorrecto de columnas")
            yield {key: value.strip() for key, value in row.items()}


def read_queries(path):
    queries, seen = {}, set()
    for row in csv_rows(path, ("query_id", "query")):
        qid, query = row["query_id"], row["query"]
        normalized = " ".join(query.casefold().split())
        if not qid or not query or qid in queries or normalized in seen:
            raise ValueError("Consultas vacías o duplicadas")
        queries[qid] = query
        seen.add(normalized)
    if len(queries) < 5:
        raise ValueError("Se requieren al menos cinco consultas")
    return queries


def read_qrels(path, queries):
    qrels = {qid: {} for qid in queries}
    for row in csv_rows(path, ("query_id", "doc_id", "relevance")):
        qid, doc, rel = row["query_id"], row["doc_id"], row["relevance"]
        if qid not in queries or not doc or rel not in {"0", "1", "2"}:
            raise ValueError(f"Juicio inválido: {qid!r}, {doc!r}, {rel!r}")
        if doc in qrels[qid]:
            raise ValueError(f"Juicio duplicado: {qid}/{doc}")
        qrels[qid][doc] = int(rel)
    if any(not judgments for judgments in qrels.values()):
        raise ValueError("Cada consulta requiere juicios humanos")
    return qrels


def read_ids(path, exact=None):
    ids = set()
    for row in csv_rows(path, ("doc_id",)):
        doc = row["doc_id"]
        if not doc or doc in ids:
            raise ValueError(f"{path}: doc_id vacío o duplicado: {doc!r}")
        ids.add(doc)
    if not ids or (exact is not None and len(ids) != exact):
        raise ValueError(f"{path}: cantidad de IDs inválida ({len(ids)})")
    return ids


def sha256(path):
    return hashlib.sha256(Path(path).read_bytes()).hexdigest()


def write_json(path, payload):
    path = Path(path)
    path.parent.mkdir(parents=True, exist_ok=True)
    with path.open("w", encoding="utf-8", newline="\n") as fh:
        json.dump(payload, fh, ensure_ascii=False, indent=2, allow_nan=False)
        fh.write("\n")


def freeze(queries_path, qrels_path, manifest_path, sample_ids_path,
           confirm_human_review=False, full_ids_path=None, unjudged="error"):
    if not confirm_human_review:
        raise ValueError("Confirma la revisión humana y congelación antes de rankings")
    if unjudged not in {"error", "zero"}:
        raise ValueError("Política de documentos sin juzgar inválida")
    if Path(manifest_path).exists():
        raise ValueError("El manifiesto ya existe: no se sobrescribe una congelación")
    queries = read_queries(queries_path)
    qrels = read_qrels(qrels_path, queries)
    sample = read_ids(sample_ids_path, exact=50)
    full = read_ids(full_ids_path) if full_ids_path else None
    if full is not None and not sample <= full:
        raise ValueError("El catálogo no contiene todos los IDs de la muestra")
    if full is not None and any(set(j) - full for j in qrels.values()):
        raise ValueError("Juicios fuera del catálogo")
    missing = {
        qid: {"sample": len(sample - set(judgments)),
              "full": None if full is None else len(full - set(judgments))}
        for qid, judgments in qrels.items()
    }
    if unjudged == "error" and any(
            counts["sample"] or counts["full"] for counts in missing.values()):
        raise ValueError("Hay documentos sin juicio humano; completa los qrels "
                         "o declara --unjudged zero y su naturaleza provisional")
    payload = {"schema_version": 2,
               "frozen_at_utc": datetime.now(timezone.utc).isoformat(),
               "human_review_confirmed": True,
               "queries_sha256": sha256(queries_path),
               "qrels_sha256": sha256(qrels_path),
               "sample_ids_sha256": sha256(sample_ids_path),
               "full_ids_sha256": sha256(full_ids_path) if full_ids_path else None,
               "unjudged_policy_at_freeze": unjudged,
               "unjudged_counts_by_query": missing}
    write_json(manifest_path, payload)
    return payload


def verify_freeze(queries_path, qrels_path, manifest_path, sample_ids_path,
                  full_ids_path=None):
    with Path(manifest_path).open(encoding="utf-8") as fh:
        manifest = json.load(fh)
    if not isinstance(manifest, dict) or manifest.get("schema_version") != 2:
        raise ValueError("Manifiesto no válido; se requiere versión 2 con IDs congelados")
    if manifest.get("human_review_confirmed") is not True:
        raise ValueError("Falta confirmación humana de la congelación")
    try:
        dt = datetime.fromisoformat(manifest["frozen_at_utc"])
        if dt.utcoffset() != timezone.utc.utcoffset(dt):
            raise ValueError
    except (KeyError, TypeError, ValueError):
        raise ValueError("Fecha UTC del manifiesto inválida") from None
    if (manifest.get("queries_sha256") != sha256(queries_path)
            or manifest.get("qrels_sha256") != sha256(qrels_path)):
        raise ValueError("Consultas o juicios modificados después de congelar")
    if manifest.get("sample_ids_sha256") != sha256(sample_ids_path):
        raise ValueError("IDs de muestra modificados después de congelar")
    expected_full = manifest.get("full_ids_sha256")
    if expected_full is None and full_ids_path is not None:
        raise ValueError("El universo completo no fue congelado antes de rankings")
    if expected_full is not None:
        if full_ids_path is None or expected_full != sha256(full_ids_path):
            raise ValueError("IDs de catálogo ausentes o modificados después de congelar")
    return manifest


def read_rankings(paths, queries, sample_ids, full_ids=None):
    rows = defaultdict(lambda: defaultdict(dict))
    empty = set()
    for path in paths:
        for row in csv_rows(path, ("method", "corpus", "query_id", "doc_id", "rank")):
            run = (row["method"].casefold(), row["corpus"].upper())
            qid, doc, rank_text = row["query_id"], row["doc_id"], row["rank"]
            if run not in ALLOWED_RUNS or qid not in queries:
                raise ValueError(f"Corrida o consulta inexistente: {run}, {qid}")
            universe = sample_ids if run in SAMPLE_RUNS else full_ids
            if universe is None:
                raise ValueError("Se necesitan los IDs de catálogo para A/B completos")
            slots = rows[run][qid]
            if not doc and not rank_text:
                if slots or (run, qid) in empty:
                    raise ValueError(f"Marcador vacío duplicado o mixto: {run}/{qid}")
                empty.add((run, qid))
                continue
            if not doc or not rank_text or (run, qid) in empty:
                raise ValueError(f"Documento/rank incompleto: {run}/{qid}")
            if rank_text not in map(str, range(1, 11)):
                raise ValueError(f"Rank fuera de 1–10: {rank_text}")
            rank = int(rank_text)
            if doc not in universe:
                raise ValueError(f"Documento fuera de universo: {run}/{doc}")
            if rank in slots or doc in slots.values():
                raise ValueError(f"Rank o documento duplicado: {run}/{qid}/{doc}")
            slots[rank] = doc
    result = {}
    for run, by_query in rows.items():
        if set(by_query) != set(queries):
            raise ValueError(f"Faltan consultas en {run}: {set(queries) - set(by_query)}")
        result[run] = {}
        for qid, slots in by_query.items():
            if set(slots) != set(range(1, len(slots) + 1)):
                raise ValueError(f"Ranks no contiguos: {run}/{qid}")
            result[run][qid] = [slots[i] for i in range(1, len(slots) + 1)]
    if not result:
        raise ValueError("Ninguna corrida en los rankings")
    return result


def dcg(relevances, k=10):
    return sum((2 ** rel - 1) / math.log2(i + 2)
               for i, rel in enumerate(relevances[:k]))


def evaluate_query(ranked, judgments, universe, unjudged="error"):
    if unjudged not in {"error", "zero"}:
        raise ValueError(f"Política de documentos sin juzgar inválida: {unjudged}")
    if len(ranked) > 10 or len(ranked) != len(set(ranked)):
        raise ValueError("Ranking inválido: contiene duplicados o más de 10 items")
    if not set(ranked) <= universe:
        raise ValueError("El ranking contiene documentos fuera del universo")
    restricted = {doc: rel for doc, rel in judgments.items() if doc in universe}
    if any(rel not in {0, 1, 2} for rel in restricted.values()):
        raise ValueError("Relevancia inválida")
    missing = len(universe - set(restricted))
    if missing and unjudged == "error":
        raise ValueError(f"{missing} documentos del universo no tienen juicio")
    levels = [restricted.get(doc, 0) for doc in ranked]
    ideal = dcg(sorted(restricted.values(), reverse=True))
    actual = dcg(levels)
    return {
        "precision_at_5": sum(rel > 0 for rel in levels[:5]) / 5,
        "ndcg_at_10": actual / ideal if ideal else 0.0,
        "dcg_at_10": actual,
        "idcg_at_10": ideal,
        "no_positive_judgments": ideal == 0,
        "returned": len(ranked),
        "judged_universe": len(restricted),
        "unjudged_universe": missing,
        "unjudged_retrieved_at_5": sum(doc not in restricted for doc in ranked[:5]),
        "unjudged_retrieved_at_10": sum(doc not in restricted for doc in ranked[:10]),
    }


def evaluate_rankings(queries, qrels, rankings, sample_ids, full_ids=None,
                      unjudged="error", allow_partial=False):
    if full_ids is not None and not sample_ids <= full_ids:
        raise ValueError("El catálogo no contiene todos los IDs de la muestra")
    if set(qrels) != set(queries):
        raise ValueError("Consultas y juicios no coinciden")
    if full_ids is not None:
        outside = set().union(*(set(judgments) for judgments in qrels.values())) - full_ids
        if outside:
            raise ValueError(f"Juicios fuera del catálogo: {sorted(outside)[:5]}")
    sample_missing = SAMPLE_RUNS - set(rankings)
    if sample_missing and not allow_partial:
        raise ValueError(f"Faltan corridas de muestra: {sorted(sample_missing)}")
    if not rankings:
        raise ValueError("Ninguna corrida")
    warnings = []
    if sample_missing:
        warnings.append(f"Comparación de muestra incompleta: {sorted(sample_missing)}")
    if set(rankings) & FULL_RUNS and not FULL_RUNS <= set(rankings):
        warnings.append("A/B completos: falta una corrida BM25; no existe par comparable")
    output = []
    for run, by_query in sorted(rankings.items()):
        if run not in ALLOWED_RUNS or set(by_query) != set(queries):
            raise ValueError(f"Corrida o consultas inválidas: {run}")
        universe = sample_ids if run in SAMPLE_RUNS else full_ids
        if universe is None:
            raise ValueError("No se indicó universo completo")
        individual = []
        for qid, query in queries.items():
            try:
                metrics = evaluate_query(by_query[qid], qrels[qid], universe, unjudged)
            except ValueError as exc:
                raise ValueError(f"{run}/{qid}: {exc}") from exc
            individual.append({"query_id": qid, "query": query, **metrics})
        macro = {metric: math.fsum(row[metric] for row in individual) / len(individual)
                 for metric in ("precision_at_5", "ndcg_at_10")}
        provisional = any(row["unjudged_universe"] for row in individual)
        if provisional:
            warnings.append(
                f"{run}: juicios incompletos, métricas provisionales; "
                "documentos no juzgados tratados como relevancia 0")
        output.append({"method": run[0], "corpus": run[1],
                       "universe_size": len(universe), "provisional": provisional,
                       "macro": macro, "per_query": individual})
    return {
        "schema_version": 1, "unjudged_policy": unjudged,
        "query_count": len(queries),
        "sample_comparison_complete": not sample_missing,
        "full_comparison_complete": FULL_RUNS <= set(rankings),
        "runs": output, "warnings": warnings,
    }


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__)
    sub = parser.add_subparsers(dest="action", required=True)
    frozen = sub.add_parser("freeze", help="Congelar consultas y qrels antes de rankings")
    evaluation = sub.add_parser("evaluate", help="Evaluar los rankings exportados por M7")
    for p in (frozen, evaluation):
        p.add_argument("--queries", required=True)
        p.add_argument("--qrels", required=True)
        p.add_argument("--manifest", required=True)
        p.add_argument("--sample-ids", required=True)
        p.add_argument("--full-ids")
        p.add_argument("--unjudged", choices=("error", "zero"), default="error")
    frozen.add_argument("--confirm-human-review", action="store_true")
    evaluation.add_argument("--rankings", required=True, action="append")
    evaluation.add_argument("--output", required=True)
    evaluation.add_argument("--allow-partial", action="store_true")
    args = parser.parse_args(argv)
    try:
        if args.action == "freeze":
            freeze(args.queries, args.qrels, args.manifest, args.sample_ids,
                   args.confirm_human_review, args.full_ids, args.unjudged)
        else:
            manifest = verify_freeze(args.queries, args.qrels, args.manifest,
                                     args.sample_ids, args.full_ids)
            queries = read_queries(args.queries)
            qrels = read_qrels(args.qrels, queries)
            sample = read_ids(args.sample_ids, exact=50)
            full = read_ids(args.full_ids) if args.full_ids else None
            rankings = read_rankings(args.rankings, queries, sample, full)
            result = evaluate_rankings(queries, qrels, rankings, sample, full,
                                       args.unjudged, args.allow_partial)
            write_json(args.output, {**result, "freeze": manifest})
    except (ValueError, OSError, TypeError, csv.Error) as exc:
        parser.exit(2, f"Error M8: {exc}\n")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
