"""Scam knowledge base: the one entry point for ingest, retrieval and scenario references (docs/specs/scam-knowledge-rag.md).

Pipeline   collector/knowledge/scam_cases.jsonl -> clean -> one chunk per language -> SHA-256 (skip unchanged)
           -> embed (local multilingual-e5 via semantic_server /embed, or Azure OpenAI)
           -> store: SQLite (collector/store.py: kb_chunks + FTS5 kb_fts), optionally mirrored to Azure AI Search
Retrieval  scam-type metadata filter, then FTS5 BM25 (CJK bigrams + Latin words) and e5 cosine fused with reciprocal-rank fusion (RRF);
           Azure AI Search runs its own hybrid query when SCAM_KB_STORE=azure.
Privacy    attach() builds its query only from the scenario template and finding keys, never from collected text, so nothing
           about the person leaves this process even when the store or the embedder is in Azure. Query vectors for every
           template/finding combination are precomputed at ingest, so analysis needs no embedding service at run time.

  python scam_kb.py ingest           build or update the index (incremental)
  python scam_kb.py query "<text>"   [--mode hybrid|bm25|vector] [--k 3]
"""
import hashlib
import json
import os
import re
import sqlite3
import time
import unicodedata
from itertools import combinations
from pathlib import Path
from urllib.error import HTTPError, URLError
from urllib.request import Request, urlopen

import scenario_scoring
import llm_gateway
import store

ROOT = Path(__file__).resolve().parent.parent


def _load_azure_env(path=Path(__file__).resolve().parent / 'knowledge' / 'azure.env'):
    """Optional git-ignored settings (template: knowledge/azure.env.example); real environment variables win."""
    if path.is_file():
        for line in path.read_text(encoding='utf-8').splitlines():
            key, _, value = line.partition('=')
            if key.strip().startswith(('SCAM_KB_', 'AZURE_')) and value.strip() and not line.lstrip().startswith('#'):
                os.environ.setdefault(key.strip(), value.strip())


_load_azure_env()
CORPUS = Path(__file__).resolve().parent / 'knowledge' / 'scam_cases.jsonl'
RRF_K = 60          # standard RRF constant (Cormack et al. 2009)
MIN_COSINE = float(os.environ.get('SCAM_KB_MIN_COSINE', '0.80'))   # vector-only hits below this are not cited (abstain)

# Query wording for each scenario template and finding key. Only these words ever leave the process.
SCENARIO_TEXT = {
    'family_emergency': ('冒充家人或朋友，假装出了急事求助要钱', 'someone impersonates a family member or friend in an emergency and asks for money'),
    'partner_in_trouble': ('网恋或异地伴侣编造困境要钱', 'an online or long-distance partner invents a crisis and asks for money'),
    'investment_invitation': ('不请自来的投资邀请，承诺高收益', 'an unsolicited investment offer promising high returns'),
    'account_recovery': ('冒充银行或客服来电，骗取验证码或账号', 'a fake bank or support call to steal codes or take over an account'),
    'offer': ('虚假的工作、租房或买卖交易，要求先付钱', 'a fake job, rental or trade that asks for money first'),
}
FINDING_TEXT = {
    'media_sample': ('本人公开的照片、视频和声音可被用来 AI 换脸和克隆声音', 'own public photos, video and voice usable for AI face swap and voice cloning'),
    'relations': ('帖子里能看出家人和亲友关系', 'family members and close relationships visible in posts'),
    'remote_relation': ('异地或网上认识的伴侣', 'a partner who is far away or met online'),
    'contacts': ('公开的电话或邮箱', 'a public phone number or email'),
    'city': ('所在城市', 'the city they live in'), 'location': ('行程和位置', 'whereabouts and travel'),
    'birthday': ('生日等身份信息', 'birthday and identity details'), 'credentials': ('账号、验证码或证件信息', 'account, verification code or ID details'),
    'impersonation': ('有人冒充本人或仿冒账号', 'someone impersonating the person or a copied account'),
    'investment_interest': ('对投资理财感兴趣', 'interest in investing'), 'job': ('正在找工作', 'looking for a job'),
    'rent': ('正在找房子或招室友', 'looking for a rental or flatmate'), 'trade': ('在网上买卖东西', 'buying or selling online'),
    'orders': ('网购订单和快递', 'online orders and deliveries'), 'transaction': ('需要用钱或借钱', 'needs money or a loan'),
    'third_party_data': ('涉及他人的资料', "other people's data"),
}


