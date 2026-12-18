"""ROI from real run records only (spec ROI01) -> logs/roi/roi.json and docs/ROI.md.

Sources, all produced by earlier real runs (nothing is estimated unless the field says "projection"):
  logs/talking-head-hub/showcase/**/showcase.json   end-to-end public demo runs: per-stage seconds and models
  logs/prompt-lab/runs/**/report.json               local LLM calls: prompt/completion tokens and seconds
  logs/app.db (collector/store.py)                  knowledge-base ingests, gateway traces, agent runs, judge metrics
  logs/scam-kb/eval.json                            retrieval evaluation
  collector/knowledge/prices.json                   Azure list prices with source and date
Cost lines convert measured token counts with Azure list prices: what the same calls would cost on Azure OpenAI.
"""
import glob
import hashlib
import json
import statistics
import time
from pathlib import Path

import store

ROOT = Path(__file__).resolve().parent.parent
PRICES = json.loads((ROOT / 'collector/knowledge/prices.json').read_text(encoding='utf-8'))
OUT_JSON, OUT_MD = ROOT / 'logs/roi/roi.json', ROOT / 'docs/ROI.md'
# The same frozen account material (28 text items, 5 images) measured before and after each input-compaction step;
# run ids from docs/change-records/2026-10-14-prompt-evidence-short-ids and 2026-10-15-prompt-input-compaction.
COMPACTION = [('原始输入 / original', ('bb295cf5', 'dcd8e9eb')), ('短编号 / short evidence ids', ('1ee37fb2', 'd833ff40')),
              ('紧凑 JSON + 去跟踪参数 / compact JSON, tracking stripped', ('be2b8d24', '58fb7768'))]
STAGES = ('collect', 'voice', 'video', 'detect')


def median(values):
    values = [v for v in values if isinstance(v, (int, float))]
    if not values:
        return None
    value = statistics.median(values)
    return int(value) if all(isinstance(v, int) for v in values) and value == int(value) else round(value, 1)


def usd(tokens_in, tokens_out=0, model='gpt-4.1-mini'):
    price = PRICES['items'][model]
    return tokens_in / 1e6 * price['input_per_million'] + tokens_out / 1e6 * price.get('output_per_million', 0)


def showcase_runs():
    runs = []
    for path in sorted(glob.glob(str(ROOT / 'logs/talking-head-hub/showcase/**/showcase.json'), recursive=True)):
        if '/withdrawn/' in path.replace('\\', '/'):   # runs taken off the public site are not counted
            continue
        data = json.loads(Path(path).read_text(encoding='utf-8'))
        stages = {s: (data.get(s) or {}).get('elapsed_seconds') for s in STAGES}
        if all(isinstance(v, (int, float)) for v in stages.values()):
            runs.append({'run': Path(path).parent.name, 'case': 'ray' if '/ray/' in path.replace('\\', '/') else 'self',
                         'stages': stages, 'total': round(sum(stages.values()), 1), 'video_model': (data.get('video') or {}).get('model'),
                         'collection': (data.get('collect') or {}).get('job_id'),
                         'reused_collection': bool((data.get('collect') or {}).get('stored')),   # collect time copied from the stored job
                         'detectors': ((data.get('detect') or {}).get('model') or '').split(' · ')})
    return runs


def llm_calls():
    """Prompt Lab calls. An optimizer run's report repeats the rows of its trial runs, so identical rows are counted once."""
    calls, seen = [], set()
    for path in sorted(glob.glob(str(ROOT / 'logs/prompt-lab/runs/**/report.json'), recursive=True)):
        data = json.loads(Path(path).read_text(encoding='utf-8'))
        model = data.get('model_selected') or (data.get('installation_manifest') or {}).get('model')
        run = Path(path).parent.name
        for row in data.get('rows', []):
            usage = row.get('usage') or {}
            if not usage.get('prompt_tokens'):
                continue
            key = (row.get('case_id'), row.get('repeat'), usage['prompt_tokens'], usage.get('completion_tokens'), row.get('elapsed_seconds'),
                   hashlib.sha256(str(row.get('raw_response')).encode('utf-8')).hexdigest())
            if key in seen:
                continue
            seen.add(key)
            material = hashlib.sha256(json.dumps(row.get('input'), sort_keys=True, ensure_ascii=False).encode('utf-8')).hexdigest()
            calls.append({'run': run, 'model': model, 'prompt': usage['prompt_tokens'], 'completion': usage.get('completion_tokens') or 0,
                          'seconds': row.get('elapsed_seconds'), 'material': material, 'status': row.get('status')})
    return calls


