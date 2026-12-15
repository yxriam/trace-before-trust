"""Tool-calling agent: a scam-prevention action plan for one crawled account, on the local model only.

Loop (at most MAX_STEPS model turns):
  model -> {"action": <tool name> | "final", "args": {...}}   constrained by a JSON Schema whose action is an enum
  tool  -> agent_tools.run validates the arguments against the tool's schema; errors go back to the model, never execute
  final -> must match FINAL and cite only scenarios, evidence ids and case ids that tools actually returned, and each
           plan item must cite evidence of the finding its scenario rests on (e.g. the relation post for family_emergency);
           one repair turn is allowed, after that (or when steps run out, or the model is down) a rule-built plan is used
Every model call goes through llm_gateway (privacy personal: loopback only, traced); every step is stored in
store.agent_steps under one trace id, so a run can be replayed and audited.

  python agent.py <job_id> [--lang zh|en]
"""
import json
import sys
import time
from pathlib import Path

import agent_tools
import llm_gateway
import scenario_scoring
import store

sys.path.insert(0, str(Path(__file__).resolve().parent / 'eval'))
import prompts  # noqa: E402  collector/eval/prompts.json is the project's single prompt source

MAX_STEPS = 6
TOOL_NAMES = sorted(agent_tools.TOOLS)
ACTION = {'type': 'object', 'additionalProperties': False, 'required': ['action', 'args'],
          'properties': {'action': {'type': 'string', 'enum': TOOL_NAMES + ['final']}, 'args': {'type': 'object'}}}
FINAL = {'type': 'object', 'additionalProperties': False, 'required': ['summary', 'plan'], 'properties': {
    'summary': {'type': 'string'},
    'plan': {'type': 'array', 'minItems': 1, 'maxItems': 3, 'items': {
        'type': 'object', 'additionalProperties': False, 'required': ['scenario', 'why', 'evidence_ids', 'case_ids', 'actions'],
        'properties': {'scenario': {'type': 'string', 'enum': sorted(scenario_scoring.TEMPLATES)}, 'why': {'type': 'string'},
                       'evidence_ids': {'type': 'array', 'minItems': 1, 'items': {'type': 'string'}},
                       'case_ids': {'type': 'array', 'items': {'type': 'string'}},
                       'actions': {'type': 'array', 'minItems': 1, 'maxItems': 4, 'items': {'type': 'string'}}}}}}}
MALFORMED = ('Your previous reply was cut off or was not valid JSON. Reply again with one complete JSON action. For final, '
             'keep each why to one short sentence and give at most 3 short actions per item.')
LOCAL = {'seed': 42, 'chat_template_kwargs': {'enable_thinking': False}}


def remember(state, name, result):
    """What the model has legitimately seen; the final answer may only cite these."""
    if name == 'list_scenarios':
        for s in result.get('scenarios', []):
            state['scenarios'].add(s['scenario'])
            state['support'][s['scenario']] = s.get('support', {})
            state['evidence'].update(s['evidence_ids'])
            state['cases'].update(s['case_ids'])
    elif name == 'get_evidence':
        state['evidence'].update(e['id'] for e in result.get('evidence', []) if e.get('found'))
    elif name == 'search_cases':
        state['cases'].update(c['id'] for c in result.get('cases', []))


def grounding(answer, state):
    problems = []
    for item in answer.get('plan', []):
        if item['scenario'] not in state['scenarios']:
            problems.append(f"scenario {item['scenario']} was not returned by list_scenarios")
        problems += [f'evidence id {e} was never returned by a tool' for e in item['evidence_ids'] if e not in state['evidence']]
        problems += [f'case id {c} was never returned by a tool' for c in item['case_ids'] if c not in state['cases']]
        support = state['support'].get(item['scenario'], {})
        for key in scenario_scoring.TEMPLATES[item['scenario']]['needs']:   # the finding the scenario rests on (AG04)
            if support.get(key) and not set(item['evidence_ids']) & set(support[key]):
                problems.append(f"scenario {item['scenario']} rests on finding {key}; cite at least one of its evidence ids "
                                f"{support[key][:4]}, not only side details")
    return problems


def rule_plan(job_id, lang):
    """Deterministic fallback from the same tools: top scenarios, their evidence and the official advice of their cases."""
    listed = agent_tools.run('list_scenarios', {'job_id': job_id, 'limit': 2})
    plan = []
    for s in listed.get('scenarios', []):
        found = agent_tools.run('search_cases', {'scenario': s['scenario'], 'findings': s['findings'][:4], 'k': 2})
        cases = found.get('cases', [])
        plan.append({'scenario': s['scenario'], 'why': (s['title'] if lang == 'zh' else s['title_en']) + ' · ' + s['formula'],
                     'evidence_ids': s['evidence_ids'][:3], 'case_ids': [c['id'] for c in cases],
                     'actions': [c['verify'] if lang == 'zh' else c['verify_en'] for c in cases] or
                                [('先用已保存的号码联系本人核实' if lang == 'zh' else 'Call the person on a number you already saved')]})
    summary = '规则版计划（模型不可用或答案未通过校验）。' if lang == 'zh' else 'Rule-built plan (model unavailable or its answer failed checks).'
    return {'summary': summary, 'plan': plan}


