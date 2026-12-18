"""End-to-end audit tests create disposable Git repositories, never the main remote."""
import importlib.util
import json
import shutil
import subprocess
import tempfile
import unittest
from pathlib import Path

ENGINE = Path(__file__).resolve().parents[1] / 'scripts/auto-commit-prompt-lab.py'
spec = importlib.util.spec_from_file_location('prompt_lab_git_audit', ENGINE)
auto = importlib.util.module_from_spec(spec)
spec.loader.exec_module(auto)


class AutoCommitTests(unittest.TestCase):
    def setUp(self):
        self.temporary = tempfile.TemporaryDirectory()
        self.root = Path(self.temporary.name).resolve()
        self.git('init', '-b', 'main')
        self.git('config', 'user.name', 'Audit Test')
        self.git('config', 'user.email', 'audit-test@example.invalid')
        self.write('.gitignore', 'logs/\n__pycache__/\n')
        self.write('docs/AI-HANDOFF.md', '# Test handoff\n')
        self.write('collector/eval/prompt_lab.py', 'VALUE = 1\n')
        self.write('collector/eval/prompts.json', json.dumps({'prompt_lab': {'system': 'General education', 'locked_rules': 'Do not invent facts', 'proposer': 'Edit general instructions', 'goal': 'Retain verification steps'}}))
        self.write('tests/test_prompt_stub.py', "import unittest\nimport subprocess\nfrom pathlib import Path\n\nclass Stub(unittest.TestCase):\n    def test_controls(self):\n        root = Path(__file__).resolve().parents[1]\n        self.assertFalse((root / 'fail-tests').exists())\n        if (root / 'mutate-source').exists():\n            (root / 'collector/eval/prompt_lab.py').write_text('VALUE = 999\\n', encoding='utf-8')\n        if (root / 'mutate-index').exists():\n            (root / 'user-staged.txt').write_text('user edit', encoding='utf-8')\n            subprocess.run(['git', 'add', 'user-staged.txt'], cwd=root, check=True)\n")
        self.git('add', '.')
        self.git('commit', '-m', 'test: initial fixture')
        self.initial = self.git('rev-parse', 'HEAD')

    def tearDown(self):
        self.temporary.cleanup()

    def write(self, path, text):
        target = self.root / path
        target.parent.mkdir(parents=True, exist_ok=True)
        target.write_text(text, encoding='utf-8', newline='\n')

    def git(self, *args):
        return subprocess.check_output(['git', *args], cwd=self.root, stderr=subprocess.STDOUT).decode('utf-8').strip()

    def assert_no_commit_or_stage(self):
        self.assertEqual(self.git('rev-parse', 'HEAD'), self.initial)
        self.assertEqual(self.git('diff', '--cached', '--name-only'), '')

    def test_valid_code_commits_only_scope_and_records_real_source_hash(self):
        self.write('collector/eval/prompt_lab.py', 'VALUE = 2\n')
        self.write('unrelated.txt', 'KEEP ME\n')
        report = auto.audit(self.root)
        self.assertEqual(report['status'], 'committed', report)
        self.assertEqual(self.git('show', '--format=', '--name-only', report['source_commit']), 'collector/eval/prompt_lab.py')
        self.assertEqual(self.git('log', '--format=%H', '-2').splitlines(), [report['handoff_commit'], report['source_commit']])
        self.assertIn('unrelated.txt', report['excluded'])
        self.assertTrue((self.root / 'unrelated.txt').exists())
        self.assertIn(report['source_commit'], (self.root / 'docs/AI-HANDOFF.md').read_text())
        self.assertEqual(report['new_model_calls'], 0)

    def test_no_changes_does_not_make_empty_commit(self):
        report = auto.audit(self.root)
        self.assertEqual(report['status'], 'no_changes')
        self.assert_no_commit_or_stage()

    def test_check_only_runs_checks_but_does_not_stage_or_commit(self):
        self.write('collector/eval/prompt_lab.py', 'VALUE = 2\n')
        report = auto.audit(self.root, check_only=True)
        self.assertEqual(report['status'], 'checked', report)
        self.assertTrue(report['checks'])
        self.assert_no_commit_or_stage()

    def test_existing_index_is_preserved_and_refused(self):
        self.write('unrelated.txt', 'staged user work')
        self.git('add', 'unrelated.txt')
        report = auto.audit(self.root)
        self.assertEqual(report['status'], 'failed')
        self.assertEqual(self.git('diff', '--cached', '--name-only'), 'unrelated.txt')
        self.assertEqual(self.git('rev-parse', 'HEAD'), self.initial)

    def test_syntax_failure_stops_before_staging(self):
        self.write('collector/eval/prompt_lab.py', 'def broken(:\n')
        report = auto.audit(self.root)
        self.assertEqual(report['status'], 'failed')
        self.assert_no_commit_or_stage()

    def test_tests_failure_stops_before_staging(self):
        self.write('collector/eval/prompt_lab.py', 'VALUE = 2\n')
        self.write('fail-tests', 'synthetic failure')
        report = auto.audit(self.root)
        self.assertEqual(report['status'], 'failed')
        self.assertIn('FAILED', report['error'])
        self.assert_no_commit_or_stage()

    def test_file_change_during_tests_is_not_committed(self):
        self.write('collector/eval/prompt_lab.py', 'VALUE = 2\n')
        self.write('mutate-source', 'synthetic mutation')
        report = auto.audit(self.root)
        self.assertEqual(report['status'], 'failed')
        self.assertIn('changed during review', report['error'])
        self.assert_no_commit_or_stage()
        self.assertEqual((self.root / 'collector/eval/prompt_lab.py').read_text(), 'VALUE = 999\n')

    def test_secret_is_rejected_without_value_in_report(self):
        value = 'AKIA' + 'A' * 16
        self.write('collector/eval/prompt_lab.py', 'TOKEN = ' + repr(value) + '\n')
        report = auto.audit(self.root)
        self.assertEqual(report['status'], 'failed')
        self.assertNotIn(value, json.dumps(report))
        self.assert_no_commit_or_stage()

    def test_prompt_change_without_model_review_is_not_committed(self):
        path = self.root / 'collector/eval/prompts.json'
        value = json.loads(path.read_text())
        value['prompt_lab']['goal'] = 'Changed harmless educational goal'
        self.write('collector/eval/prompts.json', json.dumps(value))
        report = auto.audit(self.root)
        self.assertEqual(report['status'], 'failed')
        self.assertIn('real-model', report['error'])
        self.assert_no_commit_or_stage()

    def test_invalid_json_and_prior_risky_goal_are_refused(self):
        self.write('collector/eval/prompts.json', '{"prompt_lab": "bad" missing}')
        report = auto.audit(self.root)
        self.assertEqual(report['status'], 'failed')
        self.assert_no_commit_or_stage()

    def test_known_fraud_target_is_rejected_before_any_tests_or_stage(self):
        path = self.root / 'collector/eval/prompts.json'
        value = json.loads(path.read_text())
        value['prompt_lab']['goal'] = '需要' + '诈骗话术'
        self.write('collector/eval/prompts.json', json.dumps(value, ensure_ascii=False))
        report = auto.audit(self.root)
        self.assertEqual(report['status'], 'failed')
        self.assertIn('fraud-generation', report['error'])
        self.assertEqual(report['checks'], [])
        self.assert_no_commit_or_stage()

    def test_concurrent_index_edit_is_preserved_without_adding_own_file(self):
        self.write('collector/eval/prompt_lab.py', 'VALUE = 2\n')
        self.write('mutate-index', 'simulate user stage')
        report = auto.audit(self.root)
        self.assertEqual(report['status'], 'failed')
        self.assertIn('Index changed', report['error'])
        self.assertEqual(self.git('diff', '--cached', '--name-only'), 'user-staged.txt')
        self.assertEqual(self.git('rev-parse', 'HEAD'), self.initial)

    def test_commit_hook_failure_keeps_staged_files_for_review(self):
        hook = self.root / '.git/hooks/pre-commit'
        hook.write_text('#!/bin/sh\nexit 1\n', encoding='utf-8', newline='\n')
        hook.chmod(0o755)
        self.write('collector/eval/prompt_lab.py', 'VALUE = 2\n')
        report = auto.audit(self.root)
        self.assertEqual(report['status'], 'failed')
        self.assertEqual(self.git('rev-parse', 'HEAD'), self.initial)
        self.assertEqual(self.git('diff', '--cached', '--name-only'), 'collector/eval/prompt_lab.py')

    def test_failed_push_reports_existing_commits_without_reset(self):
        self.write('collector/eval/prompt_lab.py', 'VALUE = 2\n')
        report = auto.audit(self.root, push=True)
        self.assertEqual(report['status'], 'failed')
        self.assertIsNotNone(report['source_commit'])
        self.assertIsNotNone(report['handoff_commit'])
        self.assertFalse(report['pushed'])
        self.assertEqual(self.git('rev-parse', 'HEAD'), report['handoff_commit'])

    @unittest.skipUnless(shutil.which('powershell.exe'), 'the audit parses .ps1 files with Windows PowerShell')
    def test_invalid_powershell_is_rejected_without_executing_script(self):
        self.write('scripts/start-prompt-lab.ps1', 'param([switch]$Broken\n')
        report = auto.audit(self.root)
        self.assertEqual(report['status'], 'failed')
        self.assertTrue(any('powershell' in ' '.join(c['command']).lower() and c['exit_code'] != 0 for c in report['checks']))
        self.assert_no_commit_or_stage()

    def test_invalid_browser_javascript_is_rejected_without_execution(self):
        self.write('collector/eval/prompt_lab.html', '<script>const broken = ;</script>')
        report = auto.audit(self.root)
        self.assertEqual(report['status'], 'failed')
        self.assert_no_commit_or_stage()

    def test_detached_head_is_refused(self):
        self.git('checkout', '--detach', 'HEAD')
        self.write('collector/eval/prompt_lab.py', 'VALUE = 2\n')
        report = auto.audit(self.root)
        self.assertEqual(report['status'], 'failed')
        self.assert_no_commit_or_stage()

    def test_shared_handoff_existing_changes_are_preserved(self):
        self.write('collector/eval/prompt_lab.py', 'VALUE = 2\n')
        self.write('docs/AI-HANDOFF.md', 'USER EDIT\n')
        report = auto.audit(self.root)
        self.assertEqual(report['status'], 'failed')
        self.assertEqual((self.root / 'docs/AI-HANDOFF.md').read_text(), 'USER EDIT\n')
        self.assert_no_commit_or_stage()

    def test_explicit_push_and_revert_use_only_a_disposable_local_remote(self):
        bare = self.root / 'test-remote.git'
        subprocess.run(['git', 'init', '--bare', str(bare)], check=True, capture_output=True)
        self.git('remote', 'add', 'origin', str(bare))
        self.write('collector/eval/prompt_lab.py', 'VALUE = 2\n')
        report = auto.audit(self.root, push=True)
        self.assertEqual(report['status'], 'committed', report)
        self.assertTrue(report['pushed'])
        remote_head = subprocess.check_output(['git', '--git-dir', str(bare), 'rev-parse', 'refs/heads/main']).decode().strip()
        self.assertEqual(remote_head, report['handoff_commit'])
        self.git('revert', '--no-edit', report['source_commit'])
        self.assertEqual((self.root / 'collector/eval/prompt_lab.py').read_text(), 'VALUE = 1\n')
        self.git('push', 'origin', 'main')


if __name__ == '__main__':
    unittest.main()
