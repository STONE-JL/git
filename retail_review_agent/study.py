"""Local, counterbalanced usability study. No generated participants or ratings."""
import argparse
from collections import Counter
import csv
from decimal import Decimal, InvalidOperation
import json
from random import SystemRandom
import re
from statistics import median
from uuid import uuid4

from data import HERE, load_snapshot

PROMPTS = {
    "A": "11 月增长是否全靠大单？写出全量及剔除后增速、大单贡献率和结论。",
    "B": "8 月交易额环比是否稳健？写出两种增速、大单贡献率和反转风险。",
    "C": "6 月交易额如何变化？给出金额净变化、订单量项和平均订单金额项。",
    "D": "9 月哪个国家的金额变化排名第一？写出该国变化、贡献率和其余合计变化。",
}
ARMS = ("固定复盘", "智能问数")
FIELDS = ["id", "period_scope", "numbers", "evidence", "conclusion", "severe"]
STATUSES = {"submitted", "failed", "abandoned"}


def write_new(path, columns, rows):
    with path.open("x", encoding="utf-8-sig", newline="") as f:
        writer = csv.DictWriter(f, fieldnames=columns)
        writer.writeheader()
        writer.writerows(rows)


def plan(folder, people, snapshot):
    if people < 4 or people % 4:
        raise ValueError("此平衡设计每组需要 4 个匿名席位。")
    rng = SystemRandom()
    seats = list(range(people))
    rng.shuffle(seats)
    tasks = list(PROMPTS)
    rng.shuffle(tasks)
    records = []
    for i, seat in enumerate(seats):
        for pos in range(4):
            task = tasks[(seat + pos) % 4]
            records.append(dict(id=uuid4().hex[:16], seat=f"P{i+1:03}", position=pos+1,
                                arm=ARMS[(seat + int(pos in (1, 2))) % 2], task=task,
                                prompt=PROMPTS[task]))
    folder.mkdir(exist_ok=False, parents=True)
    (folder / "assignment.json").write_text(json.dumps(dict(snapshot=snapshot, records=records),
                                                       ensure_ascii=False, indent=2), encoding="utf-8")
    write_new(folder / "sessions.csv", list(records[0]) + ["status", "seconds", "cost_cny", "submission"], records)
    return records


def indexed(path, ids):
    output = {}
    with path.open(encoding="utf-8-sig", newline="") as f:
        for row in csv.DictReader(f):
            key = row["id"]
            if key in output or key not in ids:
                raise ValueError("提交含未知或重复编号")
            output[key] = row
    return output


def number(value, key):
    try:
        n = Decimal(value)
    except InvalidOperation:
        raise ValueError(f"{key} 的耗时或费用无效") from None
    if not n.is_finite() or n < 0:
        raise ValueError(f"{key} 的耗时或费用无效")
    return n


def read_sessions(folder, snapshot):
    allocation = json.loads((folder / "assignment.json").read_text(encoding="utf-8"))
    if snapshot != allocation["snapshot"]:
        raise ValueError("快照变化，请分开研究。")
    expected = {r["id"]: r for r in allocation["records"]}
    actual = indexed(folder / "sessions.csv", expected)
    for key, item in expected.items():
        result = actual.get(key)
        if result is None or result["status"] not in STATUSES:
            raise ValueError(f"{key} 缺少状态。未结束研究不可估计完成率。")
        if any(result[k] != str(v) for k, v in item.items()):
            raise ValueError(f"{key} 分配记录变更")
        if result["status"] == "submitted" and not result["submission"].strip():
            raise ValueError(f"{key} 缺少原始提交")
        if not number(result["seconds"], key):
            raise ValueError(f"{key} 请记录到提交、失败或放弃的实际秒数")
        if result["cost_cny"]:
            number(result["cost_cny"], key)
    return actual


def blind(folder, sessions):
    tasks = []
    for k, row in sessions.items():
        if row["status"] == "submitted":
            text = row["submission"].strip()
            if text.startswith(("=", "+", "-", "@")):
                text = "'" + text
            tasks.append(dict(id=k, prompt=row["prompt"], submission=text))
    SystemRandom().shuffle(tasks)
    write_new(folder / "blind.csv", ["id", "prompt", "submission"], tasks)
    write_new(folder / "ratings.csv", FIELDS, [{"id": r["id"]} for r in tasks])
    (folder / "sealed.json").write_text(json.dumps(sessions, ensure_ascii=False), encoding="utf-8")


