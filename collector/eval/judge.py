"""LLM-as-judge for faithfulness: is each statement fully supported by the evidence it cites?

  python judge.py calibrate   agreement with human labels on data/judge_calibration.json (synthetic, no real person)
                              -> eval_metrics suite judge_calibration: accuracy, recall_unsupported, recall_supported, kappa
  python judge.py holdout     the same on data/judge_holdout.json, written after prompt tuning and never used for it
                              -> eval_metrics suite judge_holdout (the number to quote; the calibration set is the tuning set)
  python judge.py agent [N] [--since ISO]
                              judge the 'why' of the last N model-written agent plans (optionally only runs at or after
                              ISO time, so one evaluation session is not mixed with older prompts) against their evidence
                              -> eval_metrics suite agent_faithfulness: supported_rate, statements

A judge is only trusted as far as its calibration: recall_unsupported is the share of planted errors (changed relation,
number, certainty, added fact) it catches. Each statement is judged alone, so its verdict cannot depend on which other
statements happened to share a batch. Before any score is reported the same statements are judged REPEATS times without the
cache (same model, same prompt, shuffled order); only if every verdict repeats is the judge used (stability, JD03).
Prompt: prompts.json judge_faithfulness. Calls go through llm_gateway: calibration data is synthetic (privacy public),
agent plans quote collected posts (privacy personal, loopback only).
"""
import argparse
import hashlib
import json
import random
import sys
from pathlib import Path

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE.parent))
sys.path.insert(0, str(HERE))
import agent_tools  # noqa: E402
import llm_gateway  # noqa: E402
import prompts  # noqa: E402
import store  # noqa: E402

CALIBRATION = HERE / 'data' / 'judge_calibration.json'
HOLDOUT = HERE / 'data' / 'judge_holdout.json'
BATCH = 1      # one statement per call: a verdict depends only on the prompt, the statement and its evidence
REPEATS = 3    # how many times stability() judges the same statements
STABLE = 1.0   # share of statements that must get the same label in every repeat before a score is reported
# cache_prompt off: with the server's prefix cache a borderline verdict changed between two runs of the same prompt
LOCAL = {'seed': 42, 'cache_prompt': False, 'chat_template_kwargs': {'enable_thinking': False}}


def judge(items, lang='zh', privacy='personal', chat=None, cache=True):
    """items: [{id, claim, evidence: [text]}] -> {id: {'label', 'reason', 'model'}}"""
    chat = chat or llm_gateway.chat
    out = {}
    for start in range(0, len(items), BATCH):
        batch = items[start:start + BATCH]
        ids = [item['id'] for item in batch]
        schema = {'type': 'object', 'additionalProperties': False, 'required': ['verdicts'], 'properties': {'verdicts': {
            'type': 'array', 'minItems': len(batch), 'maxItems': len(batch), 'items': {
                'type': 'object', 'additionalProperties': False, 'required': ['id', 'label', 'reason'],
                'properties': {'id': {'type': 'string', 'enum': ids}, 'label': {'type': 'string', 'enum': ['supported', 'unsupported']},
                               'reason': {'type': 'string', 'maxLength': 200}}}}}}
        user = [{'id': item['id'], 'statement': item['claim'], 'evidence': item['evidence']} for item in batch]
        reply = chat('judge_faithfulness', [{'role': 'system', 'content': prompts.get('judge_faithfulness', lang)},
                                            {'role': 'user', 'content': json.dumps(user, ensure_ascii=False)}],
                     privacy=privacy, schema=schema, max_tokens=400 * len(batch), extra=LOCAL, cache=cache)
        for verdict in reply['parsed']['verdicts']:
            out[verdict['id']] = {'label': verdict['label'], 'reason': verdict['reason'], 'model': reply.get('model')}
    return out


def stability(items, lang='zh', privacy='personal', chat=None, repeats=REPEATS):
    """Judge the same statements `repeats` times, no cache, shuffled order.

    -> (verdicts of the first pass, {consistency, repeats, statements, models, prompt_sha, changed})
    consistency is the share of statements that got the same label every time; `stable` also needs one single model."""
    passes = []
    for seed in range(repeats):
        order = list(items)
        random.Random(seed).shuffle(order)
        passes.append(judge(order, lang, privacy, chat, cache=False))
    labels = {item['id']: [p.get(item['id'], {}).get('label') for p in passes] for item in items}
    changed = {key: seen for key, seen in labels.items() if len(set(seen)) > 1}
    models = sorted({str(v.get('model')) for p in passes for v in p.values()})
    consistency = round(1 - len(changed) / len(items), 3)
    report = {'consistency': consistency, 'repeats': repeats, 'statements': len(items), 'models': models,
              'prompt_sha': hashlib.sha256(prompts.get('judge_faithfulness', lang).encode('utf-8')).hexdigest()[:12],
              'changed': changed, 'stable': consistency >= STABLE and len(models) == 1}
    return passes[0], report


