"""One entry point for model calls: privacy routing, timeouts, retries, fallback, response cache, GPU queue, cost, tracing.

    import llm_gateway as gw
    reply = gw.chat('warning_card_rewrite', messages, privacy='personal', schema=schema)
    reply['parsed'], reply['model'], reply['trace_id']

    with gw.traced('account_analysis', provider='local-8002', privacy='personal') as span:   # calls that are not chat
        response = ...
        span['model'] = response['model']

Providers speak the OpenAI chat-completions format:
  local  LOCAL_LLM_URL (default http://127.0.0.1:8015, Prompt Lab's Qwen); loopback only; one request at a time (shared GPU)
  azure  AZURE_OPENAI_ENDPOINT + AZURE_OPENAI_API_KEY + AZURE_OPENAI_CHAT_DEPLOYMENT
Routing   privacy='personal' (anything derived from collected accounts) -> local only, enforced here, not by callers;
          privacy='public' (public corpus, scenario categories, synthetic eval data) -> LLM_ROUTE order, default "local,azure".
Retries   timeouts, HTTP 429 and 5xx: up to LLM_RETRIES (2) more tries, exponential backoff with jitter, Retry-After honoured;
          other 4xx are not retried; a refused connection moves straight to the next provider.
Cache     temperature 0 requests are cached by content hash in store.llm_cache (LLM_CACHE_TTL_S, default 7 days; LLM_CACHE=0 off).
          The hash covers messages, schema, sampling options, extras and the allowed route, not the model behind a URL.
Tracing   one row in store.llm_calls per logical call: trace and parent span, provider, model, attempts, queue wait,
          latency, tokens, cost (collector/knowledge/prices.json; local = 0), status.
"""
import contextvars
import hashlib
import json
import os
import random
import socket
import threading
import time
from contextlib import contextmanager
from pathlib import Path
from urllib.error import HTTPError, URLError
from urllib.parse import urlsplit
from urllib.request import ProxyHandler, Request, build_opener

import store

PRICES = Path(__file__).resolve().parent / 'knowledge' / 'prices.json'
_span = contextvars.ContextVar('llm_span', default=None)   # (trace_id, span_id) of the enclosing operation
_gpu = threading.Semaphore(1)                             # the local model shares one GPU with generation jobs


class GatewayError(RuntimeError):
    """All providers failed or none was allowed; `errors` lists (provider, reason)."""

    def __init__(self, message, errors=()):
        super().__init__(message)
        self.errors = list(errors)


class Retryable(Exception):
    def __init__(self, reason, wait=None):
        super().__init__(reason)
        self.wait = wait


# ---------- tracing ----------

@contextmanager
def trace(name=None):
    """Group the calls inside under one trace (an agent run, one analysis); nested traces become child spans."""
    parent = _span.get()
    current = (parent[0] if parent else store.new_id(), store.new_id())
    token = _span.set(current)
    try:
        yield current[0]
    finally:
        _span.reset(token)


def _record(row):
    try:
        with store.tx() as db:
            db.execute('INSERT INTO llm_calls(trace_id, span_id, parent_id, at, feature, provider, model, privacy, status, error, attempts,'
                       ' cache_hit, queue_ms, prompt_tokens, completion_tokens, latency_ms, cost_usd, request_sha)'
                       ' VALUES (:trace_id, :span_id, :parent_id, :at, :feature, :provider, :model, :privacy, :status, :error, :attempts,'
                       ' :cache_hit, :queue_ms, :prompt_tokens, :completion_tokens, :latency_ms, :cost_usd, :request_sha)', row)
    except Exception:   # tracing must never break the call it describes
        pass


def _new_row(feature, provider, privacy):
    parent = _span.get()
    return {'trace_id': parent[0] if parent else store.new_id(), 'span_id': store.new_id(), 'parent_id': parent[1] if parent else None,
            'at': store.now(), 'feature': feature, 'provider': provider, 'model': None, 'privacy': privacy, 'status': 'ok',
            'error': None, 'attempts': 1, 'cache_hit': 0, 'queue_ms': None, 'prompt_tokens': None, 'completion_tokens': None,
            'latency_ms': None, 'cost_usd': None, 'request_sha': None}


@contextmanager
def traced(feature, provider, privacy='personal'):
    """Trace a call that does not go through chat() (8002 account analysis, embeddings). Fill the yielded dict as you go."""
    row = _new_row(feature, provider, privacy)
    started = time.perf_counter()
    try:
        yield row
    except BaseException as error:
        row.update(status='error', error=f'{type(error).__name__}: {error}'[:300])
        raise
    finally:
        row['latency_ms'] = round((time.perf_counter() - started) * 1000, 1)
        if row.get('cost_usd') is None:
            row['cost_usd'] = cost(row['model'], row['prompt_tokens'] or 0, row['completion_tokens'] or 0, row['provider'])
        _record(row)


# ---------- providers ----------

