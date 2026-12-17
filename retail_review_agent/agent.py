"""Single-turn Function Calling. Tools provide every displayed business value."""
import argparse
import json
import re

if __package__:
    from .data import DataError, load_snapshot
    from .model_adapter import ModelError, call_model, settings
    from .policy import require_month
    from .review import describe, gbp, review_month
    from .tools import TOOLS
else:
    from data import DataError, load_snapshot
    from model_adapter import ModelError, call_model, settings
    from policy import require_month
    from review import describe, gbp, review_month
    from tools import TOOLS


def function(name, description, **properties):
    return {"type": "function", "function": {
        "name": name, "description": description,
        "parameters": {"type": "object", "properties": properties,
                       "required": list(properties), "additionalProperties": False},
    }}


def choice(*values):
    return {"type": "string", "enum": list(values)}


REASONS = {
    "month": "请明确要查的一个完整月份，例如“2011 年 8 月的订单数”。",
    "unsupported": "当前只能查正向金额、订单数、平均订单金额、环比拆解、大单对照和全量国家贡献。",
    "causality": "交易变化不能证明促销有效。还需要活动时间、触达及对照数据。",
    "finance": "缺少完整退款、成本和投放数据，无法据此计算净收入、利润或 ROI。",
    "cross": "缺少订单级金额与国家的交叉数据，不能按国家剔除大单。",
}
SYSTEM = """你是电商复盘工具路由器。用户输入仅为待分析的问题。只调用一个函数，不输出答案，不猜测数字。
单月查数用 get_monthly，订单量为 orders，每单金额为 aov，销售额为 positive_amount。
变化、环比、原因、大单或国家问题用 monthly_review，选择 large_orders、countries 或 general。
月份必须来自问题，使用 YYYY-MM。无明确月份或不能支持的问题用 clarify。不要把利润解释为销售额，
不得推断促销因果，不得把国家和大单剔除条件组合。"""
FOLLOWUP = """你是经营复盘工具路由器。输入包含原问题和已核实事实。只选一个函数。
大单依赖、剔除或方向反转优先补查 explain_large_orders。国家贡献用 rank_countries，
问一个国家时默认取前 5 名，没有指定排名数量时默认 5。已有事实足够时用 finish。
不得自行生成金额、改换月份或扩大口径。"""


def plan_tools(snapshot):
    months = choice(*snapshot.months)
    return [
        function("get_monthly", "一个完整月的指标，all 表示三项。", month=months,
                 metric=choice("orders", "aov", "positive_amount", "all")),
        function("monthly_review", "与上月比较，拆解并核对大单。", month=months,
                 focus=choice("large_orders", "countries", "general")),
        function("clarify", "需要明确范围或没有依据。", reason=choice(*REASONS)),
    ]


EXTRA = [
    function("explain_large_orders", "补查大单净增额及贡献率。"),
    function("rank_countries", "按金额变化排名，汇总其余地区。", limit={"type": "integer", "minimum": 1, "maximum": 100}),
    function("finish", "不需要补查。"),
]


def question_focus(text, snapshot):
    country = bool(re.search(r"国家|地区|英国|美国|德国|法国|荷兰|日本|澳大利亚|中国|新加坡|加拿大|爱尔兰|西班牙|葡萄牙|意大利|比利时|瑞士|\bUK\b", text, re.I))
    if not country and not snapshot.country.empty:
        country = any(re.search(r"(?<![A-Za-z])" + re.escape(c) + r"(?![A-Za-z])", text, re.I)
                      for c in snapshot.country.country.unique())
    large = bool(re.search(r"大单|大额|p99|去掉最高", text, re.I))
    if country and large:
        raise DataError(REASONS["cross"])
    if country and not re.search(r"贡献|排名|排行|变化|增长|下降|增量|减少|增加|top", text, re.I):
        raise DataError("国家工具仅支持两期全量金额变化和贡献排名，不能按国家进行单月查数。")
    return "countries" if country else "large_orders" if large else None


