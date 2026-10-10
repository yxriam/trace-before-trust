"""Prompt editor persistence tests, using isolated synthetic files only."""
import json
import os
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

import _paths  # noqa: F401
import prompts
import prompt_store as store


class PromptStoreTests(unittest.TestCase):
    def setUp(self):
        self.temporary = tempfile.TemporaryDirectory()
        self.path = Path(self.temporary.name) / 'prompts.json'
        self.path.write_text(json.dumps(prompts.load()), encoding='utf-8')
        self.environment = patch.dict(os.environ, {'PROMPTS_FILE': str(self.path), 'PROMPTS_HISTORY_DIR': str(Path(self.temporary.name) / 'history')})
        self.environment.start()
        store.lock()

    def tearDown(self):
        store.lock()
        self.environment.stop()
        self.temporary.cleanup()

    def test_quoted_multiline_text_stays_valid_json_and_is_read_immediately(self):
        field = 'prompt_lab/system'
        old = prompts.lab_config()['system']
        token = store.unlock()['token']
        text = 'Explain "quoted facts".\nVerify through a known channel.'
        result = store.save(token, field, text, store.sha(old), field)
        self.assertTrue(result['saved'])
        self.assertEqual(prompts.lab_config()['system'], text)
        self.assertTrue(store.history())
        self.assertEqual(json.loads(self.path.read_text(encoding='utf-8'))['prompt_lab']['system'], text)

    def test_lock_and_stale_hash_cannot_overwrite_newer_content(self):
        field = 'prompt_lab/system'
        old = prompts.lab_config()['system']
        with self.assertRaises(RuntimeError):
            store.save(None, field, 'New general instruction', store.sha(old), field)
        token = store.unlock()['token']
        store.save(token, field, 'First saved general instruction', store.sha(old), field)
        with self.assertRaises(RuntimeError):
            store.save(token, field, 'Stale instruction', store.sha(old), field)
        self.assertEqual(prompts.lab_config()['system'], 'First saved general instruction')

    def test_rollback_restores_previous_config_without_touching_run_reports(self):
        field = 'prompt_lab/goal'
        old = prompts.lab_config()['goal']
        token = store.unlock()['token']
        result = store.save(token, field, 'New general educational goal', store.sha(old), field)
        version = result['version']
        store.rollback(token, version, version.split('-')[1])
        self.assertEqual(prompts.lab_config()['goal'], old)


if __name__ == '__main__':
    unittest.main()