def cost(model, prompt_tokens, completion_tokens, provider):
    if not provider.startswith('azure') or not model:
        return 0.0
    try:
        items = json.loads(PRICES.read_text(encoding='utf-8'))['items']
    except (OSError, ValueError, KeyError):
        return None
    price = next((p for name, p in sorted(items.items(), key=lambda kv: -len(kv[0])) if name in model), None)
    if not price:
        return None
    return round(prompt_tokens / 1e6 * price['input_per_million'] + completion_tokens / 1e6 * price.get('output_per_million', 0), 8)


def loopback(url):
    parts = urlsplit(url)
    return parts.scheme == 'http' and parts.hostname in {'127.0.0.1', 'localhost', '::1'} and not parts.username


def providers():
    """Configured providers in route order: [(name, url, headers, local?)]."""
    out = {}
    local = os.environ.get('LOCAL_LLM_URL') or os.environ.get('WARNING_CARD_LLM') or 'http://127.0.0.1:8015'
    if loopback(local):
        out['local'] = (local.rstrip('/') + '/v1/chat/completions', {}, True)
    endpoint, key, deployment = (os.environ.get(n) for n in ('AZURE_OPENAI_ENDPOINT', 'AZURE_OPENAI_API_KEY', 'AZURE_OPENAI_CHAT_DEPLOYMENT'))
    if endpoint and key and deployment:
        version = os.environ.get('AZURE_OPENAI_API_VERSION', '2024-10-21')
        out['azure'] = (f"{endpoint.rstrip('/')}/openai/deployments/{deployment}/chat/completions?api-version={version}", {'api-key': key}, False)
    order = [name.strip() for name in os.environ.get('LLM_ROUTE', 'local,azure').split(',')]
    return [(name, *out[name]) for name in order if name in out]


def _send(url, headers, payload, timeout):
    request = Request(url, data=json.dumps(payload, ensure_ascii=False).encode('utf-8'),
                      headers={'Content-Type': 'application/json', **headers})
    try:
        with build_opener(ProxyHandler({})).open(request, timeout=timeout) as response:   # never through a proxy
            return json.load(response)
    except HTTPError as error:
        if error.code == 429 or error.code >= 500:
            wait = error.headers.get('Retry-After') if error.headers else None
            raise Retryable(f'HTTP {error.code}', float(wait) if wait and wait.isdigit() else None) from error
        raise
    except (TimeoutError, socket.timeout) as error:
        raise Retryable('timeout') from error
    except URLError as error:
        if isinstance(error.reason, (TimeoutError, socket.timeout)):
            raise Retryable('timeout') from error
        raise


def _attempts(url, headers, payload, timeout, retries, sleep):
    """(reply, attempts used); a raised error carries .attempts too."""
    attempt = 0
    while True:
        attempt += 1
        try:
            return _send(url, headers, payload, timeout), attempt
        except Retryable as error:
            if attempt > retries:
                error.attempts = attempt
                raise
            sleep(min(10.0, error.wait if error.wait is not None else 0.5 * 2 ** (attempt - 1) + random.uniform(0, 0.25)))
        except Exception as error:
            error.attempts = attempt
            raise


# ---------- cache ----------

def request_sha(messages, schema, options):
    body = json.dumps({'messages': messages, 'schema': schema, 'options': options}, ensure_ascii=False, sort_keys=True)
    return hashlib.sha256(body.encode('utf-8')).hexdigest()


def _cache_get(sha):
    if os.environ.get('LLM_CACHE', '1') == '0':
        return None
    ttl = float(os.environ.get('LLM_CACHE_TTL_S', 7 * 24 * 3600))
    try:
        rows = store.query('SELECT response FROM llm_cache WHERE request_sha = ? AND created > ?', (sha, time.time() - ttl))
    except Exception:
        return None
    return json.loads(rows[0]['response']) if rows else None


def _cache_put(sha, reply):
    if os.environ.get('LLM_CACHE', '1') == '0':
        return
    try:
        with store.tx() as db:
            db.execute('INSERT OR REPLACE INTO llm_cache(request_sha, response, model, created) VALUES (?, ?, ?, ?)',
                       (sha, json.dumps(reply, ensure_ascii=False), reply.get('model'), time.time()))
    except Exception:
        pass


# ---------- schema check (also used for agent tool arguments) ----------

TYPES = {'object': dict, 'array': list, 'string': str, 'integer': int, 'number': (int, float), 'boolean': bool}


