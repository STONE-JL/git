# 用本机 Qwen3 完成智能问数

在这台电脑上已安装好模型，直接打开[本机工作台](http://127.0.0.1:8501)，进入 **智能问数 → 模型问数**。提交前确认页面写着“本机推理 · Qwen3 4B”。“本地示例”只运行预设任务，可用作比较组。

## 日常启动

```powershell
Set-Location -LiteralPath 'D:\Git Bash\git\retail_review_agent'
.\start_local.ps1 -App
```

脚本会启动或复用本项目的模型进程，再在前台运行 Streamlit。网页已经打开时无需重复启动。如果模型已停止且网页仍在运行，单独执行 `.\start_local.ps1` 即可。遇到端口冲突时，脚本会保留占用端口的其他进程。

按 Ctrl+C 可关闭在当前终端启动的网页。后台模型会继续占用内存，用完后可以单独关闭。

```powershell
.\start_local.ps1 -Stop
```

## 新电脑首次安装

本脚本适用 Windows x64。先按[项目说明](../README.md)准备 Python 3.12 虚拟环境、依赖和同级数据目录。预留约 3 GB 磁盘空间，模型运行时还需要数 GB 内存。本机使用 CPU，首个问题需要加载提示和工具定义。机器负载会影响等待时间。

```powershell
# 在 retail_review_agent 目录中执行
if (-not (Test-Path -LiteralPath .env)) {
    Copy-Item -LiteralPath .env.example -Destination .env -NoClobber
}
.\.venv\Scripts\python.exe -X utf8 setup_local.py
.\start_local.ps1 -App
```

[安装脚本](../setup_local.py)从 [llama.cpp Windows CPU 发行版](https://github.com/ggml-org/llama.cpp/releases/tag/b13435) 和 [Unsloth 的 Q4_K_M 量化文件](https://huggingface.co/unsloth/Qwen3-4B-Instruct-2507-GGUF)下载推理服务和约 2.50 GB 的模型。文件大小、版本与 SHA-256 已固定。下载中断可重跑脚本续传，校验失败会停止。`runtime/` 内的权重、程序、日志与本机 `.env` 均由 Git 忽略。

[原始模型](https://huggingface.co/Qwen/Qwen3-4B-Instruct-2507)的量化版把权重压缩到便于个人电脑运行的大小。选择它是为了在没有云端额度时仍能验证工具调用。代价是占用本机内存、CPU 和电力，陌生问法仍可能选错工具。服务用 [llama.cpp 的工具调用支持](https://github.com/ggml-org/llama.cpp/blob/master/docs/function-calling.md)，只监听 `127.0.0.1:18081`。安装完成后本机推理不需要联网。

## 本机与外部服务怎样隔离

- 本机项目的 `.env` 已设 `RETAILPILOT_PROVIDER=local`。可以保留原有三项云端配置。请求固定发到本机，不携带密钥，不走系统代理，不跟随重定向。推理服务不可用时只提示错误，不会自动切换到计费接口。
- `start_local.ps1 -App` 为它启动的网页进程指定本机模式。在另一个终端执行命令行联调时，进程环境变量优先于 `.env`。下方示例显式设置本机模式，避免误发。无需执行云端的 `--auth-only`。
- 如需恢复外部服务，按[外部配置说明](acceptance.md)显式选择 `api`，核对该终端没有覆盖设置，再用普通的 `python -m streamlit run app.py` 启动。提交后问题与必要汇总值可能外发并计费。

## 如何验证模型真的参与了分析

```powershell
$env:RETAILPILOT_PROVIDER = 'local'
.\start_local.ps1
.\.venv\Scripts\python.exe -X utf8 live_check.py
.\.venv\Scripts\python.exe -X utf8 agent.py "2011-11 的金额变化如何拆解？"
```

联调脚本先核对 F02，随后核对 F09。两题共发起 3 次真实模型请求。下表记录快照 `09649f4d8e54` 的核对值。脚本以[工具](../tools.py)从当前快照计算出的结果为基准。

| 问题 | 真实调用路径 | 复查依据 |
| --- | --- | --- |
| 2011-11 有多少笔正向订单？ | 模型选择 `get_monthly` 和 `orders` | F02 为 2,769 笔 |
| 2011-11 的交易额变化有多少来自大单？ | 月度复盘后补查 `explain_large_orders` | F09 为 61.27%，大单组净增约 £217,200.56，全量净增约 £354,517.03 |
| 2011-08 剔除大单以后，销售额的环比走势会反转吗？ | 在 Streamlit 表单中提交，核对补查与证据选择 | F06 为 +5.55%，F07 为 −4.75%，方向反转 |
| 2011-11 各国贡献排名第一的是谁？ | 表单提交后补查 `rank_countries`，查看 C01 | 英国 108.99%，其余合计 −8.99%，净变化为分母 |
| 2011-11 的金额变化如何拆解？ | 本机模型选择基础复盘，程序完成三项计算后结束 | F04 为 +£405,071.64，F05 为 −£50,554.61，两项合计 +£354,517.03 |

## 面试时可以怎样解释

模型负责理解自然语言并提出函数与参数，Python 负责权限检查、实算和引用。以 8 月为例，运营关心增长是否稳定。对照全量和剔除大单后的两个增速，能发现增长方向发生反转。这个比较不能证明某项营销活动的效果。

调试时发现，基础拆解已经齐全后，本机模型偶尔把 `finish` 写成普通文本，导致额外等待并触发拒绝。只限制参数仍会复现。现在本机基础复盘在三项计算完成后直接返回，大单和国家问题才进一步选工具。普通文本仍不能作为指令执行。后续应在独立问题集上分别记录选对工具、引用可复算、错误拒答以及耗时分布。上述演示题不能代表总体准确率。
