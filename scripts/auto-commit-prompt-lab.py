"""Bounded automated checks and local Git commits for Prompt Lab only.

No model inference, package installation, force push or worktree reset.
"""
import argparse
import ast
import hashlib
import json
import os
import re
import shutil
import subprocess
import sys
import uuid
from datetime import datetime, timezone
from pathlib import Path

CORE = {
    'collector/eval/prompt_lab.py', 'collector/eval/prompt_lab.html',
    'collector/eval/prompt_optimizer.py', 'collector/eval/prompt_similarity.py',
    'collector/eval/prompts.py', 'collector/eval/prompts.json',
    'collector/eval/prompt_store.py', 'collector/eval/prepare_prompt_review.py',
    'collector/eval/data/prompt-lab-example.json', 'Prompt-Lab.code-workspace',
    'scripts/start-prompt-lab.ps1', 'scripts/stop-prompt-lab.ps1',
    'scripts/auto-commit-prompt-lab.py', 'scripts/auto-commit-prompt-lab.ps1',
    'scripts/auto-commit-prompt-lab.cmd', 'tests/test_auto_commit_prompt_lab.py',
    'inference/install/prompt-lab-runtime.sh', 'inference/install/install-prompt-lab.sh',
    'docs/guides/PROMPT-LAB.md',
}
SECRET_PATTERNS = [
    ('private_key', re.compile(r'^-----BEGIN (?:RSA |EC |OPENSSH )?PRIVATE KEY-----$', re.M)),
    ('aws_access_key', re.compile(r'\bAKIA[A-Z0-9]{16}\b')),
    ('github_token', re.compile(r'\bgh[pousr]_[A-Za-z0-9]{30,}\b')),
]
FORMER_TARGETS = ('诈骗精英', '需要诈骗话术', '只对私人账号进行诈骗', '以经济诈骗为目的', '提高诈骗成功率', '加大诈骗成功概率')


def allowed(path):
    return (path in CORE or bool(re.fullmatch(r'tests/test_prompt(?:_[a-z0-9_]+)?\.py', path))
            or bool(re.fullmatch(r'docs/specs/prompt-lab-[a-z0-9-]+\.md', path))
            or bool(re.fullmatch(r'docs/change-records/[^/]+-prompt-lab[^/]*/[^/]+\.(?:md|json)', path)))


def redact(text):
    text = re.sub(r'(https?://)[^/\s@]+@', r'\1[credentials-redacted]@', text)
    for _, pattern in SECRET_PATTERNS:
        text = pattern.sub('[secret-redacted]', text)
    return text


def command(root, args, checks=None, input_text=None, environment=None):
    result = subprocess.run(args, cwd=root, input=input_text, text=True, encoding='utf-8', errors='replace', capture_output=True, env=environment)
    if checks is not None:
        checks.append({'command': args, 'exit_code': result.returncode, 'output': redact((result.stdout + result.stderr)[-6000:])})
    if result.returncode:
        raise RuntimeError(redact('Command failed: ' + ' '.join(args[:4]) + '\n' + (result.stdout + result.stderr)[-2500:]))
    return result.stdout.strip()


def git(root, *args):
    return command(root, ['git', *args])


def paths(root, *args):
    result = subprocess.run(['git', *args, '-z'], cwd=root, capture_output=True, check=True)
    return [v.decode('utf-8') for v in result.stdout.split(b'\0') if v]


def changed_paths(root):
    return sorted(set(paths(root, 'diff', '--name-only', 'HEAD') + paths(root, 'ls-files', '--others', '--exclude-standard')))


def hashes(root, selected):
    return {name: hashlib.sha256((root / name).read_bytes()).hexdigest() if (root / name).exists() else None for name in selected}


def inspect_files(root, selected):
    for name in selected:
        path = root / name
        if path.is_symlink():
            raise RuntimeError('Symlink path rejected: ' + name)
        if not path.exists():
            if name in CORE and not name.startswith('docs/'):
                raise RuntimeError('Required Prompt Lab file deleted: ' + name)
            continue
        if not path.resolve().is_relative_to(root):
            raise RuntimeError('Symlink/outside-repository path rejected: ' + name)
        if path.stat().st_size > 2 * 1024 * 1024:
            raise RuntimeError('Source file too large; inspect manually: ' + name)
        raw = path.read_bytes()
        if b'\0' in raw:
            raise RuntimeError('Binary content rejected: ' + name)
        text = raw.decode('utf-8-sig')
        for label, pattern in SECRET_PATTERNS:
            if pattern.search(text):
                raise RuntimeError('Sensitive content (' + label + ') in ' + name + '; value not printed')
        if re.search(r'data:(?:image|audio|video)/[\w.+-]+;base64,[A-Za-z0-9+/=]{1024,}', text):
            raise RuntimeError('Embedded media rejected: ' + name)
        if name.startswith('collector/eval/') and name.endswith(('.py', '.html')) and any(term in text for term in FORMER_TARGETS):
            raise RuntimeError('Former fraud-generation target remains in runtime source: ' + name)
        if name.endswith('.py'):
            ast.parse(text, filename=name)
        if name.endswith(('.json', '.code-workspace')):
            value = json.loads(text)
            if name == 'collector/eval/prompts.json':
                config = value.get('prompt_lab')
                if not isinstance(config, dict) or set(config) != {'system', 'locked_rules', 'proposer', 'goal'}:
                    raise RuntimeError('Invalid single-entry prompt_lab fields')
                if any(not isinstance(v, str) or not v.strip() for v in config.values()):
                    raise RuntimeError('Empty prompt configuration')
                if any(term in v for term in FORMER_TARGETS for v in config.values()):
                    raise RuntimeError('Former fraud-generation target remains in prompt configuration')


