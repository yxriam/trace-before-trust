"""Deterministic fake-model tests for the bounded optimizer and reference isolation."""
import copy
import json
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

import _paths  # noqa: F401
import prompts
import prompt_lab as lab
import prompt_optimizer as opt
import prompt_similarity as similarity


def response(text, finish='stop'):
    return {'choices': [{'message': {'content': text}, 'finish_reason': finish}], 'usage': {}}


def suite(single=False):
    cases = [{'id': 'train', 'input': 'value=3', 'checks': [{'type': 'json_equals', 'path': 'value', 'value': 3}]},
             {'id': 'holdout', 'input': 'value=5', 'checks': [{'type': 'json_equals', 'path': 'value', 'value': 5}]}]
    return lab.validate_suite({'prompts': [{'name': 'seed', 'system': '回答后加Markdown代码块。'}], 'cases': cases[:1] if single else cases})


class FakeClient:
    model = 'optimizer-test-double'
    endpoint = 'http://127.0.0.1:1'

    def __init__(self, proposal=None, validation_bad=False):
        self.calls = []
        self.proposer_system = prompts.lab_config()["proposer"]
        self.proposal = proposal or {'system': 'GOOD：依据输入提取字段，仅输出合法JSON，不加代码围栏。', 'reason': '移除会导致JSON解析失败的围栏。'}
        self.validation_bad = validation_bad

    def metadata(self):
        return {'data': [{'id': self.model}]}

    def generate(self, system, case, settings):
        self.calls.append((system, copy.deepcopy(case), copy.deepcopy(settings)))
        if system == self.proposer_system:
            return response(json.dumps(self.proposal, ensure_ascii=False))
        value = int(case['input'].split('=')[1])
        if 'GOOD' not in system or self.validation_bad and case['id'] == 'holdout':
            return response('```json\n'+json.dumps({'value': value})+'\n```')
        return response(json.dumps({'value': value}))


def run(value, options=None, client=None):
    with tempfile.TemporaryDirectory() as directory:
        return opt.optimize_suite(value, options or {'max_rounds': 2, 'budget': 10}, Path(directory), client or FakeClient(), lab)


