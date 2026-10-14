"""Evidence transport tests: captured HTTP payloads and explicit fake responses."""
import copy
import json
import tempfile
import threading
import unittest
from pathlib import Path

import _paths  # noqa: F401
import evidence_ids
import prompt_evidence as aliases
import prompt_lab as lab
import prompt_optimizer as opt
import prompts
from test_prompt_fixed_format import fixed_suite
from test_prompt_lab import response
from test_prompt_multi_image import pool_suite


def global_suite(pool=False):
    suite = pool_suite() if pool else fixed_suite()
    case = suite['cases'][0]
    material = json.loads(case['input'])
    ids = {key: evidence_ids.imported_id('synthetic-test', key[0], key)
           for key in material['allowed_evidence_ids']}
    material = aliases.translate(material, ids)
    material['facts'][0].update(legacy_id='E99', display_label='Text 99', date='2026-01-02',
                              text='Original quote “E99” stays unchanged.')
    material['media_manifest'][0]['time_evidence_id'] = ids['E1']
    case['input'] = json.dumps(material, ensure_ascii=False)
    case['media'] = aliases.translate(case['media'], ids)
    case['checks'] = [{'type': 'account_warning', 'values': list(ids.values())}]
    return suite, ids


class CapturedClient(lab.ModelClient):
    def __init__(self, reply=None):
        super().__init__()
        part = {'text': 'Synthetic defensive prose.', 'evidence_ids': ['E1', 'M1']}
        self.reply = reply or response(json.dumps({'account_type': 'personal', 'basis': [part], 'zh': [part], 'en': [part]}))
        self.requests = []

    def metadata(self):
        return {'data': [{'id': self.model}]}

    def request(self, path, payload=None):
        self.requests.append(copy.deepcopy(payload))
        return copy.deepcopy(self.reply)


