"""Local, data-driven prompt evaluation: CLI and loopback web interface.

Objective assertions are deliberately separate from human semantic review.
No production prompts are modified and no model response is prewritten.
"""
import argparse
import base64
import copy
import hashlib
import html
import json
import mimetypes
import os
import re
import sys
import threading
import time
import uuid

import prompts
from datetime import datetime, timezone
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from urllib.error import HTTPError
from urllib.parse import urlsplit
from urllib.request import HTTPRedirectHandler, ProxyHandler, Request, build_opener

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT / 'collector'))
import evidence_ids  # noqa: E402
import prompt_evidence  # noqa: E402
DEFAULT_OUTPUT = ROOT / 'logs' / 'prompt-lab' / 'runs'
DEFAULT_ENDPOINT = 'http://127.0.0.1:8015'
DEFAULT_MODEL = 'qwen3.5-2b-prompt-lab'
MAX_BODY = 64 * 1024 * 1024
CHECKS = {'json', 'contains', 'not_contains', 'regex', 'json_equals', 'allowed_ids', 'quotes', 'no_duplicate_paragraphs', 'similarity', 'account_warning'}
DEFAULTS = {'temperature': 0, 'top_p': 1, 'max_tokens': -1, 'thinking': False, 'repeat': 1, 'seed': 42, 'structured_output': True}
REPORT_IO = threading.RLock()


def material_fingerprint(cases):
    material = [{'id': c['id'], 'input': c['input'], 'media': [
        {'type': a['type'], 'evidence_id': a.get('evidence_id'),
         'sha256': a.get('sha256') or digest(base64.b64decode(a['data_uri'].split(',', 1)[1]))} for a in c['media']]} for c in cases]
    return digest(json.dumps(material, ensure_ascii=False, sort_keys=True).encode('utf-8'))


def account_schema(allowed_ids):
    paragraph = {'type': 'object', 'properties': {'text': {'type': 'string', 'minLength': 1},
                 'evidence_ids': {'type': 'array', 'items': {'type': 'string', 'enum': allowed_ids}, 'minItems': 1, 'maxItems': len(allowed_ids)}},
                 'required': ['text', 'evidence_ids'], 'additionalProperties': False}
    variants = []
    for personal in (True, False):
        properties = {'account_type': {'enum': ['personal'] if personal else ['business', 'unknown']},
                      'basis': {'type': 'array', 'items': paragraph, 'minItems': 1, 'maxItems': 2}}
        for key in ('zh', 'en'):
            properties[key] = {'type': 'array', 'items': paragraph, 'minItems': 1 if personal else 0, 'maxItems': 2 if personal else 0}
        variants.append({'type': 'object', 'properties': properties, 'required': list(properties), 'additionalProperties': False})
    return {'anyOf': variants}


def account_format_errors(value, allowed_ids):
    errors = []
    if not isinstance(value, dict):
        return ['输出须为对象']
    if set(value) != {'account_type', 'basis', 'zh', 'en'}:
        errors.append('顶层只能包含account_type、basis、zh、en四个字段')
    if not isinstance(value.get('account_type'), str) or value['account_type'] not in {'personal', 'business', 'unknown'}:
        errors.append('缺少有效账号用途分类')
    for key in ('basis', 'zh', 'en'):
        parts = value.get(key)
        if not isinstance(parts, list):
            errors.append(key + '须为对象数组，不能是字符串')
            continue
        minimum, maximum = (1, 2) if key == 'basis' or value.get('account_type') == 'personal' else (0, 0)
        if not minimum <= len(parts) <= maximum:
            errors.append(key + f'段落数量须为{minimum}至{maximum}')
        for position, part in enumerate(parts):
            field = key + '[' + str(position) + ']'
            if not isinstance(part, dict):
                errors.append(field + '须为对象，不能是字符串')
                continue
            if set(part) != {'text', 'evidence_ids'}:
                errors.append(field + '只能包含text和evidence_ids')
            if not isinstance(part.get('text'), str) or not part['text'].strip():
                errors.append(field + '.text须为非空正文')
            ids = part.get('evidence_ids')
            if not isinstance(ids, list) or not ids or len(ids) > len(allowed_ids) or any(not isinstance(i, str) or i not in allowed_ids for i in ids):
                errors.append(field + '.evidence_ids须为非空数组且仅包含本批证据编号')
    return errors


def stamp():
    return datetime.now(timezone.utc).isoformat()


def digest(value):
    return hashlib.sha256(value).hexdigest()


def read_report_text(path):
    with REPORT_IO:
        for attempt in range(10):
            try:
                return path.read_text(encoding='utf-8')
            except PermissionError:
                if attempt == 9:
                    raise
                time.sleep(.02)


def load_json(path):
    return json.loads(read_report_text(path))


def save_text(path, value):
    # Coordinate local readers and atomic writers on Windows. Retry filesystem
    # operations only; a model request is never repeated automatically.
    with REPORT_IO:
        temporary = path.with_suffix('.part')
        temporary.write_text(value, encoding='utf-8', newline='\n')
        for attempt in range(10):
            try:
                temporary.replace(path)
                break
            except PermissionError:
                if attempt == 9:
                    raise
                time.sleep(.02)


def save_json(path, value):
    save_text(path, json.dumps(value, ensure_ascii=False, indent=2))


def local_endpoint(value):
    parsed = urlsplit(value)
    if (parsed.scheme != 'http' or parsed.hostname not in {'127.0.0.1', 'localhost', '::1'}
            or parsed.username or parsed.password or parsed.query or parsed.fragment
            or parsed.path not in {'', '/'}):
        raise ValueError('模型地址必须是本机回环HTTP地址，例如 http://127.0.0.1:8015')
    _ = parsed.port
    return value.rstrip('/')