class KBError(RuntimeError):
    pass


# ---------- corpus, cleaning and chunks ----------

def clean(text):
    return re.sub(r'\s+', ' ', unicodedata.normalize('NFKC', str(text or ''))).strip()


def load_corpus(path=CORPUS):
    entries = [json.loads(line) for line in Path(path).read_text(encoding='utf-8').splitlines() if line.strip()]
    ids = [entry['id'] for entry in entries]
    if len(ids) != len(set(ids)):
        raise KBError('corpus has duplicate ids')
    return {entry['id']: entry for entry in entries}


def chunks(entry):
    """One chunk per language: title + summary + what to do. Entries are short, so a chunk never needs splitting."""
    return {f"{entry['id']}#zh": clean(' '.join([entry['title'], entry['summary'], entry['verify']])),
            f"{entry['id']}#en": clean(' '.join([entry['title_en'], entry['summary_en'], entry['verify_en']]))}


def digest(*parts):
    return hashlib.sha256('\x1f'.join(parts).encode('utf-8')).hexdigest()


# ---------- query wording (privacy boundary) ----------

def query_text(key, findings):
    """Bilingual query from a template key and finding keys only - never from evidence text."""
    head = SCENARIO_TEXT.get(key) or (key.replace('_', ' '),) * 2
    words = [FINDING_TEXT[f] for f in dict.fromkeys(findings) if f in FINDING_TEXT]
    return clean('；'.join([head[0]] + [w[0] for w in words]) + ' | ' + '; '.join([head[1]] + [w[1] for w in words]))


def query_specs():
    """Every (template, findings used, query) attach() can produce - precomputed at ingest. scenario_scoring lists found `needs`
    first, then found `adds`, each in template order, and query_findings keeps the first need plus two more."""
    out = {}
    for key, template in scenario_scoring.TEMPLATES.items():
        needs, adds = list(template['needs']), [a for a in template['adds'] if a not in template['needs']]
        for n in range(1, len(needs) + 1):
            for core in combinations(needs, n):
                for m in range(0, len(adds) + 1):
                    for extra in combinations(adds, m):
                        used = query_findings({'key': key, 'findings': [*core, *extra]})
                        out[query_text(key, used)] = (key, used)
    return [(key, used, text) for text, (key, used) in sorted(out.items())]


def all_query_texts():
    return [text for _, _, text in query_specs()]


def query_findings(scenario, max_adds=2):
    needs = scenario_scoring.TEMPLATES.get(scenario['key'], {}).get('needs', ())
    core = [f for f in scenario.get('findings', []) if f in needs][:1]
    return core + [f for f in scenario.get('findings', []) if f not in core][:max_adds]


def scenario_query(scenario):
    return query_text(scenario['key'], query_findings(scenario))


# ---------- terms for FTS5 BM25 ----------

CJK = re.compile(r'[㐀-鿿]+')
WORD = re.compile(r'[a-z0-9]+')
STOP = {'a', 'an', 'the', 'and', 'or', 'of', 'to', 'in', 'on', 'for', 'is', 'are', 'it', 'you', 'your', 'with', 'as', 'by', 'be', 'at', 'from', 'that', 'this', 'they', 'their', 'then'}


def tokens(text):
    text = clean(text).lower()
    out = [w for w in WORD.findall(text) if w not in STOP]
    for run in CJK.findall(text):
        out += [run[i:i + 2] for i in range(len(run) - 1)] or [run]
    return out


def fts_terms(text):
    return ' '.join(tokens(text))


def fts_query(text):
    """OR of the query's terms, each quoted so FTS5 never reads them as operators."""
    return ' OR '.join('"' + term.replace('"', '""') + '"' for term in dict.fromkeys(tokens(text)))


# ---------- embedders ----------