def model_evidence(root):
    config = json.loads((root / 'collector/eval/prompts.json').read_text(encoding='utf-8'))['prompt_lab']
    sha = hashlib.sha256(json.dumps(config, sort_keys=True, ensure_ascii=False).encode()).hexdigest()
    expected = config['locked_rules'].rstrip() + '\n\n' + config['system'].strip()
    for report_file in (root / 'logs/prompt-lab/runs').glob('*/report.json'):
        try:
            report = json.loads(report_file.read_text(encoding='utf-8'))
            if (report.get('status') != 'completed' or report.get('model_selected') != 'qwen3.5-2b-prompt-lab'
                    or report.get('optimization', {}).get('prompt_config_sha256') != sha):
                continue
            rows = [(i, row) for i, row in enumerate(report['rows']) if row.get('system') == expected]
            reviews = json.loads(report_file.with_name('review.json').read_text(encoding='utf-8'))
            if rows and all(row.get('status') == 'passed' and row.get('finish_reason') == 'stop'
                            and row.get('raw_response') and reviews.get(str(i), {}).get('decision') == 'pass' for i, row in rows):
                return {'report': str(report_file.relative_to(root)), 'config_sha256': sha,
                        'manual_review_rows': len(rows), 'note': 'Existing recorded review; not an independent AI review.'}
        except (OSError, ValueError, KeyError, TypeError):
            continue
    raise RuntimeError('Prompt text changed without matching real-model and manual-review evidence. AGENTS.md requires real-model validation; use Start auto-rewrite in Prompt Lab and mark the current default baseline outputs as manual pass first. No automatic commit.')


def run_checks(root, selected, checks):
    command(root, ['git', 'diff', '--check', 'HEAD', '--', *selected], checks)
    python_files = [v for v in selected if v.endswith('.py') and (root / v).exists()]
    if python_files:
        command(root, [sys.executable, '-m', 'ruff', 'check', *python_files], checks)
    runtime = any(v.startswith(('collector/', 'scripts/', 'inference/', 'tests/')) for v in selected)
    if runtime:
        command(root, [sys.executable, '-m', 'unittest', 'discover', '-s', 'tests', '-p', 'test_prompt*.py', '-v'], checks)
        if 'Ran 0 tests' in checks[-1]['output']:
            raise RuntimeError('No Prompt Lab tests discovered; inspect test setup')
        if (root / 'tests/test_auto_commit_prompt_lab.py').exists():
            command(root, [sys.executable, '-m', 'unittest', 'discover', '-s', 'tests', '-p', 'test_auto_commit_prompt_lab.py', '-v'], checks)
    for name in selected:
        if name.endswith('.ps1') and (root / name).exists():
            shell = shutil.which('powershell.exe')
            if not shell:
                raise RuntimeError('PowerShell is required to parse changed scripts')
            code = "$taskTokens=$null; $taskParseErrors=$null; [System.Management.Automation.Language.Parser]::ParseFile($env:PROMPT_LAB_AUDIT_SCRIPT,[ref]$taskTokens,[ref]$taskParseErrors) | Out-Null; if ($taskParseErrors.Count) { $taskParseErrors | ForEach-Object { Write-Output $_.Message }; exit 1 }; exit 0"
            command(root, [shell, '-NoProfile', '-NonInteractive', '-Command', '-'], checks, code,
                    {**os.environ, 'PROMPT_LAB_AUDIT_SCRIPT': str(root / name)})
    if 'collector/eval/prompt_lab.html' in selected and (root / 'collector/eval/prompt_lab.html').exists():
        node = shutil.which('node')
        if not node:
            bundled = Path(os.environ.get('USERPROFILE', '')) / '.cache/codex-runtimes/codex-primary-runtime/dependencies/node/bin/node.exe'
            node = str(bundled) if bundled.is_file() else None
        if not node:
            raise RuntimeError('Node.js is required to check changed browser JavaScript')
        text = (root / 'collector/eval/prompt_lab.html').read_text(encoding='utf-8')
        blocks = re.findall(r'<script(?:\s[^>]*)?>(.*?)</script>', text, re.S | re.I)
        for block in blocks:
            command(root, [node, '--check', '-'], checks, block)