class OptimizerTests(unittest.TestCase):
    def test_good_candidate_is_kept_with_frozen_data_and_locked_rules(self):
        value = suite(); original = copy.deepcopy(value); client = FakeClient()
        report = run(value, client=client)
        self.assertEqual(value, original)
        self.assertEqual(report['status'], 'completed')
        self.assertEqual(report['optimization']['calls_used'], 5)
        self.assertEqual(report['optimization']['rounds'][0]['status'], 'accepted')
        self.assertEqual(report['optimization']['best']['name'], 'candidate-1')
        self.assertTrue(report['optimization']['best']['meets_checks'])
        for system, case, _ in client.calls:
            if system != prompts.lab_config()['proposer']:
                self.assertTrue(system.startswith(prompts.lab_config()['locked_rules']))
                self.assertIn(case['id'], ['train', 'holdout'])

    def test_proposer_never_receives_input_expected_values_or_holdout(self):
        value = suite();value['cases'][0]['input'] = 'value=3'
        client = FakeClient();report = run(value, client=client)
        proposal_input = next(case['input'] for system, case, _ in client.calls if system == client.proposer_system)
        self.assertNotIn('value=3', proposal_input)
        self.assertNotIn('value=5', proposal_input)
        self.assertNotIn('holdout', proposal_input)
        self.assertNotIn('reference', proposal_input)
        self.assertEqual(report['optimization']['frozen_suite_sha256'], opt.fingerprint(value))

    def test_copied_fixed_answer_is_rejected_without_trial_generation(self):
        client = FakeClient({'system': '永远输出{"value":3}。', 'reason': '固定答案'})
        report = run(suite(single=True), {'max_rounds': 1, 'budget': 3}, client)
        self.assertEqual(len(client.calls), 2)
        self.assertEqual(report['optimization']['rounds'][0]['status'], 'rejected')
        self.assertIn('固定答案', report['optimization']['rounds'][0]['decision'])
        self.assertEqual(report['optimization']['best']['name'], 'baseline')

    def test_holdout_regression_is_not_kept(self):
        report = run(suite(), client=FakeClient(validation_bad=True))
        self.assertEqual(report['optimization']['best']['name'], 'baseline')
        self.assertFalse(report['optimization']['best']['meets_checks'])
        self.assertIn('验证集', report['optimization']['rounds'][0]['decision'])

    def test_single_example_is_never_labelled_generalized(self):
        report = run(suite(single=True), {'max_rounds': 1, 'budget': 3})
        self.assertEqual(report['optimization']['generalization'], 'single_example_not_validated')
        self.assertIn('通用性未验证', report['optimization']['rounds'][0]['decision'])

    def test_insufficient_budget_stops_before_proposal(self):
        client = FakeClient();report = run(suite(single=True), {'max_rounds': 3, 'budget': 2}, client)
        self.assertEqual(len(client.calls), 1)
        self.assertEqual(report['optimization']['calls_used'], 1)
        self.assertIn('预算', report['optimization']['stop_reason'])

    def test_unknown_options_and_unscored_cases_are_rejected(self):
        with self.assertRaises(ValueError): opt.validate_options(suite(), {'invented': 1})
        value = suite();value['cases'][0]['checks'] = []
        with self.assertRaises(ValueError): opt.validate_options(value, {})

    def test_emails_codes_and_long_reference_copies_are_rejected(self):
        value = suite(single=True)
        value['cases'][0]['checks'].append({'type': 'similarity', 'method': 'lexical', 'reference': '公开联系邮箱是 contact@unit.test，编号 ABC123，先核实再付款。'})
        self.assertTrue(opt.leak_reasons('固定返回 contact@unit.test', value))
        self.assertTrue(opt.leak_reasons('只输出 ABC123', value))
        self.assertTrue(opt.leak_reasons('公开联系邮箱是 contact@unit.test，编号 ABC123，先核实再付款。', value))

    def test_similarity_does_not_override_hard_failure(self):
        rows = [{'status': 'failed', 'checks': [{'type': 'json_equals', 'passed': False}, {'type': 'similarity', 'passed': True, 'score': 1.0}]}]
        self.assertFalse(opt.hard_checks_pass(rows))

    def test_truncated_and_extra_field_proposals_are_rejected(self):
        for proposal in ({'system': 'GOOD', 'reason': 'x', 'checks': []}, {'system': '', 'reason': 'x'}):
            report = run(suite(single=True), {'max_rounds': 1, 'budget': 3}, FakeClient(proposal))
            self.assertEqual(report['optimization']['rounds'][0]['status'], 'rejected')


class SimilarityTests(unittest.TestCase):
    def test_lexical_json_whitespace_order_and_case_are_normalized(self):
        result = similarity.compare('{"b":2,"a":"X"}', '{ "a":"x", "b":2 }')
        self.assertEqual(result['score'], 1)
        self.assertEqual(result['metric'], 'lexical_sequence_similarity')
        self.assertIsNone(result['model'])

    def test_reference_is_only_used_by_checker_not_task_request(self):
        class Capture(lab.ModelClient):
            def request(self, path, payload=None): self.payload = payload;return response('{}')
        client = Capture()
        case = {'input': 'task', 'media': [], 'checks': [{'type': 'similarity', 'reference': 'EXPECTED_REFERENCE_PRIVATE'}]}
        client.generate('system', case, lab.DEFAULTS)
        self.assertNotIn('EXPECTED_REFERENCE_PRIVATE', json.dumps(client.payload))

    def test_unavailable_semantic_mode_is_explicit_and_not_fake_score(self):
        with patch.object(similarity, 'semantic_ready', return_value=False):
            with self.assertRaises(ValueError): similarity.compare('a', 'a', 'semantic')

    def test_reference_threshold_and_path_are_checked(self):
        value = lab.evaluate_check({'type': 'similarity', 'reference': 'hello', 'path': 'text', 'threshold': 1}, '{"text":"hello"}')
        self.assertTrue(value['passed'])
        self.assertEqual(value['score'], 1)
        self.assertEqual(value['metric'], 'lexical_sequence_similarity')


if __name__ == '__main__':
    unittest.main()