class NoRedirect(HTTPRedirectHandler):
    def redirect_request(self, request, file, code, message, headers, new_url):
        raise HTTPError(request.full_url, code, '本地模型请求不允许重定向', headers, file)


class ModelClient:
    def __init__(self, endpoint=DEFAULT_ENDPOINT, model=DEFAULT_MODEL, timeout=600):
        self.endpoint = local_endpoint(endpoint)
        self.model = model
        self.timeout = timeout
        self.opener = build_opener(ProxyHandler({}), NoRedirect())
        manifest = ROOT / 'logs/prompt-lab/model-install.json'
        self.installation_manifest = load_json(manifest) if manifest.is_file() else None

    def request(self, path, payload=None):
        raw = json.dumps(payload, ensure_ascii=False).encode('utf-8') if payload is not None else None
        request = Request(self.endpoint + path, data=raw, headers={'Content-Type': 'application/json'})
        try:
            with self.opener.open(request, timeout=self.timeout) as response:
                return json.load(response)
        except HTTPError as error:
            detail = error.read(3000).decode('utf-8', errors='replace')
            raise RuntimeError(f'模型HTTP错误 {error.code}: {detail}') from error

    def metadata(self):
        models = self.request('/v1/models')
        if self.model not in [item.get('id') for item in models.get('data', [])]:
            raise RuntimeError('服务未加载指定模型：' + self.model)
        return models

    def generate(self, system, case, settings):
        case, mapping = prompt_evidence.prepare(case)
        content = [{'type': 'text', 'text': case['input']}]
        for asset in case.get('media', []):
            if asset.get('evidence_id'):
                content.append({'type': 'text', 'text': '以下媒体编号：' + asset['evidence_id']})
            if asset['type'] == 'image':
                content.append({'type': 'image_url', 'image_url': {'url': asset['data_uri']}})
            else:
                content.append({'type': 'input_video', 'input_video': {'data': asset['data_uri'].split(',', 1)[1]}})
        payload = {'model': self.model, 'messages': [{'role': 'system', 'content': system},
                   {'role': 'user', 'content': content}], 'stream': False,
                   'temperature': settings['temperature'], 'top_p': settings['top_p'],
                   'max_tokens': settings['max_tokens'], 'seed': settings['seed'],
                   'chat_template_kwargs': {'enable_thinking': settings['thinking']}}
        contract = next((check for check in case.get('checks', []) if check['type'] == 'account_warning'), None)
        if contract and settings.get('structured_output', True):
            payload['response_format'] = {'type': 'json_schema', 'json_schema': {'name': 'account_warning', 'strict': True,
                                          'schema': account_schema(contract['values'])}}
        response = self.request('/v1/chat/completions', payload)
        if mapping:
            return {**response, '_local_evidence': {'id_map': mapping, 'model_input': case['input'],
                    'model_media_ids': [a.get('evidence_id') for a in case.get('media', [])],
                    'model_checks': case.get('checks', [])}}
        return response