def summarize(folder, sessions):
    if json.loads((folder / "sealed.json").read_text(encoding="utf-8")) != sessions:
        raise ValueError("盲评后提交发生变化")
    submitted = {k for k, v in sessions.items() if v["status"] == "submitted"}
    ratings = indexed(folder / "ratings.csv", submitted)
    if set(ratings) != submitted or any(row.get(k) not in ("0", "1") for row in ratings.values() for k in FIELDS[1:]):
        raise ValueError("完整填写所有提交的 0/1 评分后再汇总。")
    result = {}
    for arm in ARMS:
        group = [r for r in sessions.values() if r["arm"] == arm]
        grades = [ratings[r["id"]] for r in group if r["id"] in ratings]
        passed = sum(all(r[k] == "1" for k in FIELDS[1:-1]) and r["severe"] == "0" for r in grades)
        cost = None
        if passed and all(r["cost_cny"] for r in group):
            cost = str(sum(Decimal(r["cost_cny"]) for r in group) / passed)
        result[arm] = dict(assigned=len(group), outcomes=dict(Counter(r["status"] for r in group)),
                          qualified=passed, completion=passed/len(group),
                          median_seconds=float(median(Decimal(r["seconds"]) for r in group)),
                          severe=sum(r["severe"] == "1" for r in grades), cny_per_qualified=cost)
    return result


def answer_key(data):
    """Keep the numerical key separate from the participants' prompts."""
    from grading import reference
    from review import gbp, percent

    lines = ["# 评分人参考值", "", f"快照 {data.version}", "", "使用全量正向交易和上月对照，金额单位为英镑。"]
    for key, month, intent in [("A", "11", "large"), ("B", "08", "large"),
                               ("C", "06", "base"), ("D", "09", "country")]:
        row = dict(month="2011-" + month, intent=intent, parameter="1" if intent == "country" else "")
        ref = reference(data, row)
        lines.extend(["", "## " + key + "　" + PROMPTS[key], ""])
        if intent == "large":
            full, trim = ref["F06"][0]["rate"], ref["F07"][0]["rate"]
            share = ref["F09"][0]["contribution_rate"]
            lines.append(f"F06 全量 {percent(full)}，F07 剔除后 {percent(trim)}，"
                         f"F09 大单贡献率 {percent(share, signed=False)}。")
            if full is not None and trim is not None and full*trim < 0:
                lines.append("应明确指出方向反转。")
        elif intent == "base":
            for code, field in [("F01", "change"), ("F04", "value"), ("F05", "value")]:
                lines.append(f"- {code} {gbp(ref[code][0][field], signed=True)}")
        else:
            top, sources = ref["C01"]
            lines.append(f"C01 {sources[0]['country']} 变化 {gbp(top['change'], signed=True)}，"
                         f"贡献率 {percent(top['contribution_rate'], signed=False)}，"
                         f"C00 其余合计变化 {gbp(ref['C00'][0]['change'], signed=True)}。")
    return "\n".join(lines) + "\n"


def main():
    parser = argparse.ArgumentParser(description="仅对真实分配和实际提交进行盲评。")
    parser.add_argument("action", choices=["plan", "blind", "summary"])
    parser.add_argument("study")
    parser.add_argument("--people", type=int, default=4)
    args = parser.parse_args()
    if not re.fullmatch("[a-zA-Z0-9-]+", args.study):
        parser.error("研究名称只能包含英文、数字和短横线")
    folder = HERE / "runtime" / "studies" / args.study
    data = load_snapshot()
    snapshot = data.version
    if args.action == "plan":
        reference = answer_key(data)
        plan(folder, args.people, snapshot)
        (folder / "key.md").write_text(reference, encoding="utf-8")
        print("空白分配表已生成", folder / "sessions.csv")
    elif args.action == "blind":
        blind(folder, read_sessions(folder, snapshot))
        print("核对提交已脱敏，仅交给评分人 blind.csv 和 ratings.csv。")
    else:
        print(json.dumps(summarize(folder, read_sessions(folder, snapshot)), ensure_ascii=False, indent=2))


if __name__ == "__main__":
    main()