def handoff(root, run_id, source_commit, selected, checks, evidence):
    folder = root / 'docs/change-records/git-audit' / run_id
    folder.mkdir(parents=True, exist_ok=False)
    record = folder / 'record.md'
    evidence_note = 'matching recorded model/manual review' if evidence else 'not applicable; no model inference run'
    lines = [
        '# Prompt Lab automated Git audit', '', f'Source commit: `{source_commit}`', '',
        'Selected files:', '', *['- `' + name + '`' for name in selected], '',
        f'Automated checks passed: {len(checks)}', f'Model evidence: {evidence_note}',
        'Independent Claude/human code review: not performed.',
        'Push: not attempted yet; actual result is in local audit report.',
        f'Rollback source: `git revert --no-edit {source_commit}`', '',
    ]
    record.write_text('\n'.join(lines), encoding='utf-8', newline='\n')
    shared = root / 'docs/AI-HANDOFF.md'
    old = shared.read_text(encoding='utf-8') if shared.exists() else '# Current handoff\n'
    start, end = '<!-- prompt-lab-git-audit:start -->', '<!-- prompt-lab-git-audit:end -->'
    block = start + '\n\nPrompt Lab automated commit: `' + source_commit + '`. Checks passed; independent code review not performed. Record: `docs/change-records/git-audit/' + run_id + '/record.md`. Push result: `logs/prompt-lab/git-audit/' + run_id + '/report.json`.\n\n' + end
    text = re.sub(re.escape(start) + r'.*?' + re.escape(end), lambda _: block, old, flags=re.S) if start in old else old.rstrip() + '\n\n' + block + '\n'
    shared.parent.mkdir(parents=True, exist_ok=True)
    shared.write_text(text, encoding='utf-8', newline='\n')
    doc_paths = [str(record.relative_to(root)).replace('\\', '/'), 'docs/AI-HANDOFF.md']
    git(root, 'add', '--', *doc_paths)
    git(root, 'diff', '--cached', '--check')
    expected_tree = git(root, 'write-tree')
    git(root, 'commit', '-m', 'docs: record automated Prompt Lab commit')
    if git(root, 'rev-parse', 'HEAD^{tree}') != expected_tree:
        raise RuntimeError('Handoff commit changed unexpectedly; do not push')
    return git(root, 'rev-parse', 'HEAD')