def _step(run_id, n, kind, tool=None, args=None, result=None, ok=True, started=None):
    with store.tx() as db:
        db.execute('INSERT INTO agent_steps(run_id, n, kind, tool, args, result, ok, latency_ms) VALUES (?, ?, ?, ?, ?, ?, ?, ?)',
                   (run_id, n, kind, tool, json.dumps(args, ensure_ascii=False) if args is not None else None,
                    json.dumps(result, ensure_ascii=False)[:20000] if result is not None else None, int(ok),
                    round((time.perf_counter() - started) * 1000, 1) if started else None))


def _finish(run_id, status, answer, steps, error=None):
    with store.tx() as db:
        db.execute('UPDATE agent_runs SET status = ?, answer = ?, steps = ?, error = ? WHERE id = ?',
                   (status, json.dumps(answer, ensure_ascii=False) if answer else None, steps, error, run_id))


def run(job_id, lang='zh', chat=None, max_steps=MAX_STEPS):
    """{run_id, trace_id, status ok|repaired|fallback|ineligible, answer, steps}; an unexpected error marks the run 'error'."""
    run_id = store.new_id()
    with llm_gateway.trace() as trace_id:
        with store.tx() as db:
            db.execute('INSERT INTO agent_runs(id, at, trace_id, goal, job_id, status) VALUES (?, ?, ?, ?, ?, ?)',
                       (run_id, store.now(), trace_id, 'scam-prevention plan', job_id, 'running'))
        try:
            return _loop(run_id, trace_id, job_id, lang, chat or llm_gateway.chat, max_steps)
        except Exception as error:
            _finish(run_id, 'error', None, 0, f'{type(error).__name__}: {error}'[:500])
            raise


def _loop(run_id, trace_id, job_id, lang, chat, max_steps):
    task = {'goal': 'scam-prevention action plan', 'job_id': job_id, 'language': lang, 'max_steps': max_steps,
            'tools': agent_tools.describe()}
    messages = [{'role': 'system', 'content': prompts.get('agent_planner', lang)},
                {'role': 'user', 'content': json.dumps(task, ensure_ascii=False)}]
    state = {'scenarios': set(), 'evidence': set(), 'cases': set(), 'support': {}}
    repaired, n, error = False, 0, None
    while n < max_steps:
        n += 1
        started = time.perf_counter()
        try:
            reply = chat('agent_step', messages, privacy='personal', schema=ACTION, max_tokens=1200, extra=LOCAL)
        except llm_gateway.GatewayError as failure:
            error = str(failure)
            _step(run_id, n, 'model_error', result={'error': error, 'providers': failure.errors}, ok=False, started=started)
            malformed = failure.errors and all(reason.startswith(('JSONDecodeError', 'ValueError: schema')) for _, reason in failure.errors)
            if malformed and not repaired:   # the model answered but the reply was cut off or broke the format: one retry
                repaired = True
                messages.append({'role': 'user', 'content': MALFORMED})
                continue
            break
        action, args = reply['parsed']['action'], reply['parsed'].get('args') or {}
        messages.append({'role': 'assistant', 'content': reply['content']})
        if action == 'final':
            problems = llm_gateway.check(FINAL, args) or grounding(args, state)
            if not problems:
                _step(run_id, n, 'final', args=args, ok=True, started=started)
                status = 'repaired' if repaired else 'ok'
                _finish(run_id, status, args, n)
                return {'run_id': run_id, 'trace_id': trace_id, 'status': status, 'answer': args, 'steps': n}
            _step(run_id, n, 'rejected', args=args, result={'problems': problems}, ok=False, started=started)
            if repaired:
                error = 'final answer failed checks twice'
                break
            repaired = True
            messages.append({'role': 'user', 'content': 'Your final answer was rejected: ' + '; '.join(problems[:6]) +
                             '. Use only scenarios and ids that tools returned, or call a tool to get them.'})
            continue
        result = agent_tools.run(action, args)
        if 'error' not in result:
            remember(state, action, result)
        _step(run_id, n, 'tool', tool=action, args=args, result=result, ok='error' not in result, started=started)
        if action == 'list_scenarios' and result.get('eligible') is False:
            _finish(run_id, 'ineligible', None, n, result.get('reason'))
            return {'run_id': run_id, 'trace_id': trace_id, 'status': 'ineligible', 'answer': None, 'steps': n, 'reason': result.get('reason')}
        messages.append({'role': 'user', 'content': f'Tool result for {action}:\n' + json.dumps(result, ensure_ascii=False)[:4000]})
    answer = rule_plan(job_id, lang)
    _step(run_id, n + 1, 'fallback', result=answer, ok=True)
    _finish(run_id, 'fallback', answer, n, error or 'step limit reached')
    return {'run_id': run_id, 'trace_id': trace_id, 'status': 'fallback', 'answer': answer, 'steps': n, 'reason': error or 'step limit reached'}


if __name__ == '__main__':
    import argparse
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument('job_id')
    parser.add_argument('--lang', default='zh', choices=['zh', 'en'])
    args = parser.parse_args()
    print(json.dumps(run(args.job_id, args.lang), ensure_ascii=False, indent=2))