def main():
    all_runs, calls = showcase_runs(), llm_calls()
    runs = [r for r in all_runs if not r['reused_collection']]   # end to end only where the collection actually ran
    counts = sorted(len(r['detectors']) for r in runs)
    typical = next((r['detectors'] for r in runs if len(r['detectors']) == median(counts)), [])
    pipeline = {'runs': len(runs), 'runs_reusing_a_stored_collection': len(all_runs) - len(runs),
                'distinct_collections': len({r['collection'] for r in all_runs}), 'cases': sorted({r['case'] for r in runs}),
                'median_seconds': {s: median([r['stages'][s] for r in runs]) for s in STAGES},
                'median_total_seconds': median([r['total'] for r in runs]),
                'fastest_total_seconds': min((r['total'] for r in runs), default=None),
                'slowest_total_seconds': max((r['total'] for r in runs), default=None),
                'detector_counts': counts, 'typical_detectors': typical,
                'by_video_model': {m: median([r['total'] for r in runs if r['video_model'] == m]) for m in sorted({r['video_model'] for r in runs})}}
    analysis = [c for c in calls if c['prompt'] >= 3000]   # calls with full account material, not short prompt checks
    llm = {'calls': len(analysis), 'materials': len({c['material'] for c in analysis}),
           'by_model': {m: sum(1 for c in analysis if c['model'] == m) for m in sorted({c['model'] for c in analysis if c['model']})},
           'passed_checks': sum(1 for c in analysis if c['status'] == 'passed'),
           'median_prompt_tokens': median([c['prompt'] for c in analysis]), 'median_completion_tokens': median([c['completion'] for c in analysis]),
           'median_seconds_local_gpu': median([c['seconds'] for c in analysis])}
    llm['azure_usd_per_analysis'] = round(usd(llm['median_prompt_tokens'] or 0, llm['median_completion_tokens'] or 0), 5)
    llm['projection_azure_usd_per_1000_analyses'] = round(llm['azure_usd_per_analysis'] * 1000, 2)
    compaction = []
    for label, prefixes in COMPACTION:
        rows = [c for c in calls if c['run'].startswith(prefixes)]
        compaction.append({'step': label, 'calls': len(rows), 'prompt_tokens': median([c['prompt'] for c in rows]),
                           'seconds_local_gpu': median([c['seconds'] for c in rows])})
    if compaction[0]['prompt_tokens'] and compaction[-1]['prompt_tokens']:
        first, last = compaction[0]['prompt_tokens'], compaction[-1]['prompt_tokens']
        raw = [statistics.median([c['seconds'] for c in calls if c['run'].startswith(prefixes) and c['seconds']]) for _, prefixes in COMPACTION]
        saving = {'prompt_token_reduction_pct': round(100 * (1 - last / first), 1),
                  'latency_reduction_pct': round(100 * (1 - raw[-1] / raw[0]), 1),   # from unrounded medians
                  'projection_azure_input_usd_per_1000_before': round(usd(first) * 1000, 2),
                  'projection_azure_input_usd_per_1000_after': round(usd(last) * 1000, 2)}
    else:
        saving = {}
    kb_dir = ROOT / 'logs/scam-kb'
    ingests = [json.loads(row['stats']) for row in store.query('SELECT stats FROM kb_ingests ORDER BY id')]
    full = next((i for i in reversed(ingests) if i['embedded'] == i['chunks'] and i['model'] != 'none'), None)
    chunks_only = next((i for i in reversed(ingests) if i['embedded'] == i['chunks'] and i['queries_embedded'] == 0 and i['model'] != 'none'), None)
    incremental = next((i for i in reversed(ingests) if i['embedded'] == 0 and i['queries_embedded'] == 0), None)
    evaluation = json.loads((kb_dir / 'eval.json').read_text(encoding='utf-8')) if (kb_dir / 'eval.json').is_file() else None
    rag = {'full_ingest': full, 'incremental_ingest': incremental,
           'azure_usd_to_embed_corpus': round(usd(chunks_only['embed_tokens'], model='text-embedding-3-small'), 6) if chunks_only else None,
           'corpus_embed_tokens': chunks_only and chunks_only['embed_tokens'],
           'evaluation': evaluation and {k: evaluation[k] for k in ('natural', 'scenario', 'scenario_filtered', 'scenario_cited', 'search_latency', 'query_embedding_latency', 'corpus') if k in evaluation}}
    if rag['evaluation']:
        vector = rag['evaluation']['natural']['vector']
        cos = lambda values: round(statistics.median(values), 3) if values else None
        rag['cosine_separation'] = {'relevant_median': cos(vector.get('cosine_top3_relevant', [])),
                                    'other_median': cos(vector.get('cosine_top3_other', []))}
        for mode in rag['evaluation']['natural'].values():
            mode.pop('cosine_top3_relevant', None)
            mode.pop('cosine_top3_other', None)
    gateway = store.query('SELECT feature, count(*) AS calls, sum(cache_hit) AS cache_hits, sum(attempts > 1) AS retried,'
                          " sum(status = 'error') AS errors, sum(provider LIKE 'azure%') AS azure_calls,"
                          ' sum(coalesce(prompt_tokens, 0)) AS prompt_tokens, sum(coalesce(cost_usd, 0)) AS cost_usd'
                          ' FROM llm_calls GROUP BY feature ORDER BY calls DESC')
    for row in gateway:
        latencies = [r['latency_ms'] for r in store.query('SELECT latency_ms FROM llm_calls WHERE feature = ? AND cache_hit = 0'
                                                          " AND status = 'ok' AND latency_ms IS NOT NULL", (row['feature'],))]
        row['p50_ms'] = median(latencies)
    agent_runs = store.query('SELECT status, count(*) AS runs, avg(steps) AS avg_steps FROM agent_runs GROUP BY status')
    judged = {'judge_calibration': store.latest_metrics('judge_calibration')[0],
              'judge_holdout': store.latest_metrics('judge_holdout')[0],
              'judge_holdout_prompt': next((json.loads(r['details'] or '{}').get('stability', {}).get('prompt_sha') for r in store.query(
                  "SELECT details FROM eval_metrics WHERE suite = 'judge_holdout' ORDER BY id DESC LIMIT 1")), None),
              # consistency is stored with the score only since JD03 (judge stable over 3 repeats); older scores have none
              'agent_faithfulness_sessions': [{'at': r['at'], 'supported_rate': r['value'], 'consistency': r['consistency'],
                                               'prompt_sha': json.loads(r['details'] or '{}').get('prompt_sha'),
                                               'unique_statements': r['unique_statements']} for r in store.query(
                  "SELECT s.at, s.value, s.details, c.value AS consistency, u.value AS unique_statements FROM eval_metrics s "
                  "LEFT JOIN eval_metrics u ON u.run_id = s.run_id AND u.metric = 'unique_statements' LEFT JOIN eval_metrics c "
                  "ON c.run_id = s.run_id AND c.metric = 'consistency' "
                  "WHERE s.suite = 'agent_faithfulness' AND s.metric = 'supported_rate' ORDER BY s.at")]}
    report = {'generated_at': time.strftime('%Y-%m-%dT%H:%M:%SZ', time.gmtime()), 'prices': PRICES, 'pipeline': pipeline,
              'llm_account_analysis': llm, 'input_compaction': {'steps': compaction, **saving}, 'rag': rag,
              'gateway': gateway, 'agent': {'runs': agent_runs, **judged}}
    OUT_JSON.parent.mkdir(parents=True, exist_ok=True)
    OUT_JSON.write_text(json.dumps(report, ensure_ascii=False, indent=2), encoding='utf-8')
    OUT_MD.write_text(markdown(report), encoding='utf-8')
    print(markdown(report))


