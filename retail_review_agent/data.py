"""Read the local Online Retail aggregates. No model or Streamlit dependency."""
from __future__ import annotations

import argparse
import csv
import hashlib
import io
import json
import os
from dataclasses import dataclass
from datetime import date
from decimal import Decimal, InvalidOperation
from pathlib import Path

import pandas as pd

HERE = Path(__file__).resolve().parent
CATALOG = json.loads((HERE / "catalog.json").read_text(encoding="utf-8"))
TABLES = CATALOG["tables"]
PENNY = Decimal("0.01")
CHANGE_FIELDS = ["amount_change", "order_count_effect", "aov_effect"]


class DataError(ValueError):
    """A source cannot support a reliable result."""


def previous(month: str) -> str:
    return str(pd.Period(month, freq="M") - 1)


@dataclass
class Snapshot:
    root: Path
    version: str
    expected: list[str]
    focus: str
    monthly: pd.DataFrame
    p99: pd.DataFrame
    country: pd.DataFrame
    warnings: list[str]

    @property
    def months(self) -> list[str]:
        return self.monthly.index.tolist()

    @property
    def comparable(self) -> list[str]:
        """Both calendar months must exist in both monthly sources."""
        ready = self.monthly.index.intersection(self.p99.index)
        return [m for m in ready if previous(m) in ready]

    def period(self, month: str) -> list[str]:
        if month not in self.monthly.index:
            raise DataError(f"{month} 无完整月记录。可选月份：{'、'.join(self.months)}。")
        prior = previous(month)
        return [prior, month] if prior in self.monthly.index else [month]


def read_window(raw: bytes) -> tuple[list[str], str]:
    """analysis_end is exclusive. The observed final month is incomplete."""
    try:
        config = json.loads(raw.decode("utf-8-sig"))
        start = date.fromisoformat(config["analysis_start"])
        end = date.fromisoformat(config["analysis_end"])
        focus = date.fromisoformat(config["focal_month"]).strftime("%Y-%m")
    except (ValueError, KeyError, TypeError) as exc:
        raise DataError("config.json 应包含 analysis_start、analysis_end 和 focal_month 日期。") from exc
    observed = date.fromisoformat(CATALOG["observed_until"])
    if start.day != 1 or end.day != 1 or not start < end <= observed.replace(day=1):
        raise DataError("配置须使用月初作为起止边界，结束边界不含在内，不能包含未完结月。")
    months = pd.date_range(start, end, freq="MS", inclusive="left").strftime("%Y-%m").tolist()
    return months, focus


def number(value: str, field: str, key: str) -> Decimal:
    try:
        result = Decimal(value)
    except InvalidOperation as exc:
        raise DataError(f"{key} 的 {field} 缺失或不是数字。") from exc
    if not result.is_finite():
        raise DataError(f"{key} 的 {field} 不是有限数值。")
    if field.startswith("orders") and result != result.to_integral_value():
        raise DataError(f"{key} 的 {field} 必须是整数。")
    if field not in CHANGE_FIELDS and result < 0:
        raise DataError(f"{key} 的 {field} 不能为负。")
    return result


def read_table(raw: bytes, name: str, expected: list[str]) -> pd.DataFrame:
    spec = TABLES[name]
    keys = spec["key"]
    metrics = list(spec["metrics"])
    try:
        # Pandas renames duplicate headers (orders -> orders.1), hiding a source error.
        reader = csv.reader(io.StringIO(raw.decode("utf-8-sig"), newline=""), strict=True)
        header = next((row for row in reader if row), [])
        if len(header) != len(set(header)):
            raise DataError("CSV 表头存在重复字段，请核对源文件。")
        df = pd.read_csv(io.BytesIO(raw), encoding="utf-8-sig", dtype=str, keep_default_na=False)
    except DataError:
        raise
    except (ValueError, csv.Error) as exc:
        raise DataError("无法解析，请检查 CSV 表头和 UTF-8 编码。") from exc
    missing = set(keys + metrics) - set(df.columns)
    if missing:
        raise DataError(f"缺少字段：{', '.join(sorted(missing))}。")
    df = df[keys + metrics].copy()
    dates = pd.to_datetime(df["month"], format="ISO8601", errors="coerce")
    if df.empty or dates.isna().any():
        raise DataError("缺少有效的月份记录。")
    df["month"] = dates.dt.strftime("%Y-%m")
    if "country" in keys:
        df["country"] = df["country"].str.strip()
        if df["country"].eq("").any():
            raise DataError("国家或地区键为空。")
    duplicate = df.duplicated(keys, keep=False)
    if duplicate.any():
        raise DataError(f"归一化后的主键重复：{df.loc[duplicate, keys].iloc[0].to_dict()}。")
    outside = sorted(set(df["month"]) - set(expected))
    if outside:
        raise DataError(f"存在分析范围外的月份：{'、'.join(outside)}。请核对配置与文件版本。")
    # Parse money directly from the CSV text. Do not round before reconciliation.
    available = set(df["month"])
    for field in metrics:
        values = []
        for month, value in zip(df["month"], df[field]):
            if field in CHANGE_FIELDS and (previous(month) not in available or not value.strip()):
                # Missing breakdowns should not block a verified single-month query.
                values.append(None)
                continue
            if field.startswith("aov") and not value.strip():
                values.append(None)  # Allowed only with a zero denominator, checked below.
                continue
            values.append(number(value, field, month))
        df[field] = [int(v) for v in values] if field.startswith("orders") else values
    return df.sort_values(keys).set_index("month")


