"""Prompt Lab logic/API tests use labelled fake model responses, never GPU claims."""
import copy
import json
import os
import tempfile
import threading
import time
import unittest
from http.server import ThreadingHTTPServer
from pathlib import Path
from urllib.error import HTTPError
from urllib.request import Request, urlopen

import _paths  # noqa: F401
import prompts
import prompt_lab as lab


def suite(checks=None):
    return {'prompts': [{'name': 'arbitrary-a', 'system': 'Return the requested value.'},
                        {'name': 'arbitrary-b', 'system': 'Return only JSON.'}],
            'cases': [{'id': 'arbitrary-case', 'input': 'value=3',
                       'checks': checks if checks is not None else [{'type': 'json_equals', 'path': 'value', 'value': 3}]}]}


def response(text='{"value":3}', finish='stop'):
    return {'model': 'test-double', 'choices': [{'message': {'content': text}, 'finish_reason': finish}],
            'usage': {'prompt_tokens': 10, 'completion_tokens': 5}}


class FakeClient:
    model = 'test-double'
    endpoint = 'http://127.0.0.1:1'

    def __init__(self, replies=None):
        self.replies = iter(replies or [response(), response()])
        self.calls = []

    def metadata(self):
        return {'data': [{'id': self.model}]}

    def generate(self, system, case, settings):
        self.calls.append((system, case, settings))
        reply = next(self.replies)
        if isinstance(reply, Exception):
            raise reply
        return reply


class ValidationTests(unittest.TestCase):
    def test_only_loopback_endpoints_are_allowed(self):
        for endpoint in ['https://localhost:8015', 'http://localhost.evil.test', 'http://user@127.0.0.1',
                         'http://127.0.0.1:8015/path', 'http://127.0.0.1:8015?redirect=x']:
            with self.subTest(endpoint=endpoint), self.assertRaises(ValueError):
                lab.local_endpoint(endpoint)
        self.assertEqual(lab.local_endpoint('http://127.0.0.1:8015/'), 'http://127.0.0.1:8015')

    def test_invalid_checks_and_over_budget_are_rejected_before_inference(self):
        cases = [suite([{'type': 'invented'}]), suite([{'type': 'regex', 'pattern': '('}]),
                 suite([{'type': 'contains', 'values': []}])]
        budget = suite()
        budget['cases'] = [{'id': str(index), 'input': 'x'} for index in range(50)]
        budget['settings'] = {'repeat': 5}
        cases.append(budget)
        for value in cases:
            with self.assertRaises((ValueError, __import__('re').error)):
                lab.validate_suite(value)

    def test_duplicate_names_and_ids_do_not_create_ambiguous_comparisons(self):
        value = suite()
        value['prompts'][1]['name'] = value['prompts'][0]['name']
        with self.assertRaises(ValueError):
            lab.validate_suite(value)
        value = suite()
        value['cases'].append(copy.deepcopy(value['cases'][0]))
        with self.assertRaises(ValueError):
            lab.validate_suite(value)

    def test_media_is_hashed_and_missing_files_are_not_success(self):
        with tempfile.TemporaryDirectory() as directory:
            folder = Path(directory)
            (folder / 'image.png').write_bytes(b'fixture-image')
            value = suite()
            value['cases'][0]['media'] = [{'type': 'image', 'path': 'image.png'}]
            clean = lab.validate_suite(value, folder, allow_paths=True)
            asset = clean['cases'][0]['media'][0]
            self.assertEqual(asset['sha256'], lab.digest(b'fixture-image'))
            self.assertIn('base64,', asset['data_uri'])
            with self.assertRaises(ValueError):
                lab.validate_suite(value, folder, allow_paths=False)
            value['cases'][0]['media'][0]['path'] = 'missing.png'
            with self.assertRaises(ValueError):
                lab.validate_suite(value, folder, allow_paths=True)

    def test_remote_media_and_invalid_base64_are_rejected(self):
        for uri in ('https://example.com/private.png', 'data:image/png;base64,!bad'):
            value = suite()
            value['cases'][0]['media'] = [{'type': 'image', 'data_uri': uri}]
            with self.assertRaises(ValueError):
                lab.validate_suite(value)

    def test_native_image_video_content_and_seed_are_sent_to_model(self):
        class Capture(lab.ModelClient):
            def request(self, path, payload=None):
                self.payload = payload
                return response()
        client = Capture()
        assets = [{'type': 'image', 'data_uri': 'data:image/png;base64,YQ=='},
                  {'type': 'video', 'data_uri': 'data:video/mp4;base64,Yg=='}]
        client.generate('system', {'input': 'task', 'media': assets, 'checks': [{'type': 'json_equals', 'value': 'CHECK_ONLY_SECRET'}]}, lab.DEFAULTS)
        self.assertEqual(client.payload['messages'][1]['content'][1]['type'], 'image_url')
        self.assertEqual(client.payload['messages'][1]['content'][2], {'type': 'input_video', 'input_video': {'data': 'Yg=='}})
        self.assertEqual(client.payload['seed'], 42)
        self.assertNotIn('CHECK_ONLY_SECRET', json.dumps(client.payload))
        self.assertFalse(client.payload['chat_template_kwargs']['enable_thinking'])


