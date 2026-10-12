"""Multi-image selection freezes input; labelled fake clients verify boundaries."""
import copy
import json
import tempfile
import threading
import unittest
from pathlib import Path

import _paths  # noqa: F401
import prompts
import prepare_prompt_review as review
import prompt_lab as lab
import prompt_optimizer as opt
from test_prompt_lab import response


def pool_suite():
    media = [{'type': 'image', 'data_uri': 'data:image/png;base64,YQ==', 'evidence_id': f'M{i}', 'name': f'{i}.png'} for i in range(1, 9)]
    material = {'facts': [{'id': 'E1', 'text': 'Original post'}], 'time_observations': [],
                'allowed_evidence_ids': ['E1'] + [m['evidence_id'] for m in media],
                'media_manifest': [{'evidence_id': m['evidence_id'], 'caption': 'Original post', 'related_fact_ids': ['E1']} for m in media]}
    return lab.validate_suite({'prompts': [{'name': 'seed', 'system': 'Use evidence; return JSON.'}],
                              'cases': [{'id': 'selected-posts', 'input': json.dumps(material), 'media': media, 'select_images': 6,
                                         'checks': [{'type': 'json'}]}], 'settings': {'max_tokens': -1}})


class SelectClient:
    model = 'fake-selector'
    endpoint = 'http://127.0.0.1:1'

    def __init__(self, ids=None, truncated=False):
        self.calls = []
        self.ids = ids if ids is not None else ['M8', 'M6', 'M4', 'M2', 'M1', 'M3']
        self.truncated = truncated

    def metadata(self):
        return {'data': [{'id': self.model}]}

    def generate(self, system, case, settings):
        self.calls.append((system, copy.deepcopy(case), settings.copy()))
        if system == prompts.lab_config()['selector']:
            return response(json.dumps({'image_ids': self.ids, 'reason': 'Compare posts with visible source evidence.'}), 'length' if self.truncated else 'stop')
        if system == prompts.lab_config()['proposer']:
            return response(json.dumps({'system': 'Return legal JSON from the provided evidence.', 'reason': 'Remove formatting ambiguity.'}))
        return response('invalid' if len(self.calls) == 2 else '{}')


