"""Reference comparison with explicit lexical/semantic labels; no answer generation."""
import difflib
import json
import math
from urllib.error import HTTPError, URLError
from urllib.request import HTTPRedirectHandler, ProxyHandler, Request, build_opener

SEMANTIC_ENDPOINT = 'http://127.0.0.1:8017'


class NoRedirect(HTTPRedirectHandler):
    def redirect_request(self, request, file, code, message, headers, new_url):
        raise HTTPError(request.full_url, code, '相似度请求不允许重定向', headers, file)


def semantic_ready():
    try:
        opener = build_opener(ProxyHandler({}), NoRedirect())
        with opener.open(SEMANTIC_ENDPOINT + '/health', timeout=2) as response:
            info = json.load(response)
        return bool(info.get('ready')) and info.get('model') == 'intfloat/multilingual-e5-small'
    except (OSError, ValueError):
        return False


def normalized(text):
    try:
        value = json.loads(text)
        text = json.dumps(value, sort_keys=True, ensure_ascii=False, separators=(',', ':'))
    except (ValueError, TypeError):
        pass
    return ''.join(text.casefold().split())


def compare(reference, candidate, method='lexical'):
    if method == 'lexical':
        a, b = normalized(reference), normalized(candidate)
        return {'score': difflib.SequenceMatcher(None, a, b, autojunk=False).ratio(),
                'metric': 'lexical_sequence_similarity', 'model': None,
                'note': '字面匹配，不是语义正确率；JSON键顺序、空白与大小写归一。'}
    if method != 'semantic':
        raise ValueError('相似度method只支持lexical或semantic')
    if not semantic_ready():
        raise ValueError('本地语义评分模型未就绪；尚未安装时不能冒充语义评分')
    request = Request(SEMANTIC_ENDPOINT + '/similarity', data=json.dumps({'reference': reference, 'candidate': candidate}, ensure_ascii=False).encode(), headers={'Content-Type': 'application/json'})
    try:
        opener = build_opener(ProxyHandler({}), NoRedirect())
        with opener.open(request, timeout=30) as response:
            result = json.load(response)
    except (OSError, URLError, ValueError) as error:
        raise ValueError('本地语义评分失败：' + str(error)) from error
    if (type(result.get('score')) not in (int, float) or not math.isfinite(result['score'])
            or not -1 <= result['score'] <= 1 or result.get('metric') != 'cosine'
            or result.get('model') != 'intfloat/multilingual-e5-small'):
        raise ValueError('相似度服务没有返回有效且可追溯的分数')
    return result
