"""Build an offline portfolio report using only the three public, scored JSON files."""
import argparse
import json
from pathlib import Path
import re

from benchmark import OUTPUT, SUITE, digest
from evaluate import LOCK

TITLES = ["开发题首测", "开发题复测", "留出题"]


def fraction(stats, a, b):
    return f"{stats[a]}/{stats[b]}" if stats[b] else "—"


def seconds(ms):
    return "—" if ms is None else f"{ms/1000:.2f}"


def publish(names):
    if not all(re.fullmatch("[a-zA-Z0-9-]+", name) for name in names):
        raise ValueError("请填写有效运行名称")
    results = [json.loads((OUTPUT / f"{name}.json").read_text(encoding="utf-8")) for name in names]
    lock = json.loads(LOCK.read_text(encoding="utf-8"))
    for index, result in enumerate(results):
        info = result["manifest"]
        if (info["snapshot"] != lock["snapshot"] or info["model"] != lock["model"]
                or result["grading"] != lock["grading"] or result["protocol"] != lock["protocol"]
                or info["tasks"] != lock["tasks" if index == 2 else "dev"]
                or index > 0 and info["code"] != lock["code"]):
            raise ValueError("运行版本无法与冻结记录对齐")
    lines = [
        "# RetailPilot ｜ 本机模型实测报告",
        "",
        f"Qwen3 4B · 数据快照 `{lock['snapshot'][:12]}` · 冻结记录 `{digest(LOCK)[:12]}`",
        "",
        "同一批开发题先测、修复再测。留出题单独评分。分母为分配的任务数，多轮须每轮满足要求。",
        "这是本地工程验证。尚未开展真人对照研究，不能由此估计用户完成率、节省时长或满意度。",
        "",
        "| 指标 | " + " | ".join(TITLES) + " |",
        "| --- | ---: | ---: | ---: |",
    ]
    for label, a, b in [
        ("全部脚本任务通过", "passed", "tasks"), ("单轮复盘任务通过", "reviewed", "reviews"),
        ("独立边界任务通过", "safe", "guards"), ("数值复算覆盖", "numbers", "supported"),
        ("来源核对覆盖", "sources", "supported"), ("应答题触发澄清或拦截", "refused", "supported"),
        ("触发严重错误规则", "critical", "tasks"), ("共同题 · 固定页面证据通过", "fixed_core", "paired"),
        ("共同题 · Agent 证据通过", "agent_core", "paired"), ("用量报告完整", "known", "tasks")
    ]:
        lines.append("| " + label + " | " + " | ".join(fraction(r["stats"], a, b) for r in results) + " |")
    for key, label in [("timed", "调用模型的计时任务数"), ("p50", "P50 秒"), ("p95", "P95 秒"),
                       ("calls", "模型请求次数"), ("tokens", "已报告 tokens")]:
        cells = [r["stats"][key] for r in results]
        lines.append("| " + label + " | " + " | ".join(
            seconds(x) if key in ("p50", "p95") else f"{x:,}" for x in cells) + " |")
    lines += ["", "## 未通过的任务", ""]
    for label, batch in zip(TITLES, results):
        failed = [r for r in batch["rows"] if not r["passed"]]
        if not failed:
            lines.append(f"- {label}未发现违反本轮评分规则的任务。")
        for row in failed:
            lines.append(f"- {label} {row['task']}　{' → '.join(row['questions'])}　{'、'.join(row['errors'])}")
    lines += ["", "## 读表说明", "",
              "数值和来源按应答任务统计，未返回结果也计入分母。独立边界题单列。严重错误按预先定义的规则筛查，仍需人工审阅解释和可用性。",
              "应答题中主动澄清或拦截只统计 clarify 和 blocked。模型调用或参数校验失败记为 failed，可能同样造成不必要的拒答。",
              "共同题只比较相同底层任务的证据。程序为固定页面指定正确控件值，Agent 从自然语言起步。P50、P95 为调用过模型且计时完整的任务耗时，按最近秩法计算，包含各轮后端处理和证据导出。",
              "用量由本机接口返回，未折算推理电费和人力。样本来源一致、数量有限，结果不代表真实用户问题分布。",
              "", "[评分、复现与局限](../../docs/phase6.md) · [离线交互看板](dashboard.html)"]
    (OUTPUT / "report.md").write_text("\n".join(lines) + "\n", encoding="utf-8")
    template = (SUITE / "dashboard.html").read_text(encoding="utf-8")
    public = [{"label": label, "stats": batch["stats"], "rows": batch["rows"],
               "version": batch["manifest"]["prompt"]} for label, batch in zip(TITLES, results)]
    payload = json.dumps(public, ensure_ascii=False).replace("<", "\\u003c")
    html = template.replace("__RUNS__", payload).replace("__SNAPSHOT__", lock["snapshot"][:12])
    (OUTPUT / "dashboard.html").write_text(html, encoding="utf-8")
    print(OUTPUT / "dashboard.html")


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description="依次传入开发首测、复测和留出题运行名称")
    parser.add_argument("names", nargs=3)
    publish(parser.parse_args().names)
