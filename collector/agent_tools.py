"""Read-only tools shared by the local agent (agent.py) and the MCP server (mcp_server.py).

Each tool has a JSON Schema for its arguments (checked before it runs) and a privacy level:
  public    only public data in and out                       e.g. search_cases
  derived   computed from an account, no collected text out   e.g. list_scenarios (keys, scores, evidence ids)
  personal  returns collected text                            e.g. get_evidence
The local agent may use every level (its model is on loopback). The MCP server exposes public + derived only unless
MCP_ALLOW_PERSONAL=1, because an MCP client usually forwards tool results to a cloud model.
search_cases takes a scam type and finding categories (enums), never free text, so a model cannot put personal data
into a retrieval query - the same privacy boundary as scam_kb.attach.
"""
import json
import re
from dataclasses import dataclass
from pathlib import Path
from typing import Callable

import account_risk
import llm_gateway
import scam_kb
import scenario_scoring

DATA = Path(__file__).resolve().parent / 'crawl-data'
JOB_ID = re.compile(r'^[a-f0-9]{32}$')
FINDINGS = sorted(scam_kb.FINDING_TEXT)


@dataclass(frozen=True)
class Tool:
    name: str
    description: str
    schema: dict
    privacy: str
    run: Callable


def _job(job_id):
    if not JOB_ID.fullmatch(job_id):
        raise ValueError('job_id must be 32 lowercase hex characters')
    path = DATA / job_id / 'job.json'
    if not path.is_file():
        raise LookupError(f'no crawl job {job_id}')
    item = json.loads(path.read_text(encoding='utf-8'))
    if item.get('kind') != 'crawl' or item.get('status') != 'done' or not item.get('result'):
        raise LookupError('the crawl job has not finished')
    return item


_reports = {}


def _report(job_id):
    """Rule analysis of a finished crawl (no model); cached per job for the life of the process."""
    if job_id not in _reports:
        _reports[job_id] = account_risk.analyze(_job(job_id)['result'])
    return _reports[job_id]


def list_jobs(limit=10):
    jobs = []
    for path in sorted(DATA.glob('*/job.json'), key=lambda p: p.stat().st_mtime, reverse=True):
        item = json.loads(path.read_text(encoding='utf-8'))
        if item.get('kind') == 'crawl' and item.get('status') == 'done':
            jobs.append({'job_id': item['id'], 'finished_at': item.get('finished_at'), 'profile': (item.get('result') or {}).get('source_url')})
        if len(jobs) >= limit:
            break
    return {'jobs': jobs}


def list_scenarios(job_id, limit=3):
    report = _report(job_id)
    scope = report.get('analysis_scope', {})
    if not scope.get('eligible'):
        return {'eligible': False, 'reason': scope.get('reason'), 'scenarios': []}
    return {'eligible': True, 'scenarios': [
        {'scenario': s['key'], 'title': s['title'], 'title_en': s['title_en'], 'score': s['score'], 'factors': s['factors'],
         'formula': scenario_scoring.formula(s), 'findings': s['findings'], 'evidence_ids': s['evidence_ids'][:6],
         'support': {key: refs[:6] for key, refs in s['support'].items()},
         'case_ids': [ref['id'] for ref in s.get('references', [])]} for s in report['scenarios'][:limit]]}


def _media_text(sample):
    """Media samples (M_ ids) carry no text; describe what was measured so the planner and the judge can read it."""
    if sample.get('kind') == 'voice':
        return f"public video or audio with about {round(sample.get('voice_seconds') or 0)} seconds of the account owner's voice"
    return f"public image with a clearly visible face (short side {sample.get('short_side')} px)"