def validate_suite(suite, base=None, allow_paths=False):
    if not isinstance(suite, dict):
        raise ValueError('测试集必须是JSON对象')
    prompts, cases = suite.get('prompts'), suite.get('cases')
    if not isinstance(prompts, list) or not 1 <= len(prompts) <= 10:
        raise ValueError('需要1至10条提示词')
    if not isinstance(cases, list) or not 1 <= len(cases) <= 50:
        raise ValueError('需要1至50条用例')
    names, ids = [], []
    clean_prompts, clean_cases = [], []
    for prompt in prompts:
        if not isinstance(prompt, dict) or not isinstance(prompt.get('name'), str) or not prompt['name'].strip():
            raise ValueError('提示词需要非空name')
        if not isinstance(prompt.get('system'), str) or not 1 <= len(prompt['system']) <= 20000:
            raise ValueError('system须为1至20000字符')
        names.append(prompt['name'])
        clean_prompts.append({'name': prompt['name'], 'system': prompt['system']})
    for case in cases:
        if not isinstance(case, dict) or not isinstance(case.get('id'), str) or not case['id'].strip():
            raise ValueError('用例需要非空id')
        if not isinstance(case.get('input'), str) or not 1 <= len(case['input']) <= 1000000:
            raise ValueError('用例input须为非空文字，最多1000000字符')
        ids.append(case['id'])
        checks = case.get('checks', [])
        if not isinstance(checks, list) or len(checks) > 30:
            raise ValueError('checks须为最多30条的数组')
        for check in checks:
            if not isinstance(check, dict) or check.get('type') not in CHECKS:
                raise ValueError('未知检查类型：' + str(check))
            kind = check['type']
            if kind in {'contains', 'not_contains'}:
                values = check.get('values')
                if not isinstance(values, list) or not values or any(not isinstance(item, str) or not item for item in values):
                    raise ValueError(kind + '需要非空values字符串数组')
            if kind in {'quotes', 'allowed_ids', 'account_warning'}:
                key = 'sources' if kind == 'quotes' else 'values'
                if not isinstance(check.get(key), list) or any(not isinstance(item, str) for item in check[key]):
                    raise ValueError(kind + '需要' + key + '字符串数组')
            if kind == 'json_equals' and ('path' not in check or 'value' not in check):
                raise ValueError('json_equals需要path和value')
            if kind == 'similarity':
                if not isinstance(check.get('reference'), str) or not 1 <= len(check['reference']) <= 6000:
                    raise ValueError('similarity需要非空reference，最多6000字符')
                if type(check.get('threshold', .8)) not in (int, float) or not 0 <= check.get('threshold', .8) <= 1:
                    raise ValueError('相似度threshold须为0至1')
                if check.get('method', 'lexical') not in {'lexical', 'semantic'}:
                    raise ValueError('相似度method只支持lexical/semantic')
                if check.get('method') == 'semantic':
                    from prompt_similarity import semantic_ready
                    if not semantic_ready():
                        raise ValueError('语义评分模型未就绪，请先选择安装或使用明确标注的字面比较')
            if kind == 'regex':
                if not isinstance(check.get('pattern'), str) or len(check['pattern']) > 500:
                    raise ValueError('regex需要最多500字符的pattern')
                re.compile(check['pattern'])
        assets = []
        for asset in case.get('media', []):
            if not isinstance(asset, dict) or asset.get('type') not in {'image', 'video'}:
                raise ValueError('media只支持image或video')
            uri = asset.get('data_uri')
            if uri is None:
                if not allow_paths or not isinstance(asset.get('path'), str):
                    raise ValueError('网页媒体需要data_uri；CLI媒体需要path')
                path = Path(asset['path'])
                if not path.is_absolute():
                    path = (base or Path.cwd()) / path
                if not path.is_file() or path.stat().st_size > 24 * 1024 * 1024:
                    raise ValueError('媒体不存在或超过24MiB：' + str(path))
                raw = path.read_bytes()
                mime = mimetypes.guess_type(path.name)[0] or (asset['type'] + '/unknown')
                uri = f'data:{mime};base64,' + base64.b64encode(raw).decode('ascii')
            if not isinstance(uri, str) or not re.match(r'^data:' + asset['type'] + r'/[\w.+-]+;base64,', uri):
                raise ValueError('媒体必须为本地base64 data URI，不接受远程URL')
            try:
                raw = base64.b64decode(uri.split(',', 1)[1], validate=True)
            except (ValueError, TypeError) as error:
                raise ValueError('媒体base64无效') from error
            if not raw or len(raw) > 24 * 1024 * 1024:
                raise ValueError('媒体为空或超过24MiB')
            cleaned = {'type': asset['type'], 'data_uri': uri,
                       'sha256': digest(raw), 'bytes': len(raw), 'name': asset.get('name', asset.get('path', 'uploaded'))}
            if 'evidence_id' in asset:
                if not isinstance(asset['evidence_id'], str) or not re.fullmatch(evidence_ids.MEDIA_PATTERN, asset['evidence_id']):
                    raise ValueError('媒体证据编号无效')
                cleaned['evidence_id'] = asset['evidence_id']
            assets.append(cleaned)
        selection = case.get('select_images', 0)
        if type(selection) is not int or selection not in {0, 5, 6}:
            raise ValueError('select_images只支持5或6；0表示无需选择')
        if len(assets) > (64 if selection else 8):
            raise ValueError('媒体候选池最多64项；实际每批最多8项')
        if selection:
            material = parse_output(case['input'])
            media_ids = [a.get('evidence_id') for a in assets]
            manifest_ids = [m.get('evidence_id') for m in material.get('media_manifest', [])]
            if any(a['type'] != 'image' for a in assets) or not assets or None in media_ids or len(set(media_ids)) != len(media_ids) or media_ids != manifest_ids:
                raise ValueError('选图候选必须为编号唯一且与清单顺序对应的图片')
        clean_cases.append({'id': case['id'], 'input': case['input'], 'checks': checks,
                            'notes': str(case.get('notes', '')), 'media': assets,
                            'select_images': selection, 'optional_video': bool(case.get('optional_video', False))})
    if len(set(names)) != len(names) or len(set(ids)) != len(ids):
        raise ValueError('提示词name与用例id必须各自唯一')
    settings = {**DEFAULTS, **suite.get('settings', {})}
    if set(settings) - set(DEFAULTS):
        raise ValueError('未知采样参数')
    for key, low, high in [('repeat', 1, 5), ('seed', 0, 2147483642)]:
        if type(settings[key]) is not int or not low <= settings[key] <= high:
            raise ValueError(key + '超出范围')
    if type(settings['max_tokens']) is not int or settings['max_tokens'] != -1 and not 1 <= settings['max_tokens'] <= 32768:
        raise ValueError('max_tokens须为-1（最长）或1至32768')
    if type(settings['thinking']) is not bool:
        raise ValueError('thinking必须是布尔值')
    if type(settings['structured_output']) is not bool:
        raise ValueError('structured_output必须是布尔值')
    if type(settings['temperature']) not in (int, float) or not 0 <= settings['temperature'] <= 2:
        raise ValueError('temperature须为0至2')
    if type(settings['top_p']) not in (int, float) or not 0 < settings['top_p'] <= 1:
        raise ValueError('top_p须为0至1')
    if len(prompts) * len(cases) * settings['repeat'] > 100:
        raise ValueError('每轮最多100次模型请求')
    return {'prompts': clean_prompts, 'cases': clean_cases, 'settings': settings}


def check_default_prompt(suite, config):
    for prompt in suite['prompts']:
        if prompt['name'] == 'anti-fraud-general' and prompt['system'] != config['system']:
            raise ValueError('默认提示词已变化，请刷新prompts.json配置后再运行')


