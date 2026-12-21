"""Evidence for local reviews and single-turn queries. Short labels are local to one book."""
from dataclasses import asdict, dataclass
from decimal import Decimal
import hashlib
import json

if __package__:
    from .data import CATALOG, TABLES, DataError, Snapshot, check_amount, previous
    from .review import country_rows, review_month
else:
    from data import CATALOG, TABLES, DataError, Snapshot, check_amount, previous
    from review import country_rows, review_month


@dataclass(frozen=True)
class Fact:
    ref: str
    title: str
    unit: str
    tool: str
    filters: str
    values: dict
    formulas: list[str]
    rows: list[dict]


@dataclass
class EvidenceBook:
    context: dict
    report: dict
    facts: dict[str, Fact]

    def resolve(self, ref: str) -> Fact:
        """Only accept a full ID issued for this exact review."""
        for fact in self.facts.values():
            if fact.ref == ref:
                return fact
        raise DataError("该引用不属于当前复盘，请从当前月份的依据中重新选择。")

    def to_json(self) -> str:
        return json.dumps({
            "context": self.context,
            "facts": {code: asdict(fact) for code, fact in self.facts.items()},
            "unavailable": self.report["errors"],
        }, ensure_ascii=False, indent=2, default=str, allow_nan=False)


def _inputs(snapshot, table, months, fields):
    frame = getattr(snapshot, table)
    return [{"table": TABLES[table]["file"], "month": m,
             **{field: int(frame.at[m, field]) if field == "orders" else frame.at[m, field]
                for field in fields}} for m in months]


def _number(value):
    """Display rounding only. Raw rows and numeric values keep their original precision."""
    return f"{value:,}" if isinstance(value, int) else f"{value:,.2f}"


def _delta_steps(pair):
    before, after = pair["previous"], pair["current"]
    if before is None or after is None:
        return ["有一期没有可用值，暂停计算变化与环比。"]
    steps = [f"变化 = 本期 − 上期 = {_number(after)} − {_number(before)} = {_number(pair['change'])}"]
    if before == 0:
        steps.append("上期为零，不计算环比。")
    else:
        steps.append(f"环比 = 变化 ÷ 上期 = {_number(pair['change'])} ÷ {_number(before)} ≈ {pair['rate']:.2%}")
    return steps


def _share_step(delta, total, share):
    if total == 0:
        return "全量净变化为零，贡献率无定义。"
    return f"贡献率 = 分组变化 ÷ 全量净变化 = {_number(delta)} ÷ {_number(total)} ≈ {share:.2%}"


def _monthly(snapshot, periods, results, add):
    current = results["get_monthly"]
    split = results.get("decompose_change")
    for code, column, metric in (("F01", "positive_amount", "amount"),
                                 ("F02", "orders", "orders"), ("F03", "aov", "aov")):
        if column not in current:
            continue  # A single-metric query must not manufacture the other two facts.
        label, _, unit, meaning = TABLES["monthly"]["metrics"][column]
        fields = ["positive_amount", "orders", "aov"] if column == "aov" else [column]
        rows = _inputs(snapshot, "monthly", periods if split else periods[-1:], fields)
        steps = [meaning]
        if column == "aov":
            for row in rows:
                if row["orders"]:
                    steps.append(f"{row['month']} · {_number(row['positive_amount'])} ÷ {row['orders']:,} ≈ {_number(row['aov'])}")
        if split:
            values = split[metric]
            steps += _delta_steps(values)
        else:
            values = {"current": current[column]}
        add(code, label, unit, "decompose_change" if split else "get_monthly",
            "全量正向交易", values, steps, rows)

    if not split or split["order_count_effect"] is None:
        return
    counts, averages = split["orders"], split["aov"]
    for code, key, label, diff, mean in (
        ("F04", "order_count_effect", "订单量项", counts, averages),
        ("F05", "aov_effect", "平均订单金额项", averages, counts),
    ):
        rows = _inputs(snapshot, "monthly", periods, ["orders", "aov", "positive_amount"])
        last = rows[-1]
        last[key] = snapshot.monthly.at[periods[-1], key]
        last["amount_change"] = snapshot.monthly.at[periods[-1], "amount_change"]
        steps = [
            TABLES["monthly"]["metrics"][key][3],
            f"({_number(diff['current'])} − {_number(diff['previous'])}) × "
            f"({_number(mean['previous'])} + {_number(mean['current'])}) ÷ 2 ≈ {_number(split[key])}",
            f"对账 · 订单量项 + 平均订单金额项 ≈ 金额变化 {_number(split['amount_change'])}，误差小于 £0.01。",
        ]
        add(code, label, "£", "decompose_change", "全量正向交易 · 两期均值分解",
            {"value": split[key], "source_value": last[key]}, steps, rows)


