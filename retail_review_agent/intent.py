"""Independent checks on the user's explicit constraints, before trusting model arguments."""
from dataclasses import dataclass
import re

if __package__:
    from .data import DataError
    from .policy import require_month
else:
    from data import DataError
    from policy import require_month


REASONS = {
    "month": "请明确要查的一个完整月份，例如“2011 年 8 月的订单数”。",
    "unsupported": "当前只能查正向金额、订单数、平均订单金额、环比拆解、大单对照和全量国家贡献。",
    "causality": "交易变化不能证明促销有效。还需要活动时间、触达及对照数据。",
    "finance": "缺少完整退款、成本和投放数据，无法据此计算净收入、利润或 ROI。",
    "cross": "缺少订单级金额与国家的交叉数据，不能按国家剔除大单。",
}

COUNTRIES = {
    "英国": "United Kingdom", "美国": "USA", "德国": "Germany", "法国": "France",
    "荷兰": "Netherlands", "日本": "Japan", "澳大利亚": "Australia", "中国": "China",
    "新加坡": "Singapore", "加拿大": "Canada", "爱尔兰": "EIRE", "西班牙": "Spain",
    "葡萄牙": "Portugal", "意大利": "Italy", "比利时": "Belgium", "瑞士": "Switzerland",
    "巴西": "Brazil", "芬兰": "Finland", "瑞典": "Sweden", "挪威": "Norway",
    "香港": "Hong Kong", "奥地利": "Austria", "以色列": "Israel", "希腊": "Greece",
    "波兰": "Poland", "丹麦": "Denmark", "冰岛": "Iceland", "阿联酋": "United Arab Emirates",
    "捷克": "Czech Republic", "沙特": "Saudi Arabia", "黎巴嫩": "Lebanon",
    "巴林": "Bahrain", "塞浦路斯": "Cyprus", "马耳他": "Malta", "南非": "RSA",
}


@dataclass(frozen=True)
class Constraints:
    month: str
    focus: str | None
    metric: str | None
    comparison: bool
    country: str | None
    limit: int | None


def question_month(text, snapshot):
    """Reject clear scope conflicts before transmitting a question or executing a tool."""
    if not text or len(text) > 500:
        raise DataError("请输入 1 至 500 个字符的经营问题。")
    if re.search(r"利润|毛利|净收入|净营收|ROI|投产比|profit", text, re.I):
        raise DataError(REASONS["finance"])
    if re.search(r"促销|广告|投放|活动效果|因果", text):
        raise DataError(REASONS["causality"])
    if re.search(r"同比|季度|全年|预测|退款率|复购|转化率|客户数|商品|品类|库存|任意SQL|日均|按天|\d+\s*月\s*\d+\s*[日号]|\d{4}[-/.]\d{1,2}[-/.]\d", text, re.I):
        raise DataError(REASONS["unsupported"])
    if re.search(r"今年|去年|明年|本月|这个月|最近", text):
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
        month = f"{year or next(iter(years))}-{n:02d}"
        # An incomplete calendar month matters even in a two-month question.
        require_month(snapshot, month)
        found.add(month)
    if re.search(r"上个?月", text):
        # Treat a relative date as a comparator only when the target is explicit.
        comparator = re.search(r"(?:比|较|对照|相对|相比于?)\s*上个?月|(?:和|与|跟)\s*上个?月\s*(?:相?比|对比|比较)", text)
        if not found or not comparator:
            require_month(snapshot, "上个月")
    if len(found) > 1:
        raise DataError("一次只复盘一个目标月，程序会自动读取前一个自然月。请只写目标月并注明环比。")
    return found.pop() if found else None


def trimmed_scope(text):
    """An explicit exclusion carries forward. A full-vs-trimmed comparison does not."""
    return bool(re.search(r"(?:剔除|去掉|排除|不含|去除).{0,6}(?:大单|大额|大订单|P99)", text, re.I)
                and not re.search(r"全量|前后|对照|对比|反转|依赖", text))