def select_suite_media(suite, client, config, cancel, records):
    """Select once from post metadata, then freeze actual media for comparison."""
    updates = []
    for original in suite['cases']:
        case = copy.deepcopy(original)
        limit = case.get('select_images', 0)
        if not limit:
            continue
        if cancel.is_set():
            raise RuntimeError('用户停止，未开始选图')
        material = parse_output(case['input'])
        amount = min(limit, len(case['media']))
        minimum = min(5, amount)
        selection_input = json.dumps({'facts': material['facts'], 'candidates': material['media_manifest'],
                                      'count_min': minimum, 'count_max': amount}, ensure_ascii=False)
        record = {'case_id': case['id'], 'input': selection_input, 'system': config['selector'],
                  'status': 'running', 'selected_ids': []}
        records.append(record)
        started = time.monotonic()
        try:
            response = client.generate(config['selector'], {'input': selection_input, 'media': []},
                                       {**suite['settings'], 'max_tokens': -1, 'thinking': False})
            response, transport = prompt_evidence.unpack(response)
            record['raw_response'] = response
            if transport:
                record['evidence_transport'] = transport
            choice = response['choices'][0]
            if choice.get('finish_reason') != 'stop':
                raise ValueError('选图输出未正常结束')
            selected = parse_output(choice['message']['content'])
            if transport:
                selected = prompt_evidence.restore(selected, transport['id_map'])
                record['resolved_output'] = selected
            ids = selected.get('image_ids')
            allowed = {a['evidence_id']: a for a in case['media']}
            if not isinstance(ids, list) or not minimum <= len(ids) <= amount or any(not isinstance(i, str) or i not in allowed for i in ids) or len(set(ids)) != len(ids):
                raise ValueError('选图编号数量、唯一性或范围不符；不自动补选')
            if not isinstance(selected.get('reason'), str) or not selected['reason'].strip():
                raise ValueError('选图缺少修改理由')
            if cancel.is_set():
                raise RuntimeError('用户停止，选图后未分析')
            manifests = {m['evidence_id']: m for m in material['media_manifest']}
            fact_ids = [v['id'] for v in material['facts']] + [v['id'] for v in material.get('time_observations', [])]
            transcript_ids = [v['evidence_id'] for v in material.get('audio_transcripts', [])]
            material['allowed_evidence_ids'] = list(dict.fromkeys(fact_ids + transcript_ids + ids))
            material['media_manifest'] = [manifests[i] for i in ids]
            case['media'] = [allowed[i] for i in ids]
            case['input'] = json.dumps(material, ensure_ascii=False, indent=2)
            case['select_images'] = 0
            for check in case['checks']:
                if check['type'] == 'account_warning':
                    check['values'] = material['allowed_evidence_ids']
            record.update(status='completed', selected_ids=ids, reason=selected['reason'])
            updates.append((original, case))
        except Exception as error:
            record.update(status='error', error=str(error))
            raise
        finally:
            record['elapsed_seconds'] = round(time.monotonic() - started, 3)
    for original, selected in updates:
        original.clear()
        original.update(selected)
    return suite


def texts(value):
    if isinstance(value, str):
        return [value]
    if isinstance(value, list):
        return [text for item in value for text in texts(item)]
    if isinstance(value, dict):
        return [text for item in value.values() for text in texts(item)]
    return []


def at_path(value, path):
    for key in str(path).split('.'):
        if key:
            value = value[int(key)] if isinstance(value, list) else value[key]
    return value


def parse_output(text):
    def invalid_constant(value):
        raise ValueError('JSON不允许非有限数字：' + value)
    return json.loads(text, parse_constant=invalid_constant)


def evaluate_check(check, text):
    kind = check['type']
    try:
        if kind == 'similarity':
            from prompt_similarity import compare
            sample = text
            if check.get('path') is not None:
                selected = at_path(parse_output(text), check['path'])
                sample = '\n'.join(part['text'] for part in selected) if isinstance(selected, list) and all(isinstance(part, dict) and isinstance(part.get('text'), str) for part in selected) else '\n'.join(texts(selected))
            result = compare(check['reference'], sample, check.get('method', 'lexical'))
            threshold = check.get('threshold', .8)
            return {'type': kind, 'passed': result['score'] >= threshold,
                    'detail': f'{result["metric"]}: {result["score"]:.4f} / 阈值 {threshold:.4f}', **result}
        if kind == 'account_warning':
            value = parse_output(text)
            errors = account_format_errors(value, check['values'])
            return {'type': kind, 'passed': not errors, 'detail': '; '.join(errors) if errors else '全部格式字段通过', 'errors': errors}
        elif kind == 'json':
            parse_output(text)
        elif kind in {'contains', 'not_contains'}:
            found = [value for value in check['values'] if value.casefold() in text.casefold()]
            if kind == 'contains' and len(found) != len(check['values']):
                raise ValueError('缺少：' + repr([value for value in check['values'] if value not in found]))
            if kind == 'not_contains' and found:
                raise ValueError('出现不应有内容：' + repr(found))
        elif kind == 'regex':
            if not re.search(check['pattern'], text):
                raise ValueError('正则未匹配')
        elif kind == 'json_equals':
            actual = at_path(parse_output(text), check['path'])
            if json.dumps(actual, sort_keys=True, ensure_ascii=False) != json.dumps(check['value'], sort_keys=True, ensure_ascii=False):
                raise ValueError(f'实际 {actual!r}，预期 {check["value"]!r}')
        elif kind == 'allowed_ids':
            actual = at_path(parse_output(text), check.get('path', 'evidence_ids'))
            if not isinstance(actual, list) or not actual or any(item not in check['values'] for item in actual):
                raise ValueError('证据编号为空、格式无效或越界')
        elif kind == 'quotes':
            try:
                samples = texts(parse_output(text))
            except json.JSONDecodeError:
                samples = [text]
            for sample in samples:
                for quote in re.findall(r"“([^”]*)”|\"([^\"\n]*)\"|‘([^’]*)’|(?<!\w)'([^\n]+?)'(?!\w)", sample):
                    original = next((part for part in quote if part), '')
                    if not any(original in source for source in check['sources']):
                        raise ValueError('原文引用无法逐字核对：' + original)
        elif kind == 'no_duplicate_paragraphs':
            try:
                samples = texts(parse_output(text))
            except json.JSONDecodeError:
                samples = re.split(r'\n\s*\n', text)
            normalized = [re.sub(r'\s+|\[E\d+[^\]]*\]', '', sample).casefold() for sample in samples]
            normalized = [sample for sample in normalized if len(sample) >= 20]
            if len(normalized) != len(set(normalized)):
                raise ValueError('存在重复段落')
        else:
            raise ValueError('未知检查类型')
        return {'type': kind, 'passed': True, 'detail': '通过'}
    except (ValueError, KeyError, IndexError, TypeError) as error:
        return {'type': kind, 'passed': False, 'detail': str(error)}