class MultiImageTests(unittest.TestCase):
    def test_maximum_tokens_and_invalid_limits(self):
        self.assertEqual(lab.validate_suite({'prompts': [{'name': 'p', 'system': 's'}], 'cases': [{'id': 'c', 'input': 'i'}]})['settings']['max_tokens'], -1)
        for limit in [0, -2, 32769, True]:
            value = pool_suite();value['settings']['max_tokens'] = limit
            with self.assertRaises(ValueError): lab.validate_suite(value)
        value = pool_suite();value['settings']['max_tokens'] = 32768
        self.assertEqual(lab.validate_suite(value)['settings']['max_tokens'], 32768)

    def test_selection_excludes_reference_and_preserves_selected_order_only(self):
        value = pool_suite();original = copy.deepcopy(value)
        value['cases'][0]['checks'].append({'type': 'similarity', 'reference': 'PRIVATE_EXPECTED_ANSWER', 'path': 'zh'})
        client = SelectClient();records = []
        lab.select_suite_media(value, client, prompts.lab_config(), threading.Event(), records)
        _, case, settings = client.calls[0]
        self.assertEqual(case['media'], [])
        self.assertNotIn('PRIVATE_EXPECTED_ANSWER', case['input'])
        self.assertEqual(settings['max_tokens'], -1)
        material = json.loads(value['cases'][0]['input'])
        self.assertEqual(material['allowed_evidence_ids'], ['E1'] + client.ids)
        self.assertEqual([a['evidence_id'] for a in value['cases'][0]['media']], client.ids)
        self.assertEqual([m['evidence_id'] for m in material['media_manifest']], client.ids)
        self.assertNotIn('M5', material['allowed_evidence_ids'])
        self.assertEqual(len(original['cases'][0]['media']), 8)

    def test_invalid_or_truncated_selection_has_no_fallback(self):
        for client in [SelectClient(['M1'] * 6), SelectClient(['M99'] * 6), SelectClient(truncated=True)]:
            value = pool_suite();before = copy.deepcopy(value);records = []
            with self.assertRaises(ValueError): lab.select_suite_media(value, client, prompts.lab_config(), threading.Event(), records)
            self.assertEqual(value, before)
            self.assertEqual(records[0]['status'], 'error')
            self.assertEqual(len(client.calls), 1)

    def test_five_images_and_small_inventory_are_allowed_without_padding(self):
        value = pool_suite();records = []
        lab.select_suite_media(value, SelectClient(['M2', 'M3', 'M4', 'M5', 'M6']), prompts.lab_config(), threading.Event(), records)
        self.assertEqual(len(value['cases'][0]['media']), 5)
        value = pool_suite();value['cases'][0]['media'] = value['cases'][0]['media'][:2]
        material = json.loads(value['cases'][0]['input']);material['media_manifest'] = material['media_manifest'][:2]
        value['cases'][0]['input'] = json.dumps(material)
        lab.select_suite_media(value, SelectClient(['M2', 'M1']), prompts.lab_config(), threading.Event(), [])
        self.assertEqual(len(value['cases'][0]['media']), 2)

    def test_cancelled_selection_does_not_call_model(self):
        client = SelectClient();event = threading.Event();event.set()
        with self.assertRaises(RuntimeError): lab.select_suite_media(pool_suite(), client, prompts.lab_config(), event, [])
        self.assertEqual(client.calls, [])

    def test_second_pool_failure_does_not_partially_mutate_frozen_suite(self):
        value = pool_suite();second = copy.deepcopy(value['cases'][0]);second['id'] = 'second'
        value['cases'].append(second);before = copy.deepcopy(value);client = SelectClient()
        generate = client.generate
        def fail_second(system, case, settings):
            if client.calls:
                raise RuntimeError('second selection failed')
            return generate(system, case, settings)
        client.generate = fail_second
        with self.assertRaises(RuntimeError):lab.select_suite_media(value, client, prompts.lab_config(), threading.Event(), [])
        self.assertEqual(value, before)

    def test_optimizer_selects_once_and_reuses_images_counts_budget(self):
        client = SelectClient()
        with tempfile.TemporaryDirectory() as folder:
            report = opt.optimize_suite(pool_suite(), {'budget': 4, 'max_rounds': 1}, Path(folder), client, lab)
        self.assertEqual(report['optimization']['calls_used'], 4)
        self.assertEqual(report['optimization']['rounds'][0]['status'], 'accepted')
        task_calls = [(c, s) for system, c, s in client.calls if system not in {prompts.lab_config()['selector'], prompts.lab_config()['proposer']}]
        self.assertEqual(len(task_calls), 2)
        self.assertEqual(task_calls[0][0]['media'], task_calls[1][0]['media'])
        self.assertEqual(task_calls[0][0]['input'], task_calls[1][0]['input'])
        self.assertEqual(report['optimization']['rounds'][0]['proposal_settings']['max_tokens'], -1)
        self.assertEqual(len(report['media_selection']), 1)

    def test_failed_selection_is_saved_as_error_without_analysis(self):
        client = SelectClient(truncated=True)
        with tempfile.TemporaryDirectory() as folder:
            report = lab.run_suite(pool_suite(), Path(folder), client)
        self.assertEqual(report['status'], 'error')
        self.assertEqual(report['media_selection'][0]['status'], 'error')
        self.assertEqual(report['rows'][0]['status'], 'not_run')
        self.assertEqual(len(client.calls), 1)

    def test_post_relationship_uses_explicit_post_or_caption_not_profile(self):
        facts = [{'id': 'E1', 'text': 'Long original post content for matching.', 'source_url': 'https://facebook.com/photo/?fbid=123&set=a'},
                 {'id': 'E2', 'text': 'Profile information', 'source_url': 'https://facebook.com/person'}]
        linked = review.media_post_links({'source_url': 'https://facebook.com/photo/?fbid=123&set=b'}, facts)
        self.assertEqual(linked['related_fact_ids'], ['E1'])
        self.assertEqual(review.media_post_links({'source_url': 'https://facebook.com/person'}, facts)['link_status'], 'unknown')
        self.assertEqual(review.media_post_links({'caption': facts[0]['text']}, facts)['related_fact_ids'], ['E1'])
        self.assertEqual(review.media_post_links({'source_url': 'https://other.invalid/photo/?fbid=123'}, facts)['related_fact_ids'], [])

    def test_prose_is_extracted_and_raw_data_remains_unmodified(self):
        text = json.dumps({'basis': [{'text': 'Personal account evidence', 'evidence_ids': ['E1']}], 'zh': [{'text': '核实身份后再付款。', 'evidence_ids': ['E1']}], 'en': [{'text': 'Verify identity before payment.'}]})
        parts = lab.readable_output(text)
        self.assertIn(('中文结果', '核实身份后再付款。'), parts)
        self.assertEqual(lab.readable_output('{broken')[0][0], '输出说明')
        self.assertNotIn('account_type', '\n'.join(p[1] for p in parts))
        self.assertEqual(lab.readable_output(json.dumps({'system': 'prompt', 'reason': 'Clearer format'})), [('修改原因', 'Clearer format')])

    def test_requests_label_actual_media_in_order(self):
        class Capture(lab.ModelClient):
            def request(self, path, payload=None): self.payload = payload;return response('{}')
        client = Capture();value = pool_suite();records = []
        lab.select_suite_media(value, SelectClient(), prompts.lab_config(), threading.Event(), records)
        client.generate('s', value['cases'][0], value['settings'])
        content = client.payload['messages'][1]['content']
        self.assertEqual(len([v for v in content if v['type'] == 'image_url']), 6)
        self.assertEqual([v['text'] for v in content[1:] if v['type'] == 'text'], ['以下媒体编号：' + i for i in records[0]['selected_ids']])


if __name__ == '__main__':
    unittest.main()