def agreement(items, verdicts):
    pairs = [(item['label'], verdicts.get(item['id'], {}).get('label')) for item in items]
    total = len(pairs)
    accuracy = sum(a == b for a, b in pairs) / total
    recall = {label: (sum(1 for a, b in pairs if a == label and b == label) / max(1, sum(1 for a, _ in pairs if a == label)))
              for label in ('supported', 'unsupported')}
    expected = sum((sum(1 for a, _ in pairs if a == label) / total) * (sum(1 for _, b in pairs if b == label) / total)
                   for label in ('supported', 'unsupported'))
    kappa = (accuracy - expected) / (1 - expected) if expected < 1 else 1.0   # Cohen's kappa: agreement beyond chance
    return {'accuracy': round(accuracy, 3), 'recall_unsupported': round(recall['unsupported'], 3),
            'recall_supported': round(recall['supported'], 3), 'kappa': round(kappa, 3), 'items': total}


def calibrate(chat=None, path=CALIBRATION, suite='judge_calibration'):
    items = json.loads(path.read_text(encoding='utf-8'))['items']
    verdicts, stable = stability(items, privacy='public', chat=chat)
    metrics = {**agreement(items, verdicts), 'consistency': stable['consistency']}
    misses = [{'id': item['id'], 'label': item['label'], 'judge': verdicts.get(item['id'])} for item in items
              if verdicts.get(item['id'], {}).get('label') != item['label']]
    store.record_metrics(suite, {k: v for k, v in metrics.items() if k != 'items'},
                         details={'misses': misses, 'stability': stable})
    return {**metrics, 'misses': misses, 'stable': stable['stable']}


def agent_statements(limit=5, since=''):
    runs = store.query("SELECT id, job_id, answer FROM agent_runs WHERE status IN ('ok', 'repaired') AND answer IS NOT NULL "
                       'AND at >= ? ORDER BY at DESC LIMIT ?', (since, limit))
    items = []
    for run in runs:
        for index, plan in enumerate(json.loads(run['answer'])['plan']):
            found = agent_tools.run('get_evidence', {'job_id': run['job_id'], 'evidence_ids': plan['evidence_ids'][:6]})
            evidence = [f"({e.get('context') or 'post'}) {e['text']}" for e in found.get('evidence', []) if e.get('found')]
            if evidence:
                items.append({'id': f"{run['id'][:8]}-{index}", 'claim': plan['why'], 'evidence': evidence})
    return items


def agent_faithfulness(limit=5, chat=None, since=''):
    items = agent_statements(limit, since)
    if not items:
        return {'statements': 0, 'note': 'no model-written agent plan with retrievable evidence yet'}
    verdicts, stable = stability(items, privacy='personal', chat=chat)
    store.record_metrics('judge_stability', {'consistency': stable['consistency'], 'statements': len(items)}, details=stable)
    if not stable['stable']:   # an unstable judge says nothing about the agent: report that instead of a score
        return {'statements': len(items), 'consistency': stable['consistency'], 'changed': stable['changed'],
                'models': stable['models'], 'note': 'judge not stable on these statements; supported_rate not reported'}
    same = {}   # the same statement with the same evidence can come from several runs under different ids
    for item in items:
        same.setdefault((item['claim'], tuple(item['evidence'])), []).append(item['id'])
    disagree = [ids for ids in same.values() if len({verdicts.get(i, {}).get('label') for i in ids}) > 1]
    if disagree:   # repeats of one id agreed, yet the verdict moved with the id: still not a judge to score with
        return {'statements': len(items), 'unique_statements': len(same), 'disagree': disagree,
                'note': 'identical statements got different verdicts under different ids; supported_rate not reported'}
    supported = sum(1 for item in items if verdicts.get(item['id'], {}).get('label') == 'supported')
    metrics = {'supported_rate': round(supported / len(items), 3), 'statements': len(items), 'unique_statements': len(same),
               'runs': len({item['id'].rsplit('-', 1)[0] for item in items}), 'consistency': stable['consistency']}
    store.record_metrics('agent_faithfulness', metrics,
                         details={'prompt_sha': stable['prompt_sha'], 'unsupported': [{'id': i['id'], 'reason': verdicts.get(i['id'], {}).get('reason')} for i in items
                                                  if verdicts.get(i['id'], {}).get('label') != 'supported']})
    return metrics


if __name__ == '__main__':
    parser = argparse.ArgumentParser(description='LLM-as-judge: calibration or agent faithfulness')
    parser.add_argument('command', nargs='?', default='calibrate', choices=['calibrate', 'holdout', 'agent'])
    parser.add_argument('limit', nargs='?', type=int, default=5)
    parser.add_argument('--since', default='', help='only agent runs at or after this ISO time (UTC, e.g. 2026-11-27T15:00:00Z)')
    options = parser.parse_args()
    if options.command == 'agent':
        result = agent_faithfulness(options.limit, since=options.since)
    else:
        result = calibrate() if options.command == 'calibrate' else calibrate(path=HOLDOUT, suite='judge_holdout')
    print(json.dumps(result, ensure_ascii=False, indent=2))
