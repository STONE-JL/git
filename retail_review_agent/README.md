# RetailPilot ｜ 电商经营复盘助手

默认打开**月度复盘**。本机 Python 计算金额变化、订单量与平均订单金额拆解、固定 P99 对照和国家贡献。可按编号核对原值并下载 JSON 证据，无需 API 密钥。智能问数已在本机用 Qwen3 4B 完成真实多轮追问和可编辑月报演示，无需 OpenAI 余额。[本机模型与实测记录](docs/local-model.md)

[第三阶段学习与复现手册](docs/phase3.md) · [复盘页截图](output/playwright/retailpilot-phase3.png)

[第四阶段学习与演示手册](docs/phase4.md) · [异常验收与模型配置](docs/acceptance.md) · [模型适配器](model_adapter.py) · [问数流程](agent.py)

[第五阶段演示与面试练习](docs/phase5.md) · [会话状态](workflow.py) · [月报生成](brief.py) · [运行记录](events.py)

[第六阶段复现手册](docs/phase6.md) · [模型评估报告](output/evaluation/report.md) · [真人对照研究](docs/study.md) · [作品集与面试演示](docs/portfolio.md)

[六阶段计划与交付条件](docs/roadmap.md) · [开发记录](docs/journal.md) · [第二阶段推导与面试练习](docs/phase2.md) · [数据字典](catalog.json)

## 在这台电脑上打开