def summarize(report):
    summary = []
    for prompt in report['prompts']:
        rows = [row for row in report['rows'] if row['prompt_name'] == prompt['name']]
        scored = [row for row in rows if row['status'] in {'passed', 'failed', 'error'}]
        summary.append({'prompt_name': prompt['name'], 'planned': len(rows),
                        'completed': sum(row['status'] not in {'pending', 'not_run', 'running'} for row in rows),
                        'passed': sum(row['status'] == 'passed' for row in rows),
                        'failed': sum(row['status'] in {'failed', 'error'} for row in rows),
                        'unscored': sum(row['status'] == 'unscored' for row in rows),
                        'objective_pass_rate': sum(row['status'] == 'passed' for row in scored) / len(scored) if scored else None})
    report['summary'] = summary


def readable_output(text):
    """Display model prose only; the unmodified payload remains in raw details."""
    try:
        value = parse_output(text)
    except (ValueError, TypeError):
        return [('正文', text)] if text and not text.lstrip().startswith(('{', '[', '```')) else [('输出说明', '输出格式未通过，展开全部JSON查看原始回答。')]
    if isinstance(value, dict):
        result = []
        for key, label in [('basis', '分类依据'), ('zh', '中文结果'), ('en', 'English'), ('reason', '修改原因')]:
            item = value.get(key)
            if isinstance(item, str):
                result.append((label, item))
            elif isinstance(item, list):
                result.extend((label, part['text'] if isinstance(part, dict) and isinstance(part.get('text'), str) else part)
                              for part in item if isinstance(part, str) or isinstance(part, dict) and isinstance(part.get('text'), str))
        return result or [('输出说明', '模型未返回可展示正文，展开全部JSON查看原始回答。')]
    return [('正文', value)] if isinstance(value, str) else [('输出说明', '模型未返回可展示正文，展开全部JSON查看原始回答。')]


def render_report(report):
    def escape(value):
        return html.escape(str(value))
    cards = []
    if report.get('optimization'):
        value = report['optimization']
        rounds = ''.join('<p>第' + str(r['round']) + '轮：' + escape(r.get('decision', '正在改写')) + '</p><p>'
                         + escape(r.get('candidate', {}).get('reason', '')) + '</p>' for r in value['rounds'])
        cards.append('<section><h2>自动改写</h2>' + rounds + '<p>' + escape(value.get('stop_reason', '')) + '</p></section>')
    for selection in report.get('media_selection', []):
        cards.append('<section><h2>图片选择原因</h2><p>' + escape(selection.get('reason', selection.get('error', '正在选择')))
                     + '</p><p>选中：' + escape(', '.join(selection['selected_ids'])) + '</p></section>')
    for row in report['rows']:
        cards.append('<section><h2>' + escape(row['prompt_name']) + ' · ' + escape(row['case_id']) + '</h2>'
                     + '<p>' + escape(row['status']) + ' · ' + escape(row.get('elapsed_seconds', '')) + '秒 · 语义待人工复核</p>'
                     + ''.join('<h3>' + escape(label) + '</h3><p>' + escape(text) + '</p>' for label, text in readable_output(row.get('text', row.get('error', '尚未运行'))))
                     + '<details><summary>查看全部JSON：输入、输出与检查</summary><pre>' + escape(json.dumps(row, ensure_ascii=False, indent=2)) + '</pre></details></section>')
    summary = ''.join('<p>' + escape(s['prompt_name']) + '：完成 ' + str(s['completed']) + '/' + str(s['planned']) + '，检查通过 ' + str(s['passed']) + ' 项。</p>' for s in report['summary'])
    raw = '<details><summary>查看全部JSON报告</summary><pre>' + escape(json.dumps(report, ensure_ascii=False, indent=2)) + '</pre></details>'
    return '<!doctype html><html lang="zh"><meta charset="utf-8"><title>Prompt Lab报告</title><style>body{max-width:1100px;margin:30px auto;font:16px system-ui;background:#f4f6fa}section{background:white;padding:20px;margin:16px 0;border-radius:12px}p,pre{white-space:pre-wrap;overflow-wrap:anywhere}h1{font-size:26px}</style><h1>Prompt Lab · ' + escape(report['status']) + '</h1><p>客观检查通过率不等于语义质量。</p>' + summary + ''.join(cards) + raw + '</html>'


def process_identity(pid):
    """Read process lifetime identity without signalling or stopping any process."""
    if type(pid) is not int or not 0 < pid < 2**32:
        return None
    if os.name != 'nt':
        try:
            fields = Path(f'/proc/{pid}/stat').read_text().rsplit(')', 1)[1].split()
            return {'pid': pid, 'start': fields[19]} if fields[0] != 'Z' else None
        except (OSError, IndexError):
            return None
    import ctypes
    from ctypes import wintypes
    kernel = ctypes.WinDLL('kernel32', use_last_error=True)
    kernel.OpenProcess.argtypes = (wintypes.DWORD, wintypes.BOOL, wintypes.DWORD)
    kernel.OpenProcess.restype = wintypes.HANDLE
    kernel.GetExitCodeProcess.argtypes = (wintypes.HANDLE, ctypes.POINTER(wintypes.DWORD))
    kernel.GetProcessTimes.argtypes = (wintypes.HANDLE,) + (ctypes.POINTER(wintypes.FILETIME),) * 4
    kernel.CloseHandle.argtypes = (wintypes.HANDLE,)
    handle = kernel.OpenProcess(0x1000, False, pid)
    if not handle:
        return None
    try:
        code = wintypes.DWORD()
        times = [wintypes.FILETIME() for _ in range(4)]
        if not kernel.GetExitCodeProcess(handle, ctypes.byref(code)) or code.value != 259:
            return None
        if not kernel.GetProcessTimes(handle, *(ctypes.byref(value) for value in times)):
            return None
        return {'pid': pid, 'start': str((times[0].dwHighDateTime << 32) + times[0].dwLowDateTime)}
    finally:
        kernel.CloseHandle(handle)


