"""Conversation state is local to one tab. Only structured constraints cross turns."""
from dataclasses import dataclass, field
import re
from uuid import uuid4

if __package__:
    from . import agent, brief, events
    from .data import CATALOG, DataError
    from .intent import REASONS, country_name, question_month, trimmed_scope
else:
    import agent, brief, events
    from data import CATALOG, DataError
    from intent import REASONS, country_name, question_month, trimmed_scope


_MONTH_ONLY = re.compile(
    r"(?:那|那么|再看|改看|换成|换到|看看|请问)?(?:(?:\d{4})(?:年|[-/.]))?"
    r"(?:\d{1,2}|[一二三四五六七八九十]{1,2})月?(?:呢|的呢|怎么样)?[？?。]?"
)
_REPORT = re.compile(r"月报|复盘报告|经营报告|给主管的摘要|生成摘要|写一份报告")
_FULL = re.compile(r"全量|恢复全部|包含大单|含大单的全量")
_METRICS = {"orders": "有多少笔正向订单", "positive_amount": "正向交易金额是多少",
            "aov": "平均订单金额是多少", "all": "交易额、订单数和平均订单金额是多少"}


def repeat_task(context, month):
    focus = context["focus"]
    if focus == "single":
        task = _METRICS[context["metric"]]
    elif focus == "countries":
        if context.get("country"):
            task = f"{context['country']} 的金额变化和贡献率是多少"
        elif context.get("limit"):
            task = f"各国贡献排名前 {context['limit']} 名有哪些"
        else:
            raise DataError("上轮国家补查未完成，请重新指定国家或排名数量。")
    elif context.get("trimmed"):
        task = "剔除大单后，交易额环比变化多少"
    elif focus == "large_orders":
        task = "的交易额变化有多少来自大单？请分析大单贡献率"
    else:
        task = "的金额变化如何拆解"
    return f"{month} {task}？"


def _resolve(text, data, prior):
    month = question_month(text, data)
    target = month or (prior and prior["month"])
    if not target:
        raise DataError(REASONS["month"])
    if _MONTH_ONLY.fullmatch(re.sub(r"\s+", "", text)):
        if not month or not prior:
            raise DataError("请同时写明月份和要查的指标，或指定复盘任务。")
        return repeat_task(prior, target), target
    country = country_name(text, data)
    national = country or re.search(r"国家|各国|地区|国别", text)
    if prior and prior.get("trimmed") and not _FULL.search(text):
        if national:
            raise DataError(REASONS["cross"] + f"如需更换口径，请明确月份，例如“{target} 按全量查看英国贡献”。")
        if not trimmed_scope(text):
            text = "剔除大单后，" + text
    if (prior and not national and not _FULL.search(text)
            and re.fullmatch(r"(?:那|那么)?(?:这个|该|其|的)?贡献率?(?:呢|是多少|多少)?[？?。]?", text.strip())):
        if prior["focus"] in ("countries", "large_orders"):
            return repeat_task(prior, target), target
        raise DataError("请说明要查大单贡献，还是某个国家的贡献。")
    if country and not re.search(r"增长|变化|下降|排名|贡献|订单|金额|销售|交易|大单|大额|P99", text, re.I):
        # A short drill-down like “那英国呢？” inherits the comparison period.
        if prior and prior["focus"] != "single" and not re.search(r"去掉|排除|剔除", text):
            text += " 请查该国金额变化和贡献率。"
    if not month and not re.search(
            r"大单|大额|订单|金额|多少单|多少笔|单量|交易|国家|各国|地区|贡献|拆解|环比|销售|复盘|平均|AOV", text, re.I):
        raise DataError("请说明想沿用的指标、月份或分析范围。")
    return (text if month else f"{target} {text}"), target


@dataclass
class Turn:
    question: str
    message: str
    run: events.Run


