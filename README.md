# RetailPilot ｜ 电商经营复盘 Agent

面向准备月报的电商运营人员。目标是回答“销售变化来自哪里，去掉大单后结论还成立吗”，并让使用者能回到两期数据核对结论。

**当前进度**　已实现五个只读经营工具和固定复盘页面。可查看订单量与平均订单金额拆解、固定 P99 对照及国家贡献。新增“智能问数”入口，通过兼容 Chat Completions 的接口发起单轮问数和补查。未配置时可使用本地分析。

**验收状态**　43 项离线验收通过，包含模拟工具调用及服务异常。真实模型联调需要有效的服务配置。跨轮追问、逐项证据编号和月报仍在计划中。[查看验收、模型配置与联调命令](retail_review_agent/docs/acceptance.md)

[安装、运行与验收](retail_review_agent/README.md) · [五个工具与案例推导](retail_review_agent/docs/phase2.md) · [开发路线](retail_review_agent/docs/roadmap.md) · [开发记录](retail_review_agent/docs/journal.md)

![RetailPilot 经营分析，2011 年 11 月订单构成及两期对照](retail_review_agent/output/playwright/retailpilot-phase2.png)

**演示路径**　11 月查看剔除大单后是否仍增长，切到 8 月观察方向反转，再回到 11 月选择“国家与地区”，查看排名第一的英国为何贡献超过 100%。[查看阶段 1 数据工作台](retail_review_agent/output/playwright/retailpilot-phase1.png)

应用位于 `retail_review_agent/`。同级的 `online_retail_project/` 仅包含交接数据快照。原始数据为 Chen, D. (2015), [UCI Online Retail](https://doi.org/10.24432/C5BW33)，按 [CC BY 4.0](https://creativecommons.org/licenses/by/4.0/) 授权。已筛选正向交易，按月、固定订单金额阈值和客户所在国家或地区汇总。
