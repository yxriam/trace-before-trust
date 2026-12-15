"""Regression gate: compare the latest stored metrics with baseline.json; exit 1 on any regression.

  python gate.py                            every suite in baseline.json; suites never measured here are skipped
  python gate.py --require retrieval_keyword   these suites must exist and pass (CI uses this)

baseline.json: {suite: {metric: {"min": x} | {"max": x}}}. Floors are set a little below a measured run, so noise passes
and a real drop fails; raise them when a change makes things better.
"""
import argparse
import json
import sys
from pathlib import Path

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE.parent))
import store  # noqa: E402

BASELINE = HERE / 'baseline.json'


def evaluate(baseline, required=()):
    rows, failed = [], False
    for suite, limits in baseline['suites'].items():
        values, (run_id, at) = store.latest_metrics(suite)
        if not values:
            status = 'missing' if suite in required else 'skipped'
            failed |= status == 'missing'
            rows.append((suite, '-', None, '-', status))
            continue
        for metric, limit in limits.items():
            value = values.get(metric)
            if value is None:
                ok = False
            elif 'min' in limit:
                ok = value >= limit['min']
            else:
                ok = value <= limit['max']
            failed |= not ok
            bound = f">= {limit['min']}" if 'min' in limit else f"<= {limit['max']}"
            rows.append((suite, metric, value, bound, 'pass' if ok else 'FAIL'))
    return rows, failed


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument('--require', nargs='*', default=[], help='suites that must be present')
    args = parser.parse_args(argv)
    rows, failed = evaluate(json.loads(BASELINE.read_text(encoding='utf-8')), args.require)
    width = max(len(r[1]) for r in rows) if rows else 10
    for suite, metric, value, bound, status in rows:
        shown = '-' if value is None else f'{value:.3f}'
        print(f'{status:7s} {suite:20s} {metric:{width}s} {shown:>8s}  {bound}')
    print('gate:', 'FAILED' if failed else 'passed')
    return 1 if failed else 0


if __name__ == '__main__':
    sys.exit(main())
