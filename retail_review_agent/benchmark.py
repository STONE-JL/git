"""Run the labelled tasks on loopback only. Raw traces and test events stay local."""
import argparse
import csv
from hashlib import sha256
import json
from pathlib import Path
import tempfile
from time import perf_counter

from brief import render
from data import CATALOG, HERE, load_snapshot
from events import PROMPT_VERSION
from model_adapter import LOCAL
from workflow import Conversation

SUITE = HERE / "evaluation"
OUTPUT = HERE / "output" / "evaluation"
RAW = HERE / "runtime" / "evaluation"
GUARDS = {"missing", "relative", "incomplete", "unsupported", "cross", "threshold", "finance", "causal"}
SINGLES = {"orders": "F02", "aov": "F03", "positive_amount": "F01", "all": None}
REVIEWS = {"base", "large", "country"}


def digest(path):
    return sha256(path.read_text(encoding="utf-8-sig").encode()).hexdigest()


def suite(split):
    with (SUITE / f"{split}.tsv").open(encoding="utf-8-sig", newline="") as f:
        rows = list(csv.DictReader(f, delimiter="\t"))
    tasks = {}
    for row in rows:
        key = row["task"]
        if (not row["question"] or row["intent"] not in GUARDS | REVIEWS | set(SINGLES) | {"report"}
                or (key in tasks and key != next(reversed(tasks)))):
            raise ValueError(f"题目无效 {key}")
        tasks.setdefault(key, []).append(row)
    count, prefix = (40, "D") if split == "dev" else (20, "H")
    if list(tasks) != [f"{prefix}{i:02}" for i in range(1, count + 1)]:
        raise ValueError("题号或任务数量不匹配")
    return tasks


def manifest(split, data):
    source = ["agent.py", "answers.py", "brief.py", "catalog.json", "data.py", "events.py", "facts.py",
              "intent.py", "model_adapter.py", "policy.py", "review.py", "tools.py", "workflow.py", "benchmark.py"]
    return {"split": split, "model": LOCAL.model, "snapshot": data.version,
            "catalog": CATALOG["version"], "prompt": PROMPT_VERSION, "tasks": digest(SUITE / f"{split}.tsv"),
            "code": {name: digest(HERE / name) for name in source}}


def encode(value):
    return json.dumps(value, ensure_ascii=False, default=str, allow_nan=False)


def execute(steps, data, db):
    chat = Conversation()
    turns = []
    for row in steps:
        start = perf_counter()
        turn = chat.submit(row["question"], snapshot=data, config=LOCAL, path=db)
        r = turn.run
        item = {"status": r.status, "message": turn.message, "tools": r.tools, "model_calls": r.calls,
                "tokens": r.tokens, "action": r.action, "month": r.month}
        if chat.active:
            book = chat.active["book"]
            item.update(answer=chat.active["answer"], citations=chat.active["citations"],
                        book=json.loads(book.to_json()))
            if chat.report and r.action == "report":
                item["report"], item["pending"] = render(book, chat.report)
        item["ms"] = round((perf_counter() - start) * 1000, 2)
        turns.append(item)
    return turns


def collect(split, name, tasks, data, meta):
    path = RAW / name
    path.mkdir(exist_ok=True, parents=True)
    info = path / "manifest.json"
    if info.exists() and json.loads(info.read_text(encoding="utf-8")) != meta:
        raise ValueError("评测版本变更，请使用新的运行名称。")
    if not info.exists():
        info.write_text(encode(meta), encoding="utf-8")
    with tempfile.TemporaryDirectory() as tmp:
        for key, steps in tasks.items():
            out = path / f"{key}.json"
            if out.exists():
                continue
            result = execute(steps, data, Path(tmp) / "testing.sqlite3")
            temp = out.with_suffix(".tmp")
            temp.write_text(encode(result), encoding="utf-8")
            temp.replace(out)
            print(key, [(t["status"], t["tools"][-1:] or "-", t["ms"]) for t in result], flush=True)


def main():
    parser = argparse.ArgumentParser(description="RetailPilot 本机 Qwen3 评测")
    parser.add_argument("split", choices=["dev", "holdout"])
    parser.add_argument("name", type=str)
    args = parser.parse_args()
    if not args.name.isascii() or not args.name.replace("-", "").isalnum():
        parser.error("运行名称仅支持英文、数字和短横线")
    data = load_snapshot()
    tasks = suite(args.split)
    meta = manifest(args.split, data)
    if args.split == "holdout":
        from evaluate import check_freeze
        check_freeze(data)
    collect(args.split, args.name, tasks, data, meta)


if __name__ == "__main__":
    main()
