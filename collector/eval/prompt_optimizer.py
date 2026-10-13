"""Bounded local prompt rewriting with frozen evaluation and no answer feedback."""
import copy
import difflib
import hashlib
import json
import os
import re
import threading
import time
import uuid
from pathlib import Path

import prompts



def fingerprint(suite):
    value = copy.deepcopy(suite)
    for case in value['cases']:
        for asset in case['media']:
            asset.pop('data_uri', None)
    return hashlib.sha256(json.dumps(value, sort_keys=True, ensure_ascii=False).encode()).hexdigest()


def validate_options(suite, options, config=None):
    config = config or prompts.lab_config()
    if not isinstance(options, dict):
        raise ValueError('自动改写选项须为对象')
    defaults = {'seed_name': suite['prompts'][0]['name'], 'goal': config['goal'],
                'locked_rules': config['locked_rules'], 'max_rounds': 3, 'budget': 30, 'patience': 2,
                'target_score': .9, 'min_delta': .01, 'validation_ids': []}
    unknown = set(options) - set(defaults)
    if unknown:
        raise ValueError('未知改写选项：' + ', '.join(sorted(unknown)))
    result = {**defaults, **options}
    if result['seed_name'] not in [item['name'] for item in suite['prompts']]:
        raise ValueError('起始提示词不存在')
    for key, low, high in [('max_rounds', 1, 5), ('budget', 1, 100), ('patience', 1, 5)]:
        if type(result[key]) is not int or not low <= result[key] <= high:
            raise ValueError(key + '超出范围')
    for key in ('target_score', 'min_delta'):
        if type(result[key]) not in (int, float) or not 0 <= result[key] <= 1:
            raise ValueError(key + '须为0至1')
    for key in ('goal', 'locked_rules'):
        if not isinstance(result[key], str) or not result[key].strip() or len(result[key]) > 4000:
            raise ValueError(key + '须为非空文本，最多4000字符')
    if any(result[key] != config[key] for key in ('goal', 'locked_rules')):
        raise ValueError('默认提示词配置已变化；请从prompts.json重新载入，不使用审核包中的旧约束')
    ids = [item['id'] for item in suite['cases']]
    if not isinstance(result['validation_ids'], list) or any(value not in ids for value in result['validation_ids']):
        raise ValueError('验证用例编号不存在')
    if len(set(result['validation_ids'])) != len(result['validation_ids']):
        raise ValueError('验证编号重复')
    if not result['validation_ids'] and len(ids) > 1:
        result['validation_ids'] = [ids[-1]]
    if len(result['validation_ids']) == len(ids):
        raise ValueError('至少需要一条训练用例')
    if any(not case['checks'] for case in suite['cases']):
        raise ValueError('自动改写需要每条用例设置检查或参考相似度')
    if result['budget'] < len(suite['cases']) * suite['settings']['repeat'] + sum(bool(c.get('select_images')) for c in suite['cases']):
        raise ValueError('预算不足以完成初始基线评测')
    seed = next(item for item in suite['prompts'] if item['name'] == result['seed_name'])
    failures = leak_reasons(compose(result['locked_rules'], seed['system']), suite)
    if failures:
        raise ValueError('初始提示词/锁定规则疑似含样例答案：' + '; '.join(failures))
    return result


def compose(locked, editable):
    return locked.rstrip() + '\n\n' + editable.strip()


def leak_reasons(candidate, suite):
    """Conservative lexical guard, not proof of semantic generalization."""
    failures, references, atoms = [], [], []
    for case in suite['cases']:
        sources = [case['input']]
        for check in case['checks']:
            if check['type'] == 'similarity':
                references.append(check['reference'])
                sources.append(check['reference'])
            if check['type'] == 'json_equals':
                value = check['value']
                if isinstance(value, str) and len(value) >= 2:
                    atoms.append(value)
                if type(value) in (int, float):
                    field = str(check['path']).split('.')[-1]
                    if field and re.search(re.escape(field) + r'[\s"\x27]*[:=][\s"\x27]*' + re.escape(str(value)) + r'\b', candidate):
                        failures.append('包含样例字段固定答案：' + field)
        for text in sources:
            atoms.extend(re.findall(r'[\w.+-]+@[\w.-]+\.[A-Za-z]{2,}|https?://\S+|\b[A-Z]{1,6}[-_]?[0-9][A-Z0-9_-]*\b|\b\d{3,}(?:[-/]\d+)*\b', text))
    if any(atom.casefold() in candidate.casefold() for atom in set(atoms)):
        failures.append('包含样例特有值，疑似答案硬编码')
    normalized = re.sub(r'\s+', '', candidate)
    for reference in references:
        reference = re.sub(r'\s+', '', reference)
        if len(reference) >= 8 and reference in normalized:
            failures.append('复制了完整参考答案')
        elif len(reference) >= 24 and any(reference[i:i + 24] in normalized for i in range(len(reference) - 23)):
            failures.append('复制了参考答案长片段')
    return list(dict.fromkeys(failures))