def check_amount(actual: Decimal, expected: Decimal, label: str) -> None:
    if abs(actual - expected) >= PENNY:
        raise DataError(f"{label} 相差 £{abs(actual - expected):,.4f}，须小于 £0.01。")


def check_average(row: pd.Series, suffix: str = "") -> None:
    amount, orders, average = (row[key + suffix] for key in ("positive_amount", "orders", "aov"))
    if orders == 0:
        if amount != 0 or average is not None:
            raise DataError("零订单时金额应为零，平均订单金额应为空。")
    elif average is None:
        raise DataError(f"缺少 aov{suffix}。")
    else:
        check_amount(average * int(orders), amount, "平均订单金额 × 订单数与交易金额")


def check_p99(row: pd.Series, base: pd.Series) -> None:
    check_amount(row.positive_amount_full, base.positive_amount, "全量与月表金额")
    if row.orders_full != base.orders:
        raise DataError("全量订单数与月表不一致。")
    if (row.positive_amount_without_p99 > row.positive_amount_full
            or row.orders_without_p99 > row.orders_full):
        raise DataError("剔除大单后金额或订单数超过全量。")
    check_average(row, "_full")
    check_average(row, "_without_p99")


def check_country(rows: pd.DataFrame, base: pd.Series) -> None:
    check_amount(rows.positive_amount.sum(), base.positive_amount, "国家合计与月表金额")
    if rows.orders.sum() != base.orders:
        raise DataError("国家订单数合计与月表不一致。")


def load_snapshot(data_dir: str | Path | None = None) -> Snapshot:
    """Use only the config and three allowlisted tables, never transaction details."""
    path = data_dir or os.getenv("RETAILPILOT_DATA_DIR") or "../online_retail_project"
    root = (HERE / Path(path).expanduser()).resolve()
    digest = hashlib.sha256()
    warnings = []

    def read(relative: str) -> bytes:
        try:
            content = (root / relative).read_bytes()
        except OSError as exc:
            raise DataError(f"无法读取 {relative}，请检查数据目录和读取权限。") from exc
        digest.update(relative.encode("utf-8") + b"\x00" + hashlib.sha256(content).digest())
        return content

    expected, focus = read_window(read("config.json"))

    def table(name: str) -> pd.DataFrame:
        file = TABLES[name]["file"]
        try:
            frame = read_table(read(f"outputs/tables/{file}"), name, expected)
        except DataError as exc:
            raise DataError(f"{file} · {exc}") from exc
        absent = [m for m in expected if m not in frame.index]
        if absent:
            warnings.append(f"{file} 缺少 {'、'.join(absent)}，涉及这些月份的比较暂停。")
        return frame

    monthly = table("monthly")
    for month, row in monthly.iterrows():
        try:
            check_average(row)
        except DataError as exc:
            raise DataError(f"b_monthly.csv · {month} · {exc}") from exc

    def supplement(name: str) -> pd.DataFrame:
        title = TABLES[name]["title"]
        try:
            df = table(name)
            if name == "p99":
                thresholds = df.fixed_p99_threshold
                if thresholds.nunique() != 1 or thresholds.iloc[0] <= 0:
                    raise DataError("固定 P99 必须大于零且全期一致。")
        except DataError as exc:
            warnings.append(f"{title}暂不可用。{exc}")
            return pd.DataFrame(columns=TABLES[name]["metrics"].keys())
        valid = []
        for month, group in df.groupby(level="month"):
            if month not in monthly.index:
                continue
            try:
                if name == "p99":
                    check_p99(group.iloc[0], monthly.loc[month])
                else:
                    check_country(group, monthly.loc[month])
            except DataError as exc:
                warnings.append(f"{title} · {month} 暂不可用。{exc}")
            else:
                valid.append(month)
        return df.loc[df.index.isin(valid)]

    p99 = supplement("p99")
    country = supplement("country")
    if focus not in monthly.index:
        warnings.append(f"配置的焦点月 {focus} 缺少记录，默认展示最近可用月。")
        focus = monthly.index[-1]
    return Snapshot(root, digest.hexdigest(), expected, focus, monthly, p99, country, warnings)


def main() -> None:
    parser = argparse.ArgumentParser(description="RetailPilot 本地数据接入概览")
    parser.add_argument("--data-dir", help="含 config.json 的分析项目目录")
    parser.add_argument("--month", help="YYYY-MM，默认使用配置的焦点月")
    args = parser.parse_args()
    try:
        snapshot = load_snapshot(args.data_dir)
        month = args.month or snapshot.focus
        periods = snapshot.period(month)
    except DataError as exc:
        parser.error(str(exc))
    print(f"数据目录 {snapshot.root}\n数据 SHA-256 {snapshot.version} · 规则 {CATALOG['version']}")
    for name, spec in TABLES.items():
        frame = getattr(snapshot, name)
        print(f"{spec['file']} · {len(frame)} 行可用 · {frame.index.nunique()} 个月")
    for text in snapshot.warnings:
        print(f"注意：{text}")
    print("可单查", " ".join(snapshot.months))
    print("双表可复盘", " ".join(snapshot.comparable) or "无")
    print(snapshot.monthly.loc[periods, ["positive_amount", "orders", "aov"]].to_string())
    if month not in snapshot.comparable:
        print("缺少连续两期的月表或固定 P99 对照，仅展示可核实数据。")
    if month in snapshot.p99.index:
        print(snapshot.p99.loc[snapshot.p99.index.isin(periods),
              ["positive_amount_full", "positive_amount_without_p99", "fixed_p99_threshold"]].to_string())


if __name__ == "__main__":
    main()