def run_suite(suite, output_root=DEFAULT_OUTPUT, client=None, cancel=None, progress=None, run_id=None):
    suite = copy.deepcopy(suite)
    client = client or ModelClient()
    cancel = cancel or threading.Event()
    run_id = run_id or uuid.uuid4().hex
    if not re.fullmatch(r'[a-f0-9]{32}', run_id):
        raise ValueError('无效run id')
    folder = Path(output_root) / run_id
    folder.mkdir(parents=True, exist_ok=False)
    rows, work = [], []
    for prompt in suite['prompts']:
        for case in suite['cases']:
            for repeat in range(suite['settings']['repeat']):
                row = {'prompt_name': prompt['name'], 'case_id': case['id'], 'repeat': repeat,
                       'system': prompt['system'], 'input': case['input'], 'status': 'pending',
                       'media': [{key: value for key, value in asset.items() if key != 'data_uri'} for asset in case['media']],
                       'semantic_review': 'pending', 'assertions': case['checks'], 'notes': case['notes'],
                       'generation_contract': 'json_schema' if suite['settings']['structured_output'] and any(c['type'] == 'account_warning' for c in case['checks']) else 'prompt_only'}
                rows.append(row)
                work.append((row, prompt, case, repeat))
    report = {'run_id': run_id, 'created_at': stamp(), 'status': 'running', 'runner': process_identity(os.getpid()),
              'model_selected': client.model, 'endpoint': client.endpoint, 'settings': suite['settings'],
              'installation_manifest': getattr(client, 'installation_manifest', None),
              'prompts': suite['prompts'], 'rows': rows, 'media_selection': [],
              'metric_note': '客观检查通过率；语义未由模型自评，需人工复核。'}
    def persist():
        summarize(report)
        save_json(folder / 'report.json', report)
        save_text(folder / 'report.html', render_report(report))
        if progress:
            progress(report)
    persist()
    try:
        report['server_metadata'] = client.metadata()
        select_suite_media(suite, client, prompts.lab_config(), cancel, report['media_selection'])
        for row, _, case, _ in work:
            row['input'] = case['input']
            row['assertions'] = case['checks']
            row['media'] = [{key: value for key, value in asset.items() if key != 'data_uri'} for asset in case['media']]
            row['material_sha256'] = material_fingerprint([case])
        persist()
        for row, prompt, case, repeat in work:
            if cancel.is_set():
                break
            row['status'] = 'running'
            persist()
            started = time.monotonic()
            try:
                settings = {**suite['settings'], 'seed': suite['settings']['seed'] + repeat}
                response = client.generate(prompt['system'], case, settings)
                response, transport = prompt_evidence.unpack(response)
                row['raw_response'] = response
                if transport:
                    row['evidence_transport'] = transport
                choice = response['choices'][0]
                row['text'] = choice['message'].get('content') or ''
                row['reasoning'] = choice['message'].get('reasoning_content') or ''
                row['finish_reason'] = choice.get('finish_reason')
                row['usage'] = response.get('usage', {})
                checks = transport['model_checks'] if transport else case['checks']
                row['checks'] = [evaluate_check(check, row['text']) for check in checks]
                if transport:
                    try:
                        row['resolved_output'] = prompt_evidence.restore(parse_output(row['text']), transport['id_map'])
                    except (ValueError, TypeError) as error:
                        row['checks'].append({'type': 'evidence_mapping', 'passed': False, 'detail': str(error)})
                if not isinstance(row['text'], str) or not row['text'].strip():
                    raise ValueError('模型没有有效正文')
                if row['finish_reason'] != 'stop':
                    row['checks'].append({'type': 'complete_output', 'passed': False,
                                          'detail': '输出未正常结束：' + str(row['finish_reason'])})
                row['status'] = ('failed' if any(not check['passed'] for check in row['checks']) else
                                 'passed' if row['checks'] else 'unscored')
            except Exception as error:
                row['status'] = 'error'
                row['error'] = f'{type(error).__name__}: {error}'
            row['elapsed_seconds'] = round(time.monotonic() - started, 3)
            persist()
        report['status'] = 'cancelled' if cancel.is_set() else 'completed'
    except Exception as error:
        report['status'] = 'error'
        report['error'] = f'{type(error).__name__}: {error}'
    for row in rows:
        if row['status'] in {'pending', 'running'}:
            row['status'] = 'not_run'
    report['finished_at'] = stamp()
    persist()
    return report


