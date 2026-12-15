"""LLM judge (JD01) and regression gate (JD02): scripted judge, fresh database per test."""
import hashlib
import io
import json
import os
import tempfile
import unittest
from contextlib import redirect_stdout
from pathlib import Path
from unittest import mock

import _paths  # noqa: F401
import gate
import judge
import store

ITEMS = json.loads(judge.CALIBRATION.read_text(encoding='utf-8'))['items']


def scripted_judge(answer):
    """Fake chat: labels each statement with answer(item_id); records the batches it was sent."""
    batches = []

    def chat(feature, messages, **kwargs):
        sent = json.loads(messages[1]['content'])
        batches.append((sent, kwargs))
        verdicts = [{'id': s['id'], 'label': answer(s['id']), 'reason': 'r'} for s in sent]
        return {'parsed': {'verdicts': verdicts}, 'content': json.dumps({'verdicts': verdicts}), 'model': 'judge', 'provider': 'local'}
    chat.batches = batches
    return chat


class Base(unittest.TestCase):
    def setUp(self):
        self.dir = tempfile.TemporaryDirectory()
        self.env = mock.patch.dict(os.environ, {'APP_DB': str(Path(self.dir.name) / 'app.db')})
        self.env.start()

    def tearDown(self):
        self.env.stop()
        self.dir.cleanup()


class Judge(Base):
    def test_calibration_set_is_balanced_and_labelled(self):
        labels = [item['label'] for item in ITEMS]
        self.assertEqual(set(labels), {'supported', 'unsupported'})
        self.assertGreaterEqual(min(labels.count('supported'), labels.count('unsupported')), 10)

    def test_perfect_judge_scores_one_and_is_stored(self):   # JD01
        truth = {item['id']: item['label'] for item in ITEMS}
        chat = scripted_judge(lambda i: truth[i])
        result = judge.calibrate(chat=chat)
        self.assertEqual((result['accuracy'], result['kappa'], result['misses']), (1.0, 1.0, []))
        self.assertTrue(all(len(sent) <= judge.BATCH for sent, _ in chat.batches))
        self.assertTrue(all(kwargs['privacy'] == 'public' for _, kwargs in chat.batches))   # synthetic data
        values, _ = store.latest_metrics('judge_calibration')
        self.assertEqual(values['recall_unsupported'], 1.0)

    def test_always_supported_judge_has_zero_kappa_and_catches_nothing(self):
        result = judge.calibrate(chat=scripted_judge(lambda i: 'supported'))
        self.assertEqual((result['recall_unsupported'], result['kappa']), (0.0, 0.0))
        self.assertEqual(len(result['misses']), sum(1 for item in ITEMS if item['label'] == 'unsupported'))

    def test_holdout_is_balanced_and_shares_nothing_with_the_tuning_set(self):
        held = json.loads(judge.HOLDOUT.read_text(encoding='utf-8'))['items']
        labels = [item['label'] for item in held]
        self.assertEqual(labels.count('supported'), labels.count('unsupported'))
        self.assertFalse({i['id'] for i in held} & {i['id'] for i in ITEMS})
        self.assertFalse({e for i in held for e in i['evidence']} & {e for i in ITEMS for e in i['evidence']})

    def test_holdout_is_stored_under_its_own_suite(self):
        held = {item['id']: item['label'] for item in json.loads(judge.HOLDOUT.read_text(encoding='utf-8'))['items']}
        result = judge.calibrate(chat=scripted_judge(lambda i: held[i]), path=judge.HOLDOUT, suite='judge_holdout')
        self.assertEqual(result['accuracy'], 1.0)
        self.assertEqual(store.latest_metrics('judge_holdout')[0]['accuracy'], 1.0)
        self.assertFalse(store.latest_metrics('judge_calibration')[0])   # the tuning-set score is not overwritten

    def test_agreement_math(self):
        items = [{'id': 'a', 'label': 'supported'}, {'id': 'b', 'label': 'unsupported'}, {'id': 'c', 'label': 'unsupported'}, {'id': 'd', 'label': 'supported'}]
        verdicts = {'a': {'label': 'supported'}, 'b': {'label': 'unsupported'}, 'c': {'label': 'supported'}, 'd': {'label': 'supported'}}
        metrics = judge.agreement(items, verdicts)
        self.assertEqual((metrics['accuracy'], metrics['recall_unsupported'], metrics['recall_supported']), (0.75, 0.5, 1.0))
        self.assertEqual(metrics['kappa'], 0.5)   # p_o 0.75, p_e 0.5

    def test_agent_faithfulness_only_judges_runs_since_the_session_start(self):
        plan = json.dumps({'summary': 's', 'plan': [{'scenario': 'x', 'why': 'posted an email', 'evidence_ids': ['E_1'],
                                                     'case_ids': [], 'actions': ['a']}]})
        with store.tx() as db:
            for run_id, at in (('old', '2026-11-26T15:06:19Z'), ('new', '2026-11-26T15:12:32Z')):
                db.execute('INSERT INTO agent_runs(id, at, trace_id, goal, job_id, status, answer) VALUES (?, ?, ?, ?, ?, ?, ?)',
                           (run_id, at, run_id, 'g', 'f' * 32, 'ok', plan))
        evidence = {'evidence': [{'id': 'E_1', 'found': True, 'text': 'mum@mail.test', 'context': 'post'}]}
        with mock.patch.object(judge.agent_tools, 'run', return_value=evidence):
            chat = scripted_judge(lambda i: 'supported')
            result = judge.agent_faithfulness(5, chat=chat, since='2026-11-26T15:11:00Z')
        self.assertEqual((result['statements'], result['runs'], result['supported_rate']), (1, 1, 1.0))
        sent = chat.batches[0][0]
        self.assertEqual([s['id'] for s in sent], ['new-0'])
        self.assertEqual(sent[0]['evidence'], ['(post) mum@mail.test'])   # the judge sees where each piece of evidence came from
        self.assertEqual(chat.batches[0][1]['privacy'], 'personal')
        self.assertEqual(len(chat.batches), judge.REPEATS)                       # JD03: judged REPEATS times,
        self.assertTrue(all(kw['cache'] is False for _, kw in chat.batches))     # never answered from the cache
        self.assertEqual(store.latest_metrics('judge_stability')[0]['consistency'], 1.0)

    def test_unstable_judge_reports_no_supported_rate(self):   # JD03
        plan = json.dumps({'summary': 's', 'plan': [{'scenario': 'x', 'why': 'posted an email', 'evidence_ids': ['E_1'],
                                                     'case_ids': [], 'actions': ['a']}]})
        with store.tx() as db:
            db.execute('INSERT INTO agent_runs(id, at, trace_id, goal, job_id, status, answer) VALUES (?, ?, ?, ?, ?, ?, ?)',
                       ('run', '2026-11-26T15:12:32Z', 'run', 'g', 'f' * 32, 'ok', plan))
        evidence = {'evidence': [{'id': 'E_1', 'found': True, 'text': 'mum@mail.test', 'context': 'post'}]}
        calls = []

        def flipping(item_id):   # same statement, different verdict on the second pass
            calls.append(item_id)
            return 'unsupported' if len(calls) == 2 else 'supported'
        with mock.patch.object(judge.agent_tools, 'run', return_value=evidence):
            result = judge.agent_faithfulness(5, chat=scripted_judge(flipping))
        self.assertNotIn('supported_rate', result)
        self.assertEqual((result['consistency'], list(result['changed'])), (0.0, ['run-0']))
        self.assertEqual(store.latest_metrics('agent_faithfulness')[0], {})
        self.assertEqual(store.latest_metrics('judge_stability')[0]['consistency'], 0.0)

    def test_agent_score_records_which_judge_prompt_produced_it(self):   # JD04: needed to match it to the holdout score
        items = [{'id': 'r1-0', 'claim': 'c', 'evidence': ['e']}]
        with mock.patch.object(judge, 'agent_statements', return_value=items):
            judge.agent_faithfulness(chat=scripted_judge(lambda i: 'supported'))
        details = json.loads(store.query("SELECT details FROM eval_metrics WHERE suite = 'agent_faithfulness' LIMIT 1")[0]['details'])
        self.assertEqual(details['prompt_sha'], hashlib.sha256(judge.prompts.get('judge_faithfulness', 'zh').encode('utf-8')).hexdigest()[:12])

    def test_same_statement_judged_differently_under_two_ids_reports_no_rate(self):   # seen in the 2026-12-15 run
        items = [{'id': 'r1-0', 'claim': 'c', 'evidence': ['e']}, {'id': 'r2-0', 'claim': 'c', 'evidence': ['e']},
                 {'id': 'r3-0', 'claim': 'other', 'evidence': ['e']}]
        with mock.patch.object(judge, 'agent_statements', return_value=items):
            result = judge.agent_faithfulness(chat=scripted_judge(lambda i: 'supported' if i == 'r1-0' else 'unsupported'))
        self.assertNotIn('supported_rate', result)
        self.assertEqual(result['disagree'], [['r1-0', 'r2-0']])
        self.assertFalse(store.latest_metrics('agent_faithfulness')[0])
        with mock.patch.object(judge, 'agent_statements', return_value=items):
            same = judge.agent_faithfulness(chat=scripted_judge(lambda i: 'supported'))
        self.assertEqual((same['supported_rate'], same['unique_statements']), (1.0, 2))

    def test_two_models_are_not_one_stable_judge(self):   # JD03
        models = iter(['a', 'b', 'a'] * len(ITEMS))

        def chat(feature, messages, **kwargs):
            sent = json.loads(messages[1]['content'])
            verdicts = [{'id': s['id'], 'label': 'supported', 'reason': 'r'} for s in sent]
            return {'parsed': {'verdicts': verdicts}, 'model': next(models)}
        _, report = judge.stability(ITEMS[:2], chat=chat)
        self.assertEqual((report['consistency'], report['models'], report['stable']), (1.0, ['a', 'b'], False))