def _post(url, body, headers, timeout):
    request = Request(url, data=json.dumps(body, ensure_ascii=False).encode('utf-8'), headers={'Content-Type': 'application/json', **headers})
    try:
        with urlopen(request, timeout=timeout) as response:
            return json.load(response)
    except HTTPError as error:
        raise KBError(f'{url.split("?")[0]} -> HTTP {error.code}') from error
    except (URLError, TimeoutError, ValueError) as error:
        raise KBError(f'{url.split("?")[0]} unreachable') from error


class LocalE5:
    """multilingual-e5-small served by collector/eval/semantic_server.py on loopback (CPU)."""
    provider = 'local'

    def __init__(self, base=None, timeout=60):
        self.base = (base or os.environ.get('SEMANTIC_API', 'http://127.0.0.1:8018')).rstrip('/')
        self.timeout = timeout
        self.model = 'intfloat/multilingual-e5-small'
        self.tokens = 0

    def embed(self, texts, kind):
        out = []
        for start in range(0, len(texts), 64):
            with llm_gateway.traced('kb_embed_' + kind, 'local-e5', 'public') as span:
                reply = _post(self.base + '/embed', {'texts': texts[start:start + 64], 'kind': kind}, {}, self.timeout)
                span.update(model=self.model, prompt_tokens=sum(reply.get('tokens', [])))
            out += reply['vectors']
            self.tokens += sum(reply.get('tokens', []))
        return out


class AzureEmbed:
    """Azure OpenAI embeddings deployment (e.g. text-embedding-3-small). Only corpus text and template queries are sent."""
    provider = 'azure'

    def __init__(self, timeout=60):
        missing = [n for n in ('AZURE_OPENAI_ENDPOINT', 'AZURE_OPENAI_API_KEY', 'AZURE_OPENAI_EMBED_DEPLOYMENT') if not os.environ.get(n)]
        if missing:
            raise KBError('Azure embeddings need ' + ', '.join(missing))
        self.endpoint = os.environ['AZURE_OPENAI_ENDPOINT'].rstrip('/')
        self.key = os.environ['AZURE_OPENAI_API_KEY']
        self.model = os.environ['AZURE_OPENAI_EMBED_DEPLOYMENT']
        self.version = os.environ.get('AZURE_OPENAI_API_VERSION', '2024-10-21')
        self.timeout = timeout
        self.tokens = 0

    def embed(self, texts, kind):
        out = []
        for start in range(0, len(texts), 64):
            with llm_gateway.traced('kb_embed_' + kind, 'azure-embed', 'public') as span:
                reply = _post(f'{self.endpoint}/openai/deployments/{self.model}/embeddings?api-version={self.version}',
                              {'input': texts[start:start + 64]}, {'api-key': self.key}, self.timeout)
                span.update(model=self.model, prompt_tokens=reply.get('usage', {}).get('prompt_tokens', 0))
            out += [row['embedding'] for row in sorted(reply['data'], key=lambda row: row['index'])]
            self.tokens += reply.get('usage', {}).get('prompt_tokens', 0)
        return out


def embedder():
    return AzureEmbed() if os.environ.get('SCAM_KB_EMBED', 'local') == 'azure' else LocalE5()


