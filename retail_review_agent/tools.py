"""RetailPilot 的五个只读业务工具。snapshot 由调用方注入，缺省时读取本地文件。"""
from decimal import Decimal

if __package__:
    from .events import track_tool
    from .data import CATALOG, TABLES, DataError, Snapshot, check_amount, check_country, load_snapshot
    from .policy import monthly_fields, movement, ratio, require_country_scope, require_month, require_pair, reversal
else:
    from events import track_tool
    from data import CATALOG, TABLES, DataError, Snapshot, check_amount, check_country, load_snapshot
    from policy import monthly_fields, movement, ratio, require_country_scope, require_month, require_pair, reversal

P99_FIELDS = ("positive_amount_full", "positive_amount_without_p99", "fixed_p99_threshold")


def _result(snapshot, tool, month, prior, sources, **values):
    """保留数据版本、时间键、字段和原始精度。UI 与模型适配层不重新计算。"""
    return {
        "tool": tool, "month": month, "previous_month": prior,
        "snapshot": snapshot.version, "catalog_version": CATALOG["version"],
        "currency": "GBP", "scope": "positive_transactions",
        "sources": {TABLES[key]["file"]: list(fields) for key, fields in sources.items()},
        **values,
    }


@track_tool
def get_monthly(month: str, *, metric: str | None = None, snapshot: Snapshot | None = None) -> dict:
    """查询一个完整月，订单数按不同发票号计。"""
    data = snapshot or load_snapshot()
    require_month(data, month)
    fields = monthly_fields(metric)
    row = data.monthly.loc[month]
    values = {key: int(row[key]) if key == "orders" else row[key] for key in fields}
    # AOV can be verified from both inputs, even if only the average was requested.
    source_fields = monthly_fields(None) if "aov" in fields else fields
    return _result(data, "get_monthly", month, None, {"monthly": source_fields}, **values)


@track_tool
def decompose_change(month: str, *, snapshot: Snapshot | None = None) -> dict:
    """用两期均值对称分解金额变化，逐项核对上游拆解。"""
    data = snapshot or load_snapshot()
    prior = require_pair(data, month)
    before, after = data.monthly.loc[prior], data.monthly.loc[month]
    amount = movement(before.positive_amount, after.positive_amount)
    orders = movement(int(before.orders), int(after.orders))
    aov = movement(before.aov, after.aov)
    change = amount["change"]
    if after.amount_change is None:
        raise DataError(f"{month} 缺少 amount_change，无法核对变化拆解。")
    check_amount(change, after.amount_change, "复算金额变化与月表")
    n_effect = a_effect = None
    if aov["change"] is not None:
        n_effect = orders["change"] * (before.aov + after.aov) / 2
        a_effect = aov["change"] * (orders["previous"] + orders["current"]) / 2
        for field, calculated in (("order_count_effect", n_effect), ("aov_effect", a_effect)):
            if after[field] is None:
                raise DataError(f"{month} 缺少 {field}，无法核对变化拆解。")
            check_amount(calculated, after[field], f"{month} {field} 复算值与月表")
        check_amount(n_effect + a_effect, change, "两项复算合计与实际金额变化")
        check_amount(after.order_count_effect + after.aov_effect, change, "月表两项合计与实际金额变化")
    fields = (*monthly_fields(None), "amount_change", "order_count_effect", "aov_effect")
    return _result(data, "decompose_change", month, prior, {"monthly": fields},
                   amount=amount, orders=orders, aov=aov, amount_change=change,
                   order_count_effect=n_effect, aov_effect=a_effect)


def _p99_pair(data, month):
    prior = require_pair(data, month, "p99")
    before, after = data.p99.loc[prior], data.p99.loc[month]
    if before.fixed_p99_threshold != after.fixed_p99_threshold or after.fixed_p99_threshold <= 0:
        raise DataError("两期没有使用同一个有效的大单阈值。")
    full = movement(before.positive_amount_full, after.positive_amount_full)
    ordinary = movement(before.positive_amount_without_p99, after.positive_amount_without_p99)
    change = data.monthly.at[month, "positive_amount"] - data.monthly.at[prior, "positive_amount"]
    check_amount(full["change"], change, "大单对照表与月表的全量金额变化")
    return prior, after.fixed_p99_threshold, full, ordinary


