# RetailPilot ｜ 电商经营复盘助手

目前可运行**阶段 1 · 数据工作台**。你可以选择月份、查看三项经营指标、切换月度走势、对照两期源字段，核对国家汇总与固定 P99 数据是否齐全。此版本读取本地汇总数据，不使用模型，不需要 API 密钥。自然语言问数和自动归因在后续阶段接入。

[六阶段计划与交付条件](docs/roadmap.md) · [第一阶段学习与面试笔记](docs/journal.md) · [数据字典](catalog.json)

## 在这台电脑上打开

若已启动，直接访问 [本机工作台](http://127.0.0.1:8501)。重新启动时，在 PowerShell 里执行：

```powershell
Set-Location -LiteralPath 'D:\Git Bash\git\retail_review_agent'
.\.venv\Scripts\python.exe -m streamlit run app.py
```

浏览器打开终端打印的 URL。当前配置只监听本机。手动启动时按 Ctrl+C 结束进程。若 8501 已占用，先看已有页面，或在命令末尾加 `--server.port 8502`。使用虚拟环境内的 Python 可以省去激活脚本，也避免装到另一个解释器。

## 从零复现

安装 Windows 64 位 Python 3.12。将独立应用和数据快照放在同级目录。若从仓库根目录开始，运行：

```powershell
Set-Location .\retail_review_agent
py -3.12 -m venv .venv
.\.venv\Scripts\python.exe -m pip install -r requirements-win-py312.lock
.\.venv\Scripts\python.exe -X utf8 data.py
.\.venv\Scripts\python.exe -m streamlit run app.py
```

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
    ├── catalog.json                  本版允许使用的指标、别名和口径
    ├── docs/                         路线与开发记录，handoff 仅本机保留
    └── .streamlit/config.toml        本地监听与主题
```

默认路径相对于 `data.py`，与终端启动位置无关。若要切换到同结构的来源，可在同一个 PowerShell 窗口设置下列环境变量，再重启应用。目录要指向含 `config.json` 的目录，不要指向 CSV 文件夹。

```powershell
$env:RETAILPILOT_DATA_DIR = '..\online_retail_project'
.\.venv\Scripts\python.exe -X utf8 data.py --month 2011-08
```

也可给命令行入口单次传 `--data-dir`。优先级为命令参数、环境变量、项目默认位置。此版本不读取 `.env`。配置文件与三张表要来自同一批导出，整批替换后刷新页面。若数据观测期发生变化，也要更新字典中的观测截止日和口径版本。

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
