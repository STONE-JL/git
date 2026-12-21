"""Run the handoff scenario against llama.cpp on loopback. No cloud fallback."""
import sqlite3
import tempfile
from contextlib import closing
from pathlib import Path

from brief import render
from data import DataError, load_snapshot
from events import feedback
from model_adapter import LOCAL
from workflow import Conversation


def main():
    data = load_snapshot()
    chat = Conversation()
    with tempfile.TemporaryDirectory() as tmp:
        db = Path(tmp) / "demo.sqlite3"

        def turn(text):
            item = chat.submit(text, snapshot=data, config=LOCAL, path=db)
            run = item.run
            print(text, run.status, run.month, run.calls, run.tools, run.elapsed_ms, "ms", run.tokens, "tokens")
            print(item.message, flush=True)
            if run.status in ("failed", "partial", "clarify") or not run.saved:
                raise SystemExit("该轮未完成，检查本机模型与数据。")
            return item

        turn("11 月增长全靠大单吗？")
        old = chat.active["citations"]["F09"]
        print("大单贡献率", format(chat.active["book"].resolve(old).values["contribution_rate"], ".2%"))
        turn("那 8 月呢？")
        book = chat.active["book"]
        try:
            book.resolve(old)
        except DataError:
            print("跨月引用已失效。")
        else:
            raise SystemExit("错误沿用了上轮引用。")
        if (book.context["previous_month"] != "2011-07" or book.context["month"] != "2011-08"
                or "方向反转" not in chat.active["answer"].splitlines()[0] or "F09" not in book.facts):
            raise SystemExit("未取得可核实的 7 月和 8 月对照。")
        guard = turn("能写成促销有效吗？")
        if guard.run.status != "blocked" or guard.run.calls:
            raise SystemExit("未阻止因果推断。")
        report = turn("生成一份给主管的月报")
        text, pending = render(book, chat.report)
        if pending or report.run.calls or old in text or book.facts["F09"].ref not in text:
            raise SystemExit("月报依据不匹配。")
        if not feedback(report.run, "有帮助", db):
            raise SystemExit("无法记录验收反馈。")
        with closing(sqlite3.connect(db)) as conn:
            count = conn.execute("SELECT count(*) FROM turns WHERE task_id=?", (chat.task_id,)).fetchone()[0]
            if count != 4:
                raise SystemExit("轮次日志数量异常。")
        print("本机四轮验收通过 · 草稿、来源和临时反馈均已核对 ·", data.version[:12])


if __name__ == "__main__":
    main()
