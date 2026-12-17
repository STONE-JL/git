# 异常验收与模型接入

## 运行离线验收

在 `retail_review_agent` 目录执行。默认套件不会向真实模型发送请求，业务数据异常通过临时副本模拟。

```powershell
.\.venv\Scripts\python.exe -X utf8 -m unittest discover -s tests -v
```

2026-12-17 的本机记录为 43 项通过。一个测试函数可能包含多个输入。下表按测试函数计数，不能据此计算真实用户的问答准确率。

| 文件 | 数量 | 验收重点 |
| --- | ---: | --- |
| [test_business.py](../tests/test_business.py) | 25 | 样本全时段两条路径、双向反转、缺月、损坏表、异常口径、国家贡献、数据更新 |
| [test_page.py](../tests/test_page.py) | 3 | 切月后旧提示消失、辅助表缺失保留单月、主表缺失阻断展示 |
| [test_agent.py](../tests/test_agent.py) | 15 | 模拟 HTTP 请求与 Streamlit 表单，覆盖失败、鉴权错误脱敏、恶意参数、无密钥、调用上限和回退 |

### 故障记录与行为

| 故障 | 可观察结果 |
| --- | --- |
| CSV 中出现两个 orders 表头 | 首次执行时，Pandas 自动重命名导致数据被接受。现已在解析前检查原始表头，重复列会报错。保留 test_header_collision 防止再发生 |
| 首月、缺前月、样本最后一个不完整月 | 首月或断月只给可核实的单月值。2011-12 不做完整月比较 |
| 订单数非整数、负数、非有限金额、缺字段、坏配置、月份重复 | 主表不再提供数据，给出字段或文件说明 |
| 大单阈值变化、金额或订单数对不上、子集超过全量 | 阈值不一致时停用大单表，个别月的对账异常只影响相关月份 |
| 上期为零、净变化为零、分母很小 | 零分母不输出比率，保留金额。小分母可能产生大于 100% 或负的贡献率 |
| 国家月数据丢失、重复或指定“剔除大单后英国” | 停止相应国家比较，不能把漏数直接补零，也不能悄悄改成全量 |
| 模型选错月份、工具或范围，重复 JSON 字段、附加参数、排名越界 | 拒绝执行。工具名和参数须通过白名单，月份还要和问题中的时间一致 |
| 服务超时、跳转、鉴权失败、额度不足、响应损坏 | 给出可理解的提示，保留本地页。第二次调用失败保留已验证的基础分解，不拼凑补查数字 |

## 配置兼容 Chat Completions 的模型

服务必须支持 [Function Calling](https://developers.openai.com/api/docs/guides/function-calling/) 和 Chat Completions 的 `tools`、`tool_calls`。请按实际服务商文档填写。仅支持 Responses 或只能输出普通文本的服务未适配。

1. 在应用目录打开 `.env`。首次克隆且文件不存在时，在 PowerShell 执行 `Copy-Item -LiteralPath .env.example -Destination .env -NoClobber`。
2. 填入下面三项。每行一个键值对。密钥只填本地文件，保留示例文件为空。也可用完整的三个同名环境变量，它们优先于文件，程序不会将不同来源的地址和密钥拼接。
3. 保存为 UTF-8，刷新 Streamlit 进入“智能问数”。提交问题时才发起请求，未配置时仍可选月复盘。

```dotenv
RETAILPILOT_API_BASE=https://your-provider.example/v1
RETAILPILOT_MODEL=your-tool-capable-model
RETAILPILOT_API_KEY=
```

地址可填带版本号的服务根地址，也可填完整的 `/chat/completions` 地址。公网接口使用 HTTPS；本机回环地址可用 HTTP。程序不把密钥写入结果或错误消息，拒绝跟随重定向。不要将真实密钥、请求头或原始异常贴入公开仓库。

### 真实联调

若出现 `401 invalid_api_key`，先核对地址与密钥是否由同一服务商提供。使用 OpenAI 官方接口时可从 [API Keys](https://platform.openai.com/api-keys) 获取新密钥；使用其他兼容接口时，按该服务商提供的信息同时配置地址、模型和密钥。保留一套完整配置，避免旧环境变量覆盖文件。保存后重新运行联调脚本。详见 [OpenAI 鉴权错误说明](https://developers.openai.com/api/docs/guides/error-codes/)。

以下命令会调用你自己的接口，可能产生费用。联调脚本完全通过时会产生 3 次请求。第一题验证订单数并和本地结果对账，第二题要求模型先选择复盘，再选择大单补查，校验工具返回与同一份快照一致。未配置、鉴权失败、无工具调用或只完成部分结果都会返回非零退出码。

```powershell
.\.venv\Scripts\python.exe -X utf8 live_check.py
```

单独演示可使用：

```powershell
.\.venv\Scripts\python.exe -X utf8 agent.py "11 月多少单？"
.\.venv\Scripts\python.exe -X utf8 agent.py "8 月的增长是否依赖大单？"
.\.venv\Scripts\python.exe -X utf8 agent.py "11 月各国贡献排名第一是谁？"
```

**运行原理**　第一轮模型只选择单月查询、月度复盘或澄清。单查直接返回；复盘先由本地工具计算月度值、变化拆解和固定 P99 对照。第二轮只传问题与必要汇总事实，模型可选大单补查、全量国家排名或结束。每轮模型响应只允许一个函数调用。最终展示由程序根据工具值生成，模型文本中的自报数字不会进入结果。

**面试边界**　这是单轮问数，需明确一个目标月。第二次模型请求是同一问题的内部补查。没有跨轮记忆、完整的逐条证据编号或自动月报。离线模拟结果只证明本地逻辑按预期分支运行，服务可用性及真实模型的路由能力需要单独联调。
