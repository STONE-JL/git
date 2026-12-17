"""RetailPilot · 本地经营数据与分析工具。"""
import json

import altair as alt
import pandas as pd
import streamlit as st

from agent import ask
from model_adapter import ModelError, settings
from data import CATALOG, TABLES, DataError, Snapshot, load_snapshot, previous
from review import (
    breakdown_text, country_note, country_rows, gbp, headline, large_text,
    percent, review_month,
)

st.set_page_config(page_title="RetailPilot · 月度经营数据", page_icon="📊", layout="wide")


def month_label(key):
    return f"{key[:4]} 年 {int(key[-2:])} 月"


def trend(snapshot: Snapshot, selected: str):
    labels = {"正向交易金额": "positive_amount", "订单数": "orders", "平均订单金额": "aov"}
    left, right = st.columns([3, 2], vertical_alignment="center")
    left.markdown("#### 月度走势")
    choice = right.selectbox("走势指标", list(labels), label_visibility="collapsed")
    field = labels[choice]
    amounts = snapshot.monthly[field].reindex(snapshot.expected)
    # Plot numeric values, but format money from Decimal for the tooltip.
    chart_data = pd.DataFrame({
        "月份": snapshot.expected,
        "value": amounts.astype(float).tolist(),
        "display": [
            "缺少记录" if pd.isna(v) else f"{v:,.0f} 笔" if field == "orders" else gbp(v)
            for v in amounts
        ],
    })
    chart = alt.Chart(chart_data).mark_bar(cornerRadiusTopLeft=4, cornerRadiusTopRight=4).encode(
        x=alt.X("月份:N", title=None, sort=snapshot.expected, axis=alt.Axis(labelAngle=0)),
        y=alt.Y("value:Q", title="订单数（笔）" if field == "orders" else f"{choice}（£）",
                axis=alt.Axis(format="~s")),
        color=alt.condition(alt.datum["月份"] == selected, alt.value("#006D64"), alt.value("#A9CFC8")),
        tooltip=[alt.Tooltip("月份:N"), alt.Tooltip("display:N", title=choice)],
    ).properties(height=245)
    st.altair_chart(chart, width="stretch")
    st.caption("深绿色为所选月份。图表使用全量正向交易，缺失月份留空。")


def preview(snapshot: Snapshot, selected: str):
    keys = snapshot.period(selected)
    if len(keys) == 1:
        st.info(f"缺少 {previous(selected)} 月表记录，仅展示 {selected}，不做两期比较。")
    elif selected not in snapshot.comparable:
        st.warning("固定 P99 对照缺少可核实的两期数据，仅显示月度经营表。")
    rows = []
    for key in keys:
        row = snapshot.monthly.loc[key]
        item = {"月份": key, "正向交易金额": gbp(row.positive_amount),
                "订单数": f"{row.orders:,}", "平均订单金额": gbp(row.aov)}
        if selected in snapshot.comparable or (len(keys) == 1 and selected in snapshot.p99.index):
            trimmed = snapshot.p99.loc[key]
            item.update({"剔除大单后金额": gbp(trimmed.positive_amount_without_p99),
                         "剔除后订单数": f"{trimmed.orders_without_p99:,}"})
        rows.append(item)
    st.dataframe(rows, hide_index=True, width="stretch")
    if "剔除大单后金额" in rows[0]:
        threshold = snapshot.p99.loc[selected, "fixed_p99_threshold"]
        st.caption(f"固定 P99 · 仅剔除超过 £{threshold:,.4f} 的订单。阈值由整个分析期的订单计算。")
    with st.expander("查看源字段与原始精度"):
        for name in ("monthly", "p99", "country"):
            df = getattr(snapshot, name)
            subset = df.loc[df.index.isin(keys)].reset_index()
            st.markdown(f"**{TABLES[name]['title']}**　`{TABLES[name]['file']}`")
            if subset.empty:
                st.caption("所选期间暂无可用记录。")
                continue
            st.dataframe(subset.fillna("—").astype(str), hide_index=True, width="stretch")
        st.caption("月份已统一为 YYYY-MM。仅展示接入字段，缺上月依据的变化项显示为「—」。")


