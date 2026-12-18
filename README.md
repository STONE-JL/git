# RetailPilot ｜ 电商经营复盘 Agent

面向准备月报的电商运营人员。目标是回答“销售变化来自哪里，去掉大单后结论还成立吗”，并让使用者能回到两期数据核对结论。

**当前进度**　第四阶段已实现单轮问数与逐项引用。程序核对模型建议的工具和参数，用 Python 计算结果并生成带编号的回答。可查看两期原值、计算步骤、筛选口径以及工具记录，下载 JSON 证据。保留无需密钥的月度复盘和本地示例。

**验收状态**　75 项离线检查通过。本机 Qwen3 4B 已在真实数据上完成订单查询、大单补查和国家排名，无需云端密钥。OpenAI 只读鉴权已通过，生成仍受余额限制。跨轮追问和可编辑月报留待后续阶段。[本机模型安装与实测](retail_review_agent/docs/local-model.md) · [验收记录](retail_review_agent/docs/acceptance.md)

[安装、运行与验收](retail_review_agent/README.md) · [五个工具与案例推导](retail_review_agent/docs/phase2.md) · [第三阶段证据追溯与演示](retail_review_agent/docs/phase3.md) · [第四阶段问数与验收](retail_review_agent/docs/phase4.md) · [开发路线](retail_review_agent/docs/roadmap.md) · [开发记录](retail_review_agent/docs/journal.md)

![RetailPilot 智能问数的本地示例，11 月大单贡献率、工具步骤和计算依据](retail_review_agent/output/playwright/retailpilot-phase4.png)

在“智能问数”中选择“模型问数”，看到“本机推理 · Qwen3 4B”后输入问题并提交。切到“本地示例”可以对照固定流程，两种方式都使用真实数据。

**演示路径**　11 月查看 F09，解释剔除大单后为什么仍增长。切到 8 月观察方向反转，核对两期来源已更新。再回到 11 月，选择“国家与地区”并展示前 1 名，用 C01 和 C00 解释英国贡献率为何超过 100%。[阶段 1 数据工作台](retail_review_agent/output/playwright/retailpilot-phase1.png) · [阶段 2 经营分析](retail_review_agent/output/playwright/retailpilot-phase2.png) · [阶段 3 月度复盘](retail_review_agent/output/playwright/retailpilot-phase3.png)

应用位于 `retail_review_agent/`。同级的 `online_retail_project/` 仅包含交接数据快照。原始数据为 Chen, D. (2015), [UCI Online Retail](https://doi.org/10.24432/C5BW33)，按 [CC BY 4.0](https://creativecommons.org/licenses/by/4.0/) 授权。已筛选正向交易，按月、固定订单金额阈值和客户所在国家或地区汇总。
