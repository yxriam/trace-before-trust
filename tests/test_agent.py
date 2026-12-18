"""Agent and tools (AG01, AG02): a scripted fake model, a synthetic crawl job, a fresh database per test."""
import json
import os
import tempfile
import unittest
from pathlib import Path
from unittest import mock

import _paths  # noqa: F401
import agent
import agent_tools
import llm_gateway
import scam_kb
import store
from test_scam_kb import FakeEmbed

JOB = 'a' * 32
ACCOUNT = {'source_url': 'https://www.facebook.com/test/', 'media': [], 'text': [
    {'text': '私人账号，个人生活记录', 'context': 'profile_or_page'},
    {'text': 'My mum is not good with computers. Contact her at mum@mail.test', 'context': 'post', 'date': '2026年11月20日'}]}


class Scripted:
    """Fake gateway chat: returns the scripted actions in order and keeps every message list it was sent."""

    def __init__(self, *actions):
        self.actions, self.seen = list(actions), []

    def __call__(self, feature, messages, **kwargs):
        self.seen.append((feature, [dict(m) for m in messages], kwargs))
        if not self.actions:
            raise llm_gateway.GatewayError('script ended', [('local', 'no more replies')])
        action = self.actions.pop(0)
        if callable(action):
            action = action(self)
        return {'content': json.dumps(action), 'parsed': action, 'model': 'scripted', 'provider': 'local'}


class AgentBase(unittest.TestCase):
    account = ACCOUNT

    def setUp(self):
        self.dir = tempfile.TemporaryDirectory()
        root = Path(self.dir.name)
        self.env = mock.patch.dict(os.environ, {'APP_DB': str(root / 'app.db')})
        self.env.start()
        (root / 'crawl-data' / JOB).mkdir(parents=True)
        (root / 'crawl-data' / JOB / 'job.json').write_text(json.dumps(
            {'id': JOB, 'kind': 'crawl', 'status': 'done', 'finished_at': '2026-11-26T00:00:00Z', 'result': self.account}), encoding='utf-8')
        self.data = mock.patch.object(agent_tools, 'DATA', root / 'crawl-data')
        self.data.start()
        agent_tools._reports.clear()
        scam_kb._retriever = None
        scam_kb.ingest(embed=FakeEmbed())

    def tearDown(self):
        scam_kb._retriever = None
        agent_tools._reports.clear()
        self.data.stop()
        self.env.stop()
        self.dir.cleanup()

    def scenario_and_evidence(self):
        listed = agent_tools.run('list_scenarios', {'job_id': JOB})
        top = listed['scenarios'][0]
        return top, listed


class Tools(AgentBase):
    def test_unknown_tool_and_bad_arguments_never_run(self):   # AG01
        self.assertIn('unknown', agent_tools.run('delete_everything', {})['error'])
        self.assertIn('invalid arguments', agent_tools.run('get_evidence', {'job_id': JOB})['error'])
        self.assertIn('invalid arguments', agent_tools.run('search_cases', {'scenario': 'family_emergency', 'findings': ['my mum lily@x']})['error'])
        self.assertIn('ValueError', agent_tools.run('list_scenarios', {'job_id': '../../etc'})['error'])

    def test_derived_tool_returns_no_collected_text(self):
        listed = json.dumps(agent_tools.run('list_scenarios', {'job_id': JOB}), ensure_ascii=False)
        self.assertNotIn('mum@mail.test', listed)
        self.assertNotIn('not good with computers', listed)

    def test_personal_tool_is_hidden_from_public_levels(self):   # what the MCP server offers by default
        top, _ = self.scenario_and_evidence()
        self.assertIn('unavailable', agent_tools.run('get_evidence', {'job_id': JOB, 'evidence_ids': top['evidence_ids'][:1]},
                                                     levels=('public', 'derived'))['error'])
        self.assertNotIn('get_evidence', [t['name'] for t in agent_tools.describe(('public', 'derived'))])

    def test_media_evidence_is_described_not_missing(self):
        report = {'source_facts': [], 'media_samples': [{'id': 'M_face', 'kind': 'face', 'short_side': 720},
                                                        {'id': 'M_voice', 'kind': 'voice', 'voice_seconds': 16.7}]}
        with mock.patch.dict(agent_tools._reports, {JOB: report}):
            found = agent_tools.get_evidence(JOB, ['M_face', 'M_voice', 'M_gone'])['evidence']
        self.assertEqual([e['found'] for e in found], [True, True, False])
        self.assertIn('visible face', found[0]['text'])
        self.assertIn('17 seconds', found[1]['text'])
        self.assertEqual(found[0]['context'], 'public_media')

    def test_search_cases_query_is_built_from_categories(self):
        found = agent_tools.run('search_cases', {'scenario': 'family_emergency', 'findings': ['relations', 'contacts']})
        self.assertEqual(found['query'], scam_kb.query_text('family_emergency', ['relations', 'contacts']))
        self.assertTrue(found['cases'])