def analysis(snapshot: Snapshot, selected: str):
    if len(snapshot.period(selected)) == 1:
        st.info(f"缺少 {previous(selected)} 的月表记录。可在经营概览中查看 {selected} 的单月数据。")
        return

    left, right = st.columns([3, 1])
    focus = left.radio("补充分析", ["大单构成", "国家与地区"], horizontal=True)
    countries = focus == "国家与地区"
    limit = right.selectbox("展示前几名", [1, 3, 5, 10]) if countries else 5
    report = review_month(selected, snapshot=snapshot,
                          focus="countries" if countries else "large_orders", limit=limit)
    results = report["results"]
    comp = results.get("compare_large_orders")
    if comp and comp["direction_reversed"]:
        st.warning(headline(report))
    else:
        st.subheader(headline(report))
    for error in report["errors"].values():
        st.warning(error)

    if decomp := results.get("decompose_change"):
        st.markdown("#### 订单量和平均订单金额各影响了多少？")
        st.write(breakdown_text(decomp))
        st.caption("按两期均值拆分金额变化。两项使用原始精度对账，展示时各自四舍五入。")

    if comp:
        st.markdown("#### 同一阈值下的两期对照")
        groups = [("全量", comp["full"]), ("剔除大单后", comp["without_p99"])]
        explanation = results.get("explain_large_orders")
        if explanation:
            groups.append(("仅大单", explanation["large_orders"]))
        st.dataframe([{
            "订单范围": label, comp["previous_month"]: gbp(pair["previous"]),
            selected: gbp(pair["current"]), "金额变化": gbp(pair["change"], signed=True),
            "环比": percent(pair["rate"]),
        } for label, pair in groups], hide_index=True, width="stretch")
        st.caption(f"两期均剔除超过 £{comp['fixed_p99_threshold']:,.4f} 的订单。上期为零时不计算环比。")
        if explanation:
            st.write(large_text(explanation))

    if ranking := results.get("rank_countries"):
        st.markdown("#### 国家与地区贡献 · 全量正向交易")
        st.dataframe([{
            "国家或地区": item["country"], ranking["previous_month"]: gbp(item["previous"]),
            selected: gbp(item["current"]), "金额变化": gbp(item["change"], signed=True),
            "贡献率": percent(item["contribution_rate"], signed=False),
        } for item in country_rows(ranking)], hide_index=True, width="stretch")
        st.write(country_note(ranking))
        st.caption("按金额变化从高到低排列。现有国家表无法按订单大小筛选。")
    with st.expander("查看本次工具结果与来源"):
        st.caption("本地 Python 计算。金额与比率以十进制字符串保留精度，比率 0.1 表示 10%。")
        st.json(json.dumps(report, ensure_ascii=False, default=str), expanded=False)


def sources(snapshot: Snapshot):
    st.markdown("#### 来源与核对")
    checks = {
        "monthly": "月份唯一，平均订单金额 × 订单数与交易金额一致",
        "p99": "固定阈值全期一致，全量金额与订单数对齐月表",
        "country": "月份与国家组合唯一，各月金额与订单合计对齐月表",
    }
    rows = []
    for name, spec in TABLES.items():
        df = getattr(snapshot, name)
        rows.append({"数据表": spec["file"], "可用行": len(df),
                     "可用月份": f"{df.index.nunique()} / {len(snapshot.expected)}",
                     "唯一键": " + ".join(spec["key"]), "校验规则": checks[name]})
    st.dataframe(rows, hide_index=True, width="stretch")
    st.caption("金额允许误差小于 £0.01，订单数须完全相同。国家表只有全量数据。")
    st.write("**单月可查**　" + " · ".join(snapshot.months))
    st.write("**双表可复盘**　" + (" · ".join(snapshot.comparable) or "暂无连续两期"))
    st.caption(f"只读目录　{snapshot.root}")
    st.code(f"SHA-256  {snapshot.version}", language=None)
    st.markdown("#### 指标字典")
    entries = []
    for spec in TABLES.values():
        for field, (title, aliases, unit, definition) in spec["metrics"].items():
            entries.append({"名称": title, "单位": unit, "常见问法": aliases,
                            "定义": definition, "来源": spec["file"], "字段": field})
    st.dataframe(entries, hide_index=True, width="stretch", height=36 * (len(entries) + 1))


