"""月度复盘页面。数字由工具计算，界面只组合已绑定来源的事实。"""
from html import escape
import json
from pathlib import Path

import streamlit as st

from data import CATALOG, DataError, Snapshot, previous
from facts import EvidenceBook, Fact, build_evidence
from review import country_note, country_rows, gbp, headline, large_text, percent


def brand(snapshot: Snapshot):
    st.html("<style>" + Path(__file__).with_name("review.css").read_text(encoding="utf-8") + "</style>")
    st.html(f"""
        <div class="rp-brand">
          <div class="rp-mark" aria-hidden="true"><i></i><i></i><i></i></div>
          <div><strong>RetailPilot</strong><span>经营复盘</span>
          <small>Online Retail　·　{snapshot.expected[0]} 至 {snapshot.expected[-1]}　·　正向交易　·　GBP</small></div>
        </div>""")


def _chip(code):
    return f'<span class="rp-chip">{escape(code)}</span>'


def _rate(value, *, share=False):
    color = "flat" if not value else "up" if value > 0 else "down"
    return f'<span class="rp-{color}">{percent(value, signed=not share)}</span>'


def _value(fact: Fact, value):
    if value is None:
        return "—"
    if fact.unit == "笔":
        return f"{value:,} 笔"
    return gbp(value)


def _summary(book: EvidenceBook):
    facts, context = book.facts, book.context
    month, prior = context["month"], context["previous_month"]
    period = f"{prior} → {month}" if prior else month
    codes = "F06 · F07" if "F06" in facts else "F01 · F02"
    amount = facts["F01"].values
    if "change" in amount:
        label, figure = "全量金额变化", gbp(amount["change"], signed=True)
    else:
        label, figure = "本月正向交易金额", gbp(amount["current"])
    note = "仅展示有数据依据的本月指标。"
    if "F08" in facts:
        note = (f"大单组变化 {gbp(facts['F08'].values['change'], signed=True)}　"
                f"其余订单变化 {gbp(facts['F07'].values['change'], signed=True)}")
        note += "　" + _chip("F08 · F07")
    elif "C01" in facts:
        leader = book.report["results"]["rank_countries"]["countries"][0]
        note = (f"按全量金额变化排序，{escape(leader['country'])} 居首，"
                f"变化 {gbp(leader['change'], signed=True)}　" + _chip("C01"))
    elif "F06" in facts:
        note = "两期均以全期固定 P99 划分大单。" + _chip("F10")
    elif prior:
        note = "大单对照不可用。下方仅展示有数据依据的结果。"

    cards = []
    for code in ("F01", "F02", "F03"):
        fact = facts[code]
        values = fact.values
        detail = '<small>仅查本月</small>'
        if "previous" in values:
            detail = (_rate(values["rate"]) +
                      f'<small>上月 {_value(fact, values["previous"])}</small>')
        cards.append(f"""<article><div>{escape(fact.title)} {_chip(code)}</div>
            <strong>{_value(fact, values["current"])}</strong><div>{detail}</div></article>""")
    st.html(f"""
        <section class="rp-lead">
          <div><small>{period}　 /　 本地计算　 {_chip(codes)}</small>
            <strong>{escape(headline(book.report))}</strong>
            <div class="rp-note">{note}</div>
          </div>
          <div class="rp-hero-value"><small>{label}　{_chip('F01')}</small><b>{figure}</b></div>
        </section>
        <div class="rp-kpis">{''.join(cards)}</div>""")
    if book.report["results"].get("compare_large_orders", {}).get("direction_reversed"):
        st.warning("方向反转 · 剔除大单后，金额变化与全量方向相反。复盘时应同时保留两种口径。")
    for key, reason in book.report["errors"].items():
        if key == "previous_month":
            st.info(f"缺少 {previous(month)} 的月表记录，暂停环比、拆解与贡献分析。")
        else:
            st.warning(reason)


