"""Guarded write layer for prompts.json, used by the Prompt Lab page.

Reads go through prompts.py. A change is accepted only when ALL of these hold:
  1. the page is unlocked (short-lived token; expires after UNLOCK_SECONDS idle),
  2. the caller saw the field's current hash (a newer edit is never overwritten),
  3. the field name was typed back as confirmation,
  4. the text is valid and actually different.
The previous file is snapshotted into .prompt-history/ (inside this folder) before
every write, so any earlier version can be restored. Writes are atomic.
Override locations for testing: PROMPTS_FILE (see prompts.py), PROMPTS_HISTORY_DIR.
"""
import difflib
import hashlib
import hmac
import json
import os
import re
import secrets
import tempfile
import threading
import time
from datetime import datetime, timezone
from pathlib import Path

import prompts

UNLOCK_SECONDS = 600
MAX_TEXT = 12000
_lock = threading.RLock()
_unlock_state = {'token': None, 'until': 0.0}
_VERSION = re.compile(r'\d{8}T\d{12}Z-[0-9a-f]{8}')


def history_dir():
    return Path(os.environ.get('PROMPTS_HISTORY_DIR') or Path(__file__).with_name('.prompt-history'))


def sha(text):
    return hashlib.sha256(text.encode('utf-8')).hexdigest()


def fields(data):
    """Flatten {"a": str, "b": {"zh": str}} into {"a": str, "b/zh": str}."""
    out = {}
    for key, value in data.items():
        if isinstance(value, dict):
            for lang, text in value.items():
                out[key + '/' + lang] = text
        else:
            out[key] = value
    return out


def with_field(data, field, text):
    new = json.loads(json.dumps(data))
    for key, value in new.items():
        if isinstance(value, dict):
            for lang in value:
                if key + '/' + lang == field:
                    value[lang] = text
                    return new
        elif key == field:
            new[key] = text
            return new
    raise ValueError('没有这个提示词')


def check_text(text):
    if not isinstance(text, str):
        raise ValueError('提示词必须是文本')
    text = text.replace('\r\n', '\n')
    if not text.strip():
        raise ValueError('提示词不能为空')
    if len(text) > MAX_TEXT:
        raise ValueError('提示词最多%d个字符' % MAX_TEXT)
    if re.search(r'[\x00-\x08\x0b\x0c\x0e-\x1f]', text):
        raise ValueError('含有不可见的控制字符')
    return text


def check_snapshot(snapshot, current):
    if not isinstance(snapshot, dict):
        raise ValueError('历史版本格式不对')
    flat = fields(snapshot)
    for text in flat.values():
        check_text(text)
    missing = sorted(set(fields(current)) - set(flat))
    if missing:
        raise ValueError('这个旧版本缺少现有的提示词：' + '、'.join(missing) + '，不能整体恢复')


def atomic_write(path, text):
    path.parent.mkdir(parents=True, exist_ok=True)
    handle, temp = tempfile.mkstemp(dir=str(path.parent), prefix=path.name + '.', suffix='.tmp')
    try:
        with os.fdopen(handle, 'w', encoding='utf-8', newline='\n') as output:
            output.write(text)
        os.replace(temp, str(path))
    except BaseException:
        try:
            os.unlink(temp)
        except OSError:
            pass
        raise


def dump(data):
    return json.dumps(data, ensure_ascii=False, indent=2) + '\n'


def snapshot(data, action, field):
    now = datetime.now(timezone.utc)
    raw = json.dumps(data, ensure_ascii=False, sort_keys=True)
    version = now.strftime('%Y%m%dT%H%M%S%fZ') + '-' + hashlib.sha256(raw.encode('utf-8')).hexdigest()[:8]
    item = {'id': version, 'saved_at': now.isoformat(), 'action': action, 'field': field, 'prompts': data}
    atomic_write(history_dir() / (version + '.json'), dump(item))
    return version


# ---- lock -----------------------------------------------------------------

def status():
    with _lock:
        left = int(_unlock_state['until'] - time.monotonic()) if _unlock_state['token'] else 0
        if left <= 0:
            _unlock_state['token'] = None
            left = 0
        return {'unlocked': left > 0, 'seconds_left': left}


def unlock():
    with _lock:
        _unlock_state['token'] = secrets.token_urlsafe(24)
        _unlock_state['until'] = time.monotonic() + UNLOCK_SECONDS
        return {'token': _unlock_state['token'], 'seconds_left': UNLOCK_SECONDS}


def lock():
    with _lock:
        _unlock_state['token'] = None
        return {'unlocked': False}


