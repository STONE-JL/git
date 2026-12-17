"""本地复盘入口。选择固定工具组合，并为终端和页面生成同一份经营摘要。"""
import argparse
import json

if __package__:
    from .data import DataError, load_snapshot
    from .tools import TOOLS, get_monthly
else:
    from data import DataError, load_snapshot
    from tools import TOOLS, get_monthly


def review_month(month, *, snapshot=None, focus="large_orders", limit=5):
    """共享一次快照；月度数据可用时，辅助分析失败只影响相应部分。"""
    if focus not in ("large_orders", "countries", "base"):
        raise DataError("未知的复盘范围。")
    data = snapshot or load_snapshot()
    monthly = get_monthly(month, snapshot=data)
    results = {"get_monthly": monthly}
    errors = {}
    if len(data.period(month)) == 1:
        errors["previous_month"] = "缺少前一个自然月的记录，仅展示本月数据。"
    else:
        sequence = ["decompose_change", "compare_large_orders"]
        if focus != "base":
            sequence.append("rank_countries" if focus == "countries" else "explain_large_orders")
        for name in sequence:
            if name == "explain_large_orders" and "compare_large_orders" not in results:
                continue
            kwargs = {"limit": limit} if name == "rank_countries" else {}
            try:
                results[name] = TOOLS[name](month, snapshot=data, **kwargs)
            except DataError as exc:
                errors[name] = str(exc)
    return {"month": month, "results": results, "errors": errors}


def gbp(value, *, signed=False):
    if value is None:
        return "—"
    sign = "-" if value < 0 else "+" if signed and value > 0 else ""
    return f"{sign}£{abs(value):,.2f}"


def percent(value, *, signed=True):
    if value is None:
        return "—"
    return f"{value:+.2%}" if signed else f"{value:.2%}"


def describe_change(pair):
    if pair["rate"] is None:
        return f"金额变化 {gbp(pair['change'], signed=True)}（上期为零）"
    return f"环比 {percent(pair['rate'])}"


def headline(review):
    comp = review["results"].get("compare_large_orders")
    if not comp:
        row = review["results"]["get_monthly"]
        return f"本月正向交易金额为 {gbp(row['positive_amount'])}，共 {row['orders']:,} 笔订单。"
    prefix = "方向反转，" if comp["direction_reversed"] else ""
    return (f"{prefix}全量{describe_change(comp['full'])}，"
            f"剔除大单后{describe_change(comp['without_p99'])}。")


def breakdown_text(decomp):
    change = gbp(decomp["amount_change"], signed=True)
    if decomp["order_count_effect"] is None:
        return f"金额变化 {change}。有一期没有订单，无法拆分平均订单金额与订单量的影响。"
    return (f"订单数环比 {percent(decomp['orders']['rate'])}，对应 {gbp(decomp['order_count_effect'], signed=True)}；"
            f"平均订单金额环比 {percent(decomp['aov']['rate'])}，对应 {gbp(decomp['aov_effect'], signed=True)}。"
            f"合计变化 {change}。")


def large_text(explanation):
    share = explanation["contribution_rate"]
    detail = ("全量净变化为零，不计算贡献率。" if share is None else
              f"大单组对净变化的贡献率为 {percent(share, signed=False)}。")
    if share is not None and share < 0:
        detail += "大单组与总变化方向相反，抵消了部分变化。"
    elif share is not None and share > 1:
        detail += "其余订单与总变化方向相反，因此贡献率超过 100%。"
    return (f"大单组变化 {gbp(explanation['large_orders']['change'], signed=True)}，"
            f"其余订单变化 {gbp(explanation['without_p99']['change'], signed=True)}。{detail}")


def country_rows(ranking):
    rows = list(ranking["countries"])
    if ranking["other"]["count"]:
        rows.append(ranking["other"])
    return rows


def country_note(ranking):
    if ranking["amount_change"] == 0:
        return "全量净变化为零，仅展示各国金额变化。"
    if any(item["contribution_rate"] > 1 for item in country_rows(ranking)):
        return "贡献率以全量净变化为分母。其他地区反向变化时，单个地区的贡献率可以超过 100%。"
    return "贡献率为各国金额变化除以全量净变化，负值表示与总变化方向相反。"


def describe(review):
    results = review["results"]
    row = results["get_monthly"]
    lines = [f"【{review['month']}】{headline(review)}"]
    if "compare_large_orders" in results:
        lines.append(f"  全量 {gbp(row['positive_amount'])} · {row['orders']:,} 笔 · 平均每单 {gbp(row['aov'])}")
    if "decompose_change" in results:
        lines.append("  " + breakdown_text(results["decompose_change"]))
    if "explain_large_orders" in results:
        lines.append("  " + large_text(results["explain_large_orders"]))
    if "rank_countries" in results:
        for item in country_rows(results["rank_countries"]):
            share = percent(item["contribution_rate"], signed=False)
            lines.append(f"  {item['country']}  {gbp(item['change'], signed=True)}  贡献率 {share}")
        lines.append("  " + country_note(results["rank_countries"]))
    for reason in review["errors"].values():
        lines.append(f"  提示：{reason}")
    return "\n".join(lines)


def main():
    parser = argparse.ArgumentParser(description="RetailPilot 本地经营复盘 · 金额单位为英镑")
    periods = parser.add_mutually_exclusive_group()
    periods.add_argument("--month", help="YYYY-MM，默认使用配置的焦点月")
    periods.add_argument("--all-months", action="store_true", help="按月输出整个样本期")
    action = parser.add_mutually_exclusive_group()
    action.add_argument("--focus", choices=["large_orders", "countries"], default="large_orders")
    action.add_argument("--tool", choices=sorted(TOOLS), help="单独调用一个工具并输出原精度 JSON")
    parser.add_argument("--metric", help="仅用于 get_monthly，接受字段名、中文名或指标别名")
    parser.add_argument("--limit", type=int, default=5, help="按金额变化降序展示的国家数量")
    parser.add_argument("--data-dir", help="含 config.json 的目录")
    parser.add_argument("--json", action="store_true", help="输出原精度结果与来源")
    args = parser.parse_args()
    if args.limit < 1:
        parser.error("--limit 必须是正整数。")
    if args.metric is not None and args.tool != "get_monthly":
        parser.error("--metric 需要和 --tool get_monthly 一起使用。")
    try:
        data = load_snapshot(args.data_dir)
        months = data.months if args.all_months else [args.month or data.focus]
        if args.tool:
            kwargs = {"limit": args.limit} if args.tool == "rank_countries" else {}
            if args.tool == "get_monthly":
                kwargs["metric"] = args.metric
            if args.all_months and args.tool != "get_monthly":
                months = [m for m in months if len(data.period(m)) == 2]
            output = [TOOLS[args.tool](m, snapshot=data, **kwargs) for m in months]
        else:
            output = [review_month(m, snapshot=data, focus=args.focus, limit=args.limit) for m in months]
    except DataError as exc:
        parser.error(str(exc))
    if args.json or args.tool:
        print(json.dumps(output if args.all_months else output[0], ensure_ascii=False, indent=2, default=str))
    else:
        print(f"RetailPilot · 正向交易 · GBP · 本地计算 · 快照 {data.version[:12]}")
        for warning in data.warnings:
            print(f"注意：{warning}")
        for review in output:
            print(describe(review))


if __name__ == "__main__":
    main()
