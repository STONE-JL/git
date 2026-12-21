# 异常验收与模型接入

## 运行离线验收

在 `retail_review_agent` 目录执行。默认套件不会向真实模型发送请求，业务数据异常通过临时副本模拟。

```powershell
.\.venv\Scripts\python.exe -X utf8 -m unittest discover -s tests -v
```

第六阶段本机记录为 103 项通过。一个测试函数可能包含多个输入。下表按测试函数计数，不能据此计算真实用户的问答准确率。

| 文件 | 数量 | 验收重点 |
| --- | ---: | --- |
| [test_business.py](../tests/test_business.py) | 25 | 样本全时段两条路径、双向反转、缺月、损坏表、异常口径、国家贡献、数据更新 |
| [test_page.py](../tests/test_page.py) | 3 | 切月后旧提示消失、辅助表缺失保留单月、主表缺失阻断展示 |
| [test_agent.py](../tests/test_agent.py) | 15 | 模拟 HTTP 请求与 Streamlit 表单，覆盖失败、鉴权错误脱敏、恶意参数、无密钥、调用上限和回退 |
| [test_evidence.py](../tests/test_evidence.py) | 6 | 换月、换范围、换排名数量和快照后旧编号失效，JSON 独立复算、补零和无定义比率 |
| [test_queries.py](../tests/test_queries.py) | 15 | 单查引用、复盘引用、优先编号、国家筛选、澄清、重复请求防护、单题与完整联调脚本 |
| [test_access.py](../tests/test_access.py) | 6 | 只读和问数共用代理、TLS 校验、空请求体、拒绝重定向、超时、429 分类和错误脱敏 |
| [test_local_model.py](../tests/test_local_model.py) | 6 | 本机配置隔离与模块重新加载、无凭据且绕过代理、拒绝重定向、无云端回退、基础拆解完成后停止、混用配置时阻断请求 |
| [test_workflow.py](../tests/test_workflow.py) | 16 | 多轮承接、换月重算、筛选冲突、失效引用、月报防误引、预算、日志与反馈、Streamlit 操作 |
| [test_evaluation.py](../tests/test_evaluation.py) | 11 | 分批与冻结、错误注入、共同任务、分母与空值、相对月份、分配平衡、盲评完整性与临时 CSV 全流程 |

[第六阶段实测](../output/evaluation/report.md)另计本机 Qwen3 运行结果。103 项离线回归没有调用真实模型。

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

## 在本机运行 Qwen3 4B

按[安装和启动说明](local-model.md)运行模型。确认 `.env` 中 `RETAILPILOT_PROVIDER=local`，并检查当前终端没有相反的环境变量。执行 `.\.venv\Scripts\python.exe -X utf8 live_check.py` 会在本机进行真实工具调用。已用同一数据快照核对 11 月订单数 F02 和大单贡献率 F09。服务未启动时会向用户说明原因，禁止自动切换付费接口。

## 可选的外部 Chat Completions 服务