class CheckTests(unittest.TestCase):
    def test_json_field_values_and_allowed_evidence(self):
        self.assertTrue(lab.evaluate_check({'type': 'json_equals', 'path': 'items.0.count', 'value': 3}, '{"items":[{"count":3}]}')['passed'])
        self.assertFalse(lab.evaluate_check({'type': 'allowed_ids', 'values': ['E1']}, '{"evidence_ids":["E99"]}')['passed'])
        self.assertFalse(lab.evaluate_check({'type': 'json'}, '```json\n{}\n```')['passed'])

    def test_keywords_do_not_cover_fake_quotes_or_duplicate_paragraphs(self):
        self.assertTrue(lab.evaluate_check({'type': 'contains', 'values': ['email']}, '“I like email.”')['passed'])
        self.assertFalse(lab.evaluate_check({'type': 'quotes', 'sources': ['我喜欢邮箱。']}, '“I like email.”')['passed'])
        duplicate = 'Repeated defensive paragraph with sufficient length.'
        self.assertFalse(lab.evaluate_check({'type': 'no_duplicate_paragraphs'}, duplicate + '\n\n' + duplicate)['passed'])

    def test_nonstandard_json_bool_as_integer_and_translated_single_quotes_fail(self):
        self.assertFalse(lab.evaluate_check({'type': 'json'}, '{"value":NaN}')['passed'])
        self.assertFalse(lab.evaluate_check({'type': 'json_equals', 'path': 'value', 'value': 1}, '{"value":true}')['passed'])
        self.assertFalse(lab.evaluate_check({'type': 'quotes', 'sources': ['我在求职。']}, '‘I am job hunting.’')['passed'])
        self.assertFalse(lab.evaluate_check({'type': 'quotes', 'sources': ['我在求职。']}, "'I am job hunting.'")['passed'])
        self.assertTrue(lab.evaluate_check({'type': 'quotes', 'sources': ["My mother's email."]}, "Original: 'My mother's email.'")['passed'])

    def test_json_property_names_are_not_mistaken_for_original_quotes(self):
        output = json.dumps({'text': 'Original: “source words”.'})
        self.assertTrue(lab.evaluate_check({'type': 'quotes', 'sources': ['source words']}, output)['passed'])