def _large_orders(snapshot, periods, results, add):
    comp = results.get("compare_large_orders")
    if not comp:
        return
    threshold = comp["fixed_p99_threshold"]
    full, ordinary = comp["full"], comp["without_p99"]
    full_col, trim_col = "positive_amount_full", "positive_amount_without_p99"
    threshold_col = "fixed_p99_threshold"
    base_rows = _inputs(snapshot, "monthly", periods, ["positive_amount"])
    fields = [full_col, trim_col, threshold_col]
    pairs = _inputs(snapshot, "p99", periods, fields)
    add("F06", "全量金额对照", "£", "compare_large_orders", "全量正向交易",
        full, _delta_steps(full) + ["两期全量金额及其变化均与月表对账。"],
        _inputs(snapshot, "p99", periods, [full_col]) + base_rows)
    add("F07", "剔除大单后金额对照", "£", "compare_large_orders",
        f"两期均保留订单金额 ≤ 固定 P99 的记录（约 £{threshold:,.4f}）", ordinary, _delta_steps(ordinary),
        _inputs(snapshot, "p99", periods, [trim_col, threshold_col]))
    add("F10", "固定 P99 阈值", "£", "compare_large_orders",
        f"{snapshot.expected[0]} 至 {snapshot.expected[-1]} 全期正向订单",
        {"value": threshold},
        ["取上游全期订单金额的第 99 百分位。核对已接入各月的阈值相同，不按月重新取分位数。",
         "本地只有汇总表，不能从订单明细重新估计分位数。"],
        _inputs(snapshot, "p99", list(snapshot.p99.index), [threshold_col]))
    if not (explanation := results.get("explain_large_orders")):
        return
    large = explanation["large_orders"]
    rules = f"两期均取订单金额超过固定 P99（约 £{threshold:,.4f}）的订单"
    steps = ["大单组金额 = 全量金额 − 剔除大单后金额"]
    for m, k in zip(periods, ("previous", "current")):
        steps.append(f"{m} · {_number(full[k])} − {_number(ordinary[k])} = {_number(large[k])}")
    change_steps = steps + _delta_steps(large)
    add("F08", "大单组金额变化", "£", "explain_large_orders", rules, large, change_steps, pairs)
    share = explanation["contribution_rate"]
    add("F09", "大单对净变化的贡献率", "%", "explain_large_orders", rules,
        {"large_change": large["change"], "total_change": full["change"], "contribution_rate": share},
        steps + [
            f"大单净变化 = {_number(large['current'])} − {_number(large['previous'])} = {_number(large['change'])}",
            f"全量净变化 = {_number(full['current'])} − {_number(full['previous'])} = {_number(full['change'])}",
            _share_step(large["change"], full["change"], share),
        ], pairs + base_rows)


def _countries(snapshot, periods, ranking, add):
    amounts = {}
    for month in periods:
        rows = snapshot.country.loc[[month]]
        amounts[month] = dict(zip(rows.country, rows.positive_amount))
    names = amounts[periods[0]].keys() | amounts[periods[1]].keys()
    shown = {item["country"] for item in ranking["countries"]}
    totals = _inputs(snapshot, "monthly", periods, ["positive_amount"])
    total = ranking["amount_change"]
    for i, item in enumerate(country_rows(ranking), 1):
        remainder = "count" in item
        members = sorted(names - shown) if remainder else [item["country"]]
        rows = []
        for month, side in zip(periods, ("previous", "current")):
            subtotal = Decimal(0)
            for country in members:
                value = amounts[month].get(country)
                rows.append({"table": TABLES["country"]["file"], "month": month, "country": country,
                             "positive_amount": value, "zero_filled": value is None})
                if value is not None:
                    subtotal += value
            check_amount(subtotal, item[side], "国家证据分组与工具金额")
        steps = [
            f"按国家对齐两期，分别汇总组内 {len(members)} 个国家或地区。",
            f"变化 = {_number(item['current'])} − {_number(item['previous'])} = {_number(item['change'])}",
            f"全量净变化 = {_number(totals[1]['positive_amount'])} − "
            f"{_number(totals[0]['positive_amount'])} = {_number(total)}",
            _share_step(item["change"], total, item["contribution_rate"]),
        ]
        if any(r["zero_filled"] for r in rows):
            steps.append("已先核对两月国家合计。标记“补零”的国家当月无源行，按 0 参与计算。")
        if target := ranking.get("country_filter"):
            criteria = f"全量正向交易 · {target}" + (" 以外的地区" if remainder else "")
        else:
            criteria = f"全量正向交易 · 按金额变化降序 · 前 {ranking['limit']} 名"
            criteria += "以外的地区" if remainder else f" · 第 {i} 名"
        add("C00" if remainder else f"C{i:02}", f"{item['country']} · 金额贡献", "£",
            "rank_countries", criteria,
            {key: item[key] for key in ("previous", "current", "change", "contribution_rate")},
            steps, rows + totals)