class AzureSearch:
    """Azure AI Search index with a vector field; hybrid (BM25 + vector, RRF) runs inside the service."""

    def __init__(self, timeout=30):
        missing = [n for n in ('AZURE_SEARCH_ENDPOINT', 'AZURE_SEARCH_API_KEY') if not os.environ.get(n)]
        if missing:
            raise KBError('Azure AI Search needs ' + ', '.join(missing))
        self.endpoint = os.environ['AZURE_SEARCH_ENDPOINT'].rstrip('/')
        self.key = os.environ['AZURE_SEARCH_API_KEY']
        self.index = os.environ.get('AZURE_SEARCH_INDEX', 'scam-kb')
        self.version = os.environ.get('AZURE_SEARCH_API_VERSION', '2024-07-01')
        self.timeout = timeout

    def _call(self, method, path, body):
        request = Request(f'{self.endpoint}{path}?api-version={self.version}', method=method,
                          data=json.dumps(body, ensure_ascii=False).encode('utf-8'),
                          headers={'Content-Type': 'application/json', 'api-key': self.key})
        try:
            with urlopen(request, timeout=self.timeout) as response:
                raw = response.read()
                return json.loads(raw) if raw else {}
        except HTTPError as error:
            raise KBError(f'Azure AI Search {method} {path} -> HTTP {error.code}') from error
        except (URLError, TimeoutError) as error:
            raise KBError('Azure AI Search unreachable') from error

    def ensure(self, dims):
        self._call('PUT', f'/indexes/{self.index}', {
            'name': self.index,
            'fields': [{'name': 'id', 'type': 'Edm.String', 'key': True},
                       {'name': 'entry', 'type': 'Edm.String', 'filterable': True},
                       {'name': 'lang', 'type': 'Edm.String', 'filterable': True},
                       {'name': 'content', 'type': 'Edm.String', 'searchable': True},
                       {'name': 'vector', 'type': 'Collection(Edm.Single)', 'searchable': True,
                        'dimensions': dims, 'vectorSearchProfile': 'default'}],
            'vectorSearch': {'algorithms': [{'name': 'hnsw', 'kind': 'hnsw'}], 'profiles': [{'name': 'default', 'algorithm': 'hnsw'}]}})

    def upload(self, docs, removed=()):
        actions = [{'@search.action': 'mergeOrUpload', 'id': key.replace('#', '_'), 'entry': doc['entry'], 'lang': doc['lang'],
                    'content': doc['text'], 'vector': doc['vector']} for key, doc in docs.items()]
        actions += [{'@search.action': 'delete', 'id': key.replace('#', '_')} for key in removed]
        for start in range(0, len(actions), 500):
            if actions[start:start + 500]:
                self._call('POST', f'/indexes/{self.index}/docs/index', {'value': actions[start:start + 500]})

    def search(self, text, vector, k):
        body = {'search': text, 'top': k * 2, 'select': 'id,entry'}
        if vector:
            body['vectorQueries'] = [{'kind': 'vector', 'vector': vector, 'fields': 'vector', 'k': k * 2}]
        hits = self._call('POST', f'/indexes/{self.index}/docs/search', body).get('value', [])
        return [(hit['entry'], hit['@search.score']) for hit in hits]


# ---------- index in the database ----------

def ingest(corpus_path=CORPUS, embed=None, remote=None, extra_queries=()):
    """Incremental: a chunk is (re-)embedded only when its text or the embedding model changed (sha covers both)."""
    started = time.perf_counter()
    entries = load_corpus(corpus_path)
    embed = embed or embedder()
    current = {}
    for entry in entries.values():
        for key, text in chunks(entry).items():
            current[key] = {'entry': entry['id'], 'lang': key.rsplit('#', 1)[1], 'text': text, 'sha': digest(embed.model, text)}
    old = {row['id']: row for row in store.query('SELECT id, sha, vector FROM kb_chunks')}
    todo = [key for key, doc in current.items() if old.get(key, {}).get('sha') != doc['sha']]
    vectors = dict(zip(todo, embed.embed([current[key]['text'] for key in todo], 'passage'))) if todo else {}
    removed = sorted(set(old) - set(current))
    queries = list(dict.fromkeys([*all_query_texts(), *extra_queries]))
    cached = {row['sha'] for row in store.query('SELECT sha FROM kb_queries WHERE model = ?', (embed.model,))}
    new_queries = [q for q in queries if digest(embed.model, q) not in cached]
    query_vectors = embed.embed(new_queries, 'query') if new_queries else []
    dims = len(next(iter(vectors.values()))) if vectors else len(store.unpack(old[next(iter(old))]['vector'])) if old else 0
    if remote:
        remote.ensure(dims)
        remote.upload({key: {**current[key], 'vector': vectors[key]} for key in todo}, removed)
    stats = {'entries': len(entries), 'chunks': len(current), 'embedded': len(todo), 'reused': len(current) - len(todo),
             'removed': len(removed), 'queries_embedded': len(new_queries), 'queries_total': len(cached) + len(new_queries),
             'embed_tokens': embed.tokens, 'model': embed.model}
    with store.tx() as db:
        db.executemany('DELETE FROM kb_chunks WHERE id = ?', [(key,) for key in removed])
        db.executemany('DELETE FROM kb_fts WHERE id = ?', [(key,) for key in removed + todo])
        db.executemany('INSERT OR REPLACE INTO kb_chunks(id, entry, lang, text, sha, model, vector) VALUES (?, ?, ?, ?, ?, ?, ?)',
                       [(key, current[key]['entry'], current[key]['lang'], current[key]['text'], current[key]['sha'], embed.model,
                         store.pack(vectors[key])) for key in todo])
        db.executemany('INSERT INTO kb_fts(id, terms) VALUES (?, ?)', [(key, fts_terms(current[key]['text'])) for key in todo])
        db.executemany('INSERT OR REPLACE INTO kb_queries(sha, model, text, vector) VALUES (?, ?, ?, ?)',
                       [(digest(embed.model, q), embed.model, q, store.pack(v)) for q, v in zip(new_queries, query_vectors)])
        db.executemany('INSERT OR REPLACE INTO kb_meta(key, value) VALUES (?, ?)', [
            ('provider', embed.provider), ('model', embed.model), ('dims', str(dims)), ('remote', 'azure' if remote else 'none'),
            ('corpus_sha', digest(Path(corpus_path).read_text(encoding='utf-8'))), ('built_at', store.now())])
        stats['seconds'] = round(time.perf_counter() - started, 3)
        db.execute('INSERT INTO kb_ingests(at, stats) VALUES (?, ?)', (store.now(), json.dumps(stats, ensure_ascii=False)))
    return stats