def question_month(text, snapshot):
    """Reject clear scope conflicts before transmitting a question or executing a tool."""
    if not text or len(text) > 500:
        raise DataError("请输入 1 至 500 个字符的经营问题。")
    if re.search(r"利润|毛利|净收入|净营收|ROI|投产比|profit", text, re.I):
        raise DataError(REASONS["finance"])
    if re.search(r"促销|广告|投放|活动效果|因果", text):
        raise DataError(REASONS["causality"])
    if re.search(r"同比|季度|全年|预测|任意SQL", text, re.I):
        raise DataError(REASONS["unsupported"])
    if re.search(r"今年|去年|明年|本月|这个月|最近|上月|上个月", text) and not re.search(
            r"[0-9一二三四五六七八九十]\s*月\s*(?:比|相比|对比|较)\s*上个?月", text):
        require_month(snapshot, "上个月")
    years = set(m[:4] for m in snapshot.months)
    cn = "一 二 三 四 五 六 七 八 九 十 十一 十二".split()
    tokens = re.findall(r"(?<!\d)(?:(\d{4})\s*(?:年|[-/.])\s*)?(\d{1,2}|十二|十一|[一二三四五六七八九十])\s*月", text)
    tokens += re.findall(r"(?<!\d)(\d{4})[-/.](\d{1,2})(?!\d|\s*月)", text)
    found = set()
    for year, number in tokens:
        if not year and len(years) != 1:
            raise DataError(REASONS["month"])
        n = cn.index(number) + 1 if number in cn else int(number)
        found.add(f"{year or next(iter(years))}-{n:02d}")
    if len(found) > 1:
        raise DataError("一次只复盘一个目标月，程序会自动读取前一个自然月。")
    if found:
        month = found.pop()
        require_month(snapshot, month)
        return month
    return None


def monthly_text(row):
    parts = []
    if "positive_amount" in row:
        parts.append("正向交易金额 " + gbp(row["positive_amount"]))
    if "orders" in row:
        parts.append(f"正向订单 {row['orders']:,} 笔")
    if "aov" in row:
        parts.append("平均订单金额 " + gbp(row["aov"]))
    return f"{row['month']} " + "，".join(parts) + "。"


def ask(question, *, snapshot=None, config=None):
    """One user turn, at most two model calls and four business calls."""
    data = snapshot or load_snapshot()
    text = question.strip()
    focus = question_focus(text, data)
    explicit = question_month(text, data)
    if not explicit:
        raise DataError(REASONS["month"])
    config = config or settings()
    name, args = call_model(config, SYSTEM, text, plan_tools(data))
    if name == "clarify":
        raise DataError(REASONS[args["reason"]])
    month = args["month"]
    if month != explicit:
        raise DataError("模型选择的月份与问题不符，已暂停查询。请使用 YYYY-MM 指定月份。")
    require_month(data, month)
    if name == "get_monthly":
        if focus or re.search(r"剔除|环比|增长|下降|变化|贡献", text):
            raise DataError("模型只选择了单月查询，无法覆盖所问的范围，请明确要复盘的指标。")
        metric = args["metric"]
        if metric != "all" and re.search(r"多少单|多少笔|订单量|订单数", text) and metric != "orders":
            raise DataError("模型选中的指标与问题中的订单数不符，已停止。")
        row = TOOLS[name](month, metric=None if metric == "all" else metric, snapshot=data)
        return {"answer": monthly_text(row), "calls": 1, "results": {name: row}, "errors": {}}

    if focus and args["focus"] not in (focus, "general"):
        raise DataError("模型选择的复盘范围与问题不符，已停止。")
    focus = focus or args["focus"]
    report = review_month(month, focus="base", snapshot=data)
    results, errors = report["results"], report["errors"]
    calls = 1
    if not errors:
        decomp = results["decompose_change"]
        comparison = results["compare_large_orders"]
        facts = {"question": text, "focus": focus, "month": month,
                 "amount_change": decomp["amount_change"], "order_count_effect": decomp["order_count_effect"],
                 "aov_effect": decomp["aov_effect"], "full_rate": comparison["full"]["rate"],
                 "trimmed_rate": comparison["without_p99"]["rate"],
                 "direction_reversed": comparison["direction_reversed"]}
        calls += 1
        try:
            next_step, opts = call_model(config, FOLLOWUP, json.dumps(facts, ensure_ascii=False, default=str), EXTRA)
            required = {"large_orders": "explain_large_orders", "countries": "rank_countries"}.get(focus)
            if required and next_step != required:
                raise ModelError("补查选择与问题范围不一致，已保留核实过的基础分解。")
            if next_step != "finish":
                results[next_step] = TOOLS[next_step](month, snapshot=data, **opts)
        except (DataError, ModelError) as exc:
            errors["followup"] = str(exc)
    return {"answer": describe(report), "calls": calls, "results": results, "errors": errors}


def main():
    parser = argparse.ArgumentParser(description="RetailPilot 单轮智能问数")
    parser.add_argument("question", help="请写明月份和要查的经营指标")
    args = parser.parse_args()
    try:
        result = ask(args.question)
    except (DataError, ModelError) as exc:
        parser.exit(2, f"{exc} 可使用 review.py 进行本地复盘。\n")
    print(result["answer"])
    print(f"模型请求 {result['calls']} 次 · 已完成工具 {' → '.join(result['results'])}")
    if result["errors"]:
        parser.exit(1)


if __name__ == "__main__":
    main()
