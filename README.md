# RetailPilot ｜ 电商经营复盘 Agent

面向准备月报的电商运营人员。目标是回答“销售变化来自哪里，去掉大单后结论还成立吗”，并让使用者能回到两期数据核对结论。

**当前进度**　已完成第三阶段的本地月度复盘。选月后可查看金额拆解、固定 P99 对照和国家贡献。按编号查看两期原值、计算步骤和筛选口径，可下载当前复盘的 JSON 证据。此流程不调用模型。

**验收状态**　阶段 2 的 43 项离线验收包含模拟工具调用。单轮智能问数的真实服务鉴权仍待解决，尚未完成端到端联调。跨轮追问和可编辑月报留待后续阶段。[验收与模型配置](retail_review_agent/docs/acceptance.md)

[安装、运行与验收](retail_review_agent/README.md) · [五个工具与案例推导](retail_review_agent/docs/phase2.md) · [第三阶段证据追溯与演示](retail_review_agent/docs/phase3.md) · [开发路线](retail_review_agent/docs/roadmap.md) · [开发记录](retail_review_agent/docs/journal.md)

![RetailPilot 月度复盘，11 月大单贡献率及其计算依据](retail_review_agent/output/playwright/retailpilot-phase3.png)

**演示路径**　11 月查看 F09，解释剔除大单后为什么仍增长。切到 8 月观察方向反转，核对两期来源已更新。再回到 11 月，选择“国家与地区”并展示前 1 名，用 C01 和 C00 解释英国贡献率为何超过 100%。[阶段 1 数据工作台](retail_review_agent/output/playwright/retailpilot-phase1.png) · [阶段 2 经营分析](retail_review_agent/output/playwright/retailpilot-phase2.png)

应用位于 `retail_review_agent/`。同级的 `online_retail_project/` 仅包含交接数据快照。原始数据为 Chen, D. (2015), [UCI Online Retail](https://doi.org/10.24432/C5BW33)，按 [CC BY 4.0](https://creativecommons.org/licenses/by/4.0/) 授权。已筛选正向交易，按月、固定订单金额阈值和客户所在国家或地区汇总。