class ExecutionTests(unittest.TestCase):
    def test_all_arbitrary_prompt_case_combinations_call_same_client(self):
        value = suite()
        value['cases'].append({'id': 'another', 'input': 'value=3', 'checks': [{'type': 'json'}]})
        client = FakeClient([response()] * 4)
        with tempfile.TemporaryDirectory() as directory:
            report = lab.run_suite(lab.validate_suite(value), Path(directory), client)
        self.assertEqual(len(client.calls), 4)
        self.assertEqual(report['status'], 'completed')
        self.assertTrue(all(row['status'] == 'passed' for row in report['rows']))
        self.assertTrue(all(row['semantic_review'] == 'pending' for row in report['rows']))
        self.assertEqual(report['rows'][0]['assertions'], value['cases'][0]['checks'])
        self.assertEqual(client.calls[0][0], value['prompts'][0]['system'])
        self.assertEqual(client.calls[2][0], value['prompts'][1]['system'])

    def test_wrong_truncated_and_error_responses_are_preserved(self):
        client = FakeClient([response('{"value":4}'), response('{"value":3}', 'length')])
        with tempfile.TemporaryDirectory() as directory:
            report = lab.run_suite(lab.validate_suite(suite()), Path(directory), client)
            saved = json.loads((Path(directory) / report['run_id'] / 'report.json').read_text(encoding='utf-8'))
        self.assertEqual([row['status'] for row in saved['rows']], ['failed', 'failed'])
        self.assertEqual(saved['rows'][1]['raw_response']['choices'][0]['finish_reason'], 'length')
        self.assertEqual(saved['summary'][0]['objective_pass_rate'], 0)

    def test_error_does_not_replace_output_with_a_template(self):
        client = FakeClient([TimeoutError('test timeout'), response()])
        with tempfile.TemporaryDirectory() as directory:
            report = lab.run_suite(lab.validate_suite(suite()), Path(directory), client)
        self.assertEqual(report['rows'][0]['status'], 'error')
        self.assertNotIn('text', report['rows'][0])
        self.assertEqual(report['rows'][1]['status'], 'passed')

    def test_no_checks_is_unscored_and_offline_is_a_batch_error(self):
        with tempfile.TemporaryDirectory() as directory:
            report = lab.run_suite(lab.validate_suite(suite([])), Path(directory), FakeClient())
        self.assertTrue(all(row['status'] == 'unscored' for row in report['rows']))
        self.assertIsNone(report['summary'][0]['objective_pass_rate'])
        client = FakeClient()
        client.metadata = lambda: (_ for _ in ()).throw(RuntimeError('offline'))
        with tempfile.TemporaryDirectory() as directory:
            report = lab.run_suite(lab.validate_suite(suite()), Path(directory), client)
        self.assertEqual(report['status'], 'error')
        self.assertEqual(client.calls, [])
        self.assertTrue(all(row['status'] == 'not_run' for row in report['rows']))

    def test_cancel_stops_remaining_requests_and_reports_not_run(self):
        cancel = threading.Event()
        client = FakeClient()
        original = client.generate
        def generate(*args):
            value = original(*args)
            cancel.set()
            return value
        client.generate = generate
        with tempfile.TemporaryDirectory() as directory:
            report = lab.run_suite(lab.validate_suite(suite()), Path(directory), client, cancel)
        self.assertEqual(len(client.calls), 1)
        self.assertEqual(report['status'], 'cancelled')
        self.assertEqual(report['rows'][1]['status'], 'not_run')

    def test_run_archive_is_not_overwritten_and_html_escapes_output(self):
        with tempfile.TemporaryDirectory() as directory:
            output = Path(directory)
            client = FakeClient([response('<script>alert(1)</script>')] * 2)
            report = lab.run_suite(lab.validate_suite(suite([])), output, client, run_id='a' * 32)
            saved = (output / report['run_id'] / 'report.json').read_bytes()
            rendered = (output / report['run_id'] / 'report.html').read_text(encoding='utf-8')
            self.assertNotIn('<script>', rendered)
            self.assertIn('&lt;script&gt;', rendered)
            with self.assertRaises(FileExistsError):
                lab.run_suite(lab.validate_suite(suite()), output, FakeClient(), run_id='a' * 32)
            self.assertEqual((output / report['run_id'] / 'report.json').read_bytes(), saved)