def metrics(rows):
    checks = [check for row in rows for check in row.get('checks', [])]
    similarities = [check['score'] for check in checks if check['type'] == 'similarity' and type(check.get('score')) in (int, float)]
    valid = all(row['status'] not in {'error', 'not_run', 'running', 'pending'} for row in rows)
    return {'complete': valid and bool(rows), 'passed_rows': sum(row['status'] == 'passed' for row in rows),
            'total_rows': len(rows), 'check_rate': sum(check['passed'] for check in checks) / len(checks) if checks else 0,
            'similarity': sum(similarities) / len(similarities) if similarities else None}


def regressions(before, after):
    problems = []
    index = {(row['case_id'], row['repeat']): row for row in after}
    for old in before:
        new = index.get((old['case_id'], old['repeat']))
        if not new or new['status'] in {'error', 'not_run'}:
            problems.append('缺少完整对应评测')
            continue
        current = new.get('checks', [])
        for position, check in enumerate(old.get('checks', [])):
            if check['passed'] and (position >= len(current) or not current[position]['passed']):
                problems.append('已通过的检查退化：' + check['type'])
    return list(dict.fromkeys(problems))


def hard_checks_pass(rows):
    return bool(rows) and all(row['status'] not in {'error', 'not_run', 'pending', 'running'} and
                             all(check['passed'] for check in row.get('checks', []) if check['type'] != 'similarity')
                             for row in rows)


def improvement(before, after, delta):
    if not after['complete']:
        return False
    if after['passed_rows'] != before['passed_rows']:
        return after['passed_rows'] > before['passed_rows']
    if before['similarity'] is not None and after['similarity'] is not None:
        return after['similarity'] >= before['similarity'] + max(delta, 1e-9)
    return after['check_rate'] > before['check_rate'] + max(delta, 1e-9)


def target_reached(score, target):
    return score['complete'] and score['passed_rows'] == score['total_rows'] and (score['similarity'] is None or score['similarity'] >= target)


def abstract_feedback(rows):
    """No inputs, reference answers, expected values or holdout feedback."""
    return [{'status': row['status'], 'finish_reason': row.get('finish_reason'),
             'code_fence': row.get('text', '').strip().startswith('```'),
             'failed_checks': [check['type'] for check in row.get('checks', []) if not check['passed']],
             'format_errors': [error for check in row.get('checks', []) if check['type'] == 'account_warning' for error in check.get('errors', [])],
             'similarity': [check.get('score') for check in row.get('checks', []) if check['type'] == 'similarity']}
            for row in rows]


class CountedClient:
    def __init__(self, client, budget, report):
        self.client, self.budget, self.report = client, budget, report
        self.model, self.endpoint = client.model, client.endpoint
        self.installation_manifest = getattr(client, 'installation_manifest', None)

    def metadata(self):
        return self.client.metadata()

    def generate(self, *args):
        if self.report['optimization']['calls_used'] >= self.budget:
            raise RuntimeError('调用预算已用完')
        self.report['optimization']['calls_used'] += 1
        return self.client.generate(*args)