class Loop(AgentBase):
    def final(self, chat, scenario, evidence, cases):
        return {'action': 'final', 'args': {'summary': 'ok', 'plan': [
            {'scenario': scenario, 'why': 'because', 'evidence_ids': evidence, 'case_ids': cases, 'actions': ['call back']}]}}

    def test_grounded_plan_is_accepted_and_every_step_is_stored(self):
        top, _ = self.scenario_and_evidence()
        chat = Scripted({'action': 'list_scenarios', 'args': {'job_id': JOB}},
                        {'action': 'search_cases', 'args': {'scenario': top['scenario'], 'findings': top['findings'][:2]}},
                        lambda c: self.final(c, top['scenario'], top['evidence_ids'][:1],
                                             [json.loads(c.seen[-1][1][-1]['content'].split('\n', 1)[1])['cases'][0]['id']]))
        out = agent.run(JOB, chat=chat)
        self.assertEqual((out['status'], out['steps']), ('ok', 3))
        steps = store.query('SELECT kind, tool, ok FROM agent_steps WHERE run_id = ? ORDER BY n', (out['run_id'],))
        self.assertEqual([(s['kind'], s['tool']) for s in steps], [('tool', 'list_scenarios'), ('tool', 'search_cases'), ('final', None)])
        self.assertEqual(store.query('SELECT status FROM agent_runs')[0]['status'], 'ok')
        self.assertTrue(all(kwargs['privacy'] == 'personal' for _, _, kwargs in chat.seen))

    def test_invented_ids_are_repaired_once_then_fall_back(self):   # AG02
        top, _ = self.scenario_and_evidence()
        chat = Scripted({'action': 'list_scenarios', 'args': {'job_id': JOB}},
                        self.final(None, top['scenario'], ['E_made_up'], []),
                        self.final(None, top['scenario'], ['E_made_up'], []))
        out = agent.run(JOB, chat=chat)
        self.assertEqual(out['status'], 'fallback')
        self.assertIn('rejected', chat.seen[2][1][-1]['content'])   # the repair message reached the model
        kinds = [s['kind'] for s in store.query('SELECT kind FROM agent_steps WHERE run_id = ? ORDER BY n', (out['run_id'],))]
        self.assertEqual(kinds, ['tool', 'rejected', 'rejected', 'fallback'])
        self.assertTrue(out['answer']['plan'][0]['evidence_ids'])

    def test_repair_then_success(self):
        top, _ = self.scenario_and_evidence()
        chat = Scripted({'action': 'list_scenarios', 'args': {'job_id': JOB}},
                        self.final(None, top['scenario'], ['E_made_up'], []),
                        self.final(None, top['scenario'], top['evidence_ids'][:1], []))
        self.assertEqual(agent.run(JOB, chat=chat)['status'], 'repaired')

    def test_step_limit_and_model_down_fall_back_to_rules(self):   # AG02
        loop = Scripted(*[{'action': 'list_jobs', 'args': {}}] * 3)
        out = agent.run(JOB, chat=loop, max_steps=3)
        self.assertEqual((out['status'], out['reason']), ('fallback', 'step limit reached'))
        down = agent.run(JOB, chat=Scripted())
        self.assertEqual(down['status'], 'fallback')
        self.assertIn('script ended', down['reason'])

    def test_cut_off_reply_gets_one_retry_but_an_outage_does_not(self):
        top, _ = self.scenario_and_evidence()

        def cut_off(chat):
            raise llm_gateway.GatewayError('all providers failed', [('local', 'JSONDecodeError: Unterminated string')])
        chat = Scripted({'action': 'list_scenarios', 'args': {'job_id': JOB}}, cut_off,
                        self.final(None, top['scenario'], top['evidence_ids'][:1], []))
        out = agent.run(JOB, chat=chat)
        self.assertEqual(out['status'], 'repaired')
        self.assertEqual(chat.seen[2][1][-1]['content'], agent.MALFORMED)

        def down(chat):
            raise llm_gateway.GatewayError('all providers failed', [('local', 'URLError: connection refused')])
        self.assertEqual(agent.run(JOB, chat=Scripted({'action': 'list_scenarios', 'args': {'job_id': JOB}}, down))['status'], 'fallback')

    def test_tool_errors_go_back_to_the_model(self):
        top, _ = self.scenario_and_evidence()
        chat = Scripted({'action': 'get_evidence', 'args': {'job_id': JOB}},
                        {'action': 'list_scenarios', 'args': {'job_id': JOB}},
                        self.final(None, top['scenario'], top['evidence_ids'][:1], []))
        out = agent.run(JOB, chat=chat)
        self.assertEqual(out['status'], 'ok')
        self.assertIn('invalid arguments', chat.seen[1][1][-1]['content'])

    def test_unexpected_error_marks_the_run_instead_of_leaving_it_running(self):
        def broken(*args, **kwargs):
            raise ConnectionResetError('model process went away')
        with self.assertRaises(ConnectionResetError):
            agent.run(JOB, chat=broken)
        run = store.query('SELECT status, error FROM agent_runs')[0]
        self.assertEqual(run['status'], 'error')
        self.assertIn('ConnectionResetError', run['error'])