def markdown(r):
    p, l, c, g = r['pipeline'], r['llm_account_analysis'], r['input_compaction'], r['rag']
    minutes = lambda s: f'{s / 60:.1f}' if s else '—'
    lines = [f"# ROI：真实运行数据（{r['generated_at'][:10]} 生成）", '',
             '由 `collector/roi_report.py` 从运行记录自动生成，不手填数字。标“推算”的行是把实测 token 数按 Azure 公开单价换算，不是实际账单。样本都很小，数字说明量级，不是精确估计。', '',
             '## 端到端链路', '',
             f"{p['runs']} 次真实展示运行（{'、'.join(p['cases'])}；已撤下的不计，另有 {p['runs_reusing_a_stored_collection']} 次复用了已存的采集结果，不计入耗时；共 {p['distinct_collections']} 次独立采集）："
             f"从公开主页采集到生成伪造视频、再到多模型检测出结论，中位数 **{minutes(p['median_total_seconds'])} 分钟**（最快 {minutes(p['fastest_total_seconds'])}，最慢 {minutes(p['slowest_total_seconds'])}），中间没有人工步骤。"
             f"检测通常并用 {len(p['typical_detectors'])} 个检测器/证据源（{' · '.join(p['typical_detectors'])}；其中 C2PA 是来源凭证、Perth 是水印检查），各次分别为 {'、'.join(map(str, p['detector_counts']))} 个。", '',
             '| 阶段 | 中位耗时（秒） |', '|---|---|'] + [f"| {s} | {v} |" for s, v in p['median_seconds'].items()] + ['',
             '## 本机大模型调用（Prompt Lab 实验）', '',
             f"{l['calls']} 次去重后的本机调用（{'、'.join(f'{m} {n} 次' for m, n in l['by_model'].items())}；本机 RTX 5070 Ti Laptop），来自 {l['materials']} 份账号材料上的提示词实验，"
             f"不是线上账号分析；其中 {l['passed_checks']} 次通过全部格式检查。每次中位输入 {l['median_prompt_tokens']} token、输出 {l['median_completion_tokens']} token、耗时 {l['median_seconds_local_gpu']} 秒。",
             f"同样的 token 量在 Azure OpenAI gpt-4.1-mini 上约 **${l['azure_usd_per_analysis']}/次**，推算每 1,000 次 ${l['projection_azure_usd_per_1000_analyses']}；本机部署这部分 API 费用为 0（电费和硬件未计入），且个人资料不出本机。"
             '这里的中位输入多数是压缩前的提示词；按下一节压缩后的输入算会更低。', '',
             '## 输入压缩（同一份冻结材料）', '',
             '| 步骤 | 调用次数 | 输入 token | 本机耗时（秒） |', '|---|---|---|---|'] + [f"| {s['step']} | {s['calls']} | {s['prompt_tokens']} | {s['seconds_local_gpu']} |" for s in c['steps']]
    if c.get('prompt_token_reduction_pct') is not None:
        lines += ['', f"输入 token 减少 **{c['prompt_token_reduction_pct']}%**，本机推理耗时减少 {c['latency_reduction_pct']}%（按未取整的中位数算；每步只有 3–4 次调用，部分调用命中了模型的前缀缓存，耗时只作参考）；按 gpt-4.1-mini 输入单价推算，每 1,000 次分析的输入费用从 ${c['projection_azure_input_usd_per_1000_before']} 降到 ${c['projection_azure_input_usd_per_1000_after']}。"]
    lines += ['', '## 骗局知识库检索（RAG）', '']
    if g['full_ingest']:
        f = g['full_ingest']
        lines += [f"语料 {f['entries']} 条公开反诈资料、{f['chunks']} 个中英文块；最近一次全量入库 {f['seconds']} 秒（CPU，{f['model']}），另预计算 {f['queries_total']} 条查询向量，分析时不需要在线向量服务。"]
        if g['incremental_ingest']:
            lines += [f"内容哈希增量入库：未改动时重算 0 块，用时 {g['incremental_ingest']['seconds']} 秒。"]
        if g['azure_usd_to_embed_corpus'] is not None:
            lines += [f"同样 {f['chunks']} 块用 Azure text-embedding-3-small 向量化约 ${g['azure_usd_to_embed_corpus']}（{g['corpus_embed_tokens']} token，按 e5 分词计数换算，不含查询）。"]
    e = g['evaluation']
    if e:
        lines += ['', f"评测：{e['natural']['hybrid']['n']} 条中英文自然提问 + {e['scenario']['hybrid']['queries']} 条系统实际会发出的场景查询（由 5 类场景模板组合生成，并不独立）。"
                  f"自然提问只有 {e['natural']['hybrid']['n']} 条，Hit@1 差 1 条就是 {round(1 / e['natural']['hybrid']['n'], 3)}。", '',
                  '| 方法 | Hit@1 | Recall@3 | MRR | 场景引用 Precision@3 |', '|---|---|---|---|---|']
        lines += [f"| {m} | {e['natural'][m]['hit@1']} | {e['natural'][m]['recall@3']} | {e['natural'][m]['mrr']} | {e['scenario'][m]['precision@3']} |" for m in ('bm25', 'vector', 'hybrid')]
        if e.get('scenario_filtered'):
            f = e['scenario_filtered']
            lines += ['', f"生产路径先按骗局类型的元数据过滤、再在类型内做混合排序：场景引用 Precision@3 为 bm25 {f['bm25']['precision@3']}、vector {f['vector']['precision@3']}、"
                          f"hybrid {f['hybrid']['precision@3']}（不过滤的 hybrid 为 {e['scenario']['hybrid']['precision@3']}）。标签本身按类型定义，过滤后的提升大部分来自过滤本身，"
                          "不能算作排序算法的提升；这一行只说明类型内排序比较靠前。"]
        best = max(('bm25', 'vector', 'hybrid'), key=lambda m: e['natural'][m]['mrr'])
        best_scenario = max(('bm25', 'vector', 'hybrid'), key=lambda m: e['scenario'][m]['precision@3'] or 0)
        lines += ['', f"结论：自由提问时 {best} 最好；系统实际发出的场景查询上 {best_scenario} 最好，所以生产环境用 {best_scenario}。"
                  f"检索延迟 p50 {e['search_latency']['p50_ms']} ms（进程内，{e['search_latency'].get('samples')} 次：自然提问各 3 次，问题向量已缓存）；"
                  f"临时问题现场向量化 p50 {e['query_embedding_latency']['p50_ms']} ms（CPU，{e['query_embedding_latency'].get('samples')} 次）。"]
        sep = g.get('cosine_separation') or {}
        if sep.get('relevant_median') is not None:
            lines += [f"e5 余弦分数区分度低（前 3 名中相关结果中位 {sep['relevant_median']}，不相关 {sep['other_median']}），所以没有用余弦阈值来决定“不引用”，只引用排名靠前且有关键词或向量命中的公开案例。"]
    if r.get('gateway'):
        lines += ['', '## LLM 网关追踪（logs/app.db 的 llm_calls 表）', '', '`tool_` 开头的行是 Agent 的本地工具调用，不是模型调用。', '',
                  '| 功能 | 调用 | 缓存命中 | 重试过 | 失败 | 走 Azure | 输入 token | p50 延迟（ms，未命中缓存） | 成本（$） |', '|---|---|---|---|---|---|---|---|---|']
        lines += [f"| {g['feature']} | {g['calls']} | {g['cache_hits']} | {g['retried']} | {g['errors']} | {g['azure_calls']} | {g['prompt_tokens']} | {g['p50_ms']} | {round(g['cost_usd'], 6)} |"
                  for g in r['gateway']]
    lines += agent_lines(r.get('agent') or {})
    lines += ['', '单价来源：' + '；'.join(f"{k} {v['source']}" for k, v in r['prices']['items'].items()) + f"（{r['prices']['retrieved']} 取价）。", '']
    return '\n'.join(lines)



