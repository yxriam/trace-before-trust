"""Scam knowledge base (docs/specs/scam-knowledge-rag.md): no GPU, no network - a fake embedder and a fake HTTP layer."""
import hashlib
import io
import json
import math
import os
import tempfile
import unittest
from pathlib import Path
from unittest import mock

import _paths  # noqa: F401
import scam_kb
import store


class FakeEmbed:
    provider, model = 'fake', 'fake-hash-64'

    def __init__(self):
        self.tokens, self.calls = 0, []

    def embed(self, texts, kind):
        self.calls.append((kind, list(texts)))
        out = []
        for text in texts:
            vector = [0.0] * 64
            for token in scam_kb.tokens(text):
                vector[int(hashlib.md5(token.encode()).hexdigest(), 16) % 64] += 1
            norm = math.sqrt(sum(v * v for v in vector)) or 1
            out.append([v / norm for v in vector])
        return out


class KB(unittest.TestCase):
    def setUp(self):
        self.dir = tempfile.TemporaryDirectory()
        self.env = mock.patch.dict(os.environ, {'APP_DB': str(Path(self.dir.name) / 'app.db')})
        self.env.start()
        self.corpus = Path(self.dir.name) / 'cases.jsonl'
        self.corpus.write_text(scam_kb.CORPUS.read_text(encoding='utf-8'), encoding='utf-8')

    def tearDown(self):
        scam_kb._retriever = None
        self.env.stop()
        self.dir.cleanup()

    def test_ingest_is_incremental(self):   # KB01
        first = scam_kb.ingest(self.corpus, FakeEmbed())
        self.assertEqual(first['embedded'], first['chunks'])
        again = FakeEmbed()
        second = scam_kb.ingest(self.corpus, again)
        self.assertEqual((second['embedded'], second['queries_embedded']), (0, 0))
        self.assertEqual(again.calls, [])
        lines = self.corpus.read_text(encoding='utf-8').splitlines()
        entry = json.loads(lines[0])
        entry['summary_en'] += ' Changed.'
        self.corpus.write_text('\n'.join([json.dumps(entry, ensure_ascii=False)] + lines[1:]) + '\n', encoding='utf-8')
        third = scam_kb.ingest(self.corpus, FakeEmbed())
        self.assertEqual(third['embedded'], 1)   # only the changed English chunk

    def test_keyword_eval_leaves_the_real_index_alone(self):   # it once overwrote the e5 vectors with zero vectors
        import eval_scam_kb
        scam_kb.ingest(self.corpus, FakeEmbed())
        with mock.patch('builtins.print'):
            eval_scam_kb.main(keyword_only=True)
        self.assertEqual({row['model'] for row in store.query('SELECT model FROM kb_chunks')}, {'fake-hash-64'})
        self.assertIn('natural.bm25.mrr', store.latest_metrics('retrieval_keyword')[0])

    def test_every_attach_query_is_precomputed(self):
        scam_kb.ingest(self.corpus, FakeEmbed())
        cached = {row['sha'] for row in store.query('SELECT sha FROM kb_queries')}
        scenario = {'key': 'family_emergency', 'findings': ['relations', 'media_sample', 'contacts', 'city']}
        self.assertIn(scam_kb.digest('fake-hash-64', scam_kb.scenario_query(scenario)), cached)

    def test_hybrid_finds_the_family_voice_case(self):
        scam_kb.ingest(self.corpus, FakeEmbed())
        engine = scam_kb.Retriever(self.corpus)
        ids = [e for e, _, _ in engine.search('骗子克隆声音冒充家人打电话要钱', k=5)]
        self.assertTrue({'ftc-voice-clone-family', 'mps-ai-video-son-2026'} & set(ids))

    def test_bm25_only_when_no_vector(self):   # KB04
        scam_kb.ingest(self.corpus, FakeEmbed())
        engine = scam_kb.Retriever(self.corpus, embed=None)
        hits = engine.search('an uncached question about rental bonds and deposits', k=3)
        self.assertTrue(hits)
        self.assertTrue(all(detail['vector'] is None for _, _, detail in hits))

    def test_missing_index_keeps_analysis_running(self):   # KB04
        scam_kb._retriever = None   # nothing ingested into this empty database
        out = scam_kb.attach([{'key': 'offer', 'findings': ['rent'], 'score': 4}])
        self.assertEqual(out[0]['references'], [])
        self.assertIn('not built', out[0]['reference_status'])

    def test_query_carries_no_collected_text(self):   # KB05
        evidence = {'E_1': {'text': '我妈妈 lily@example.com 电话 021 555 0101', 'context': 'post'}}
        scenario = {'key': 'family_emergency', 'findings': ['relations', 'contacts'], 'evidence_ids': ['E_1'], 'score': 18}
        query = scam_kb.scenario_query(scenario)
        for leak in ('lily', '@', '555', 'E_1', '妈妈'):
            self.assertNotIn(leak, query)
        self.assertIn(query, scam_kb.all_query_texts())
        del evidence

    def test_attach_cites_grounded_public_cases(self):
        scam_kb.ingest(self.corpus, FakeEmbed())
        engine = scam_kb.Retriever(self.corpus)
        with mock.patch.object(scam_kb, 'retriever', return_value=engine):
            out = scam_kb.attach([{'key': 'offer', 'findings': ['rent', 'city'], 'score': 6}])
        refs = out[0]['references']
        self.assertTrue(refs and len(refs) <= 3)
        self.assertTrue(all(ref['url'].startswith('https://') for ref in refs))
        self.assertEqual(out[0]['reference_query'], scam_kb.scenario_query({'key': 'offer', 'findings': ['rent', 'city']}))