def get_evidence(job_id, evidence_ids):
    report = _report(job_id)
    facts = {fact['id']: fact for fact in report.get('source_facts', [])}
    media = {sample['id']: sample for sample in report.get('media_samples', [])}
    out = []
    for ref in evidence_ids:
        fact, sample = facts.get(ref), media.get(ref)
        if fact:
            out.append({'id': ref, 'found': True, 'text': str(fact.get('text', ''))[:400], 'date': fact.get('date') or fact.get('published_at'),
                        'context': fact.get('context')})
        elif sample:
            out.append({'id': ref, 'found': True, 'text': _media_text(sample), 'date': sample.get('date') or None, 'context': 'public_media'})
        else:
            out.append({'id': ref, 'found': False})
    return {'evidence': out}


def search_cases(scenario, findings=(), k=3):
    engine = scam_kb.retriever()
    query = scam_kb.query_text(scenario, list(findings))
    hits = [(e, s, d) for e, s, d in engine.search(query, k=k * 2, scenario=scenario) if scam_kb.grounded(d)][:k]
    return {'query': query, 'cases': [{key: value for key, value in scam_kb.reference(engine.entries[e], s, d).items()
                                       if key in ('id', 'org', 'title', 'title_en', 'url', 'published', 'verify', 'verify_en')}
                                      for e, s, d in hits]}


JOB = {'type': 'string', 'description': 'crawl job id (32 hex characters)'}
TOOLS = {tool.name: tool for tool in [
    Tool('list_jobs', 'Recent finished crawl jobs: job id, time, profile URL.',
         {'type': 'object', 'properties': {'limit': {'type': 'integer'}}, 'additionalProperties': False}, 'derived', list_jobs),
    Tool('list_scenarios', 'Top scam scenarios for a crawled account, ranked by R = S x K x N x T x C, with the finding keys, '
         'evidence ids and public case ids behind each; support maps each finding to its own evidence ids. No collected text.',
         {'type': 'object', 'properties': {'job_id': JOB, 'limit': {'type': 'integer'}}, 'required': ['job_id'], 'additionalProperties': False},
         'derived', list_scenarios),
    Tool('get_evidence', 'Collected text, date and context for evidence ids of one account (personal data).',
         {'type': 'object', 'properties': {'job_id': JOB, 'evidence_ids': {'type': 'array', 'items': {'type': 'string'}, 'minItems': 1, 'maxItems': 6}},
          'required': ['job_id', 'evidence_ids'], 'additionalProperties': False}, 'personal', get_evidence),
    Tool('search_cases', 'Public scam cases from regulators, banks and police for one scam type and finding categories, '
         'with the official advice. Arguments are categories only.',
         {'type': 'object', 'properties': {
             'scenario': {'type': 'string', 'enum': sorted(scenario_scoring.TEMPLATES)},
             'findings': {'type': 'array', 'items': {'type': 'string', 'enum': FINDINGS}, 'maxItems': 4},
             'k': {'type': 'integer'}}, 'required': ['scenario'], 'additionalProperties': False}, 'public', search_cases),
]}


def describe(levels=('public', 'derived', 'personal')):
    """Tool list for a prompt: name, privacy, description, argument schema."""
    return [{'name': t.name, 'description': t.description, 'privacy': t.privacy, 'arguments': t.schema}
            for t in TOOLS.values() if t.privacy in levels]


def run(name, args, levels=('public', 'derived', 'personal')):
    """Validate and run one tool; returns its result or {'error': ...}. Unknown, disallowed or malformed calls never run."""
    tool = TOOLS.get(name)
    if tool is None or tool.privacy not in levels:
        return {'error': f'unknown or unavailable tool {name!r}; available: {[t.name for t in TOOLS.values() if t.privacy in levels]}'}
    problems = llm_gateway.check(tool.schema, args if isinstance(args, dict) else None)
    if problems:
        return {'error': 'invalid arguments: ' + '; '.join(problems[:4])}
    try:
        with llm_gateway.traced('tool_' + name, 'local-tool', 'public' if tool.privacy == 'public' else 'personal'):
            return tool.run(**args)
    except (ValueError, LookupError, scam_kb.KBError) as error:
        return {'error': f'{type(error).__name__}: {error}'}