if __name__ == '__main__':
    unittest.main()


class CoreEvidence(AgentBase):   # AG04: a plan must cite the evidence its scenario rests on, not only side details
    account = {**ACCOUNT, 'text': ACCOUNT['text'] + [{'text': 'Born on May 17, 2002', 'context': 'profile_or_page'}]}

    def family(self):
        listed = agent_tools.run('list_scenarios', {'job_id': JOB})
        return next(s for s in listed['scenarios'] if s['scenario'] == 'family_emergency')

    def test_list_scenarios_says_which_evidence_backs_each_finding(self):
        family = self.family()
        self.assertEqual(set(family['support']), set(family['findings']))
        self.assertTrue(set(family['support']['relations']) <= set(family['evidence_ids']))
        self.assertNotIn('mum@mail.test', json.dumps(family['support']))   # still ids only, no collected text

    def test_plan_citing_only_side_details_is_repaired_with_the_missing_ids(self):
        family = self.family()
        relation = family['support']['relations']
        side = [ref for ref in family['support']['birthday'] if ref not in relation]
        self.assertTrue(side)
        chat = Scripted({'action': 'list_scenarios', 'args': {'job_id': JOB}},
                        Loop.final(None, None, 'family_emergency', side, []),
                        Loop.final(None, None, 'family_emergency', side + relation[:1], []))
        out = agent.run(JOB, chat=chat)
        self.assertEqual(out['status'], 'repaired')
        repair = chat.seen[2][1][-1]['content']
        self.assertIn('relations', repair)
        self.assertIn(relation[0], repair)