def require(token):
    with _lock:
        if not _unlock_state['token'] or time.monotonic() > _unlock_state['until']:
            _unlock_state['token'] = None
            raise RuntimeError('已锁定：请先点“解锁编辑”')
        if not isinstance(token, str) or not hmac.compare_digest(token, _unlock_state['token']):
            raise RuntimeError('解锁已失效或被新的解锁替换，请重新解锁')
        _unlock_state['until'] = time.monotonic() + UNLOCK_SECONDS


# ---- read -----------------------------------------------------------------

def listing():
    return [{'id': field, 'text': text, 'sha': sha(text), 'chars': len(text)} for field, text in fields(prompts.load()).items()]


def diff(old, new):
    ops, added, removed = [], 0, 0
    for tag, i1, i2, j1, j2 in difflib.SequenceMatcher(None, old, new, autojunk=False).get_opcodes():
        ops.append({'tag': tag, 'old': old[i1:i2], 'new': new[j1:j2]})
        if tag != 'equal':
            removed += i2 - i1
            added += j2 - j1
    return {'ops': ops, 'added': added, 'removed': removed}


def history(limit=50):
    current = fields(prompts.load())
    rows = []
    for file in sorted(history_dir().glob('*.json'), reverse=True)[:limit]:
        try:
            item = json.loads(file.read_text(encoding='utf-8'))
            old = fields(item['prompts'])
            changed = sorted(f for f in set(old) | set(current) if old.get(f) != current.get(f))
            rows.append({'id': item['id'], 'saved_at': item['saved_at'], 'action': item['action'],
                         'field': item.get('field'), 'changed_now': changed})
        except (OSError, ValueError, KeyError, TypeError, AttributeError):
            continue
    return rows


# ---- write ----------------------------------------------------------------

def preview(field, text, token=None):
    with _lock:
        if token:
            try:
                require(token)
            except RuntimeError:
                pass
        current = fields(prompts.load())
        if field not in current:
            raise ValueError('没有这个提示词')
        text = check_text(text)
        if text == current[field]:
            raise ValueError('没有任何改动')
        return dict(diff(current[field], text), sha=sha(current[field]), field=field)


def save(token, field, text, base_sha, confirm):
    with _lock:
        require(token)
        data = prompts.load()
        current = fields(data)
        if field not in current:
            raise ValueError('没有这个提示词')
        if base_sha != sha(current[field]):
            raise RuntimeError('这条提示词已在别处被改过。请刷新页面，基于最新版本重新修改，避免覆盖新版本')
        text = check_text(text)
        if text == current[field]:
            raise ValueError('没有任何改动')
        if confirm != field:
            raise ValueError('确认文字不一致：请完整输入 ' + field)
        version = snapshot(data, 'save', field)
        atomic_write(prompts.path(), dump(with_field(data, field, text)))
        return {'saved': True, 'field': field, 'version': version, 'sha': sha(text)}


def rollback(token, version, confirm):
    with _lock:
        require(token)
        if not isinstance(version, str) or not _VERSION.fullmatch(version):
            raise ValueError('无效的版本号')
        try:
            item = json.loads((history_dir() / (version + '.json')).read_text(encoding='utf-8'))
        except FileNotFoundError:
            raise ValueError('找不到这个历史版本')
        data = prompts.load()
        check_snapshot(item['prompts'], data)
        if confirm != version.split('-')[1]:
            raise ValueError('确认码不一致：请输入 ' + version.split('-')[1])
        if fields(item['prompts']) == fields(data):
            raise ValueError('现在已经是这个版本')
        backup = snapshot(data, 'rollback', None)
        atomic_write(prompts.path(), dump(item['prompts']))
        return {'restored': True, 'version': version, 'backup': backup}


# ---- HTTP glue ------------------------------------------------------------

def api_get(path):
    if path == '/api/prompts':
        return {'fields': listing(), 'lock': status(), 'file': prompts.path().name}
    if path == '/api/prompts/history':
        return history()
    return None


def api_post(path, body):
    if not isinstance(body, dict):
        raise ValueError('请求内容必须是JSON对象')
    try:
        if path == '/api/prompts/unlock':
            return unlock()
        if path == '/api/prompts/lock':
            return lock()
        if path == '/api/prompts/preview':
            return preview(body.get('field'), body.get('text'), body.get('token'))
        if path == '/api/prompts/save':
            return save(body.get('token'), body.get('field'), body.get('text'), body.get('base_sha'), body.get('confirm'))
        if path == '/api/prompts/rollback':
            return rollback(body.get('token'), body.get('version'), body.get('confirm'))
    except OSError as error:
        raise RuntimeError('读写提示词文件失败：' + str(error))
    return None