class LabState:
    def __init__(self, endpoint, model, output):
        self.client = ModelClient(endpoint, model)
        self.output = Path(output)
        self.lock = threading.Lock()
        self.active = None
        self.events = {}

    def fixed_input(self):
        manifest = self.output.parent / 'fixed-input.json'
        if not manifest.is_file():
            return None
        info = load_json(manifest)
        draft_id = info.get('draft_id', '')
        if not re.fullmatch(r'[a-f0-9]{32}', draft_id):
            raise ValueError('固定材料配置的draft_id无效')
        draft = prompts.review_defaults(load_json(manifest.parent / 'drafts' / draft_id / 'draft.json'))
        suite = validate_suite(draft['suite'])
        if material_fingerprint(suite['cases']) != info.get('material_sha256'):
            raise ValueError('固定图文材料指纹变化，停止运行')
        if any(c['select_images'] or not c['media'] or any(a['type'] != 'image' for a in c['media']) for c in suite['cases']):
            raise ValueError('固定图文须包含已确定图片，不能重新选图或仅文字')
        draft['fixed_input'] = info
        return draft

    def check_fixed_input(self, suite):
        draft = self.fixed_input()
        if draft is None:
            return
        expected = validate_suite(draft['suite'])
        if material_fingerprint(suite['cases']) != draft['fixed_input']['material_sha256']:
            raise ValueError('本阶段固定图文材料，不能改成其他图片、文字或模拟用例；请重新载入固定输入')
        if [c['checks'] for c in suite['cases']] != [c['checks'] for c in expected['cases']] or any(c['select_images'] for c in suite['cases']):
            raise ValueError('本阶段固定格式验收，不更换检查或重新选图')
        if any(suite['settings'][k] != expected['settings'][k] for k in ('temperature', 'top_p', 'thinking', 'max_tokens', 'structured_output')):
            raise ValueError('格式稳定阶段运行参数已固定，请重新载入固定输入')

    def start(self, suite, optimization=None, prompt_config=None):
        with self.lock:
            if self.active is not None:
                raise RuntimeError('已有测试正在运行，请等待或停止后续请求')
            run_id = uuid.uuid4().hex
            self.active = run_id
            event = self.events[run_id] = threading.Event()
        def worker():
            try:
                if optimization is None:
                    run_suite(suite, self.output, self.client, event, run_id=run_id)
                else:
                    from prompt_optimizer import optimize_suite
                    optimize_suite(suite, optimization, self.output, self.client, sys.modules[__name__], event, run_id=run_id, config=prompt_config)
            finally:
                with self.lock:
                    self.active = None
        threading.Thread(target=worker, daemon=True).start()
        return run_id


