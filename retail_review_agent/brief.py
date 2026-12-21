"""A deterministic brief, editable in memory and auditable as plain text."""
from dataclasses import dataclass
import re

if __package__:
    from .answers import compose
    from .data import DataError
    from .facts import EvidenceBook
else:
    from answers import compose
    from data import DataError
    from facts import EvidenceBook


@dataclass(frozen=True)
class Brief:
    review_id: str
    observations: str
    hypotheses: str
    next_steps: str


def draft(book: EvidenceBook) -> Brief:
    ctx = book.context
    text, _ = compose(book)
    lines = text.removeprefix(f"【{ctx['month']}】").splitlines()
    if "F06" in book.facts and book.report["results"]["compare_large_orders"]["direction_reversed"]:
        hypothesis = "少数高金额订单的集中出现可能影响整体走势，尚不能据此认定促销有效。"
        needs = "核查高金额订单的时间和客户分布，补充促销日历、触达名单和可比对照组。"
    elif "C01" in book.facts:
        hypothesis = "地区差异可能与订单结构有关，现有国家汇总表无法分离大单影响。"
        needs = "补充带客户所在国家、交易日期和金额的订单明细，核对各地订单构成。"
    elif "F09" in book.facts:
        hypothesis = "订单构成可能与采购节奏有关，现有数据无法证明促销效果。"
        needs = "补充大额订单日期、客户类型、活动触达和对照组，再评估采购集中度与活动效果。"
    else:
        hypothesis = "现有汇总数据只能描述交易情况，变化原因待核实。"
        needs = "补齐可比较期间的订单及渠道数据，核对订单结构和退款记录。"
    return Brief(ctx["review_id"], "\n".join(lines), hypothesis, needs)


def render(book: EvidenceBook, edited: Brief) -> tuple[str, int]:
    """Whitelist whole lines within their own section. Never trust pasted citations."""
    original = draft(book)
    if original.review_id != edited.review_id:
        raise DataError("草稿与当前证据不匹配，请重新生成。")
    ctx = book.context
    period = ctx["month"]
    if ctx["previous_month"]:
        period += f"（对照 {ctx['previous_month']}）"
    header = [f"RetailPilot ｜ {period} 经营月报", "口径 · 正向交易金额（英镑）"]
    if ctx.get("focus") == "single":
        header.append("范围 · 仅本次查询的单月指标，未进行环比拆解。")
    if book.report["errors"]:
        header.append("范围 · 部分分析未完成，仅保留有依据的结果。")
        header.extend("提示 · " + msg for msg in book.report["errors"].values())
    body, refs = [], {}
    pending = 0
    for title, field in (("已观察变化", "observations"), ("待核实假设", "hypotheses"),
                         ("建议补充的数据", "next_steps")):
        allowed = set(getattr(original, field).splitlines())
        body.extend(["", title])
        for raw in getattr(edited, field).splitlines():
            line = raw.strip()
            if not line:
                continue
            if line not in allowed:
                pending += 1
                body.append("【待复核】" + line)
                continue
            if field == "observations":
                for code in re.findall(r"\[([FC]\d+)\]", line):
                    fact = book.resolve(book.facts[code].ref)
                    files = "、".join(dict.fromkeys(row["table"] for row in fact.rows))
                    refs[code] = f"[{code}] {fact.title} · {fact.ref} · {files} · {fact.filters}"
            body.append(line)
    if not refs:
        header.append("【待复核】未保留可追溯的原始事实。")
        pending += 1
    if pending:
        header.append("含待复核内容。标注行中的数字与引用未经核对。")
    sources = ["", "来源与依据", *refs.values(), f"数据快照 · {ctx['snapshot']}",
               f"口径版本 {ctx['catalog_version']} · 公式版本 {ctx['formula_version']}",
               ctx["scope"], "数据来源 · UCI Online Retail（Chen, 2015），已筛选并汇总",
               "https://doi.org/10.24432/C5BW33 · https://creativecommons.org/licenses/by/4.0/"]
    return "\n".join(header + body + sources), pending