def build_evidence(snapshot: Snapshot, month: str, *, focus="large_orders", limit=5) -> EvidenceBook:
    """Run one fixed review and bind all facts to its exact input context."""
    report = review_month(month, snapshot=snapshot, focus=focus, limit=limit)
    return evidence_from_report(snapshot, report, focus=focus, limit=limit)


def evidence_from_report(snapshot: Snapshot, report: dict, *, focus: str, limit=None,
                         mode="review", metric=None, trimmed=False) -> EvidenceBook:
    """Bind the completed tool calls without rerunning them or filling failed steps."""
    month = report["month"]
    periods = [month] if focus == "single" else snapshot.period(month)
    results = report["results"]
    if not results.get("get_monthly") or not set(results) <= {
        "get_monthly", "decompose_change", "compare_large_orders",
        "explain_large_orders", "rank_countries",
    }:
        raise DataError("工具结果不完整或超出支持范围。")
    if "rank_countries" in results and (focus != "countries" or results["rank_countries"]["limit"] != limit):
        raise DataError("国家排名数量或范围与本次请求不同。")
    if "explain_large_orders" in results and (focus != "large_orders" or "compare_large_orders" not in results):
        raise DataError("大单补查缺少匹配的两期对照。")
    if focus == "single" and set(results) != {"get_monthly"}:
        raise DataError("单月查数不能包含其他工具的结果。")
    context = {
        "month": month, "previous_month": periods[0] if len(periods) == 2 else None,
        "focus": focus, "limit": limit if focus == "countries" else None,
        "snapshot": snapshot.version, "catalog_version": CATALOG["version"],
        "scope": CATALOG["scope"], "formula_version": "1.0",
        "units": "金额 GBP，订单数为笔，环比与贡献率用小数表示。空值表示无依据或不适用。",
        "format": "公式中的金额仅供阅读，复算请使用 rows 原值。zero_filled 为真表示该月无此国家的源行。",
        "source_keys": {spec["file"]: spec["key"] for spec in TABLES.values()},
    }
    if mode != "review":
        context.update(mode=mode, metric=metric, trimmed=trimmed, tools=list(results),
                       country=results.get("rank_countries", {}).get("country_filter"))
    digest = hashlib.sha256(json.dumps(context, sort_keys=True).encode()).hexdigest()[:12]
    context["review_id"] = f"{month}-{digest}"
    facts = {}

    def add(code, title, unit, tool, filters, values, formulas, rows):
        result = results[tool]
        if (result["tool"] != tool or result["snapshot"] != snapshot.version or result["month"] != month
                or result["catalog_version"] != CATALOG["version"]
                or result["scope"] != "positive_transactions"
                or (tool != "get_monthly" and result["previous_month"] != previous(month))):
            raise DataError("工具结果的期间、口径或版本与当前复盘不同，已停止引用。")
        if not rows:
            raise DataError("缺少能支持该结论的原值。")
        for row in rows:
            table = row["table"]
            fields = set(row) - {"table", "month", "zero_filled"}
            if (table not in result["sources"] or not fields.issubset(result["sources"][table])
                    or not set(context["source_keys"][table]).issubset(row)
                    or (code != "F10" and row["month"] not in periods)):
                raise DataError("来源表、字段或行键与当前工具不一致。")
        ref = f"{code}-{context['review_id']}"
        facts[code] = Fact(ref, title, unit, tool, filters, values, formulas, rows)

    monthly = results["get_monthly"]
    fields = {k for k in ("positive_amount", "orders", "aov") if k in monthly}
    expected = {metric} if metric and metric != "all" else {"positive_amount", "orders", "aov"}
    if (fields != expected or monthly["snapshot"] != snapshot.version or monthly["month"] != month
            or monthly["tool"] != "get_monthly" or monthly["catalog_version"] != CATALOG["version"]
            or monthly["scope"] != "positive_transactions"
            or any(monthly[k] != snapshot.monthly.at[month, k] for k in fields)):
        raise DataError("单月指标或来源与当前快照不符。")
    _monthly(snapshot, periods, results, add)
    _large_orders(snapshot, periods, results, add)
    if "rank_countries" in results:
        _countries(snapshot, periods, results["rank_countries"], add)
    return EvidenceBook(context, report, facts)
