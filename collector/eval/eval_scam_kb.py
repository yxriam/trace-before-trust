"""Retrieval evaluation for the scam knowledge base (spec KB02): BM25 vs vector vs hybrid, written to logs/scam-kb/eval.json.

Two query sets:
  natural   collector/knowledge/eval_queries.json - hand-written questions with labelled answers -> Hit@1, Recall@3, MRR
  scenario  every query attach() can send (template + finding keys) -> Precision@3 of what would be cited:
            a cited case counts when it belongs to that scam type and relies on at least one of the same findings
Needs the e5 service (semantic_server.py) only to embed queries that are not cached yet. Metrics also go to the database
(store.eval_metrics) for the regression gate (gate.py).

  python eval_scam_kb.py                 full run (BM25, vector, hybrid)              -> suite retrieval
  python eval_scam_kb.py --keyword-only  BM25 only, no model, in a throw-away database -> suite retrieval_keyword (CI)
"""
import json
import os
import statistics
import sys
import tempfile
import time
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
import scam_kb  # noqa: E402
import store  # noqa: E402

QUERIES = Path(scam_kb.CORPUS).parent / 'eval_queries.json'
OUT = scam_kb.ROOT / 'logs' / 'scam-kb' / 'eval.json'
MODES = ('bm25', 'vector', 'hybrid')


class NoVectors:
    """Keyword-only runs: a one-dimensional zero vector per text, so ingest and BM25 work without any model."""
    provider, model, tokens = 'none', 'none', 0

    def embed(self, texts, kind):
        return [[0.0] for _ in texts]


def natural(engine, queries, mode):
    hit1, recall3, rr, cos_rel, cos_other = [], [], [], [], []
    for item in queries:
        ranked = engine.search(item['q'], k=10, mode=mode)
        ids = [e for e, _, _ in ranked]
        rel = set(item['relevant'])
        hit1.append(1.0 if ids[:1] and ids[0] in rel else 0.0)
        recall3.append(len(rel & set(ids[:3])) / min(3, len(rel)))
        rr.append(next((1.0 / i for i, e in enumerate(ids, 1) if e in rel), 0.0))
        for e, _, d in ranked[:3]:
            if d.get('cosine') is not None:
                (cos_rel if e in rel else cos_other).append(d['cosine'])
    return {'hit@1': round(statistics.mean(hit1), 3), 'recall@3': round(statistics.mean(recall3), 3), 'mrr': round(statistics.mean(rr), 3),
            'n': len(queries), 'cosine_top3_relevant': cos_rel, 'cosine_top3_other': cos_other}


def scenario_labels(engine, key, findings):
    typed = [e for e, entry in engine.entries.items() if key in entry['scenarios']]
    close = [e for e in typed if set(engine.entries[e]['signals']) & set(findings)]
    return set(close or typed)


def scenario_set(engine, mode, grounded_only=False, filtered=False):
    precision, abstain, n = [], 0, 0
    for key, findings, text in scam_kb.query_specs():
        rel = scenario_labels(engine, key, findings)
        ranked = engine.search(text, k=6, mode=mode, scenario=key if filtered else None)
        if grounded_only:
            ranked = [r for r in ranked if scam_kb.grounded(r[2])]
        top = [e for e, _, _ in ranked[:3]]
        n += 1
        if not top:
            abstain += 1
            continue
        precision.append(sum(e in rel for e in top) / len(top))
    return {'precision@3': round(statistics.mean(precision), 3) if precision else None, 'queries': n, 'abstained': abstain}


