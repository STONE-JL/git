"""经营工具的共用规则。所有比率用小数，最后展示时才转成百分比。"""
from decimal import Decimal

if __package__:
    from .data import CATALOG, TABLES, DataError, Snapshot, previous
else:
    from data import CATALOG, TABLES, DataError, Snapshot, previous


def monthly_fields(metric: str | None) -> tuple[str, ...]:
    """只匹配字典里的单月指标和别名，不推测其他经营口径。"""
    fields = ("positive_amount", "orders", "aov")
    if metric is None:
        return fields
    for field in fields:
        title, aliases, *_ = TABLES["monthly"]["metrics"][field]
        names = (field, title, *aliases.split("、"))
        if isinstance(metric, str) and metric.strip().casefold() in {n.casefold() for n in names}:
            return (field,)
    raise DataError("单月仅支持正向交易金额、订单数和平均订单金额。"
                    "现有表缺少成本、完整退款、投放与对照数据，不能计算利润、净收入、ROI 或认定促销有效。")


def require_month(snapshot: Snapshot, month: str) -> None:
    if not isinstance(month, str) or month not in snapshot.monthly.index:
        cutoff = CATALOG["observed_until"]
        if month == cutoff[:7]:
            reason = f"{month} 仅覆盖至 {cutoff}，不能做整月复盘。"
        elif month == "上个月":
            reason = f"请确认是否使用样本最近的完整月 {snapshot.months[-1]}。"
        else:
            reason = "需要一个有完整记录的月份（YYYY-MM）。"
        raise DataError(f"{reason}可选月份：{'、'.join(snapshot.months)}。")


def require_pair(snapshot: Snapshot, month: str, extra: str | None = None) -> str:
    """先核对月表，再按工具需求核对辅助表。不能跳过断月。"""
    require_month(snapshot, month)
    prior = previous(month)
    if prior not in snapshot.monthly.index:
        raise DataError(f"缺少上月 {prior} 的月表记录，{month} 仅可单查。")
    if extra:
        frame = getattr(snapshot, extra)
        missing = [m for m in (prior, month) if m not in frame.index]
        if missing:
            raise DataError(f"{TABLES[extra]['title']}缺少 {'、'.join(missing)} 的有效记录，暂停该比较。")
    return prior


def ratio(numerator, denominator) -> Decimal | None:
    if numerator is None or denominator is None or denominator == 0:
        return None
    return Decimal(numerator) / Decimal(denominator)


def movement(before, after) -> dict:
    change = None if before is None or after is None else after - before
    return {"previous": before, "current": after, "change": change, "rate": ratio(change, before)}


def reversal(full_rate, trimmed_rate) -> bool | None:
    if full_rate is None or trimmed_rate is None:
        return None
    return full_rate * trimmed_rate < 0


def require_country_scope(scope: str, limit: int) -> None:
    if scope != "all":
        raise DataError("国家表只支持全量正向交易。剔除大单后分国家统计需要订单级金额与国家的交叉数据。")
    if type(limit) is not int or limit < 1:
        raise DataError("国家排名的 limit 必须是正整数。")
