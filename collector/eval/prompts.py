"""Single entry point for the system prompts used by the eval scripts.

Prompt text lives in data (prompts.json), never in code.
  * To change a prompt: edit prompts.json (one place, applies to every script).
  * To try another set without touching the repo file: set PROMPTS_FILE=/path/to.json
    (same keys). The file is re-read on every call, so edits apply immediately.

    import prompts
    prompts.get('scene_cards')        # {'zh': ..., 'en': ...}
    prompts.get('scene_cards', 'zh')  # one language
    prompts.get('ray_single_language')  # plain string
"""
import copy
import json
import os
from pathlib import Path

DEFAULT_FILE = Path(__file__).with_name('prompts.json')


def path():
    return Path(os.environ.get('PROMPTS_FILE') or DEFAULT_FILE)


def load():
    return json.loads(path().read_text(encoding='utf-8'))


def names():
    return sorted(load())


def get(name, lang=None):
    data = load()
    if name not in data:
        raise KeyError(f'prompt {name!r} not found in {path()}; available: {sorted(data)}')
    entry = data[name]
    if lang is None or not isinstance(entry, dict):
        return entry
    if lang not in entry:
        raise KeyError(f'prompt {name!r} has no language {lang!r}; available: {sorted(entry)}')
    return entry[lang]


def lab_config():
    """One authoritative default set, reloaded before a task then frozen."""
    value = get('prompt_lab')
    required = {'system', 'locked_rules', 'proposer', 'goal', 'selector'}
    if not isinstance(value, dict) or set(value) != required:
        raise ValueError('prompts.json的prompt_lab须包含system、locked_rules、proposer、goal、selector')
    for key, text in value.items():
        maximum = 8000 if key == 'system' else 4000
        if not isinstance(text, str) or not text.strip() or len(text) > maximum:
            raise ValueError('prompt_lab/' + key + '须为有效非空文字')
    return value.copy()


def review_defaults(draft):
    """Material drafts do not own model instructions; attach current defaults."""
    value = copy.deepcopy(draft)
    config = lab_config()
    value['suite']['prompts'] = [{'name': 'anti-fraud-general', 'system': config['system']}]
    value.setdefault('optimization', {}).update(seed_name='anti-fraud-general', goal=config['goal'], locked_rules=config['locked_rules'])
    return value