def latency(engine, texts, mode='hybrid', repeat=3):
    times = []
    for _ in range(repeat):
        for text in texts:
            started = time.perf_counter()
            engine.search(text, k=3, mode=mode)
            times.append((time.perf_counter() - started) * 1000)
    times.sort()
    return {'p50_ms': round(times[len(times) // 2], 2), 'p95_ms': round(times[int(len(times) * 0.95) - 1], 2), 'samples': len(times)}


def embed_latency(texts):
    embed, times = scam_kb.LocalE5(), []
    for text in texts:
        started = time.perf_counter()
        try:
            embed.embed([text], 'query')
        except scam_kb.KBError:
            return {'p50_ms': None, 'samples': 0, 'note': 'e5 service not running; run scripts/scam-kb.cmd'}
        times.append((time.perf_counter() - started) * 1000)
    times.sort()
    return {'p50_ms': round(times[len(times) // 2], 1), 'samples': len(times), 'device': 'cpu'}


def flatten(result, modes):
    metrics = {}
    for mode in modes:
        for name in ('hit@1', 'recall@3', 'mrr'):
            metrics[f'natural.{mode}.{name}'] = result['natural'][mode][name]
        metrics[f'scenario.{mode}.p@3'] = result['scenario'][mode]['precision@3']
        metrics[f'scenario_filtered.{mode}.p@3'] = result['scenario_filtered'][mode]['precision@3']
    metrics['search.p50_ms'] = result['search_latency']['p50_ms']
    return metrics


def main(keyword_only=False):
    if keyword_only:   # build the zero-vector index in a throw-away database, so the real one keeps its e5 vectors
        main_db = os.environ.get('APP_DB')
        with tempfile.TemporaryDirectory() as folder:
            os.environ['APP_DB'] = str(Path(folder) / 'keyword.db')
            try:
                result = evaluate(True)
            finally:
                if main_db is None:
                    os.environ.pop('APP_DB', None)
                else:
                    os.environ['APP_DB'] = main_db
    else:
        result = evaluate(False)
    report(result, keyword_only)


def evaluate(keyword_only):
    queries = json.loads(QUERIES.read_text(encoding='utf-8'))['queries']
    modes = ('bm25',) if keyword_only else MODES
    ingest = scam_kb.ingest(embed=NoVectors() if keyword_only else None,
                            extra_queries=[] if keyword_only else [item['q'] for item in queries])   # caches natural query vectors
    engine = scam_kb.Retriever(embed=None)
    result = {'at': time.strftime('%Y-%m-%dT%H:%M:%SZ', time.gmtime()), 'model': engine.model,
              'corpus': {'entries': len(engine.entries), 'chunks': len(engine.docs)}, 'ingest': ingest,
              'natural': {mode: natural(engine, queries, mode) for mode in modes},
              'scenario': {mode: scenario_set(engine, mode) for mode in modes},
              'scenario_cited': scenario_set(engine, 'bm25' if keyword_only else 'hybrid', grounded_only=True),
              # production path: scam-type metadata filter, hybrid ranking inside (labels also use the type, so this measures
              # ranking within the type by shared findings, not type recognition)
              'scenario_filtered': {mode: scenario_set(engine, mode, filtered=True) for mode in modes},
              'min_cosine': scam_kb.MIN_COSINE,
              'search_latency': latency(engine, [item['q'] for item in queries], mode='bm25' if keyword_only else 'hybrid')}
    if not keyword_only:
        result['query_embedding_latency'] = embed_latency([item['q'] for item in queries[:10]])
    return result


def report(result, keyword_only):
    modes = ('bm25',) if keyword_only else MODES
    if not keyword_only:
        OUT.parent.mkdir(parents=True, exist_ok=True)
        OUT.write_text(json.dumps(result, ensure_ascii=False, indent=2), encoding='utf-8')
    run_id = store.record_metrics('retrieval_keyword' if keyword_only else 'retrieval', flatten(result, modes))
    for mode in modes:
        nat, sc = result['natural'][mode], result['scenario'][mode]
        print(f"{mode:7s} natural Hit@1 {nat['hit@1']:.3f}  Recall@3 {nat['recall@3']:.3f}  MRR {nat['mrr']:.3f}   scenario P@3 {sc['precision@3']}")
    print('cited:', result['scenario_cited'])
    print('type-filtered P@3:', {m: v['precision@3'] for m, v in result['scenario_filtered'].items()})
    print('search latency:', result['search_latency'], ' query embedding:', result.get('query_embedding_latency'))
    print('metrics stored as run', run_id, '' if keyword_only else f'and written to {OUT}')


if __name__ == '__main__':
    main(keyword_only='--keyword-only' in sys.argv)