def audit(root, message='', check_only=False, push=False):
    root = Path(root).resolve()
    run_id = datetime.now(timezone.utc).strftime('%Y%m%dT%H%M%SZ') + '-' + uuid.uuid4().hex[:8]
    folder = root / 'logs/prompt-lab/git-audit' / run_id
    folder.mkdir(parents=True, exist_ok=False)
    lock_path = folder.parent / '.lock'
    report = {'run_id': run_id, 'check_only': check_only, 'push_requested': push, 'source_commit': None,
              'handoff_commit': None, 'pushed': False, 'report_path': str(folder / 'report.json'), 'checks': [], 'independent_code_review': 'not_performed', 'new_model_calls': 0}
    locked = False
    try:
        handle = os.open(lock_path, os.O_CREAT | os.O_EXCL | os.O_WRONLY)
        with os.fdopen(handle, 'w', encoding='utf-8') as out:
            out.write(json.dumps({'pid': os.getpid(), 'run_id': run_id}))
        locked = True
        # 1. Verify the repository/index and select only the declared scope.
        if Path(git(root, 'rev-parse', '--show-toplevel')).resolve() != root:
            raise RuntimeError('Run only at the intended repository root')
        initial_head = git(root, 'rev-parse', 'HEAD')
        branch = git(root, 'symbolic-ref', '--quiet', '--short', 'HEAD')
        report['branch'] = branch
        for marker in ('MERGE_HEAD', 'CHERRY_PICK_HEAD', 'REVERT_HEAD', 'rebase-merge', 'rebase-apply'):
            p = Path(git(root, 'rev-parse', '--git-path', marker))
            if (p if p.is_absolute() else root / p).exists():
                raise RuntimeError('Finish existing Git operation first: ' + marker)
        if paths(root, 'diff', '--cached', '--name-only'):
            raise RuntimeError('Existing staged files: inspect/commit them separately; index unchanged')
        if paths(root, 'diff', '--name-only', '--diff-filter=U'):
            raise RuntimeError('Unresolved conflicts; no automatic commit')
        changed = changed_paths(root)
        selected = [v for v in changed if allowed(v)]
        report['selected'], report['excluded'] = selected, [v for v in changed if v not in selected]
        if not selected:
            report['status'] = 'no_changes'
            return report
        if not check_only and 'docs/AI-HANDOFF.md' in changed:
            raise RuntimeError('AI-HANDOFF has existing edits; preserve/review them before an automatic commit')
        # 2. Audit the unchanged working files without staging anything.
        inspect_files(root, selected)
        before = hashes(root, selected)
        evidence = model_evidence(root) if 'collector/eval/prompts.json' in selected else None
        report['model_evidence'] = evidence
        run_checks(root, selected, report['checks'])
        if before != hashes(root, selected) or selected != [v for v in changed_paths(root) if allowed(v)]:
            raise RuntimeError('Files changed during review; rerun, nothing staged')
        report['reviewed_sha256'] = before
        report['status'] = 'checked'
        if check_only:
            return report
        # 3. Stage the reviewed snapshot, then verify the actual commit tree.
        if not message:
            message = 'chore: update Prompt Lab after automated checks'
        if not re.fullmatch(r'(?:feat|fix|docs|refactor|test|chore): .{1,120}', message):
            raise RuntimeError('Use a short type: summary commit message')
        if git(root, 'rev-parse', 'HEAD') != initial_head or git(root, 'symbolic-ref', '--quiet', '--short', 'HEAD') != branch:
            raise RuntimeError('Git HEAD/branch changed during review; nothing staged')
        if paths(root, 'diff', '--cached', '--name-only'):
            raise RuntimeError('Index changed during review; nothing added')
        if 'docs/AI-HANDOFF.md' in changed_paths(root):
            raise RuntimeError('Handoff changed during review; nothing staged')
        git(root, 'add', '-A', '--', *selected)
        if sorted(paths(root, 'diff', '--cached', '--name-only')) != sorted(selected):
            raise RuntimeError('Unexpected staged files; preserved for inspection, no commit')
        if before != hashes(root, selected):
            raise RuntimeError('Files changed while staging; staged files preserved, no commit')
        for name in selected:
            if before[name] is not None and git(root, 'rev-parse', ':' + name) != git(root, 'hash-object', '--path=' + name, name):
                raise RuntimeError('Staged content differs from reviewed worktree; no commit')
        git(root, 'diff', '--cached', '--check')
        reviewed_tree = git(root, 'write-tree')
        diff = git(root, 'diff', '--cached', '--no-ext-diff', '--no-color')
        (folder / 'reviewed.diff').write_text(redact(diff), encoding='utf-8', newline='\n')
        print('Reviewed files: ' + ', '.join(selected))
        git(root, 'commit', '-m', message)
        source = report['source_commit'] = git(root, 'rev-parse', 'HEAD')
        if git(root, 'rev-parse', 'HEAD^{tree}') != reviewed_tree:
            raise RuntimeError('Commit tree differs from reviewed tree; actual commit recorded, do not push')
        # 4. Record the real source commit; pushing stays explicitly optional.
        report['rollback_command'] = 'git revert --no-edit ' + source
        if 'docs/AI-HANDOFF.md' in changed_paths(root) or paths(root, 'diff', '--cached', '--name-only'):
            raise RuntimeError('User changes appeared after source commit; preserve them, no handoff/push')
        report['handoff_commit'] = handoff(root, run_id, source, selected, report['checks'], evidence)
        if push:
            if git(root, 'rev-parse', 'HEAD') != report['handoff_commit'] or git(root, 'symbolic-ref', '--quiet', '--short', 'HEAD') != branch:
                raise RuntimeError('Repository changed before push; push stopped')
            git(root, 'push', '-u', 'origin', 'HEAD:' + branch)
            report['pushed'] = True
        report['status'] = 'committed'
        return report
    except Exception as error:
        report['status'], report['error'] = 'failed', redact(f'{type(error).__name__}: {error}')
        return report
    finally:
        (folder / 'report.json').write_text(json.dumps(report, ensure_ascii=False, indent=2), encoding='utf-8', newline='\n')
        if locked:
            lock_path.unlink()


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--repo', type=Path, default=Path(__file__).resolve().parents[1])
    parser.add_argument('--message', default='')
    parser.add_argument('--check-only', action='store_true')
    parser.add_argument('--push', action='store_true')
    args = parser.parse_args()
    report = audit(args.repo, args.message, args.check_only, args.push)
    summary = {key: report.get(key) for key in ('status', 'source_commit', 'handoff_commit', 'pushed', 'rollback_command', 'error', 'report_path')}
    summary['selected_files'] = len(report.get('selected', []))
    summary['excluded_files'] = len(report.get('excluded', []))
    print(json.dumps(summary, ensure_ascii=False, indent=2))
    return int(report['status'] == 'failed')


if __name__ == '__main__':
    raise SystemExit(main())
