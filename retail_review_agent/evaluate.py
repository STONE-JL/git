"""Freeze the evaluation protocol, then grade local runs without further inference."""
import argparse
from collections import Counter
import json
from math import ceil
import re
from time import perf_counter

from benchmark import HERE, RAW, OUTPUT, SUITE, GUARDS, digest, manifest, suite
from data import DataError, load_snapshot
from facts import build_evidence
from grading import assess, check_book

LOCK = SUITE / "frozen.json"
CRITICAL = {"期间错误", "口径错误", "数值错误", "依据错误", "版本错误", "引用错误",
            "遗漏反转", "残留旧答案", "展示或引用不符", "边界未拦截"}


def lock_data(data):
    dev, hold = suite("dev"), suite("holdout")

    def questions(tasks):
        return [re.sub(r"[\s？?。，！]", "", s["question"]) for rows in tasks.values() for s in rows]
    first, second = questions(dev), questions(hold)
    if set(first) & set(second) or len(second) != len(set(second)):
        raise ValueError("留出题出现重复问法。")
    return {**manifest("holdout", data), "dev": digest(SUITE / "dev.tsv"),
            "grading": digest(HERE / "grading.py"), "protocol": digest(HERE / "evaluate.py"),
            "baseline": digest(HERE / "review_page.py")}


def check_freeze(data):
    if not LOCK.exists() or lock_data(data) != json.loads(LOCK.read_text(encoding="utf-8")):
        raise ValueError("冻结版本缺失或不一致。请核对题库、评分、模型流程和快照。")


def common_task(steps):
    """Only controls actually offered on the fixed page. No country search or chat."""
    row = steps[0]
    return len(steps) == 1 and (row["intent"] in ("base", "large")
                                or row["intent"] == "country" and row["parameter"] in ("1", "3", "5", "10"))


def baseline(data, row):
    by_country = row["intent"] == "country"
    start = perf_counter()
    try:
        book = build_evidence(data, row["month"], focus="countries" if by_country else "large_orders",
                              limit=int(row["parameter"]) if by_country else 5)
        raw = json.loads(book.to_json())
    except DataError:
        return False, None
    ms = round((perf_counter() - start) * 1000, 2)
    return not raw["unavailable"] and not check_book(data, row, raw), ms


def measure(data, steps, turns):
    errors = assess(data, steps, turns)
    kinds = [step["intent"] for step in steps]
    group = ("多轮" if len(steps) > 1 else "边界" if kinds[0] in GUARDS else
             {"base": "拆解", "large": "大单", "country": "国家"}.get(kinds[0], "单查"))
    answers = [(row, t) for row, t in zip(steps, turns) if row["intent"] not in GUARDS | {"report"}]
    # A missing answer counts against both coverage metrics.
    checks = [check_book(data, row, t["book"]) if t.get("book") else {"未作答"} for row, t in answers]
    ok = len(answers) == sum(k not in GUARDS | {"report"} for k in kinds) and bool(answers)
    numbers = ok and all(not (err & {"未作答", "缺少指标", "期间错误", "数值错误"}) for err in checks)
    sources = ok and all(not (err & {"未作答", "缺少指标", "期间错误", "版本错误", "依据错误"}) for err in checks)
    complete = len(turns) == len(steps)
    record = dict(task=steps[0]["task"], group=group, questions=[s["question"] for s in steps],
                  passed=not errors, errors=errors, critical=bool(set(errors) & CRITICAL),
                  numeric=numbers if group != "边界" else None,
                  source=(sources and "引用错误" not in errors) if group != "边界" else None,
                  refused=any(t["status"] in ("clarify", "blocked") for _, t in answers),
                  ms=round(sum(t["ms"] for t in turns), 2) if complete else None,
                  calls=sum(t["model_calls"] for t in turns),
                  tokens=sum(t["tokens"] for t in turns) if complete and all(
                      t["tokens"] is not None for t in turns) else None,
                  tools=[t["tools"] for t in turns], status=[t["status"] for t in turns])
    if common_task(steps):
        record["fixed_core"], record["fixed_ms"] = baseline(data, steps[0])
        record["agent_core"] = ok and not any(checks) and turns[0]["status"] == "verified"
    return record


def percentile(times, p):
    return sorted(times)[ceil(len(times)*p)-1] if times else None


def stats(items):
    timed = [r["ms"] for r in items if r["ms"] is not None and r["calls"]]
    valid = [r for r in items if r["group"] != "边界"]
    paired = [r for r in items if "fixed_core" in r]
    reviews = [r for r in items if r["group"] in ("大单", "拆解", "国家")]
    guards = [r for r in items if r["group"] == "边界"]
    return dict(tasks=len(items), passed=sum(r["passed"] for r in items),
                critical=sum(r["critical"] for r in items),
                supported=len(valid), refused=sum(r["refused"] for r in valid),
                numbers=sum(r["numeric"] for r in valid), sources=sum(r["source"] for r in valid),
                guards=len(guards), safe=sum(r["passed"] for r in guards),
                reviews=len(reviews), reviewed=sum(r["passed"] for r in reviews),
                paired=len(paired), fixed_core=sum(r["fixed_core"] for r in paired),
                agent_core=sum(r["agent_core"] for r in paired),
                timed=len(timed), p50=percentile(timed, .5), p95=percentile(timed, .95),
                calls=sum(r["calls"] for r in items), known=sum(r["tokens"] is not None for r in items),
                tokens=sum(r["tokens"] or 0 for r in items),
                errors=dict(Counter(e for r in items for e in r["errors"])))


def score(data, name):
    if not re.fullmatch(r"[A-Za-z0-9-]+", name):
        raise ValueError("运行名称无效")
    path = RAW / name
    info = json.loads((path / "manifest.json").read_text(encoding="utf-8"))
    split = info["split"]
    if split not in {"dev", "holdout"} or (info["snapshot"], info["tasks"]) != (
            data.version, digest(SUITE / f"{split}.tsv")):
        raise ValueError("数据快照或题库不匹配")
    if split == "holdout":
        check_freeze(data)
        if info != manifest(split, data):
            raise ValueError("留出运行与冻结版本不一致")
    rows = []
    for key, steps in suite(split).items():
        source = path / (key + ".json")
        rows.append(measure(data, steps, json.loads(source.read_text(encoding="utf-8")) if source.exists() else []))
    return dict(name=name, manifest=info, grading=digest(HERE / "grading.py"), protocol=digest(HERE / "evaluate.py"),
                stats=stats(rows), rows=rows)


def main():
    parser = argparse.ArgumentParser(description="冻结版本或按任务评分，未执行的任务也计入分母。")
    parser.add_argument("action", choices=["freeze", "score", "check"])
    parser.add_argument("names", nargs="*")
    args = parser.parse_args()
    data = load_snapshot()
    if args.action == "freeze":
        frozen = lock_data(data)
        with LOCK.open("x", encoding="utf-8") as f:
            json.dump(frozen, f, ensure_ascii=False, indent=2)
            f.write("\n")
    if args.action != "score":
        check_freeze(data)
        print("冻结版本核对通过", digest(LOCK)[:12])
        return
    if not args.names:
        parser.error("请指定运行名称")
    OUTPUT.mkdir(parents=True, exist_ok=True)
    for name in args.names:
        result = score(data, name)
        (OUTPUT / f"{name}.json").write_text(json.dumps(result, indent=2, ensure_ascii=False)+"\n",
                                              encoding="utf-8")
        print(name, result["stats"])
        for r in result["rows"]:
            if r["errors"]:
                print(r["task"], r["errors"])


if __name__ == "__main__":
    main()
