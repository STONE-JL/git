"""Opt-in real provider smoke check. Never run during unittest discovery."""
import argparse
import sys

from agent import ask
from data import DataError, load_snapshot
from model_adapter import ModelError, check_model_access, settings
from tools import explain_large_orders, get_monthly


def main(*, auth_only=False, orders_only=False):
    try:
        config = settings()
        print("本地推理 · Qwen3 4B" if config.local else "已配置的外部 API")
        if auth_only:
            check_model_access(config)
            print("只读模型信息查询通过。未读取经营数据，尚未验证模型生成和工具调用权限。")
            return
        data = load_snapshot()
        month = data.focus
        query = f"{month} 有多少笔正向订单？"
        first = ask(query, snapshot=data, config=config)
        like = first["results"].get("get_monthly", {})
        expected_orders = get_monthly(month, snapshot=data)["orders"]
        if (first["errors"] or first["calls"] != 1 or set(first["citations"]) != {"F02"}
                or like.get("orders") != expected_orders
                or first["book"].resolve(first["citations"]["F02"]).values["current"] != expected_orders):
            raise ModelError("单月联调未能正确调用订单查询。")
        print("单月问数通过 · get_monthly ·", first["answer"])
        if orders_only:
            return
        expected = explain_large_orders(month, snapshot=data)
        second = ask(f"{month} 的交易额变化有多少来自大单？请分析大单贡献率。",
                     snapshot=data, config=config)
        if (second["errors"] or second["calls"] != 2
                or second["results"].get("explain_large_orders") != expected
                or "F09" not in second["citations"]
                or second["book"].resolve(second["citations"]["F09"]).values["contribution_rate"]
                != expected["contribution_rate"]):
            raise ModelError("两轮补查未完成。" + " ".join(second["errors"].values()))
        print("两轮问数与 F09 对账通过 ·", " → ".join(second["results"]))
        print(second["answer"])
        print(f"实际模型请求共 3 次 · 数据快照 {data.version[:12]}")
    except (ModelError, DataError) as exc:
        sys.exit(f"联调未完成。{exc}")


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description="RetailPilot 真实接口联调，默认执行两道问数题。")
    mode = parser.add_mutually_exclusive_group()
    mode.add_argument("--auth-only", action="store_true",
                      help="仅向 OpenAI 官方接口发送一次模型信息 GET 请求，不生成回答。")
    mode.add_argument("--orders-only", action="store_true",
                      help="仅核验订单数 F02，不执行大单补查。")
    args = parser.parse_args()
    main(auth_only=args.auth_only, orders_only=args.orders_only)