class Azure(unittest.TestCase):   # KB06: request shape only; a real run needs the user's Azure keys
    env = {'AZURE_OPENAI_ENDPOINT': 'https://demo.openai.azure.com/', 'AZURE_OPENAI_API_KEY': 'k1', 'AZURE_OPENAI_EMBED_DEPLOYMENT': 'emb',
           'AZURE_SEARCH_ENDPOINT': 'https://demo.search.windows.net', 'AZURE_SEARCH_API_KEY': 'k2'}

    def setUp(self):   # the embed call is traced: keep its row out of the real logs/app.db
        self.dir = tempfile.TemporaryDirectory()
        self.env = {**self.env, 'APP_DB': str(Path(self.dir.name) / 'app.db')}

    def tearDown(self):
        self.dir.cleanup()

    def fake_urlopen(self, replies):
        sent = []

        def opener(request, timeout=None):
            sent.append(request)
            return io.BytesIO(json.dumps(replies.pop(0)).encode())
        return sent, opener

    def test_embeddings_request(self):
        sent, opener = self.fake_urlopen([{'data': [{'index': 1, 'embedding': [0.0, 1.0]}, {'index': 0, 'embedding': [1.0, 0.0]}],
                                           'usage': {'prompt_tokens': 7}}])
        with mock.patch.dict(os.environ, self.env), mock.patch.object(scam_kb, 'urlopen', opener):
            embed = scam_kb.AzureEmbed()
            vectors = embed.embed(['a', 'b'], 'passage')
        self.assertEqual(vectors, [[1.0, 0.0], [0.0, 1.0]])   # reordered by index
        self.assertEqual(embed.tokens, 7)
        self.assertTrue(sent[0].full_url.startswith('https://demo.openai.azure.com/openai/deployments/emb/embeddings?api-version='))
        self.assertEqual(sent[0].get_header('Api-key'), 'k1')
        self.assertEqual(json.loads(sent[0].data), {'input': ['a', 'b']})

    def test_missing_settings_are_reported(self):
        with mock.patch.dict(os.environ, {}, clear=True):
            with self.assertRaises(scam_kb.KBError):
                scam_kb.AzureEmbed()
            with self.assertRaises(scam_kb.KBError):
                scam_kb.AzureSearch()

    def test_search_upload_and_hybrid_query(self):
        sent, opener = self.fake_urlopen([{}, {}, {'value': [{'entry': 'x', '@search.score': 0.03}, {'entry': 'x', '@search.score': 0.02}]}])
        with mock.patch.dict(os.environ, self.env), mock.patch.object(scam_kb, 'urlopen', opener):
            store = scam_kb.AzureSearch()
            store.ensure(2)
            store.upload({'a#zh': {'entry': 'a', 'lang': 'zh', 'text': 't', 'vector': [0.1, 0.2]}}, removed=['b#en'])
            hits = store.search('q', [0.1, 0.2], 3)
        self.assertEqual(sent[0].get_method(), 'PUT')
        self.assertEqual(json.loads(sent[0].data)['fields'][-1]['dimensions'], 2)
        actions = json.loads(sent[1].data)['value']
        self.assertEqual([a['@search.action'] for a in actions], ['mergeOrUpload', 'delete'])
        self.assertEqual(actions[0]['id'], 'a_zh')   # '#' is not allowed in Azure keys
        body = json.loads(sent[2].data)
        self.assertEqual(body['vectorQueries'][0]['kind'], 'vector')
        self.assertEqual(hits[0], ('x', 0.03))


if __name__ == '__main__':
    unittest.main()