class Gate(Base):
    BASE = {'suites': {'retrieval_keyword': {'natural.bm25.mrr': {'min': 0.88}}, 'judge_calibration': {'accuracy': {'min': 0.8}}}}

    def run_gate(self, *args):
        out = io.StringIO()
        with mock.patch.object(gate, 'BASELINE', Path(self.dir.name) / 'baseline.json'), redirect_stdout(out):
            (Path(self.dir.name) / 'baseline.json').write_text(json.dumps(self.BASE), encoding='utf-8')
            code = gate.main(list(args))
        return code, out.getvalue()

    def test_pass_and_skip(self):   # JD02
        store.record_metrics('retrieval_keyword', {'natural.bm25.mrr': 0.9})
        code, text = self.run_gate()
        self.assertEqual(code, 0)
        self.assertIn('skipped', text)

    def test_drop_below_floor_fails(self):   # JD02
        store.record_metrics('retrieval_keyword', {'natural.bm25.mrr': 0.95})
        store.record_metrics('retrieval_keyword', {'natural.bm25.mrr': 0.80})   # the latest run is the one judged
        code, text = self.run_gate()
        self.assertEqual(code, 1)
        self.assertIn('FAIL', text)

    def test_required_suite_missing_fails(self):
        code, text = self.run_gate('--require', 'judge_calibration')
        self.assertEqual(code, 1)
        self.assertIn('missing', text)


if __name__ == '__main__':
    unittest.main()