def _breakdown(book):
    if "F04" not in book.facts:
        if "decompose_change" in book.report["results"]:
            st.info("有一期没有订单，无法拆分订单量和平均订单金额的影响。")
        return
    effects = [(code, book.facts[code].values["value"]) for code in ("F04", "F05")]
    points = [0] + [value for _, value in effects]
    lo, hi = min(points), max(points)
    scale = hi - lo or 1
    zero = -lo * 100 / scale
    bars = []
    for code, value in effects:
        color = "#007b6c" if value >= 0 else "#c66a42"
        left, width = (min(0, value) - lo) * 100 / scale, abs(value) * 100 / scale
        bars.append(f"""
            <span>{escape(book.facts[code].title)}　{_chip(code)}</span>
            <div class="track" aria-hidden="true">
              <i style="left:{left:.3f}%;width:{width:.3f}%;background:{color}"></i>
              <b style="left:{zero:.3f}%"></b>
            </div><strong>{gbp(value, signed=True)}</strong>""")
    st.html(f"""<div class="rp-section">金额变化来自哪里？</div>
        <div class="rp-bars">{''.join(bars)}</div>
        <div class="rp-sub">竖线为零。按两期均值分解，两项相加得到全量金额变化，展示时分别四舍五入。</div>""")


def _comparison(book, *, countries=False):
    results, facts = book.report["results"], book.facts
    if countries:
        ranking = results["rank_countries"]
        groups = [("C00" if "count" in item else f"C{i:02}", item["country"])
                  for i, item in enumerate(country_rows(ranking), 1)]
        title, first, last = "国家与地区贡献", "国家或地区", "贡献率"
        note = escape(country_note(ranking)) + " 国家表仅支持全量，无法分国家剔除大单。"
    else:
        groups = [("F06", "全量"), ("F07", "剔除大单后")]
        if "F08" in facts:
            groups.append(("F08", "仅大单"))
        title, first, last = "大单对照", "订单范围", "金额环比"
        threshold = facts["F10"].values["value"]
        note = f"两期均将超过 £{threshold:,.4f} 的订单计为大单，使用全期固定 P99。 {_chip('F10')}"
    headings = [first, book.context["previous_month"], book.context["month"], "金额变化", last]
    headers = "".join(f"<th>{label}</th>" for label in headings)
    rows = []
    for code, label in groups:
        values = facts[code].values
        rate = _rate(values["contribution_rate"] if countries else values["rate"], share=countries)
        rows.append(f"""<tr><td>{escape(label)}　{_chip(code)}</td>
            <td>{gbp(values['previous'])}</td><td>{gbp(values['current'])}</td>
            <td>{gbp(values['change'], signed=True)}</td><td>{rate}</td></tr>""")
    st.html(f"""<div class="rp-section">{title}</div><div class="rp-table">
        <table><thead><tr>{headers}</tr></thead><tbody>{''.join(rows)}</tbody></table>
        <div class="rp-sub">{note}</div></div>""")
    if not countries and "F09" in facts:
        detail = large_text(results["explain_large_orders"])
        st.html(f'<div class="rp-detail">{_chip("F09")}　{escape(detail)}</div>')


def _answer(code, fact):
    v = fact.values
    if code == "F09":
        return percent(v["contribution_rate"], signed=False)
    if code == "F10":
        return f"£{v['value']:,.4f}"
    if code in ("F04", "F05"):
        return gbp(v["value"], signed=True)
    if code in ("F06", "F07") and v["rate"] is not None:
        return percent(v["rate"])
    if code.startswith("C"):
        return f"{gbp(v['change'], signed=True)}　{percent(v['contribution_rate'], signed=False)}"
    if code in ("F06", "F07", "F08"):
        return gbp(v["change"], signed=True)
    return _value(fact, v["current"])