class ShortEvidenceTests(unittest.TestCase):
    def test_deterministic_mapping_and_sources_unchanged(self):
        suite, ids = global_suite()
        case = suite['cases'][0]
        before = copy.deepcopy(case)
        short, mapping = aliases.prepare(case)
        self.assertEqual(aliases.prepare(case), (short, mapping))
        self.assertEqual(case, before)
        data = json.loads(short['input'])
        self.assertEqual(data['allowed_evidence_ids'], ['E1', 'M1', 'M2', 'M3', 'M4', 'M5'])
        self.assertEqual(data['facts'][0]['text'], 'Original quote “E99” stays unchanged.')
        self.assertEqual(data['facts'][0]['date'], '2026-01-02')
        self.assertNotIn('legacy_id', data['facts'][0])
        self.assertNotIn('display_label', data['facts'][0])
        self.assertEqual(data['media_manifest'][0]['related_fact_ids'], ['E1'])
        self.assertEqual(data['media_manifest'][0]['time_evidence_id'], 'E1')
        self.assertEqual(mapping['E1'], ids['E1'])
        self.assertEqual(short['media'][0]['data_uri'], case['media'][0]['data_uri'])

    def test_mixed_legacy_ids_do_not_collide_and_batches_are_independent(self):
        suite, ids = global_suite()
        case = suite['cases'][0]
        data = json.loads(case['input'])
        data['facts'].append({'id': 'E1', 'text': 'Separate old observation'})
        data['allowed_evidence_ids'].append('E1')
        case['input'] = json.dumps(data)
        short, mapping = aliases.prepare(case)
        self.assertEqual(mapping['E2'], ids['E1'])
        self.assertEqual(mapping['E1'], 'E1')
        self.assertEqual(json.loads(short['input'])['facts'][1]['id'], 'E1')
        second, _ = global_suite()
        self.assertIn('E1', aliases.prepare(second['cases'][0])[1])

    def test_legacy_only_and_unstructured_tasks_are_unchanged(self):
        for case in [fixed_suite()['cases'][0], {'input': 'ordinary text', 'media': []}]:
            self.assertEqual(aliases.prepare(case), (case, {}))

    def test_wire_payload_schema_and_media_use_short_ids_without_map(self):
        suite, ids = global_suite()
        client = CapturedClient()
        result = client.generate('General anti-fraud format prompt', suite['cases'][0], suite['settings'])
        wire = json.dumps(client.requests[0])
        for identifier in ids.values():
            self.assertNotIn(identifier, wire)
        self.assertNotIn('id_map', wire)
        self.assertNotIn('legacy_id', wire)
        payload = client.requests[0]
        content = payload['messages'][1]['content']
        self.assertEqual([v['text'] for v in content[1:] if v['type'] == 'text'],
                         ['以下媒体编号：M' + str(i) for i in range(1, 6)])
        schema = payload['response_format']['json_schema']['schema']
        self.assertEqual(schema, lab.account_schema(['E1', 'M1', 'M2', 'M3', 'M4', 'M5']))
        raw, local = aliases.unpack(result)
        self.assertEqual(raw, client.reply)
        self.assertEqual(local['id_map']['M1'], ids['M1'])

    def test_report_keeps_raw_short_response_and_separate_global_resolution(self):
        suite, ids = global_suite()
        client = CapturedClient()
        before = copy.deepcopy(suite)
        with tempfile.TemporaryDirectory() as folder:
            report = lab.run_suite(suite, Path(folder), client)
        row = report['rows'][0]
        self.assertEqual(row['status'], 'passed')
        self.assertEqual(row['raw_response'], client.reply)
        self.assertEqual(row['text'], client.reply['choices'][0]['message']['content'])
        self.assertEqual(row['resolved_output']['zh'][0]['evidence_ids'], [ids['E1'], ids['M1']])
        self.assertEqual(json.loads(row['input'])['facts'][0]['id'], ids['E1'])
        self.assertEqual(json.loads(row['evidence_transport']['model_input'])['facts'][0]['id'], 'E1')
        self.assertEqual(suite, before)

    def test_unknown_short_and_unsent_global_ids_are_rejected_without_repair(self):
        suite, ids = global_suite()
        for invalid in ['E999', ids['E1']]:
            part = {'text': 'Synthetic prose', 'evidence_ids': [invalid]}
            raw = response(json.dumps({'account_type': 'personal', 'basis': [part], 'zh': [part], 'en': [part]}))
            with tempfile.TemporaryDirectory() as folder:
                row = lab.run_suite(suite, Path(folder), CapturedClient(raw))['rows'][0]
            self.assertEqual(row['status'], 'failed')
            self.assertEqual(row['raw_response'], raw)
            self.assertNotIn('resolved_output', row)

    def test_uuid_selection_restores_actual_media_and_order_before_freezing(self):
        suite, ids = global_suite(pool=True)
        client = CapturedClient(response(json.dumps({'image_ids': ['M8', 'M6', 'M4', 'M2', 'M1'], 'reason': 'Synthetic selection reason'})))
        records = []
        lab.select_suite_media(suite, client, prompts.lab_config(), threading.Event(), records)
        selected = [ids[i] for i in ['M8', 'M6', 'M4', 'M2', 'M1']]
        self.assertEqual(records[0]['selected_ids'], selected)
        self.assertEqual([a['evidence_id'] for a in suite['cases'][0]['media']], selected)
        self.assertEqual(records[0]['raw_response'], client.reply)
        wire = json.dumps(client.requests[0])
        self.assertTrue(all(i not in wire for i in ids.values()))

    def test_malformed_response_does_not_get_repaired(self):
        suite, _ = global_suite()
        client = CapturedClient(response('{broken'))
        with tempfile.TemporaryDirectory() as folder:
            row = lab.run_suite(suite, Path(folder), client)['rows'][0]
        self.assertEqual(row['status'], 'failed')
        self.assertEqual(row['text'], '{broken')
        self.assertNotIn('resolved_output', row)

    def test_optimizer_trials_share_same_mapping_without_sending_it_to_proposer(self):
        suite, ids = global_suite()

        class OptimizingClient(CapturedClient):
            generated = 0

            def request(self, path, payload=None):
                self.requests.append(copy.deepcopy(payload))
                if payload['messages'][0]['content'] == prompts.lab_config()['proposer']:
                    return response(json.dumps({'system': '依据材料输出结构化JSON，保持字段格式一致。', 'reason': '明确格式要求。'}))
                self.generated += 1
                return response('{broken') if self.generated == 1 else copy.deepcopy(self.reply)

        client = OptimizingClient()
        with tempfile.TemporaryDirectory() as folder:
            report = opt.optimize_suite(suite, {'budget': 3, 'max_rounds': 1}, Path(folder), client, lab)
        self.assertEqual(report['optimization']['rounds'][0]['status'], 'accepted')
        self.assertEqual(len(report['rows']), 2)
        self.assertEqual(report['rows'][0]['evidence_transport'], report['rows'][1]['evidence_transport'])
        self.assertEqual(report['rows'][1]['status'], 'passed')
        self.assertTrue(all(identifier not in json.dumps(client.requests) for identifier in ids.values()))


if __name__ == '__main__':
    unittest.main()
