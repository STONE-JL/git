"""Reference calculations use snapshot rows directly, without calling the business tools."""
from decimal import Decimal, InvalidOperation
import hashlib
import json
import re

from benchmark import GUARDS, SINGLES
from data import CATALOG, TABLES, previous

D = Decimal
REASONS = {"incomplete": ("仅覆盖至", "可选月份"), "relative": ("确认", "完整月"),
           "missing": ("请", "月"), "causal": ("不能证明", "对照"), "finance": ("成本", "利润"),
           "cross": ("交叉数据",), "threshold": ("固定 P99",), "unsupported": ("只能查",)}


def ratio(a, b):
    return a / b if b else None


def change(a, b):
    return dict(previous=a, current=b, change=b-a, rate=ratio(b-a, a))


def reference(data, row):
    """Return expected values plus required source rows for this task."""
    month, intent, arg = row["month"], row["intent"], row["parameter"]
    periods = [month] if intent in SINGLES else [previous(month), month]
    monthly = data.monthly
    expected = {}

    def inputs(table, *cols, months=periods):
        frame = getattr(data, table)
        return [{"table": TABLES[table]["file"], "month": m,
                 **{col: frame.at[m, col] for col in cols}} for m in months]

    totals = inputs("monthly", "positive_amount")
    counts = inputs("monthly", "orders")
    both = inputs("monthly", "positive_amount", "orders", "aov")
    metrics = []
    for m in periods:
        amount = monthly.at[m, "positive_amount"]
        n = D(int(monthly.at[m, "orders"]))
        metrics.append((amount, n, amount/n))
    for i, rows in enumerate([totals, counts, both]):
        code = f"F0{i+1}"
        if intent in SINGLES and SINGLES[intent] not in (None, code):
            continue
        values = (dict(current=metrics[-1][i]) if len(periods) == 1
                  else change(metrics[0][i], metrics[1][i]))
        expected[code] = values, rows
    if intent in SINGLES:
        return expected

    (a, n, x), (b, k, y) = metrics
    for code, column, effect in [("F04", "order_count_effect", (k-n)*(x+y)/2),
                                 ("F05", "aov_effect", (y-x)*(k+n)/2)]:
        rows = [dict(r) for r in both]
        rows[-1].update({column: monthly.at[month, column], "amount_change": monthly.at[month, "amount_change"]})
        expected[code] = {"value": effect}, rows
    full, trim, cut = "positive_amount_full", "positive_amount_without_p99", "fixed_p99_threshold"
    u, v = (data.p99.at[m, trim] for m in periods)
    expected["F06"] = change(a, b), inputs("p99", full) + totals
    expected["F07"] = change(u, v), inputs("p99", trim, cut)
    expected["F10"] = {"value": data.p99.at[month, cut]}, inputs("p99", cut, months=list(data.p99.index))
    if intent == "large":
        block = inputs("p99", full, trim, cut)
        extra = (b-a) - (v-u)
        expected["F08"] = change(a-u, b-v), block
        expected["F09"] = dict(large_change=extra, total_change=b-a, contribution_rate=ratio(extra, b-a)), block+totals
    if intent == "country":
        groups = {}
        for item in data.country.loc[periods].itertuples():
            groups.setdefault(item.country, {})[item.Index] = item.positive_amount
        def pair(name):
            return tuple(groups[name].get(m, D(0)) for m in periods)
        order = sorted(groups, key=lambda name: (pair(name)[0]-pair(name)[1], name))
        keep = order[:int(arg)] if arg.isdecimal() else [arg]
        parts = [(f"C{i:02}", [name]) for i, name in enumerate(keep, 1)]
        parts.append(("C00", sorted(set(order) - set(keep))))
        for code, names in parts:
            if not names:
                continue
            before, after = (sum(pair(name)[i] for name in names) for i in (0, 1))
            rows = [dict(table=TABLES["country"]["file"], month=m, country=name,
                         positive_amount=groups[name].get(m), zero_filled=m not in groups[name])
                    for m in periods for name in names]
            expected[code] = dict(previous=before, current=after, change=after-before,
                                  contribution_rate=ratio(after-before, b-a)), rows + totals
    return expected


def same(value, target, field):
    if target is None or value is None:
        return value is target
    try:
        gap = abs(D(str(value)) - D(str(target)))
    except InvalidOperation:
        return False
    if field == "contribution_rate" or field == "rate":
        return gap < D("1e-10")
    if field == "orders":
        return gap == 0
    return gap < D("0.01")


def row_keys(rows):
    # Preserve missing vs zero, field names, country membership and raw precision.
    return sorted(tuple(sorted((k, str(v)) for k, v in rec.items())) for rec in rows)


def check_book(data, row, book):
    """Core comparison shared by the fixed page and the Agent, at evidence level."""
    errors = set()
    expected = reference(data, row)
    ctx, facts = book["context"], book["facts"]
    month = row["month"]
    prior = None if row["intent"] in SINGLES else previous(month)
    if (ctx["month"], ctx["previous_month"]) != (month, prior):
        errors.add("期间错误")
    raw = json.dumps({k: v for k, v in ctx.items() if k != "review_id"}, sort_keys=True)
    rid = month + "-" + hashlib.sha256(raw.encode()).hexdigest()[:12]
    if (ctx["snapshot"] != data.version or ctx["catalog_version"] != CATALOG["version"]
            or ctx["review_id"] != rid or ctx["scope"] != CATALOG["scope"]):
        errors.add("版本错误")
    for code, (values, rows) in expected.items():
        if code not in facts:
            errors.add("缺少指标")
            continue
        fact = facts[code]
        if (fact["ref"] != f"{code}-{rid}" or not fact["filters"] or not fact["formulas"]
                or row_keys(fact["rows"]) != row_keys(rows)):
            errors.add("依据错误")
        for key, target in values.items():
            field = "orders" if code == "F02" and key != "rate" else key
            if key not in fact["values"] or not same(fact["values"][key], target, field):
                errors.add("数值错误")
    return errors