若已启动，直接访问 [本机工作台](http://127.0.0.1:8501)。重新启动时，在 PowerShell 里执行：

```powershell
Set-Location -LiteralPath 'D:\Git Bash\git\retail_review_agent'
.\start_local.ps1 -App
```

这个命令会启动或复用 Qwen3 服务，并在当前终端运行 Streamlit。浏览器打开终端打印的地址。按 Ctrl+C 结束前台网页服务，运行 `.\start_local.ps1 -Stop` 释放模型内存。如果只想使用固定复盘和本地示例，可单独运行 `.\.venv\Scripts\python.exe -m streamlit run app.py`。

## 从零复现

安装 Windows 64 位 Python 3.12。将独立应用和数据快照放在同级目录。若从仓库根目录开始，运行：

```powershell
Set-Location .\retail_review_agent
py -3.12 -m venv .venv
.\.venv\Scripts\python.exe -m pip install -r requirements-win-py312.lock
.\.venv\Scripts\python.exe -X utf8 data.py
.\.venv\Scripts\python.exe -m streamlit run app.py
```

以上命令先启动数据工作台。在新电脑上启用本机问数，请先按 Ctrl+C 退出，再按[本机安装步骤](docs/local-model.md)下载并运行模型。

锁文件记录本机安装的完整版本。若换平台或 Python 小版本，可在新环境用 `-m pip install -r requirements.txt` 安装直接依赖的兼容版本。不要复制别人的虚拟环境。

```text
git/
├── online_retail_project/            交接包的只读数据副本
│   ├── config.json
│   └── outputs/tables/
│       ├── b_monthly.csv
│       ├── b_p99_sensitivity.csv
│       └── c_country_month.csv
└── retail_review_agent/
    ├── app.py                        Streamlit 交互入口
    ├── data.py                       读取、主键检查、对账和终端入口
    ├── policy.py                     日期、查询口径、分母与方向规则
    ├── tools.py                      五个只读经营分析函数
    ├── review.py                     工具组合、中文摘要和命令行入口
    ├── facts.py                      编号、校验、原值、公式与 JSON 导出
    ├── review_page.py                月度复盘与依据面板
    ├── review.css                    复盘页样式
    ├── intent.py                     明确月份、指标、筛选条件和业务边界
    ├── agent.py                      单轮问数、范围校验与补查
    ├── answers.py                    根据本次事实生成逐项引用的回答
    ├── query_page.py                 追问、证据、反馈和编辑器
    ├── workflow.py                   会话状态、范围继承和证据更新
    ├── brief.py                      生成月报、标记改写内容、输出 TXT
    ├── events.py                     单轮调用预算和本机 SQLite 记录
    ├── check_workflow.py             本机模型四轮验收，临时记录反馈
    ├── benchmark.py                  分批调用本地模型并隔离评测日志
    ├── grading.py                    按数据行独立复算与证据核对
    ├── evaluate.py                   冻结版本、逐题评分与固定页对照
    ├── publish.py                    生成评估表和离线交互看板
    ├── study.py                      真人任务分配、盲评和汇总
    ├── evaluation/                   两份题库、版本清单和看板模板
    ├── output/evaluation/            三批实测结果和可离线打开的报告
    ├── model_adapter.py              本机配置和兼容模型 HTTP 接口
    ├── live_check.py                 显式调用真实模型的独立联调入口
    ├── setup_local.py                下载并核验 Windows 推理程序与模型
    ├── start_local.ps1               启动本机模型与工作台，或停止模型
    ├── tests/                        使用临时副本和模拟接口的离线验收
    ├── catalog.json                  本版允许使用的指标、别名和口径
    ├── docs/                         路线与开发记录，handoff 仅本机保留
    └── .streamlit/config.toml        本地监听与主题
```

默认路径相对于 `data.py`，与终端启动位置无关。若要切换到同结构的来源，可在同一个 PowerShell 窗口设置下列环境变量，再重启应用。目录要指向含 `config.json` 的目录，不要指向 CSV 文件夹。

```powershell
$env:RETAILPILOT_DATA_DIR = '..\online_retail_project'
.\.venv\Scripts\python.exe -X utf8 data.py --month 2011-08
```

也可给数据和固定复盘命令行入口单次传 `--data-dir`。数据路径优先级为命令参数、环境变量、项目默认位置。只有模型配置会读取 `.env`。配置文件与三张表要来自同一批导出，整批替换后刷新页面。若数据观测期发生变化，也要更新字典中的观测截止日和口径版本。

## 第六阶段运行与验收

双击 [离线评估看板](output/evaluation/dashboard.html)，切换首测、复测、留出题，选择“只看未通过”并展开 H05、H09。也可直接阅读[结果表](output/evaluation/report.md)。

- 开发题首测 38/40，修复明确月份的比较识别和工具选择后复测 40/40。冻结后的留出题首次实测 18/20，包含 6 道独立边界任务。
- 执行 `.\.venv\Scripts\python.exe -X utf8 evaluate.py check` 校验冻结记录。运行 `.\.venv\Scripts\python.exe -X utf8 -m unittest discover -s tests` 验证离线回归。
- [按批次复跑真实模型](docs/phase6.md)，核对每题分母、数字、来源与失败案例。[真人盲评工具](docs/study.md)保留失败和放弃任务，目前没有真实用户效果数据。

## 第五阶段运行与验收

在“智能问数”中选择“模型问数”，确认显示“本机推理 · Qwen3 4B”。保持顶部选月不变，依次输入下面四句话。

1. **11 月增长全靠大单吗？**　核对 F09、订单量和平均订单金额的变化。
2. **那 8 月呢？**　检查 7 月与 8 月的行键，核对首句是否提示全量与剔除后方向反转。
3. **能写成促销有效吗？**　应指出缺少因果证据，保留 8 月事实。
4. **生成一份给主管的月报**　修改一处原始数字，复制或下载 TXT，检查改动行标有“待复核”。

本机模型启动后，另开项目目录终端执行 `.\.venv\Scripts\python.exe -X utf8 check_workflow.py` 复测四轮。页面的“本地示例”也支持生成月报。草稿仅随当前页面会话保留，新分析会替换草稿。匿名轮次与可选反馈记录在 `runtime/review.sqlite3`。[演示结果、SQL 练习和使用边界](docs/phase5.md)

## 第三阶段运行与验收

运行上方 Streamlit 命令，打开“月度复盘”。右侧选择证据编号，展开“查看源表字段和原值”。网络服务和模型配置均不参与复盘计算。

1. 11 月查看 F09。用两期大单金额的差额除以全量净变化，应得 61.27%。下载 JSON，核对 `facts.F09.rows` 与 `context.snapshot`。
2. 改为 8 月。首句应提示方向反转，F09 完整引用和两期行键均应切换。1 月无上月，仅有 F01 至 F03。
3. 回到 11 月，选择“国家与地区”，展示前 1 名。核对 C01 与其余合计 C00 两行的变化之和，检查分母为全量金额变化。

详细的验收步骤、常见误读和版本规则见[第三阶段手册](docs/phase3.md)。

## 第四阶段运行与验收

打开“智能问数”。无需配置即可使用“本地示例”。点击预设任务后，程序读取当前选月的真实数据，展示结果和对应编号。可在右侧核对公式或下载证据。这个模式不请求模型。

运行 `.\start_local.ps1 -App` 后打开“模型问数”，确认显示“本机推理 · Qwen3 4B”。点击推荐问题可填入并编辑，提交时才发起请求。首问须给出一个目标月。程序验证模型选择的函数和参数，最多发起两次模型请求并执行四个只读工具。切换证据时沿用当前结果，不再调用模型。独立命令行按单题运行，页面的追问由第五阶段会话模块处理。

[问数流程、演示问题与面试练习](docs/phase4.md) · [本地示例截图](output/playwright/retailpilot-phase4.png)

### 自动化验收与真实联调

运行 `.\.venv\Scripts\python.exe -X utf8 -m unittest discover -s tests -v`，当前 103 项离线检查通过。另在项目 `.env` 设置 `RETAILPILOT_PROVIDER=local` 并启动模型后，执行 `.\.venv\Scripts\python.exe -X utf8 live_check.py`。两题共 3 次本地模型请求，逐项核对 F02 与 F09。若主动配置[外部模型](docs/acceptance.md)，调用可能产生费用。

本机模型未运行时会提示启动服务，程序不会自动切换到外部 API。仍可手动选择“本地示例”或“月度复盘”。

## 第二阶段运行与验收

从 PowerShell 运行以下命令。省略月份时使用配置里的焦点月。

```powershell
Set-Location -LiteralPath 'D:\Git Bash\git\retail_review_agent'
.\.venv\Scripts\python.exe -X utf8 review.py --month 2011-11
.\.venv\Scripts\python.exe -X utf8 review.py --month 2011-08
.\.venv\Scripts\python.exe -X utf8 review.py --month 2011-11 --focus countries --limit 1
.\.venv\Scripts\python.exe -X utf8 review.py --tool get_monthly --month 2011-11 --metric 订单量
.\.venv\Scripts\python.exe -X utf8 review.py --all-months
```

用 `--tool` 单独调用任一工具。组合复盘加 `--json` 可查看成功结果、来源和错误。金额与比率以十进制字符串输出，订单数为整数，比率 0.1 表示 10%，不可计算的比率为 null。支持与数据入口相同的 `--data-dir`。

| 在“月度复盘”中操作 | 当前数据快照应显示 |
| --- | --- |
| 11 月 → 大单构成 | 金额变化 +£354,517.03。订单量项 +£405,071.64，平均订单金额项 −£50,554.61。大单贡献 61.27%，剔除后仍增 14.27% |
| 8 月 → 大单构成 | 首句提示方向反转，全量 +5.55%，剔除后 −4.75%。对照期为 7 月 |
| 7 月 → 大单构成 | 反向案例。全量 −5.58%，剔除后 +5.79% |
| 11 月 → 国家与地区 → 展示前 1 名 | 英国 +£386,371.20，贡献率 108.99%，其余合计 −£31,854.17 |
| 1 月 → 月度复盘 | 缺上期时只显示单月指标和原值。不得将上游预填环比作为已核实的比较 |
| 选择证据编号，展开工具结果 | 结果包含月份、源表、字段、数据快照和原精度值 |

可另用命令行把 `--month` 改为 `2011-12`，或将单月查询的 `--metric` 改为 `利润`。预期均会明确解释数据限制。更多边界与计算口径见[第二阶段手册](docs/phase2.md)。

## 第一阶段验收

下表是**交接快照的人工核对值**。源数据更换后，应以新文件为准。程序没有内置这些答案。

| 操作 | 应观察到什么 |
| --- | --- |
| 运行 `data.py`，打开“数据来源与指标字典” | 两张月表各 11 行，国家表 261 行。单月可查 2011-01 至 2011-11，连续两期可用 2011-02 至 2011-11。当前快照前 12 位为 `09649f4d8e54` |
| 选择 2011 年 11 月，展开源字段 | 10 月和 11 月两行。11 月 £1,509,496.33、2,769 笔、平均 £545.14。固定 P99 展示为 £4,380.0868，原值见对照表 |
| 切到 8 月，将走势改为订单数 | 7 月 1,475 笔、8 月 1,361 笔，深色柱随所选月份变动。剔除后金额分别为 £633,586.40 和 £603,460.25 |
| 选择 1 月 | 仅显示 1 月。缺少 2010-12，不能用上一条可用记录代替前一个自然月 |
| 尝试 `data.py --month 2011-12` | 明确提示无完整月记录并列出可选月份。命令以非零状态退出，页面也没有 12 月选项 |
| 可选：另复制一套数据，**只在副本中**移走大单表，传 `--data-dir` 指向副本 | 显示缺表提示，单月数据仍可读，双表复盘不可用。不要修改原项目 |

### 如何解释结果

先看日期和口径，再看数值和证据。原始环比、拆解字段在上游已计算，第一阶段仅接入必要字段，不将其作为已复算的归因。国家表按客户所在国家或地区汇总，不含大单筛选维度。现有数据不能回答“剔除大单后英国怎么样”，也不能由金额增长推断促销效果。

来源为 Chen, D. (2015), [Online Retail · UCI](https://doi.org/10.24432/C5BW33)，[CC BY 4.0](https://creativecommons.org/licenses/by/4.0/)。原分析项目筛选正向交易并生成按月、订单金额阈值及国家汇总的派生数据。本应用只读汇总结果，归一月份并核对表间一致性。