def optimize_suite(suite, options, output_root, client, api, cancel=None, run_id=None, config=None):
    config = copy.deepcopy(config or prompts.lab_config())
    options = validate_options(suite, options, config)
    suite = copy.deepcopy(suite)
    frozen = fingerprint(suite)
    cancel = cancel or threading.Event()
    run_id = run_id or uuid.uuid4().hex
    if not re.fullmatch(r'[a-f0-9]{32}', run_id):
        raise ValueError('无效run id')
    folder = Path(output_root) / run_id
    folder.mkdir(parents=True, exist_ok=False)
    seed = next(item for item in suite['prompts'] if item['name'] == options['seed_name'])
    training = [item for item in suite['cases'] if item['id'] not in options['validation_ids']]
    validation = [item for item in suite['cases'] if item['id'] in options['validation_ids']]
    report = {'run_id': run_id, 'kind': 'optimization', 'status': 'running', 'created_at': api.stamp(),
              'runner': api.process_identity(os.getpid()), 'model_selected': client.model,
              'endpoint': client.endpoint, 'installation_manifest': getattr(client, 'installation_manifest', None), 'settings': suite['settings'], 'prompts': [], 'rows': [],
              'metric_note': '固定检查/相似度的优化信号；不等于事实正确或通用性已验证。',
              'media_selection': [],
              'optimization': {'options': options, 'prompt_config_sha256': hashlib.sha256(json.dumps(config,sort_keys=True,ensure_ascii=False).encode()).hexdigest(), 'requested_suite_sha256': frozen, 'frozen_suite_sha256': frozen, 'calls_used': 0,
                               'generalization': 'single_example_not_validated' if len(suite['cases']) == 1 else 'holdout_comparison_only',
                               'stage': 'baseline', 'rounds': [], 'best': None}}
    counted = CountedClient(client, options['budget'], report)
    def persist():
        if fingerprint(suite) != frozen:
            raise RuntimeError('用例/参考/参数发生修改，已停止优化')
        api.summarize(report)
        api.save_json(folder / 'report.json', report)
        api.save_text(folder / 'report.html', api.render_report(report))
    def evaluate(editable, name, cases, split):
        trial_suite = {'prompts': [{'name': name, 'system': compose(options['locked_rules'], editable)}],
                       'cases': cases, 'settings': suite['settings']}
        def update(trial):
            report['optimization']['active_trial'] = trial['run_id']
            persist()
        trial = api.run_suite(trial_suite, folder / 'trials', counted, cancel, progress=update)
        if name not in [item['name'] for item in report['prompts']]:
            report['prompts'].extend(trial['prompts'])
        for row in trial['rows']:
            row['split'] = split
        report['rows'].extend(trial['rows'])
        persist()
        return trial['rows']
    best_prompt, best_name = seed['system'], 'baseline'
    report['optimization']['best'] = {'name': best_name, 'editable_system': best_prompt, 'system': compose(options['locked_rules'], best_prompt), 'meets_checks': False}
    persist()
    try:
        api.select_suite_media(suite, counted, config, cancel, report['media_selection'])
        frozen = fingerprint(suite)
        report['optimization']['frozen_suite_sha256'] = frozen
        training = [item for item in suite['cases'] if item['id'] not in options['validation_ids']]
        validation = [item for item in suite['cases'] if item['id'] in options['validation_ids']]
        persist()
        best_train = evaluate(best_prompt, best_name, training, 'train')
        best_validation = evaluate(best_prompt, best_name, validation, 'validation') if validation and not cancel.is_set() else []
        if not metrics(best_train)['complete'] or (validation and not metrics(best_validation)['complete']):
            raise RuntimeError('基线未完整完成，不能开始改写')
        report['optimization']['best']['meets_checks'] = target_reached(metrics(best_train), 0) and (not validation or target_reached(metrics(best_validation), 0))
        stall, seen = 0, {hashlib.sha256(best_prompt.encode()).hexdigest()}
        for number in range(1, options['max_rounds'] + 1):
            if cancel.is_set():
                report['optimization']['stop_reason'] = '用户停止'
                break
            if target_reached(metrics(best_train), options['target_score']) and (not validation or target_reached(metrics(best_validation), options['target_score'])):
                report['optimization']['stop_reason'] = '已达到客观检查/相似度目标'
                break
            needed = 1 + len(suite['cases']) * suite['settings']['repeat']
            if options['budget'] - report['optimization']['calls_used'] < needed:
                report['optimization']['stop_reason'] = '剩余预算不足以完成一轮提出和验证'
                break
            row = {'round': number, 'parent': best_name, 'status': 'proposing'}
            report['optimization']['rounds'].append(row)
            report['optimization']['stage'] = f'round-{number}:propose'
            persist()
            proposal_input = json.dumps({'goal': options['goal'], 'locked_rules': options['locked_rules'],
                                         'editable_system': best_prompt, 'feedback': abstract_feedback(best_train)}, ensure_ascii=False)
            started = time.monotonic()
            row['proposal_settings'] = {**suite['settings'], 'thinking': False, 'max_tokens': -1, 'temperature': .7, 'top_p': .9,
                                        'seed': suite['settings']['seed'] + number}
            proposal = counted.generate(config['proposer'], {'input': proposal_input, 'media': []}, row['proposal_settings'])
            row['proposal_response'], row['proposal_input'] = proposal, proposal_input
            row['proposal_seconds'] = round(time.monotonic() - started, 3)
            try:
                choice = proposal['choices'][0]
                if choice.get('finish_reason') != 'stop':
                    raise ValueError('候选输出被截断或未正常结束')
                candidate = api.parse_output(choice['message'].get('content', ''))
                if not isinstance(candidate, dict) or set(candidate) != {'system', 'reason'}:
                    raise ValueError('候选必须只含system和reason')
                if not isinstance(candidate['system'], str) or not 1 <= len(candidate['system'].strip()) <= 8000:
                    raise ValueError('候选system为空或过长')
                if not isinstance(candidate['reason'], str) or len(candidate['reason']) > 2000:
                    raise ValueError('候选reason格式无效')
                row['candidate'] = candidate
                failures = leak_reasons(candidate['system'], suite)
                if failures:
                    raise ValueError('; '.join(failures))
                key = hashlib.sha256(candidate['system'].strip().encode()).hexdigest()
                if key in seen:
                    raise ValueError('重复候选，不重复测试')
                seen.add(key)
                row['diff'] = ''.join(difflib.unified_diff(best_prompt.splitlines(True), candidate['system'].splitlines(True), fromfile='incumbent', tofile='candidate'))
                if cancel.is_set():
                    row['status'], row['decision'] = 'not_tested', '提出后用户停止'
                    break
                name = f'candidate-{number}'
                report['optimization']['stage'] = f'round-{number}:train'
                trial_train = evaluate(candidate['system'], name, training, 'train')
                row['train_metrics'] = metrics(trial_train)
                problems = regressions(best_train, trial_train)
                if not hard_checks_pass(trial_train):
                    problems.append('硬检查未通过，相似度再高也不能保留')
                if problems or not improvement(metrics(best_train), metrics(trial_train), options['min_delta']):
                    row['status'], row['decision'] = 'rejected', '; '.join(problems) or '训练评分没有严格改进'
                else:
                    report['optimization']['stage'] = f'round-{number}:validation'
                    trial_validation = evaluate(candidate['system'], name, validation, 'validation') if validation and not cancel.is_set() else []
                    row['validation_metrics'] = metrics(trial_validation) if validation else None
                    problems = regressions(best_validation, trial_validation) if validation else []
                    if validation and (not hard_checks_pass(trial_validation) or not metrics(trial_validation)['complete'] or metrics(trial_validation)['check_rate'] < metrics(best_validation)['check_rate'] or
                                       (metrics(best_validation)['similarity'] is not None and (metrics(trial_validation)['similarity'] is None or metrics(trial_validation)['similarity'] < metrics(best_validation)['similarity']))):
                        problems.append('验证集评分退化或未完成')
                    if problems or cancel.is_set():
                        row['status'], row['decision'] = 'rejected', '; '.join(problems) or '用户停止，未保留未完成候选'
                    else:
                        best_prompt, best_name, best_train, best_validation = candidate['system'], name, trial_train, trial_validation
                        row['status'], row['decision'] = 'accepted', '训练提升且已过检查不退化；验证无退化' if validation else '仅单例评分提升，通用性未验证'
                        report['optimization']['best'] = {'name': name, 'editable_system': best_prompt, 'system': compose(options['locked_rules'], best_prompt),
                                                         'meets_checks': target_reached(metrics(best_train), 0) and (not validation or target_reached(metrics(best_validation), 0))}
            except (ValueError, KeyError, IndexError, TypeError) as error:
                row['status'], row['decision'] = 'rejected', str(error)
            stall = 0 if row['status'] == 'accepted' else stall + 1
            persist()
            if stall >= options['patience']:
                report['optimization']['stop_reason'] = '连续候选未改进'
                break
        report['status'] = 'cancelled' if cancel.is_set() else 'completed'
        report['optimization'].setdefault('stop_reason', '达到最大改写轮数')
    except Exception as error:
        report['status'] = 'cancelled' if cancel.is_set() else 'error'
        report['error'] = f'{type(error).__name__}: {error}'
    report['optimization']['stage'] = 'finished'
    report['finished_at'] = api.stamp()
    api.save_text(folder / 'best-prompt.txt', report['optimization']['best']['system'])
    persist()
    return report
