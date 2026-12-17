"""Opt-in real provider smoke check. Never run during unittest discovery."""
import sys

from agent import ask
from data import DataError, load_snapshot
from model_adapter import ModelError, settings
from tools import explain_large_orders, get_monthly


def main():
    try:
        config = settings()
        data = load_snapshot()
        month = data.focus
        query = f"{month} 有多少笔正向订单？"
        first = ask(query, snapshot=data, config=config)
        like = first["results"].get("get_monthly", {})
        if (first["errors"] or first["calls"] != 1
                or like.get("orders") != get_monthly(month, snapshot=data)["orders"]):
            raise ModelError("单月联调未能正确调用订单查询。")
        print("单月问数通过 · get_monthly ·", first["answer"])
        expected = explain_large_orders(month, snapshot=data)
        second = ask(f"{month} 的交易额变化有多少来自大单？请分析大单贡献率。",
                     snapshot=data, config=config)
        if (second["errors"] or second["calls"] != 2
                or second["results"].get("explain_large_orders") != expected):
            raise ModelError("两轮补查未完成。" + " ".join(second["errors"].values()))
        print("两轮问数通过 ·", " → ".join(second["results"]))
        print(second["answer"])
        print(f"实际模型请求共 3 次 · 数据快照 {data.version[:12]}")
    except (ModelError, DataError) as exc:
        sys.exit(f"联调未完成。{exc}")


if __name__ == "__main__":
    main()
