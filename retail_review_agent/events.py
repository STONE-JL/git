"""Anonymous turn metrics. No user text, answers, source rows or credentials on disk."""
from contextlib import closing, contextmanager
from contextvars import ContextVar
from dataclasses import dataclass, field
from functools import wraps
import json
from pathlib import Path
import sqlite3
from time import perf_counter
from uuid import uuid4

DB_PATH = Path(__file__).with_name("runtime") / "review.sqlite3"
FEEDBACK = ("有帮助", "数字有误", "依据不符", "未回答问题")
PROMPT_VERSION = "route-6.0"
_CURRENT = ContextVar("retailpilot_run", default=None)


@dataclass
class Run:
    task_id: str
    mode: str
    snapshot: str
    catalog: str
    event_id: str = field(default_factory=lambda: uuid4().hex)
    action: str = "query"
    status: str = "failed"
    month: str | None = None
    tools: list[str] = field(default_factory=list)
    calls: int = 0
    tokens: int | None = 0
    elapsed_ms: int = 0
    saved: bool = False

    def usage(self, data):
        usage = data.get("usage") if isinstance(data, dict) else None
        total = usage.get("total_tokens") if isinstance(usage, dict) else None
        if type(total) is not int or not 0 <= total < 2**31:
            self.tokens = None
        elif self.tokens is not None:
            self.tokens += total


def current_run():
    return _CURRENT.get()


def track_tool(fn):
    @wraps(fn)
    def wrapped(*args, **kwargs):
        run = current_run()
        if run is not None:
            if len(run.tools) >= 4 or fn.__name__ in run.tools:
                raise BudgetError("本轮工具重复或达到上限，已停止执行。")
            run.tools.append(fn.__name__)
        return fn(*args, **kwargs)
    return wrapped


class BudgetError(Exception):
    pass


def _save(run, path):
    path.parent.mkdir(parents=True, exist_ok=True)
    with closing(sqlite3.connect(path, timeout=1)) as db, db:
        db.execute("""CREATE TABLE IF NOT EXISTS turns (
            event_id TEXT PRIMARY KEY, task_id TEXT NOT NULL, created_utc TEXT DEFAULT CURRENT_TIMESTAMP,
            mode TEXT, action TEXT, month TEXT, snapshot TEXT, catalog TEXT, prompt_version TEXT,
            tools TEXT, model_calls INTEGER, total_tokens INTEGER, elapsed_ms INTEGER,
            status TEXT, feedback TEXT)""")
        db.execute("""INSERT INTO turns
            (event_id, task_id, mode, action, month, snapshot, catalog, prompt_version,
             tools, model_calls, total_tokens, elapsed_ms, status)
            VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)""",
            (run.event_id, run.task_id, run.mode, run.action, run.month, run.snapshot, run.catalog,
             PROMPT_VERSION, json.dumps(run.tools), run.calls, run.tokens, run.elapsed_ms, run.status))


@contextmanager
def measure(run, path=None):
    token = _CURRENT.set(run)
    start = perf_counter()
    try:
        yield run
    finally:
        _CURRENT.reset(token)
        run.elapsed_ms = round((perf_counter() - start) * 1000)
        try:
            _save(run, path or DB_PATH)
            run.saved = True
        except (sqlite3.Error, OSError):
            # A read-only or busy log should not hide a valid analysis.
            run.saved = False


def feedback(run, value, path=None):
    if value not in FEEDBACK or not run.saved:
        return False
    try:
        with closing(sqlite3.connect(path or DB_PATH, timeout=1)) as db, db:
            update = db.execute("UPDATE turns SET feedback=? WHERE event_id=? AND task_id=?",
                                (value, run.event_id, run.task_id))
            return update.rowcount == 1
    except (sqlite3.Error, OSError):
        return False