class WebTests(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.server = ThreadingHTTPServer(('127.0.0.1', 0), lab.LabHandler)
        self.server.lab = lab.LabState(lab.DEFAULT_ENDPOINT, lab.DEFAULT_MODEL, Path(self.temp.name))
        self.server.lab.client = FakeClient()
        self.thread = threading.Thread(target=self.server.serve_forever, daemon=True)
        self.thread.start()
        self.url = f'http://127.0.0.1:{self.server.server_port}'

    def tearDown(self):
        self.server.shutdown()
        self.server.server_close()
        self.thread.join()
        self.temp.cleanup()

    def call(self, path, body=None, origin=None):
        request = Request(self.url + path, data=json.dumps(body).encode() if body is not None else None,
                          headers={'Content-Type': 'application/json', **({'Origin': origin} if origin else {})})
        with urlopen(request, timeout=5) as response:
            return json.load(response)

    def test_submit_poll_and_review_keep_raw_response_immutable(self):
        run_id = self.call('/api/runs', suite())['run_id']
        deadline = time.monotonic() + 3
        while time.monotonic() < deadline:
            try:
                data = self.call('/api/runs/' + run_id)
                if data['report']['status'] != 'running':
                    break
            except HTTPError:
                pass
            time.sleep(.02)
        folder = Path(self.temp.name) / run_id
        before = (folder / 'report.json').read_bytes()
        result = self.call('/api/runs/' + run_id + '/review', {'row_index': 0, 'decision': 'fail', 'note': 'Manual semantic failure.'})
        self.assertTrue(result['saved'])
        self.assertEqual((folder / 'report.json').read_bytes(), before)
        self.assertEqual(self.call('/api/runs/' + run_id)['reviews']['0']['decision'], 'fail')
        self.assertEqual(data['report']['rows'][0]['text'], '{"value":3}')

    def test_cross_origin_writes_and_path_traversal_are_rejected(self):
        with self.assertRaises(HTTPError) as error:
            self.call('/api/runs', suite(), 'https://evil.test')
        self.assertEqual(error.exception.code, 400)
        with self.assertRaises(HTTPError):
            self.call('/api/runs/not-valid-id')
        self.assertEqual(self.server.lab.client.calls, [])

    def test_live_cli_owner_is_not_misreported_as_interrupted(self):
        owner = lab.process_identity(os.getpid())
        self.assertIsNotNone(owner)
        folder = Path(self.temp.name) / ('c' * 32)
        folder.mkdir()
        report = {'run_id': 'c' * 32, 'status': 'running', 'runner': owner,
                  'prompts': [{'name': 'p'}], 'rows': [{'prompt_name': 'p', 'status': 'running'}]}
        lab.save_json(folder / 'report.json', report)
        result = self.call('/api/runs/' + 'c' * 32)
        self.assertEqual(result['report']['status'], 'running')
        self.assertEqual(self.server.lab.client.calls, [])

    def test_interrupted_archive_is_displayed_without_rewriting_or_replay(self):
        folder = Path(self.temp.name) / ('b' * 32)
        folder.mkdir()
        report = {'run_id': 'b' * 32, 'status': 'running', 'prompts': [{'name': 'p'}],
                  'rows': [{'prompt_name': 'p', 'status': 'running'}]}
        lab.save_json(folder / 'report.json', report)
        original = (folder / 'report.json').read_bytes()
        result = self.call('/api/runs/' + 'b' * 32)
        self.assertEqual(result['report']['status'], 'interrupted')
        self.assertEqual(result['report']['rows'][0]['status'], 'not_run')
        self.assertEqual((folder / 'report.json').read_bytes(), original)
        self.assertEqual(self.call('/api/runs/' + 'b' * 32 + '/raw'), report)
        self.assertEqual(self.server.lab.client.calls, [])

    def test_draft_loading_is_read_only_and_never_starts_a_model(self):
        self.server.lab.output = Path(self.temp.name) / 'runs'
        folder = Path(self.temp.name) / 'drafts' / ('d' * 32)
        folder.mkdir(parents=True)
        draft = {'suite': suite(), 'review': {'facts': ['synthetic']}}
        lab.save_json(folder / 'draft.json', draft)
        self.assertEqual(self.call('/api/drafts/' + 'd' * 32), prompts.review_defaults(draft))
        self.assertEqual(self.server.lab.client.calls, [])
        self.assertIsNone(self.server.lab.active)
        with self.assertRaises(HTTPError):
            self.call('/api/drafts/invalid')

    def test_optimizer_api_uses_same_local_worker_and_saves_report(self):
        run_id = self.call('/api/optimize', {'suite': suite(), 'optimization': {'max_rounds': 1, 'budget': 4}})['run_id']
        deadline = time.monotonic() + 3
        while time.monotonic() < deadline:
            try:
                data = self.call('/api/runs/' + run_id)
                if data['report']['status'] != 'running':
                    break
            except HTTPError:
                pass
            time.sleep(.02)
        self.assertEqual(data['report']['kind'], 'optimization')
        self.assertEqual(data['report']['status'], 'completed')
        self.assertTrue((Path(self.temp.name) / run_id / 'best-prompt.txt').is_file())
        self.assertGreater(len(self.server.lab.client.calls), 0)

    def test_stale_default_from_old_browser_is_rejected_before_generation(self):
        value = suite()
        value['prompts'] = [{'name': 'anti-fraud-general', 'system': 'STALE_DEFAULT'}]
        with self.assertRaises(HTTPError) as error:
            self.call('/api/runs', value)
        self.assertEqual(error.exception.code, 400)
        self.assertEqual(self.server.lab.client.calls, [])
        self.assertIsNone(self.server.lab.active)

    def test_invalid_check_never_starts_a_model_job(self):
        with self.assertRaises(HTTPError) as error:
            self.call('/api/runs', suite([{'type': 'unknown'}]))
        self.assertEqual(error.exception.code, 400)
        self.assertIsNone(self.server.lab.active)


if __name__ == '__main__':
    unittest.main()