def _sources(fact):
    tables = {}
    for row in fact.rows:
        record = {}
        for field, value in row.items():
            if field == "zero_filled":
                record["补零"] = "是" if value else "否"
            elif field != "table":
                record[field] = str(value) if value is not None else "—"
        tables.setdefault(row["table"], []).append(record)
    for table, rows in tables.items():
        st.caption(table)
        st.dataframe(rows, hide_index=True, width="stretch")
    st.caption("月份统一为 YYYY-MM。金额按源精度显示，横向滚动查看全部字段。")
    if any(row.get("zero_filled") for row in fact.rows):
        st.caption("补零行由程序标记，源表中没有该行。")


def render_evidence(book, *, key_prefix="review", citations=None):
    ctx, facts = book.context, book.facts
    codes = sorted(facts) if citations is None else list(citations)
    labels = {facts[code].ref: f"{code}　{facts[code].title}" for code in codes}
    default = next((code for code in ("F09", "C01", "F01") if code in codes), codes[0])
    st.html('<div class="rp-section">核对计算依据</div>')
    ref = st.selectbox("选择证据编号", list(labels), format_func=labels.get,
                       index=list(labels).index(facts[default].ref),
                       key=f"{key_prefix}_evidence_{ctx['review_id']}", label_visibility="collapsed")
    fact = book.resolve(ref)
    answer = _answer(ref.split("-")[0], fact)
    steps = "".join(f"<div>{escape(step)}</div>" for step in fact.formulas)
    files = " · ".join(dict.fromkeys(r["table"] for r in fact.rows))
    st.html(f"""
        <div class="rp-detail"><strong>{answer}</strong>{escape(fact.filters)}
        <div class="rp-kicker">计算过程　·　按原值计算，金额展示到分</div>
        <div class="rp-formula">{steps}</div>
        <div class="rp-kicker">来源　{escape(files)}</div></div>""")
    with st.expander(f"查看源表字段和原值 · {len(fact.rows)} 行"):
        _sources(fact)
    st.caption(f"引用　{fact.ref}　·　口径 v{ctx['catalog_version']}　·　公式 v{ctx['formula_version']}")
    with st.expander("查看工具、交易口径与快照"):
        st.code(fact.tool, language=None)
        st.write(CATALOG["scope"])
        st.code(ctx["snapshot"], language=None)
        st.json(json.dumps(book.report["results"][fact.tool], ensure_ascii=False, default=str), expanded=False)
    st.download_button("下载本次复盘的全部证据" if citations is None else "下载本次问数证据",
                       book.to_json(), key=f"{key_prefix}_download_{ctx['review_id']}",
                       file_name=f"RetailPilot-{ctx['review_id']}.json",
                       mime="application/json", on_click="ignore", width="stretch")


def render_review(snapshot: Snapshot, selected: str):
    top = st.container()
    left, right = st.columns([1.65, 1], gap="medium")
    with left.container(border=True, key="rp_analysis"):
        paired = len(snapshot.period(selected)) == 2
        focus, limit = "large_orders", 5
        if paired:
            options, count = st.columns([3, 1])
            choice = options.radio("补充分析", ["大单构成", "国家与地区"], horizontal=True)
            if choice == "国家与地区":
                focus = "countries"
                limit = count.selectbox("展示前几名", [1, 3, 5, 10], index=2)
        try:
            book = build_evidence(snapshot, selected, focus=focus, limit=limit)
        except DataError as exc:
            st.error(f"无法核实本次复盘。{exc}")
            return
        with top:
            _summary(book)
        _breakdown(book)
        if "F06" in book.facts:
            _comparison(book)
        if "rank_countries" in book.report["results"]:
            _comparison(book, countries=True)
        if not paired:
            st.markdown("#### 如何核对本月指标？")
            st.write("选择 F01 查看正向交易金额，选择 F02 查看订单数。用金额除以订单数，可核对 F03 平均订单金额。")
        st.caption("正向交易金额不等于利润。变化拆解只能描述金额构成，判断促销效果还需要触达和对照数据。")
    with right.container(border=True, key="rp_evidence"):
        render_evidence(book)
