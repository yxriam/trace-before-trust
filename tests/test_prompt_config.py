"""Single-entry defaults and run freezing; all model calls use test doubles."""
import copy
import hashlib
import json
import contextlib
import io
import os
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

import _paths  # noqa: F401
import prompts
import prompt_lab as lab
import prompt_optimizer as opt
from test_prompt_optimizer import FakeClient, suite


class PromptConfigTests(unittest.TestCase):
    def test_next_read_observes_file_change_without_python_reload(self):
        with tempfile.TemporaryDirectory() as temporary:
            path = Path(temporary) / 'prompts.json'
            original = prompts.load()
            path.write_text(json.dumps(original), encoding='utf-8')
            with patch.dict(os.environ, {'PROMPTS_FILE': str(path)}):
                self.assertEqual(prompts.lab_config(), original['prompt_lab'])
                original['prompt_lab']['goal'] = 'Changed general anti-fraud goal'
                path.write_text(json.dumps(original), encoding='utf-8')
                self.assertEqual(prompts.lab_config()['goal'], 'Changed general anti-fraud goal')

    def test_stale_draft_templates_are_replaced_without_mutating_material(self):
        original = {'suite': {'prompts': [{'name': 'stale', 'system': 'OLD_TEMPLATE'}], 'cases': [{'id': 'a', 'input': 'UNCHANGED', 'media': []}]},
                    'optimization': {'goal': 'OLD_GOAL', 'locked_rules': 'OLD_LOCK'}}
        baseline = copy.deepcopy(original)
        value = prompts.review_defaults(original)
        self.assertEqual(original, baseline)
        self.assertEqual(value['suite']['cases'], original['suite']['cases'])
        self.assertEqual(value['suite']['prompts'][0]['system'], prompts.lab_config()['system'])
        self.assertEqual(value['optimization']['locked_rules'], prompts.lab_config()['locked_rules'])

    def test_old_constraints_cannot_override_default_source(self):
        with self.assertRaisesRegex(ValueError, '配置已变化'):
            opt.validate_options(suite(), {'locked_rules': 'STALE'})

    def test_run_uses_one_config_snapshot_even_if_file_changes_mid_run(self):
        with tempfile.TemporaryDirectory() as temporary:
            root = Path(temporary)
            path = root / 'prompts.json'
            data = prompts.load()
            frozen = copy.deepcopy(data['prompt_lab'])
            path.write_text(json.dumps(data), encoding='utf-8')
            with patch.dict(os.environ, {'PROMPTS_FILE': str(path)}):
                class EditingClient(FakeClient):
                    def generate(self, *args):
                        result = super().generate(*args)
                        if len(self.calls) == 1:
                            data['prompt_lab']['locked_rules'] = 'NEW_LOCK_NEXT_RUN'
                            data['prompt_lab']['proposer'] = 'NEW_PROPOSER_NEXT_RUN'
                            path.write_text(json.dumps(data), encoding='utf-8')
                        return result
                client = EditingClient()
                report = opt.optimize_suite(suite(single=True), {'max_rounds': 1, 'budget': 3}, root / 'runs', client, lab)
                self.assertEqual(report['status'], 'completed')
                self.assertEqual(client.calls[1][0], frozen['proposer'])
                self.assertTrue(client.calls[2][0].startswith(frozen['locked_rules']))
                self.assertEqual(report['optimization']['prompt_config_sha256'], hashlib.sha256(json.dumps(frozen, sort_keys=True, ensure_ascii=False).encode()).hexdigest())

    def test_cli_accepts_material_bundle_and_resolves_current_defaults(self):
        with tempfile.TemporaryDirectory() as temporary:
            path = Path(temporary) / 'material.json'
            value = suite(single=True)
            value.pop('prompts')
            path.write_text(json.dumps({'suite': value}), encoding='utf-8')
            with patch('sys.argv', ['prompt_lab.py', 'optimize', '--suite', str(path), '--rounds', '1', '--budget', '3', '--output', temporary]), patch.object(lab, 'ModelClient', return_value=FakeClient()), contextlib.redirect_stdout(io.StringIO()):
                self.assertEqual(lab.main(), 0)

    def test_missing_config_fields_fail_explicitly(self):
        with patch.object(prompts, 'get', return_value={'system': 'Incomplete'}):
            with self.assertRaises(ValueError):
                prompts.lab_config()


if __name__ == '__main__':
    unittest.main()
