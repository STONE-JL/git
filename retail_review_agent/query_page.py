"""Single-turn UI. Store one answer, never feed it into a later model turn."""
from html import escape

import streamlit as st

from agent import ask, example
from data import CATALOG, DataError
from model_adapter import ModelError, settings
from review_page import render_evidence


TOOL_NAMES = {
    "get_monthly": "月度指标", "decompose_change": "变化拆解",
    "compare_large_orders": "大单对照", "explain_large_orders": "大单贡献",
    "rank_countries": "国家贡献",
}
MODEL = "模型问数"
LOCAL = "本地示例"


def _fill_question(questions):
    chosen = st.session_state.get("suggestion")
    if chosen:
        st.session_state["query_text"] = questions[chosen]
        st.session_state.pop("latest_query", None)


def _display(question, result, config):
    book = result["book"]
    context = book.context
    prior, month = context["previous_month"], context["month"]
    period = f"{prior} → {month}" if prior else month
    n = result["calls"]
    label = "本机 Qwen3 4B" if config and config.local else "云端模型"
    mode = f"{label} · 请求 {n} 次" if n else "本地示例 · 未调用模型"
    left, right = st.columns([1.65, 1], gap="medium")
    with left.container(border=True, key="rp_answer"):
        st.html(f"""<div class="rp-question"><small>{mode}　 /　 {period}　 /　 正向交易</small>
            <strong>{escape(question)}</strong></div>""")
        for message in result["errors"].values():
            st.warning(f"仅展示已核实的部分。{message}")
        st.text(result["answer"])
        st.caption("方括号内的编号对应本次计算依据。金额为英镑，变化拆解不能证明促销效果。")
        steps = "<b>→</b>".join(f"<span>{i}　{TOOL_NAMES[name]}</span>"
                                for i, name in enumerate(result["results"], 1))
        st.html(f'<div class="rp-section">已完成的分析步骤</div><div class="rp-path">{steps}</div>')
        with st.expander("查看工具名称、来源和版本"):
            for name, item in result["results"].items():
                st.caption(f"{TOOL_NAMES[name]}　·　{name}　·　{item['month']}")
                st.code(", ".join(item["sources"]), language=None)
            st.caption(f"数据快照 {context['snapshot'][:12]}　·　口径 v{context['catalog_version']}")
    with right.container(border=True, key="rp_query_evidence"):
        render_evidence(book, key_prefix="query", citations=result["citations"])


def intelligent_query(snapshot, selected):
    try:
        config = settings()
    except ModelError as exc:
        config = None
        st.info(f"本地模式 · {exc} 仍可查看下方示例或月度复盘。")

    questions = {"orders": f"{selected} 有多少笔正向订单？",
                 "large_orders": f"{selected} 的交易额变化有多少来自大单？",
                 "base": f"{selected} 的金额变化如何拆解？",
                 "countries": f"{selected} 各国贡献排名第一的是谁？"}
    with st.container(border=True, key="rp_question"):
        title, toggle = st.columns([1.65, 1], vertical_alignment="center")
        title.html('<div class="rp-prompt">想了解哪项经营变化？</div>')
        mode = toggle.segmented_control("分析方式", [MODEL, LOCAL] if config else [LOCAL],
                                        default=MODEL if config else LOCAL, label_visibility="collapsed")
        mode = mode or LOCAL
        context = (selected, snapshot.version, CATALOG["version"], mode,
                   (config.local, config.model) if config else None)
        if st.session_state.get("query_context") != context:
            st.session_state["query_context"] = context
            for key in ("latest_query", "suggestion", "query_text"):
                st.session_state.pop(key, None)

        if mode == LOCAL:
            st.caption("选择预设任务，用当前月份的真实数据计算。使用固定工具流程，不请求模型。")
            task = st.pills("本地示例问题", list(questions), default="large_orders",
                            format_func=questions.get, label_visibility="collapsed")
            if not task:
                st.session_state.pop("latest_query", None)
                return
            question = questions[task]
            if st.session_state.get("latest_query", (None,))[0] != question:
                st.session_state.pop("latest_query", None)
                try:
                    result = example(task, month=selected, snapshot=snapshot)
                except DataError as exc:
                    st.warning(str(exc))
                    return
                st.session_state["latest_query"] = (question, result)
        else:
            if config.local:
                st.caption("本机推理 · Qwen3 4B　｜　问题和分析数据留在本机，不消耗云端 API 额度。请写明一个完整月。")
            else:
                st.caption("外部模型 · 每次问一个完整月。提交后向已配置的模型发送问题、可选月份及必要汇总值。")
            with st.form("ask_question"):
                field, submit = st.columns([5, 1], vertical_alignment="bottom")
                question = field.text_input("经营问题", placeholder=questions["large_orders"],
                                            max_chars=500, key="query_text", label_visibility="collapsed")
                submitted = submit.form_submit_button("开始分析", type="primary", width="stretch")
            st.pills("点击填入问题，再提交分析", list(questions), format_func=questions.get,
                     key="suggestion", on_change=_fill_question, args=(questions,))
            if submitted:
                st.session_state.pop("latest_query", None)
                try:
                    with st.spinner("正在选择工具并核对来源…"):
                        result = ask(question, snapshot=snapshot, config=config)
                except (ModelError, DataError) as exc:
                    st.warning(str(exc))
                    st.caption("本次未生成答案。可以修改问题后重新提交，或切换到本地示例。")
                    return
                st.session_state["latest_query"] = (question, result)

    if "latest_query" in st.session_state:
        _display(*st.session_state["latest_query"], config)
    else:
        st.caption("可查正向交易金额、订单数、平均订单金额、环比拆解、大单影响及全量国家贡献。")
