"""SQLite store for the collector: model-call traces, response cache, knowledge base, evaluation metrics, agent runs.

One file, logs/app.db (git-ignored). WAL journal so the API, scripts and the MCP server can read while one of them writes.
Schema changes are numbered migrations applied in order and recorded in PRAGMA user_version, so an old file upgrades
itself on first use. The SQL stays portable: BLOB -> bytea, FTS5 -> tsvector/GIN, float32 BLOB -> pgvector on Postgres.

    import store
    with store.tx() as db:
        db.execute('INSERT INTO eval_metrics(...) VALUES (...)')
    rows = store.query('SELECT feature, count(*) FROM llm_calls GROUP BY feature')
"""
import array
import os
import sqlite3
import threading
import time
import uuid
from contextlib import contextmanager
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
_lock = threading.Lock()
_migrated = set()

MIGRATIONS = [
    # 1 - traces and cache for every model call, the scam knowledge base, evaluation history, agent runs
    """
    CREATE TABLE llm_calls(
        id INTEGER PRIMARY KEY, trace_id TEXT NOT NULL, span_id TEXT NOT NULL, parent_id TEXT, at TEXT NOT NULL,
        feature TEXT NOT NULL, provider TEXT NOT NULL, model TEXT, privacy TEXT NOT NULL, status TEXT NOT NULL, error TEXT,
        attempts INTEGER NOT NULL DEFAULT 1, cache_hit INTEGER NOT NULL DEFAULT 0, queue_ms REAL,
        prompt_tokens INTEGER, completion_tokens INTEGER, latency_ms REAL, cost_usd REAL, request_sha TEXT);
    CREATE INDEX llm_calls_feature_at ON llm_calls(feature, at);
    CREATE INDEX llm_calls_trace ON llm_calls(trace_id);
    CREATE TABLE llm_cache(request_sha TEXT PRIMARY KEY, response TEXT NOT NULL, model TEXT, created REAL NOT NULL);
    CREATE TABLE kb_chunks(
        id TEXT PRIMARY KEY, entry TEXT NOT NULL, lang TEXT NOT NULL, text TEXT NOT NULL, sha TEXT NOT NULL,
        model TEXT NOT NULL, vector BLOB NOT NULL);
    CREATE INDEX kb_chunks_entry ON kb_chunks(entry);
    CREATE VIRTUAL TABLE kb_fts USING fts5(id UNINDEXED, terms);
    CREATE TABLE kb_queries(sha TEXT PRIMARY KEY, model TEXT NOT NULL, text TEXT NOT NULL, vector BLOB NOT NULL);
    CREATE TABLE kb_meta(key TEXT PRIMARY KEY, value TEXT NOT NULL);
    CREATE TABLE kb_ingests(id INTEGER PRIMARY KEY, at TEXT NOT NULL, stats TEXT NOT NULL);
    CREATE TABLE eval_metrics(
        id INTEGER PRIMARY KEY, run_id TEXT NOT NULL, at TEXT NOT NULL, suite TEXT NOT NULL, metric TEXT NOT NULL,
        value REAL NOT NULL, details TEXT);
    CREATE INDEX eval_metrics_suite ON eval_metrics(suite, metric, at);
    CREATE TABLE agent_runs(
        id TEXT PRIMARY KEY, at TEXT NOT NULL, trace_id TEXT NOT NULL, goal TEXT NOT NULL, job_id TEXT,
        status TEXT NOT NULL, steps INTEGER NOT NULL DEFAULT 0, answer TEXT, error TEXT);
    CREATE TABLE agent_steps(
        run_id TEXT NOT NULL REFERENCES agent_runs(id), n INTEGER NOT NULL, kind TEXT NOT NULL, tool TEXT, args TEXT,
        result TEXT, ok INTEGER NOT NULL, latency_ms REAL, PRIMARY KEY(run_id, n));
    """,
]


def path():
    return Path(os.environ.get('APP_DB', ROOT / 'logs' / 'app.db'))


def migrate(db):
    version = db.execute('PRAGMA user_version').fetchone()[0]
    for number, script in enumerate(MIGRATIONS[version:], version + 1):
        db.executescript(f'BEGIN; {script} PRAGMA user_version = {number}; COMMIT;')
    return len(MIGRATIONS)


def connect():
    file = path()
    file.parent.mkdir(parents=True, exist_ok=True)
    db = sqlite3.connect(file, timeout=10, isolation_level=None)   # autocommit; tx() opens explicit transactions
    db.row_factory = sqlite3.Row
    db.execute('PRAGMA busy_timeout=10000')
    db.execute('PRAGMA foreign_keys=ON')
    key = str(file.resolve())
    if key not in _migrated:
        with _lock:
            if key not in _migrated:
                # WAL is stored in the file, so switch once per process; switching on every connection needs an exclusive
                # lock that the busy handler does not always wait for, and concurrent writers then saw 'database is locked'
                db.execute('PRAGMA journal_mode=WAL')
                migrate(db)
                _migrated.add(key)
    return db


@contextmanager
def tx():
    """One short write transaction; IMMEDIATE takes the write lock up front so two writers wait instead of failing."""
    db = connect()
    try:
        db.execute('BEGIN IMMEDIATE')
        yield db
        db.execute('COMMIT')
    except BaseException:
        db.execute('ROLLBACK')
        raise
    finally:
        db.close()


def query(sql, params=()):
    db = connect()
    try:
        return [dict(row) for row in db.execute(sql, params)]
    finally:
        db.close()


def pack(vector):
    return array.array('f', vector).tobytes()


def unpack(blob):
    values = array.array('f')
    values.frombytes(blob)
    return values.tolist()


def now():
    return time.strftime('%Y-%m-%dT%H:%M:%SZ', time.gmtime())


def new_id():
    return uuid.uuid4().hex


def record_metrics(suite, metrics, run_id=None, details=None):
    """Append {metric: value} for one evaluation run; the regression gate reads the latest run per suite."""
    import json
    run_id = run_id or new_id()
    with tx() as db:
        db.executemany('INSERT INTO eval_metrics(run_id, at, suite, metric, value, details) VALUES (?, ?, ?, ?, ?, ?)',
                       [(run_id, now(), suite, name, float(value), json.dumps(details, ensure_ascii=False) if details else None)
                        for name, value in metrics.items() if value is not None])
    return run_id


def latest_metrics(suite):
    rows = query('SELECT metric, value, run_id, at FROM eval_metrics WHERE run_id = '
                 '(SELECT run_id FROM eval_metrics WHERE suite = ? ORDER BY id DESC LIMIT 1)', (suite,))
    return {row['metric']: row['value'] for row in rows}, (rows[0]['run_id'], rows[0]['at']) if rows else (None, None)