class Retriever:
    def __init__(self, corpus_path=CORPUS, embed=None, remote=None):
        self.entries = load_corpus(corpus_path)
        rows = [row for row in store.query('SELECT id, entry, lang, text, model, vector FROM kb_chunks') if row['entry'] in self.entries]
        if not rows:
            raise KBError('knowledge base not built; run: python collector/scam_kb.py ingest')
        self.model = rows[0]['model']
        self.docs = {row['id']: {'entry': row['entry'], 'lang': row['lang'], 'text': row['text'], 'vector': store.unpack(row['vector'])}
                     for row in rows}
        self.queries = {row['sha']: store.unpack(row['vector'])
                        for row in store.query('SELECT sha, vector FROM kb_queries WHERE model = ?', (self.model,))}
        self.embed, self.remote = embed, remote

    def keyword_scores(self, text):
        """FTS5 BM25 (k1 1.2, b 0.75); SQLite returns lower-is-better, so the sign is flipped."""
        match = fts_query(text)
        if not match:
            return {}
        rows = store.query('SELECT id, bm25(kb_fts) AS score FROM kb_fts WHERE kb_fts MATCH ?', (match,))
        return {row['id']: -row['score'] for row in rows if row['id'] in self.docs}

    def query_vector(self, text):
        cached = self.queries.get(digest(self.model, text))
        if cached or self.embed is None:
            return cached
        try:
            vector = self.embed.embed([text], 'query')[0]
        except KBError:
            return None
        self.queries[digest(self.model, text)] = vector
        return vector

    @staticmethod
    def _by_entry(chunk_scores):
        best = {}
        for key, score in chunk_scores.items():
            entry = key.rsplit('#', 1)[0]
            best[entry] = max(score, best.get(entry, float('-inf')))
        return sorted(best.items(), key=lambda item: -item[1])

    def search(self, text, k=3, mode='hybrid', scenario=None):
        """[(entry_id, fused_score, {'bm25': rank|None, 'vector': rank|None, 'cosine': float|None})], best first."""
        allowed = (lambda e: scenario in self.entries[e]['scenarios']) if scenario else (lambda e: True)
        if self.remote:   # Azure AI Search: hybrid ranking happens in the service
            vector = self.query_vector(text)
            ranked = [(e, s) for e, s in self.remote.search(text, vector, k) if allowed(e)]
            seen = {}
            for e, s in ranked:
                seen.setdefault(e, s)
            return [(e, s, {'service': True}) for e, s in list(seen.items())[:k]]
        lists = {}
        if mode in ('hybrid', 'bm25'):
            lists['bm25'] = [(e, s) for e, s in self._by_entry(self.keyword_scores(text)) if allowed(e)]
        cosine = {}
        if mode in ('hybrid', 'vector'):
            vector = self.query_vector(text)
            if vector:
                sims = {key: sum(a * b for a, b in zip(vector, doc['vector'])) for key, doc in self.docs.items()}
                ranked = [(e, s) for e, s in self._by_entry(sims) if allowed(e)]
                cosine = dict(ranked)
                lists['vector'] = ranked
        fused = {}
        detail = {}
        for name, ranked in lists.items():
            for rank, (entry, _) in enumerate(ranked, 1):
                fused[entry] = fused.get(entry, 0.0) + 1.0 / (RRF_K + rank)
                detail.setdefault(entry, {'bm25': None, 'vector': None, 'cosine': None})[name] = rank
        for entry in detail:
            detail[entry]['cosine'] = round(cosine[entry], 4) if entry in cosine else None
        return [(e, round(s, 6), detail[e]) for e, s in sorted(fused.items(), key=lambda item: -item[1])[:k]]


