"""Streamlit conversation, feedback and locally editable evidence-backed reports."""
from dataclasses import replace
from html import escape
import re

import streamlit as st

import brief
import events
from workflow import Conversation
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
    if chosen in questions:
        st.session_state["query_text"] = questions[chosen]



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


def _clear_chat():
    for key in list(st.session_state):
        if key in ("latest_query", "conversation") or key.startswith("brief_"):
            st.session_state.pop(key, None)
    # Assign values so the browser resets its existing controls on rerun.
    st.session_state["query_text"] = ""
    st.session_state["suggestion"] = None


def _restore(initial):
    for name in ("observations", "hypotheses", "next_steps"):
        st.session_state[f"brief_{initial.review_id}_{name}"] = getattr(initial, name)


def _editor(chat):
    book, initial = chat.active["book"], chat.report
    source = initial.review_id
    with st.container(border=True):
        title, reset = st.columns([4, 1], vertical_alignment="center")
        title.subheader(f"{book.context['month']} 经营月报")
        reset.button("恢复草稿", on_click=_restore, args=(initial,), width="stretch")
        st.caption("编辑后按 Ctrl+Enter 或移出输入框更新预览。改写或新增的行会标记为待复核，来源由系统生成。")
        changes = {}
        for name, title, height in (("observations", "已观察变化", 210),
                                    ("hypotheses", "待核实假设", 86), ("next_steps", "建议补充的数据", 86)):
            key = f"brief_{source}_{name}"
            if key not in st.session_state:
                st.session_state[key] = getattr(initial, name)
            changes[name] = st.text_area(title, height=height, key=key, max_chars=16000)
        content, pending = brief.render(book, replace(initial, **changes))
        if pending:
            st.warning(f"有 {pending} 处待复核，复制和下载时均保留标记。")
        else:
            st.caption("观察内容可回溯至本次依据。假设仍需额外数据验证。")
        with st.expander("预览并复制月报"):
            st.code(content, language=None, wrap_lines=True)
        st.download_button("下载月报 · TXT", content, file_name=f"RetailPilot-{source}.txt",
                           mime="text/plain", type="primary", on_click="ignore")


def _history(chat):
    if len(chat.history) < 2:
        return
    with st.expander(f"此前对话 · {len(chat.history) - 1} 轮"):
        st.caption("历史摘要仅供回顾。当前回答和月报只使用最新一轮有效依据。")
        for turn in chat.history[:-1]:
            summary = re.sub(r"\s*\[[CF]\d+\]", "", turn.message)
            st.html(f'<div class="rp-detail"><b>{escape(turn.question)}</b><br>{escape(summary)}</div>')