def check(schema, value, where='$'):
    """Small JSON Schema subset: type, properties, required, additionalProperties false, items, enum, minItems, maxItems.
    Returns a list of problems (empty = valid)."""
    problems = []
    kind = schema.get('type')
    if kind and not (isinstance(value, TYPES[kind]) and not (kind in ('integer', 'number') and isinstance(value, bool))):
        return [f'{where}: expected {kind}']
    if 'enum' in schema and value not in schema['enum']:
        problems.append(f'{where}: must be one of {schema["enum"]}')
    if kind == 'object':
        props = schema.get('properties', {})
        problems += [f'{where}.{name}: required' for name in schema.get('required', []) if name not in value]
        if schema.get('additionalProperties') is False:
            problems += [f'{where}.{name}: not allowed' for name in value if name not in props]
        for name, sub in props.items():
            if name in value:
                problems += check(sub, value[name], f'{where}.{name}')
    if kind == 'array':
        if len(value) < schema.get('minItems', 0) or len(value) > schema.get('maxItems', len(value)):
            problems.append(f'{where}: {len(value)} items outside the allowed range')
        for index, item in enumerate(value):
            problems += check(schema.get('items', {}), item, f'{where}[{index}]')
    return problems


# ---------- chat ----------

def chat(feature, messages, privacy='personal', schema=None, temperature=0, max_tokens=None, timeout=90, cache=True,
         extra=None, sleep=time.sleep):
    """Returns {content, parsed, model, provider, usage, latency_ms, cache_hit, attempts, trace_id}; raises GatewayError.

    `extra` holds provider-specific options (seed, chat_template_kwargs); they are sent to the local model only.
    """
    if privacy not in ('personal', 'public'):
        raise ValueError("privacy must be 'personal' or 'public'")
    allowed = [p for p in providers() if p[3] or privacy == 'public']   # personal data never leaves loopback
    if not allowed:
        raise GatewayError('no model provider allowed for this request', [('route', f'privacy={privacy}')])
    # the key covers what the request sends (extras such as seed included) and where it may go; a different model behind the
    # same URL is not visible here, so set LLM_CACHE=0 or clear llm_cache after swapping models
    options = {'temperature': temperature, 'max_tokens': max_tokens, 'extra': extra or {}, 'route': [(p[0], p[1]) for p in allowed]}
    sha = request_sha(messages, schema, options)
    row = _new_row(feature, allowed[0][0], privacy)
    row['request_sha'] = sha
    started = time.perf_counter()
    if cache and temperature == 0:
        hit = _cache_get(sha)
        if hit:
            row.update(provider=hit['provider'], model=hit['model'], cache_hit=1, latency_ms=round((time.perf_counter() - started) * 1000, 1),
                       cost_usd=0.0)
            _record(row)
            return {**hit, 'cache_hit': True, 'attempts': 0, 'latency_ms': row['latency_ms'], 'trace_id': row['trace_id']}
    errors, used, last = [], 0, None
    for name, url, headers, local in allowed:
        payload = {'messages': messages, 'temperature': temperature, **({'max_tokens': max_tokens} if max_tokens else {}),
                   **((extra or {}) if local else {})}
        if schema:
            payload['response_format'] = {'type': 'json_schema', 'json_schema': {'name': 'output', 'strict': True, 'schema': schema}}
        waited = time.perf_counter()
        gate = _gpu if local else None
        if gate:
            gate.acquire()
        try:
            row['queue_ms'] = round((time.perf_counter() - waited) * 1000, 1)
            reply, attempts = _attempts(url, headers, payload, timeout, int(os.environ.get('LLM_RETRIES', '2')), sleep)
            used += attempts
            content = reply['choices'][0]['message']['content']
            parsed = None
            if schema:
                parsed = json.loads(content)
                problems = check(schema, parsed)
                if problems:
                    raise ValueError('schema: ' + '; '.join(problems[:3]))
        except Exception as error:   # this provider failed; record why and try the next one
            errors.append((name, f'{type(error).__name__}: {error}'[:200]))
            used += getattr(error, 'attempts', 0)   # attempts made before a transport failure (0 if the reply itself was bad)
            last = error
            continue
        finally:
            if gate:
                gate.release()
        usage = reply.get('usage') or {}
        result = {'content': content, 'parsed': parsed, 'model': str(reply.get('model') or name), 'provider': name,
                  'usage': {'prompt_tokens': usage.get('prompt_tokens'), 'completion_tokens': usage.get('completion_tokens')}}
        row.update(provider=name, model=result['model'], attempts=used,
                   prompt_tokens=usage.get('prompt_tokens'), completion_tokens=usage.get('completion_tokens'),
                   latency_ms=round((time.perf_counter() - started) * 1000, 1),
                   cost_usd=cost(result['model'], usage.get('prompt_tokens') or 0, usage.get('completion_tokens') or 0, name),
                   error='; '.join(f'{p}: {e}' for p, e in errors) or None)
        _record(row)
        if cache and temperature == 0:
            _cache_put(sha, result)
        return {**result, 'cache_hit': False, 'attempts': row['attempts'], 'latency_ms': row['latency_ms'], 'trace_id': row['trace_id']}
    row.update(status='error', error='; '.join(f'{p}: {e}' for p, e in errors), latency_ms=round((time.perf_counter() - started) * 1000, 1),
               attempts=used)
    _record(row)
    raise GatewayError(f'all providers failed for {feature}', errors) from last