def country_name(text, snapshot):
    names = {name for alias, name in COUNTRIES.items() if alias in text.replace("中国香港", "香港")}
    if re.search(r"\bUK\b", text, re.I):
        names.add("United Kingdom")
    if not snapshot.country.empty:
        for name in snapshot.country.country.unique():
            if re.search(r"(?<![a-z])" + re.escape(name) + r"(?![a-z])", text, re.I):
                names.add(name)
    if len(names) > 1:
        raise DataError("请一次指定一个国家，或查询各国贡献排名。")
    return next(iter(names), None)


def constraints(text, snapshot):
    month = question_month(text, snapshot)
    if not month:
        raise DataError(REASONS["month"])
    if re.fullmatch(r"(?:那|那么|请问)?(?:(?:\d{4})(?:年|[-/.]))?(?:\d{1,2}|[一二三四五六七八九十]{1,2})月?(?:呢)?[？?。]?",
                    re.sub(r"\s+", "", text)):
        raise DataError("请同时写明月份和问题，例如“8 月有多少笔订单”。单轮问数不会沿用上次的分析。")
    country = country_name(text, snapshot)
    national = country is not None or re.search(r"国家|各国|地区|国别", text)
    large = re.search(r"大单|大额|巨额订单|大订单|p99|去掉最高", text, re.I)
    if national and large:
        raise DataError(REASONS["cross"])
    if re.search(r"剔除|去掉|排除|不含|去除", text) and not large:
        raise DataError("只能按全期固定 P99 剔除大单，请明确筛选条件。")
    if large and re.search(r"逐月|每月各|每个月最高|前\s*\d+\s*笔|超过\s*\d+", text):
        raise DataError("当前仅支持全期固定 P99，无法改用自定义或逐月阈值。")
    if re.search(r"客单价|每位客户", text):
        raise DataError("当前可查平均每笔订单金额。若要按订单计算，请写“平均订单金额”。")
    patterns = {
        "orders": r"多少(?:笔|单|订单)|订单量|订单总?数|单量|几笔|几单",
        "aov": r"平均订单金额|平均每单|每单(?:金额|平均|多少钱)|平均订单额|单均|aov",
        "positive_amount": r"销售额|正向交易金额|交易额|销售金额|成交额",
    }
    metrics = [k for k, pattern in patterns.items() if re.search(pattern, text, re.I)]
    metric = ("all" if len(metrics) > 1 else metrics[0]) if metrics else None
    comparison = bool(re.search(r"环比|上个?月|增长|下降|变化|贡献|下滑|增量|减少|增加|涨|跌|复盘|为何|为什么|原因|拆解", text))
    if (national or large) and ("orders" in metrics or "aov" in metrics):
        raise DataError("国家和大单分析目前只核对金额变化，订单数与平均订单金额仅支持全量查询。")
    limit = None
    if national:
        if not comparison and not re.search(r"排名|排行|top|前\s*\d+", text, re.I):
            raise DataError("国家工具仅支持两期全量金额变化和贡献排名，不能按国家进行单月查数。")
        match = re.search(r"(?:前|top)\s*([0-9]+|[一二三四五六七八九十百]+)", text, re.I)
        if match:
            token = match[1]
            if not token.isdigit() and (len(token) != 1 or token == "百"):
                raise DataError("请用数字填写排名数量，例如“前 12 名”。")
            limit = int(token) if token.isdigit() else "〇一二三四五六七八九十".index(token)
            if not 1 <= limit <= 100:
                raise DataError("请指定 1 至 100 之间的国家排名数量。")
        elif re.search(r"第一|最大|最多|最高", text):
            limit = 1
        if country:
            if limit not in (None, 1):
                raise DataError("请单查一个国家的贡献，或只查各国排名。")
            limit = 1
    focus = "countries" if national else "large_orders" if large else None
    return Constraints(month, focus, metric, comparison, country, limit)