服务必须支持 [Function Calling](https://developers.openai.com/api/docs/guides/function-calling/) 和 Chat Completions 的 `tools`、`tool_calls`。请按实际服务商文档填写。仅支持 Responses 或只能输出普通文本的服务未适配。

1. 在应用目录打开 `.env`。首次克隆且文件不存在时，在 PowerShell 执行 `Copy-Item -LiteralPath .env.example -Destination .env -NoClobber`。
2. 显式选择 `RETAILPILOT_PROVIDER=api` 并填写服务地址、模型、密钥。每行一个键值对。密钥只填本地文件，保留示例文件为空。也可用完整的三个同名环境变量，它们优先于文件，程序不会将不同来源的地址和密钥拼接。
3. 保存为 UTF-8，刷新 Streamlit 进入“智能问数”。提交问题时才发起请求，未配置时仍可选月复盘。

```dotenv
RETAILPILOT_PROVIDER=api
RETAILPILOT_API_BASE=https://your-provider.example/v1
RETAILPILOT_MODEL=your-tool-capable-model
RETAILPILOT_API_KEY=
```

地址可填带版本号的服务根地址，也可填完整的 `/chat/completions` 地址。公网接口使用 HTTPS；本机回环地址可用 HTTP。程序不把密钥写入结果或错误消息，拒绝跟随重定向。不要将真实密钥、请求头或原始异常贴入公开仓库。

### 外部服务联调

使用普通 Streamlit 命令运行外部模式。`start_local.ps1 -App` 会强制该网页进程使用本机模型，忽略云端凭据。以下代理和鉴权说明针对外部服务。

若出现 `401 invalid_api_key`，先核对地址与密钥是否由同一服务商提供。使用 OpenAI 官方接口时可从 [API Keys](https://platform.openai.com/api-keys) 获取新密钥；使用其他兼容接口时，按该服务商提供的信息同时配置地址、模型和密钥。保留一套完整配置，避免旧环境变量覆盖文件。保存后重新运行联调脚本。详见 [OpenAI 鉴权错误说明](https://developers.openai.com/api/docs/guides/error-codes/)。

#### 单次只读检查

如果只想确认官方接口能否读取当前模型信息，可以单独运行以下命令。该命令使用本机配置的密钥，最多一次 GET，不读取经营数据，不发送问题，不跟随重定向，不自动重试。只读检查限定 OpenAI 官方地址，其他服务商请使用其对应的检查方式。

```powershell
.\.venv\Scripts\python.exe -X utf8 live_check.py --auth-only
```

读模型信息和实际问数都使用 Requests，从**运行应用的进程**获取代理配置，保留 TLS 校验。不同进程看到的代理可能不同。检查连接时应比较相同运行环境，避免把直连超时与经过代理的 HTTP 响应混作同一个结果。程序不写入机器专属的代理端口。

- 成功只确认当前密钥可读取指定模型信息，生成和工具调用需另外验证。
- 代理、TLS、连接超时和响应超时会分开提示。超时没有提供可判定密钥有效性的 HTTP 状态码。
- 收到 HTTP 401 时，以服务返回的错误码排查密钥或项目限制。HTTP 403 还需核对接口访问权限。

#### 单独验证第一题

在需要排查生成接口时，以下命令仅验证订单数 F02。它会向模型提交一遍订单数问题、可用月份和工具定义，可能计费。只有模型选对工具、指标和月份，且订单数和引用均与同一快照相符才算通过。执行完整联调前无需重复执行此命令。

```powershell
.\.venv\Scripts\python.exe -X utf8 live_check.py --orders-only
```

出现 HTTP 429 时先看错误码。程序只展示已识别的错误类别和安全提示，不打印服务端原文，也不自动重试。参见 [OpenAI 错误码说明](https://developers.openai.com/api/docs/guides/error-codes)。

| 返回信息 | 处理方式 |
| --- | --- |
| `credit_balance_exhausted` | 当前组织预付额度用完。到 [API 账单页](https://platform.openai.com/settings/organization/billing) 核对所属组织及可用额度，恢复后再运行完整联调 |
| 组织、项目或密钥支出上限，组织用量上限 | 按提示核对对应层级的限制 |
| `insufficient_quota` 但没有更精确的错误码 | 核对可用额度和限制，不能仅凭该类型确认具体原因 |
| 请求速率受限 | 减少请求频率。如果服务给出有效的秒数提示，至少等待相应时间 |
| 未识别的 429 | 保留原因未定的状态，不从状态码推断余额 |

#### 完整问数联调

以下命令会请求本机配置的服务，可能产生费用。最多发送 3 次请求。第一题用焦点月查询正向订单数并核对 F02。第二题查询该月大单贡献率，在必要时发送所选月份、订单数及平均订单金额环比、全量变化、拆解金额、全量与剔除后增速等汇总事实，补查后核对 F09。两题均使用示例文本，业务源行与本地文件路径不会随请求发送。单月查数失败即停止，联调失败返回非零退出码。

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

**面试边界**　[第四阶段](phase4.md)的 `agent.py` 与 `live_check.py` 按单题运行，第二次模型请求仍是同一问题的内部补查。[第五阶段](phase5.md)的智能问数页通过会话状态支持追问和编辑月报。在本机启动 Qwen3 后运行 `.\.venv\Scripts\python.exe -X utf8 check_workflow.py`，可用临时数据库复测完整四轮。离线模拟、真实模型表现和用户效果应分别记录。