def intelligent_query(snapshot, selected):
    st.subheader("智能问数")
    st.caption("单轮问答。问题中的月份独立于上方选月，结果由本地工具计算。")
    try:
        config = settings()
    except ModelError as exc:
        st.info(f"本地模式 · {exc} 保存后刷新页面。仍可在“经营分析”查看复盘。")
        return
    st.caption("已读取模型配置。提交后会向配置的服务发送问题、可选月份和必要的汇总事实。")
    with st.form("ask_question"):
        query = st.text_input("经营问题", placeholder=f"{selected} 的增长全靠大单吗？", max_chars=500)
        submitted = st.form_submit_button("开始分析", type="primary")
    if not submitted:
        return
    try:
        with st.spinner("正在选择工具并核对数据…"):
            result = ask(query, snapshot=snapshot, config=config)
    except (ModelError, DataError) as exc:
        st.warning(str(exc))
        st.caption("本次没有生成模型问数结果。可切换到“经营分析”进行本地复盘。")
        return
    if result["errors"]:
        st.warning("部分分析未完成，下方仅列出能核实的结果与原因。")
    st.text(result["answer"])
    st.caption(f"模型请求 {result['calls']} 次 · 工具完成 {len(result['results'])} 项 · 快照 {snapshot.version[:12]}")
    with st.expander("查看本次调用与来源"):
        for name, item in result["results"].items():
            st.text(f"{name}  ·  {item['month']}  ·  {', '.join(item['sources'])}")
            st.json(json.dumps(item, ensure_ascii=False, default=str), expanded=False)


def main():
    try:
        snapshot = load_snapshot()
    except DataError as exc:
        st.error(f"暂时无法展示经营数据。{exc}")
        st.info("核对 RETAILPILOT_DATA_DIR 指向的目录，其中应有 config.json 和 outputs/tables。")
        st.stop()

    st.caption("RETAILPILOT　 /　 ONLINE RETAIL　　　经营数据本地计算 · 仅智能问数提交时调用模型")
    header, picker = st.columns([3, 1], vertical_alignment="center")
    header.title("月度经营数据")
    selected = picker.selectbox("查看月份", snapshot.months, format_func=month_label,
                                index=snapshot.months.index(snapshot.focus))
    st.caption(f"分析期　{snapshot.expected[0]} 至 {snapshot.expected[-1]}　　"
               f"数据快照　{snapshot.version[:12]}　　口径版本　{CATALOG['version']}")
    for warning in snapshot.warnings:
        st.warning(warning)

    overview, review, ai, details = st.tabs(["经营概览", "经营分析", "智能问数", "数据来源与指标字典"])
    with overview:
        row = snapshot.monthly.loc[selected]
        amount, orders, average = st.columns(3)
        amount.metric("正向交易金额", gbp(row.positive_amount), border=True)
        orders.metric("订单数", f"{row.orders:,} 笔", border=True)
        average.metric("平均订单金额", gbp(row.aov), border=True)
        with st.container(border=True):
            trend(snapshot, selected)
        st.markdown("#### 月度记录")
        preview(snapshot, selected)
    with review:
        analysis(snapshot, selected)
    with ai:
        intelligent_query(snapshot, selected)
    with details:
        sources(snapshot)

    st.divider()
    st.caption(CATALOG["scope"])
    st.caption(f"源数据截至 {CATALOG['observed_until']}，最后一个月不完整。"
               "　[UCI Online Retail · Chen, 2015](https://doi.org/10.24432/C5BW33)　"
               "[CC BY 4.0](https://creativecommons.org/licenses/by/4.0/) · 已筛选并汇总")


if __name__ == "__main__":
    main()