def _actions(chat):
    turn = chat.history[-1]
    run = turn.run
    with st.container(border=True):
        left, right = st.columns([3, 1], vertical_alignment="center")
        status = {"verified": "已核对", "partial": "部分完成", "failed": "未完成",
                  "blocked": "超出证据范围", "clarify": "需澄清"}[run.status]
        tokens = f"{run.tokens} tokens" if run.tokens is not None else "未返回完整用量"
        left.caption(f"本轮 · {status}　｜　{run.elapsed_ms / 1000:.2f} 秒　｜　模型 {run.calls} 次　｜　"
                     f"工具 {len(run.tools)} 次　｜　{tokens}")
        if chat.active and not chat.report:
            if right.button("生成月报", type="primary", width="stretch"):
                chat.make_report()
                st.rerun()
        if not run.saved:
            st.caption("匿名日志暂不可写，本轮反馈不可用。")
        else:
            with left:
                rating = st.pills("评价本轮结果", events.FEEDBACK, key=f"feedback_{run.event_id}")
                if rating:
                    if events.feedback(run, rating):
                        st.caption("本轮反馈已保存在本机。")
                    else:
                        st.warning("反馈未保存，请检查本机日志目录。")
        with st.expander("查看本轮记录"):
            st.caption("只在本机记录匿名任务号、运行方式、工具、月份、版本、耗时、校验状态、用量和反馈。"
                       "不保存问题原文、回答、月报正文或密钥。清空对话不会删除匿名日志。")
            st.code(f"任务 {run.task_id[:12]} · {run.mode} · {run.action} · {run.month or '未确定期间'}"
                    f" · {events.PROMPT_VERSION} · {run.snapshot[:12]}\n"
                    + (" → ".join(run.tools) or "本轮没有调用业务工具"), language=None)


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
        title.html('<div class="rp-prompt">经营复盘助手</div>')
        mode = toggle.segmented_control("分析方式", [MODEL, LOCAL] if config else [LOCAL],
                                        default=MODEL if config else LOCAL, label_visibility="collapsed")
        mode = mode or LOCAL
        context = (selected, snapshot.version, CATALOG["version"], mode,
                   (config.local, config.model) if config else None)
        if st.session_state.get("query_context") != context:
            _clear_chat()
            st.session_state["query_context"] = context
        if "conversation" not in st.session_state:
            st.session_state["conversation"] = Conversation()
        chat = st.session_state["conversation"]
        if mode == LOCAL:
            st.caption("固定工具流程，不请求模型。可切换任务、核对证据并生成月报。")
            task = st.pills("本地示例问题", list(questions), default="large_orders",
                            format_func=questions.get, label_visibility="collapsed")
            if not task:
                _clear_chat()
                return
            if not chat.active or chat.active_question != questions[task]:
                chat.submit(questions[task], snapshot=snapshot, config=None, example_task=task, selected=selected)
        else:
            if config.local:
                st.caption("本机推理 · Qwen3 4B　｜　对话和数据留在本机。首问写明月份，后续可以追问或生成月报。")
            else:
                st.caption("外部模型 · 提交后向配置的服务发送本轮问题、必要的上下文条件、可用月份及汇总值。")
            if chat.context:
                ctx = chat.context
                scope = "剔除大单" if ctx.get("trimmed") else "全量正向交易"
                country = ctx.get("country") or ""
                st.caption(f"当前上下文　{ctx['month']}　·　{scope}　{country}　｜　换月请在对话中追问。"
                           "切换顶部月份、模式或提交新分析会重置当前草稿。")
            with st.form("ask_question"):
                field, submit = st.columns([5, 1], vertical_alignment="bottom")
                question = field.text_input("经营问题", placeholder="那 8 月呢？" if chat.active else questions["large_orders"],
                                            max_chars=500, key="query_text", label_visibility="collapsed")
                submitted = submit.form_submit_button("提交追问" if chat.active else "开始分析",
                                                      type="primary", width="stretch")
            if submitted:
                with st.spinner("正在核对上下文与分析依据…"):
                    chat.submit(question, snapshot=snapshot, config=config)
                st.rerun()
            if chat.active:
                options = {m: f"那 {m} 呢？" for m in reversed(snapshot.comparable) if m != chat.context["month"]}
                options = dict(list(options.items())[:2])
                options.update(country="按全量查看英国贡献", cause="能写成促销有效吗？", report="生成一份给主管的月报")
            else:
                options = questions
            st.pills("点击填入问题，再提交分析", list(options), format_func=options.get,
                     key="suggestion", on_change=_fill_question, args=(options,))
            if chat.history:
                st.button("清空对话和草稿", on_click=_clear_chat)
    if not chat.history:
        st.caption("可查正向交易金额、订单数、平均订单金额、环比拆解、大单影响及全量国家贡献。")
        return
    _history(chat)
    latest = chat.history[-1]
    if latest.run.action == "report":
        st.success(latest.message)
    if latest.run.status in ("blocked", "clarify", "failed"):
        st.warning(latest.message)
    if chat.active:
        st.session_state["latest_query"] = (chat.active_question, chat.active)
        _display(chat.active_question, chat.active, config)
    else:
        st.session_state.pop("latest_query", None)
    _actions(chat)
    if chat.report:
        _editor(chat)