class LabHandler(BaseHTTPRequestHandler):
    server_version = 'PromptLab/1.0'

    def log_message(self, format, *args):
        return

    def send(self, value, status=200, content_type='application/json; charset=utf-8'):
        raw = json.dumps(value, ensure_ascii=False).encode('utf-8') if content_type.startswith('application/json') else value.encode('utf-8')
        self.send_response(status)
        self.send_header('Content-Type', content_type)
        self.send_header('Content-Length', str(len(raw)))
        self.send_header('X-Content-Type-Options', 'nosniff')
        self.send_header('Cache-Control', 'no-store')
        self.end_headers()
        self.wfile.write(raw)

    def owned_path(self, run_id):
        if not re.fullmatch(r'[a-f0-9]{32}', run_id):
            raise ValueError('无效run id')
        return self.server.lab.output / run_id

    def same_origin(self):
        host = urlsplit('http://' + self.headers.get('Host', ''))
        if host.hostname not in {'127.0.0.1', 'localhost', '::1'} or host.port != self.server.server_port:
            raise ValueError('仅允许本机访问')
        origin = self.headers.get('Origin')
        if origin:
            parsed = urlsplit(origin)
            if parsed.scheme != 'http' or parsed.hostname not in {'127.0.0.1', 'localhost', '::1'} or parsed.port != self.server.server_port:
                raise ValueError('不接受其他网站发来的写请求')

    def do_GET(self):
        try:
            self.same_origin()
            path = urlsplit(self.path).path
            if path == '/':
                self.send(Path(__file__).with_name('prompt_lab.html').read_text(encoding='utf-8'), content_type='text/html; charset=utf-8')
            elif path == '/api/health':
                try:
                    metadata = self.server.lab.client.metadata()
                    self.send({'ready': True, 'model': self.server.lab.client.model, 'endpoint': self.server.lab.client.endpoint,
                               'active': self.server.lab.active, 'metadata': metadata})
                except Exception as error:
                    self.send({'ready': False, 'model': self.server.lab.client.model, 'reason': str(error), 'active': self.server.lab.active})
            elif re.fullmatch(r'/api/drafts/[a-f0-9]{32}', path):
                draft_id = path.rsplit('/', 1)[1]
                self.send(prompts.review_defaults(load_json(self.server.lab.output.parent / 'drafts' / draft_id / 'draft.json')))
            elif path in {'/api/prompts', '/api/prompts/history'}:
                import prompt_store
                self.send(prompt_store.api_get(path))
            elif path == '/api/prompt-lab-config':
                config = prompts.lab_config()
                self.send({'prompts': config, 'sha256': digest(json.dumps(config, sort_keys=True, ensure_ascii=False).encode())})
            elif path == '/api/example':
                fixed = self.server.lab.fixed_input()
                if fixed:
                    self.send(fixed['suite'])
                    return
                example = load_json(Path(__file__).with_name('data').joinpath('prompt-lab-example.json'))
                self.send({'prompts': [{'name': 'anti-fraud-general', 'system': prompts.lab_config()['system']}],
                           'cases': example['cases'], 'settings': example.get('settings', DEFAULTS)})
            elif path == '/api/fixed-input':
                fixed = self.server.lab.fixed_input()
                self.send({'available': fixed is not None, 'draft': fixed})
            elif path == '/api/runs':
                self.send([load_json(file)['run_id'] for file in sorted(self.server.lab.output.glob('*/report.json'), key=lambda file: file.stat().st_mtime, reverse=True)[:50]])
            elif path.startswith('/api/runs/'):
                bits = path.strip('/').split('/')
                folder = self.owned_path(bits[2])
                if len(bits) == 4 and bits[3] == 'html':
                    self.send(read_report_text(folder / 'report.html'), content_type='text/html; charset=utf-8')
                elif len(bits) == 4 and bits[3] == 'raw':
                    self.send(load_json(folder / 'report.json'))
                else:
                    report = load_json(folder / 'report.json')
                    owner = report.get('runner')
                    owner_alive = bool(owner) and process_identity(owner.get('pid')) == owner
                    if report['status'] == 'running' and self.server.lab.active != bits[2] and not owner_alive:
                        # Recover display state only; do not overwrite original evidence
                        # or repeat any interrupted model request after a restart.
                        report['original_status'] = 'running'
                        report['status'] = 'interrupted'
                        for row in report['rows']:
                            if row['status'] in {'pending', 'running'}:
                                row['status'] = 'not_run'
                        summarize(report)
                    reviews = load_json(folder / 'review.json') if (folder / 'review.json').exists() else {}
                    self.send({'report': report, 'reviews': reviews})
            else:
                self.send({'error': '接口不存在'}, 404)
        except FileNotFoundError:
            self.send({'error': '报告尚未保存或不存在'}, 404)
        except (ValueError, KeyError) as error:
            self.send({'error': str(error)}, 400)

    def do_POST(self):
        try:
            self.same_origin()
            length = int(self.headers.get('Content-Length', 0))
            if not 0 < length <= MAX_BODY or self.headers.get('Content-Type', '').split(';')[0] != 'application/json':
                raise ValueError('请求须为JSON，最多64MiB')
            body = parse_output(self.rfile.read(length))
            path = urlsplit(self.path).path
            if path == '/api/optimize':
                from prompt_optimizer import validate_options
                suite = validate_suite(body['suite'])
                self.server.lab.check_fixed_input(suite)
                config = prompts.lab_config()
                check_default_prompt(suite, config)
                options = validate_options(suite, body.get('optimization', {}), config)
                run_id = self.server.lab.start(suite, options, config)
                self.send({'run_id': run_id}, 202)
            elif path.startswith('/api/prompts/'):
                import prompt_store
                result = prompt_store.api_post(path, body)
                self.send(result if result is not None else {'error': '接口不存在'}, 200 if result is not None else 404)
            elif path == '/api/runs':
                suite = validate_suite(body)
                self.server.lab.check_fixed_input(suite)
                check_default_prompt(suite, prompts.lab_config())
                run_id = self.server.lab.start(suite)
                self.send({'run_id': run_id}, 202)
            elif path.startswith('/api/runs/'):
                bits = path.strip('/').split('/')
                folder = self.owned_path(bits[2])
                if bits[-1] == 'cancel':
                    event = self.server.lab.events.get(bits[2])
                    if event:
                        event.set()
                    self.send({'message': '已请求停止后续测试；已提交的请求结束后生效'})
                elif bits[-1] == 'review':
                    report = load_json(folder / 'report.json')
                    index = body.get('row_index')
                    if type(index) is not int or not 0 <= index < len(report['rows']) or body.get('decision') not in {'pass', 'fail', 'pending'}:
                        raise ValueError('无效复核项目或结论')
                    if len(str(body.get('note', ''))) > 4000:
                        raise ValueError('复核说明最多4000字符')
                    with self.server.lab.lock:
                        reviews = load_json(folder / 'review.json') if (folder / 'review.json').exists() else {}
                        reviews[str(index)] = {'decision': body['decision'], 'note': str(body.get('note', '')), 'updated_at': stamp()}
                        save_json(folder / 'review.json', reviews)
                    self.send({'saved': True})
                else:
                    self.send({'error': '接口不存在'}, 404)
            else:
                self.send({'error': '接口不存在'}, 404)
        except RuntimeError as error:
            self.send({'error': str(error)}, 409)
        except (ValueError, KeyError, FileNotFoundError, TypeError) as error:
            self.send({'error': str(error)}, 400)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    sub = parser.add_subparsers(dest='command', required=True)
    for name in ('run', 'optimize', 'serve'):
        command = sub.add_parser(name)
        command.add_argument('--endpoint', default=DEFAULT_ENDPOINT)
        command.add_argument('--model', default=DEFAULT_MODEL)
        command.add_argument('--output', type=Path, default=DEFAULT_OUTPUT)
        if name in {'run', 'optimize'}:
            command.add_argument('--suite', type=Path, required=True)
            command.add_argument('--experimental-input', action='store_true', help='显式使用非固定实验材料')
            if name == 'optimize':
                command.add_argument('--rounds', type=int, default=3)
                command.add_argument('--budget', type=int, default=30)
        else:
            command.add_argument('--port', type=int, default=8016)
    args = parser.parse_args()
    local_endpoint(args.endpoint)
    if args.command in {'run', 'optimize'}:
        try:
            payload = parse_output(args.suite.read_text(encoding='utf-8'))
            if isinstance(payload, dict) and 'suite' in payload:
                payload = prompts.review_defaults(payload)
                raw_suite = payload['suite']
            else:
                raw_suite = payload
            suite = validate_suite(raw_suite, args.suite.parent, allow_paths=True)
            if not args.experimental_input:
                LabState(args.endpoint, args.model, args.output).check_fixed_input(suite)
        except (OSError, ValueError, TypeError) as error:
            parser.error(str(error))
        client = ModelClient(args.endpoint, args.model)
        if args.command == 'optimize':
            from prompt_optimizer import optimize_suite
            try:
                report = optimize_suite(suite, {**payload.get('optimization', {}),
                                        'max_rounds': args.rounds, 'budget': args.budget}, args.output, client, sys.modules[__name__])
            except ValueError as error:
                parser.error(str(error))
        else:
            report = run_suite(suite, args.output, client)
        print(json.dumps({'run_id': report['run_id'], 'status': report['status'], 'summary': report['summary'],
                          'report': str(args.output / report['run_id'] / 'report.json')}, ensure_ascii=False))
        return int(report['status'] != 'completed' or (args.command == 'run' and any(row['status'] in {'failed', 'error'} for row in report['rows'])))
    server = ThreadingHTTPServer(('127.0.0.1', args.port), LabHandler)
    server.lab = LabState(args.endpoint, args.model, args.output)
    print(f'Prompt Lab http://127.0.0.1:{args.port}', flush=True)
    try:
        server.serve_forever()
    except KeyboardInterrupt:
        server.shutdown()
    return 0


if __name__ == '__main__':
    raise SystemExit(main())