@dataclass
class Conversation:
    task_id: str = field(default_factory=lambda: uuid4().hex)
    history: list[Turn] = field(default_factory=list)
    active: dict | None = None
    active_question: str = ""
    report: brief.Brief | None = None
    source: tuple | None = None

    @property
    def context(self):
        return self.active["book"].context if self.active else None

    def _forget(self):
        self.active = self.report = None
        self.active_question = ""

    def submit(self, question, *, snapshot, config, example_task=None, selected=None, path=None):
        mode = "example" if example_task else ("qwen" if config and config.local else "api")
        source = (snapshot.version, CATALOG["version"], mode)
        if self.source and self.source != source:
            self._forget()
            self.history.clear()
            self.task_id = uuid4().hex
        self.source = source
        run = events.Run(self.task_id, mode, snapshot.version, CATALOG["version"])
        text = question.strip()
        with events.measure(run, path):
            try:
                message = self._handle(text, snapshot, config, run, example_task, selected)
            except (DataError, agent.ModelError, events.BudgetError) as exc:
                self._forget()
                run.status = "clarify" if isinstance(exc, DataError) and run.calls == 0 else "failed"
                message = str(exc)
        turn = Turn(text[:500], message, run)
        self.history.append(turn)
        self.history = self.history[-12:]
        return turn

    def _handle(self, text, data, config, run, example_task, selected):
        if not text or len(text) > 500:
            raise DataError("请提交 1 至 500 个字符的经营问题。")
        prior = self.context
        if example_task:
            self._forget()
            run.month = selected
            result = agent.example(example_task, snapshot=data, month=selected)
        else:
            limits = []
            if re.search(r"促销|广告|投放|活动效果|因果", text):
                limits.append(REASONS["causality"])
            if re.search(r"利润|毛利|净收入|净营收|ROI|投产比|profit", text, re.I):
                limits.append(REASONS["finance"])
            if limits:
                run.action, run.status = "boundary", "blocked"
                # “月报” alone does not identify a different month.
                if prior and not re.search(r"(?:[0-9一二三四五六七八九十上本个]\s*月|\d{4}[-/.])", text):
                    run.month = prior["month"]
                    return " ".join(limits) + f" 仍可引用 {run.month} 已核实的交易事实。"
                self._forget()
                return " ".join(limits)
            make_report = bool(_REPORT.search(text))
            if make_report:
                requested = question_month(text, data)
                run.action = "report"
                changes = (country_name(text, data) or re.search(
                    r"大单|大额|剔除|国家|地区|各国|全量|单量|订单|金额|贡献|环比|变化|拆解", text))
                if prior and (not requested or requested == prior["month"]) and not changes:
                    return self._draft(run)
                if not requested and not prior:
                    raise DataError("请先指定月份并完成分析，再生成月报。")
                if not changes:
                    text = repeat_task(prior, requested) if prior else f"{requested} 的金额变化如何拆解？"
            resolved, run.month = _resolve(text, data, prior)
            self._forget()
            if config is None:
                raise DataError("模型未配置，请使用本地示例。")
            result = agent.ask(resolved, snapshot=data, config=config)
        self.active = result
        self.active_question = text if example_task else resolved
        run.status = "partial" if result["errors"] else "verified"
        if run.action == "report":
            return self._draft(run)
        return result["answer"].splitlines()[0]

    def _draft(self, run):
        if not self.active:
            raise DataError("尚无可核实的结果，请先完成一次分析。")
        run.month = self.context["month"]
        run.status = "partial" if self.active["errors"] else "verified"
        self.report = brief.draft(self.active["book"])
        return f"已根据 {run.month} 的当前证据生成月报草稿。"

    def make_report(self, path=None):
        if not self.active or not self.source:
            raise DataError("尚无可核实的结果，请先完成一次分析。")
        snapshot, catalog, mode = self.source
        run = events.Run(self.task_id, mode, snapshot, catalog, action="report")
        with events.measure(run, path):
            turn = Turn("生成月报", self._draft(run), run)
        self.history.append(turn)
        self.history = self.history[-12:]
        return turn