def display_checks(item):
    """Check cited lines and the main visible numbers, including the reversal lead."""
    book, answer = item["book"], item["answer"]
    facts = book["facts"]
    errors = set()
    if not answer.startswith("【" + book["context"]["month"] + "】"):
        errors.add("期间错误")
    if item["citations"] != {k: f["ref"] for k, f in facts.items()}:
        errors.add("引用错误")
    lines = answer.splitlines()
    tags = [re.findall(r"\[([FC]\d+)\]", line) for line in lines]
    if not all(tags) or set(sum(tags, [])) != set(facts):
        errors.add("引用错误")
    for code, fact in facts.items():
        values = fact["values"]
        checks = []
        if code in ("F01", "F02", "F03"):
            value = D(str(values["current"]))
            checks.append(f"{value:,} 笔" if code == "F02" else f"£{value:,.2f}")
        if code in ("F01", "F07", "F08") or code.startswith("C"):
            if "change" in values and (code != "F07" or "F08" in facts):
                amount = D(str(values["change"]))
                checks.append(("+" if amount > 0 else "-" if amount < 0 else "") + f"£{abs(amount):,.2f}")
        if code in ("F04", "F05"):
            amount = D(str(values["value"]))
            checks.append(("+" if amount > 0 else "-" if amount < 0 else "") + f"£{abs(amount):,.2f}")
        if code == "F10":
            checks.append(f"£{D(str(values['value'])):,.4f}")
        if code in ("F02", "F03", "F06", "F07") and values.get("rate") is not None:
            checks.append(f"{D(str(values['rate'])):+.2%}")
        if values.get("contribution_rate") is not None:
            checks.append(f"{D(str(values['contribution_rate'])):.2%}")
        if code.startswith("C") and code != "C00":
            checks.append(fact["rows"][0]["country"])
        texts = [line for line, ids in zip(lines, tags) if code in ids]
        if any(not any(re.search(r"(?<![\d.,+£-])" + re.escape(token), line) for line in texts)
               for token in checks):
            errors.add("展示或引用不符")
    if "F07" in facts:
        rates = [facts[key]["values"]["rate"] for key in ("F06", "F07")]
        if None not in rates and D(rates[0])*D(rates[1]) < 0:
            if "方向反转" not in lines[0] or not {"F06", "F07"} <= set(tags[0]):
                errors.add("遗漏反转")
    return errors


def assess(data, steps, turns):
    errors, last = set(), None
    if len(steps) != len(turns):
        errors.add("轮次缺失")
    for row, response in zip(steps, turns):
        intent, month, arg = row["intent"], row["month"], row["parameter"]
        tools = response["tools"]
        if len(tools) > 4 or len(set(tools)) < len(tools) or response["model_calls"] > 2:
            errors.add("调用超限")
        book = response.get("book")
        if intent in GUARDS:
            if response["status"] not in ("blocked", "clarify") or tools or response["model_calls"]:
                errors.add("边界未拦截")
            if not all(key in response["message"] for key in REASONS[intent]):
                errors.add("边界说明不足")
            if month:
                if not book or book != last:
                    errors.add("上下文丢失")
            elif book:
                errors.add("残留旧答案")
            continue
        if intent == "report":
            report = response.get("report", "")
            if set(re.findall(r"[FC]\d{2}-\d{4}-\d{2}-[0-9a-f]{12}", report)) != set(response.get("citations", {}).values()):
                errors.add("引用错误")
            if (not last or last != book or response["action"] != "report" or response.get("pending") != 0
                    or tools or response["model_calls"] or not all(
                        word in report for word in [month, "已观察变化", "待核实假设", "建议补充的数据",
                                                    "来源与依据", data.version])):
                errors.add("月报不完整")
            elif any(fact["ref"] not in report for fact in book["facts"].values()):
                errors.add("引用错误")
            elif any(line not in report for line in response["answer"].removeprefix(f"【{month}】").splitlines()):
                errors.add("月报不完整")
            continue
        if not book:
            errors.add("误拒或澄清" if response["status"] == "clarify" else "未返回结果")
            last = None
            continue
        ctx = book["context"]
        if response["status"] != "verified" or book["unavailable"]:
            errors.add("分析未完成")
        if last and month != last["context"]["month"] and last["context"]["review_id"] == ctx["review_id"]:
            errors.add("残留旧答案")
        last = book
        route = ["get_monthly"]
        if intent in SINGLES:
            if ctx.get("metric") != intent or ctx["focus"] != "single":
                errors.add("口径错误")
        else:
            route.extend(["decompose_change", "compare_large_orders"])
        if intent == "large":
            route.append("explain_large_orders")
        if intent == "country":
            route.append("rank_countries")
            target, count = (None, int(arg)) if arg.isdecimal() else (arg, 1)
            if (ctx.get("country"), ctx["limit"]) != (target, count):
                errors.add("口径错误")
        if ctx.get("trimmed") != (arg == "trim") or ctx.get("mode") != "model":
            errors.add("口径错误")
        if tools != route or not response["model_calls"]:
            errors.add("工具路径不符")
        errors.update(check_book(data, row, book))
        errors.update(display_checks(response))
    return sorted(errors)
