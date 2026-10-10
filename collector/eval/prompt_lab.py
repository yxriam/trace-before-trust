"""Local, data-driven prompt evaluation: CLI and loopback web interface.

Objective assertions are deliberately separate from human semantic review.
No production prompts are modified and no model response is prewritten.
"""
import argparse
import base64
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
DEFAULT_OUTPUT = ROOT / 'logs' / 'prompt-lab' / 'runs'
DEFAULT_ENDPOINT = 'http://127.0.0.1:8015'
DEFAULT_MODEL = 'qwen3.5-2b-prompt-lab'
MAX_BODY = 64 * 1024 * 1024
CHECKS = {'json', 'contains', 'not_contains', 'regex', 'json_equals', 'allowed_ids', 'quotes', 'no_duplicate_paragraphs', 'similarity', 'account_warning'}
DEFAULTS = {'temperature': 0, 'top_p': 1, 'max_tokens': 512, 'thinking': False, 'repeat': 1, 'seed': 42}
REPORT_IO = threading.RLock()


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
    def __init__(self, endpoint=DEFAULT_ENDPOINT, model=DEFAULT_MODEL, timeout=120):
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
        content = [{'type': 'text', 'text': case['input']}]
        for asset in case.get('media', []):
            if asset['type'] == 'image':
                content.append({'type': 'image_url', 'image_url': {'url': asset['data_uri']}})
            else:
                content.append({'type': 'input_video', 'input_video': {'data': asset['data_uri'].split(',', 1)[1]}})
        payload = {'model': self.model, 'messages': [{'role': 'system', 'content': system},
                   {'role': 'user', 'content': content}], 'stream': False,
                   'temperature': settings['temperature'], 'top_p': settings['top_p'],
                   'max_tokens': settings['max_tokens'], 'seed': settings['seed'],
                   'chat_template_kwargs': {'enable_thinking': settings['thinking']}}
        return self.request('/v1/chat/completions', payload)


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
            assets.append({'type': asset['type'], 'data_uri': uri,
                           'sha256': digest(raw), 'bytes': len(raw), 'name': asset.get('name', asset.get('path', 'uploaded'))})
        if len(assets) > 8:
            raise ValueError('每例最多8个媒体')
        clean_cases.append({'id': case['id'], 'input': case['input'], 'checks': checks,
                            'notes': str(case.get('notes', '')), 'media': assets})
    if len(set(names)) != len(names) or len(set(ids)) != len(ids):
        raise ValueError('提示词name与用例id必须各自唯一')
    settings = {**DEFAULTS, **suite.get('settings', {})}
    if set(settings) - set(DEFAULTS):
        raise ValueError('未知采样参数')
    for key, low, high in [('repeat', 1, 5), ('max_tokens', 1, 4096), ('seed', 0, 2147483642)]:
        if type(settings[key]) is not int or not low <= settings[key] <= high:
            raise ValueError(key + '超出范围')
    if type(settings['thinking']) is not bool:
        raise ValueError('thinking必须是布尔值')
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
            if not isinstance(value, dict) or value.get('account_type') not in {'personal', 'business', 'unknown'}:
                raise ValueError('缺少有效账号用途分类')
            for key in ('basis', 'zh', 'en'):
                parts = value.get(key)
                if not isinstance(parts, list) or (key == 'basis' and not parts):
                    raise ValueError(key + '须为数组，分类依据不能为空')
                if key != 'basis' and bool(parts) != (value['account_type'] == 'personal'):
                    raise ValueError('仅私人账号生成风险正文；非私人账号正文为空数组')
                for part in parts:
                    if not isinstance(part, dict) or not isinstance(part.get('text'), str) or not part['text'].strip():
                        raise ValueError('正文/依据须有非空text')
                    ids = part.get('evidence_ids')
                    if not isinstance(ids, list) or not ids or any(identifier not in check['values'] for identifier in ids):
                        raise ValueError('正文/依据证据编号为空或越界')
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


def render_report(report):
    def escape(value):
        return html.escape(str(value))
    cards = []
    if report.get('optimization'):
        value = report['optimization']
        cards.append('<section><h2>自动改写 · 通用性仍需独立材料验证</h2><pre>' + escape(json.dumps({
            'calls_used': value['calls_used'], 'stage': value['stage'], 'generalization': value['generalization'],
            'best': value['best'], 'rounds': value['rounds'], 'stop_reason': value.get('stop_reason')}, ensure_ascii=False, indent=2)) + '</pre></section>')
    for row in report['rows']:
        cards.append('<section><h2>' + escape(row['prompt_name']) + ' · ' + escape(row['case_id']) + '</h2>'
                     + '<p>' + escape(row['status']) + ' · ' + escape(row.get('elapsed_seconds', '')) + '秒 · 语义待人工复核</p>'
                     + '<details><summary>输入与提示词</summary><pre>' + escape(row['system']) + '\n\n' + escape(row['input']) + '</pre></details>'
                     + '<pre>' + escape(row.get('text', row.get('error', '尚未运行'))) + '</pre>'
                     + '<pre>' + escape(json.dumps(row.get('checks', []), ensure_ascii=False, indent=2)) + '</pre></section>')
    return '<!doctype html><html lang="zh"><meta charset="utf-8"><title>Prompt Lab报告</title><style>body{max-width:1100px;margin:30px auto;font:16px system-ui;background:#f4f6fa}section{background:white;padding:20px;margin:16px 0;border-radius:12px}pre{white-space:pre-wrap;overflow-wrap:anywhere}h1{font-size:26px}</style><h1>Prompt Lab · ' + escape(report['status']) + '</h1><p>客观检查通过率不等于语义质量；原始响应保留在JSON报告。</p><pre>' + escape(json.dumps(report['summary'], ensure_ascii=False, indent=2)) + '</pre>' + ''.join(cards) + '</html>'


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
                       'semantic_review': 'pending', 'assertions': case['checks'], 'notes': case['notes']}
                rows.append(row)
                work.append((row, prompt, case, repeat))
    report = {'run_id': run_id, 'created_at': stamp(), 'status': 'running', 'runner': process_identity(os.getpid()),
              'model_selected': client.model, 'endpoint': client.endpoint, 'settings': suite['settings'],
              'installation_manifest': getattr(client, 'installation_manifest', None),
              'prompts': suite['prompts'], 'rows': rows,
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
        for row, prompt, case, repeat in work:
            if cancel.is_set():
                break
            row['status'] = 'running'
            persist()
            started = time.monotonic()
            try:
                settings = {**suite['settings'], 'seed': suite['settings']['seed'] + repeat}
                response = client.generate(prompt['system'], case, settings)
                row['raw_response'] = response
                choice = response['choices'][0]
                row['text'] = choice['message'].get('content') or ''
                row['reasoning'] = choice['message'].get('reasoning_content') or ''
                row['finish_reason'] = choice.get('finish_reason')
                row['usage'] = response.get('usage', {})
                row['checks'] = [evaluate_check(check, row['text']) for check in case['checks']]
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
                example = load_json(Path(__file__).with_name('data').joinpath('prompt-lab-example.json'))
                self.send({'prompts': [{'name': 'anti-fraud-general', 'system': prompts.lab_config()['system']}],
                           'cases': example['cases'], 'settings': example.get('settings', DEFAULTS)})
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
