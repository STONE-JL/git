"""Render only local tool results. Chat text from the provider is never interpolated."""
if __package__:
    from .data import DataError
    from .facts import EvidenceBook
    from .review import country_note, country_rows, gbp, headline, large_text, percent
else:
    from data import DataError
    from facts import EvidenceBook
    from review import country_note, country_rows, gbp, headline, large_text, percent


def compose(book: EvidenceBook, lead=None):
    """Attach local labels to each claim and return the exact references for the UI."""
    facts = book.facts
    results = book.report["results"]
    month = book.context["month"]
    citations = {}
    lines = []

    def claim(sentence, *codes):
        if not codes or any(code not in facts for code in codes):
            raise DataError("回答缺少本次查询的依据，已停止展示。")
        for code in codes:
            citations[code] = book.resolve(facts[code].ref).ref
        lines.append(sentence + " " + " ".join(f"[{code}]" for code in codes))

    def monthly():
        for code in ("F01", "F02", "F03"):
            if code not in facts:
                continue
            item = facts[code]
            value = item.values["current"]
            display = f"{value:,} 笔" if code == "F02" else gbp(value)
            if value is None:
                display = "无可用值"
            claim(f"{item.title} {display}", code)

    def breakdown():
        amount = facts["F01"].values
        claim(f"正向交易金额 {gbp(amount['current'])}，较上月变化 {gbp(amount['change'], signed=True)}。", "F01")
        if "F04" not in facts:
            claim("有一期没有订单，无法拆分平均订单金额与订单量的影响。", "F02", "F03")
            return
        pairs = [("F02", "F04"), ("F03", "F05")]
        if lead in ("F03", "F05"):
            pairs.reverse()
        for metric, effect in pairs:
            item = facts[metric]
            current = item.values["current"]
            display = f"{current:,} 笔" if metric == "F02" else gbp(current)
            change = gbp(facts[effect].values["value"], signed=True)
            claim(f"{item.title} {display}，环比 {percent(item.values['rate'])}，对应金额变化 {change}。",
                  metric, effect)

    def comparison():
        claim(headline(book.report), "F06", "F07")
        if "F09" in facts:
            claim(large_text(results["explain_large_orders"]), "F08", "F07", "F09")
        threshold = facts["F10"].values["value"]
        claim(f"两期均按全期固定 P99 划分大单，门槛约 £{threshold:,.4f}。", "F10")

    def countries():
        ranking = results["rank_countries"]
        codes = []
        for i, row in enumerate(country_rows(ranking), 1):
            code = "C00" if "count" in row else f"C{i:02}"
            codes.append(code)
            values = facts[code].values
            share = values["contribution_rate"]
            detail = f"，贡献率 {percent(share, signed=False)}" if share is not None else ""
            claim(f"{row['country']} 金额变化 {gbp(values['change'], signed=True)}{detail}。", code)
        claim(country_note(ranking), "F01", *codes)

    if lead is not None and lead not in facts:
        raise DataError("模型建议的引用不属于本次查询。")
    if book.context["focus"] == "single":
        monthly()
    else:
        paired = "F06" in facts
        first = paired and (results["compare_large_orders"]["direction_reversed"]
                            or book.context["focus"] == "large_orders" or lead in ("F06", "F07"))
        if first:
            comparison()
        if "rank_countries" in results:
            countries()
        if "decompose_change" in results:
            breakdown()
        else:
            monthly()
        if paired and not first:
            comparison()
    return f"【{month}】" + "\n".join(lines), citations