def grounded(detail):
    """Cite only what keyword search matched or what is semantically close enough; otherwise abstain."""
    return detail.get('service') or detail.get('bm25') is not None or (detail.get('cosine') or 0) >= MIN_COSINE


def reference(entry, score, detail):
    return {'id': entry['id'], 'title': entry['title'], 'title_en': entry['title_en'], 'org': entry['org'], 'url': entry['url'],
            'published': entry['published'], 'verify': entry['verify'], 'verify_en': entry['verify_en'], 'score': score,
            'matched_by': [name for name in ('bm25', 'vector') if detail.get(name)] or (['service'] if detail.get('service') else [])}


_retriever = None


def retriever():
    global _retriever
    if _retriever is None:
        remote = AzureSearch() if os.environ.get('SCAM_KB_STORE', 'local') == 'azure' else None
        embed = embedder() if os.environ.get('SCAM_KB_EMBED') == 'azure' or remote else None
        _retriever = Retriever(embed=embed, remote=remote)
    return _retriever


def attach(scenarios, k=3):
    """Add `references` (public cases, at most k) to each ranked scenario; on any failure the analysis continues without them."""
    try:
        engine = retriever()
    except (KBError, OSError, ValueError, sqlite3.Error) as error:
        return [{**s, 'references': [], 'reference_status': str(error)} for s in scenarios]
    # one trace row per analysis so the lab status line shows the retrieval step (metadata only)
    with llm_gateway.traced('kb_search', 'local-kb', 'public') as span:
        span.update(model=f"{engine.model} + BM25 (RRF)" if engine.model and engine.model != 'none' else 'BM25')
        return _attach_all(engine, scenarios, k)


def _attach_all(engine, scenarios, k):
    out = []
    for scenario in scenarios:
        query = scenario_query(scenario)
        try:
            # Metadata filter first (cases curated for this scam type), hybrid ranking inside; unfiltered if the type has none.
            hits = [(e, s, d) for e, s, d in engine.search(query, k=k * 2, scenario=scenario['key']) if grounded(d)][:k] \
                or [(e, s, d) for e, s, d in engine.search(query, k=k * 2) if grounded(d)][:k]
            refs = [reference(engine.entries[e], s, d) for e, s, d in hits]
            status = 'ok' if refs else 'no grounded case'
        except (KBError, sqlite3.Error) as error:
            refs, status = [], str(error)
        out.append({**scenario, 'references': refs, 'reference_query': query, 'reference_status': status})
    return out


if __name__ == '__main__':
    import argparse
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument('command', choices=['ingest', 'query'])
    parser.add_argument('text', nargs='?')
    parser.add_argument('--mode', default='hybrid', choices=['hybrid', 'bm25', 'vector'])
    parser.add_argument('--k', type=int, default=3)
    args = parser.parse_args()
    if args.command == 'ingest':
        remote = AzureSearch() if os.environ.get('SCAM_KB_STORE', 'local') == 'azure' else None
        print(json.dumps(ingest(remote=remote), ensure_ascii=False, indent=2))
    else:
        engine = Retriever(embed=embedder())
        for entry, score, detail in engine.search(args.text or '', k=args.k, mode=args.mode):
            print(f"{score:.4f}  {entry:34s} {engine.entries[entry]['org']}  {detail}")