def agent_lines(a):
    """Agent runs and judge numbers. Quotable: the held-out judge score, and agent scores from a judge that was stable
    and ran the prompt version measured on the held-out set (stable alone is not accurate: the strict v1 was stable)."""
    if not (a.get('runs') or a.get('judge_calibration')):
        return []
    lines = ['', '## 工具调用 Agent 与 LLM 评审', '']
    if a.get('runs'):
        lines += ['Agent 运行：' + '；'.join(f"{x['status']} {x['runs']} 次（平均 {round(x['avg_steps'] or 0, 1)} 步）" for x in a['runs']) + '。']
    j, h = a.get('judge_calibration') or {}, a.get('judge_holdout') or {}
    if j:
        lines += [f"评审在调参集上（24 条合成样本，评审提示词就是对着它调的，只说明调参结果）：一致率 {j.get('accuracy')}，Cohen's kappa {j.get('kappa')}，"
                  f"抓出错误陈述的比例 {j.get('recall_unsupported')}。"]
    if h:
        lines += [f"评审在留出集上（24 条没有参与调参的合成样本，正反各半，标签待人工复核）：一致率 {h.get('accuracy')}，Cohen's kappa {h.get('kappa')}，"
                  f"抓出错误陈述的比例 {h.get('recall_unsupported')}，认出正确陈述的比例 {h.get('recall_supported')}。对外引用评审准确度时用这一行。"]
    else:
        lines += ['评审尚未在留出集上测，调参集上的数字不能当作评审的准确度对外引用。']
    sessions = a.get('agent_faithfulness_sessions') or []
    if sessions:
        lines += ['Agent 计划有据率的各次结果：' + '、'.join(
            f"{x['supported_rate']}（{x['at'][:10]}，" + (
                '评审未做稳定性检查，不作结论' if x.get('consistency') is None else
                f"评审一致率 {x['consistency']}，不作结论" if x['consistency'] != 1.0 else
                '评审稳定但提示词版本未在留出集上测过，不作结论' if not x.get('prompt_sha') or x['prompt_sha'] != a.get('judge_holdout_prompt') else
                '没有检查相同陈述的判法是否一致，不作结论' if not x.get('unique_statements') else
                '评审稳定且是留出集测过的那版提示词') + '）'
            for x in sessions) + '。只有标“评审稳定且是留出集测过的那版提示词”的结果可以引用；样本只有几次运行、十几条陈述，说明的是那一轮的情况，不是 Agent 的总体水平。']
    return lines

if __name__ == '__main__':
    main()
