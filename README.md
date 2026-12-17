# RetailPilot ｜ 电商经营复盘 Agent

面向准备月报的电商运营人员。目标是回答“销售变化来自哪里，去掉大单后结论还成立吗”，并让使用者能回到两期数据核对结论。

**当前进度 · 阶段 1 / 6**　已实现 Python + Pandas + Streamlit 本地数据工作台。支持选月、查看走势、核对原始字段、检查大单与国家汇总口径。自然语言问数、分析工具调用及报告生成尚待接入。

[安装、运行与验收](retail_review_agent/README.md) · [开发路线](retail_review_agent/docs/roadmap.md) · [数据决策与学习笔记](retail_review_agent/docs/journal.md)

![RetailPilot 本地工作台，2011 年 11 月与 10 月的真实汇总记录](retail_review_agent/output/playwright/retailpilot-phase1.png)

应用位于 `retail_review_agent/`。同级的 `online_retail_project/` 仅包含交接数据快照。原始数据为 Chen, D. (2015), [UCI Online Retail](https://doi.org/10.24432/C5BW33)，按 [CC BY 4.0](https://creativecommons.org/licenses/by/4.0/) 授权。已筛选正向交易，按月、固定订单金额阈值和客户所在国家或地区汇总。