@track_tool
def compare_large_orders(month: str, *, snapshot: Snapshot | None = None) -> dict:
    """比较两期全量与去除超过固定 P99 的订单后的金额变化。"""
    data = snapshot or load_snapshot()
    prior, threshold, full, ordinary = _p99_pair(data, month)
    return _result(data, "compare_large_orders", month, prior,
                   {"p99": P99_FIELDS, "monthly": ("positive_amount",)},
                   fixed_p99_threshold=threshold, full=full, without_p99=ordinary,
                   direction_reversed=reversal(full["rate"], ordinary["rate"]))


@track_tool
def explain_large_orders(month: str, *, snapshot: Snapshot | None = None) -> dict:
    """分别求出两期大单金额，再算大单组对全量净变化的贡献率。"""
    data = snapshot or load_snapshot()
    prior, threshold, full, ordinary = _p99_pair(data, month)
    large = movement(full["previous"] - ordinary["previous"], full["current"] - ordinary["current"])
    check_amount(large["change"] + ordinary["change"], full["change"], "两组订单变化合计与全量变化")
    return _result(data, "explain_large_orders", month, prior,
                   {"p99": P99_FIELDS, "monthly": ("positive_amount",)},
                   fixed_p99_threshold=threshold, full=full, without_p99=ordinary,
                   large_orders=large, contribution_rate=ratio(large["change"], full["change"]))


@track_tool
def rank_countries(month: str, limit: int = 5, *, scope: str = "all", country_filter: str | None = None,
                   snapshot: Snapshot | None = None) -> dict:
    """按金额净变化从高到低排列。剩余国家独立汇总，不能用倒挤的差额代替。"""
    require_country_scope(scope, limit)
    data = snapshot or load_snapshot()
    prior = require_pair(data, month, "country")
    amounts = {}
    for key in (prior, month):
        rows = data.country.loc[[key]]
        # 先确认每期完整，再对单边没有交易的国家补零。
        check_country(rows, data.monthly.loc[key])
        if not rows.country.is_unique:
            raise DataError(f"{key} 存在重复的国家记录。")
        amounts[key] = rows.set_index("country").positive_amount.to_dict()

    total = data.monthly.at[month, "positive_amount"] - data.monthly.at[prior, "positive_amount"]
    zero = Decimal(0)

    def entry(country, before, after):
        delta = after - before
        return {"country": country, "previous": before, "current": after,
                "change": delta, "contribution_rate": ratio(delta, total)}

    countries = []
    for country in amounts[prior].keys() | amounts[month].keys():
        item = entry(country, amounts[prior].get(country, zero), amounts[month].get(country, zero))
        item["zero_filled_months"] = [k for k in (prior, month) if country not in amounts[k]]
        countries.append(item)
    countries.sort(key=lambda item: (-item["change"], item["country"]))
    if country_filter is None:
        top, remaining = countries[:limit], countries[limit:]
    else:
        if limit != 1:
            raise DataError("指定国家时只能对照该国家与其余地区。")
        top = [r for r in countries if r["country"] == country_filter]
        if not top:
            raise DataError("所选国家在这两个月都没有记录，无法计算其贡献。")
        remaining = [r for r in countries if r["country"] != country_filter]
    rest = entry("其余合计", sum((r["previous"] for r in remaining), zero),
                 sum((r["current"] for r in remaining), zero))
    rest["count"] = len(remaining)
    check_amount(sum((r["change"] for r in top), zero) + rest["change"], total,
                 "展示国家与其余国家变化合计")
    return _result(data, "rank_countries", month, prior,
                   {"country": ("country", "positive_amount", "orders"),
                    "monthly": ("positive_amount", "orders")},
                   amount_change=total, limit=limit, countries=top, other=rest,
                   country_filter=country_filter)


# 对外只暴露明确列出的函数，避免把任意字符串当作函数名执行。
TOOLS = {
    "get_monthly": get_monthly,
    "decompose_change": decompose_change,
    "compare_large_orders": compare_large_orders,
    "explain_large_orders": explain_large_orders,
    "rank_countries": rank_countries,
}
