# RetailPilot ｜ 电商经营复盘 Agent

面向准备月报的电商运营人员。目标是回答“销售变化来自哪里，去掉大单后结论还成立吗”，并让使用者能回到两期数据核对结论。

**当前进度**　第六阶段已完成本机评测与一次产品迭代。支持自然语言多轮问数、经营工具补查、两期证据核对和可编辑月报。保留固定复盘页，模型不可用时仍能查询与导出证据。

**实测结果**　使用本机 Qwen3 4B 完成 40 道开发题，首测通过 38 道，修复后通过 40 道。冻结代码与评分规则后，留出题通过 **18/20**，其中单轮复盘 6/8、独立边界题 6/6。两道失败题在工具执行前停止。另有 103 项离线测试通过。真人对照研究尚未开展。

[三分钟作品集演示](retail_review_agent/docs/portfolio.md) · [真实模型评估报告](retail_review_agent/output/evaluation/report.md) · [复现与错误分析](retail_review_agent/docs/phase6.md) · [真人盲评设计](retail_review_agent/docs/study.md)

[安装、运行与验收](retail_review_agent/README.md) · [五个工具与案例推导](retail_review_agent/docs/phase2.md) · [第三阶段证据追溯与演示](retail_review_agent/docs/phase3.md) · [第四阶段问数与验收](retail_review_agent/docs/phase4.md) · [开发路线](retail_review_agent/docs/roadmap.md) · [开发记录](retail_review_agent/docs/journal.md)

![RetailPilot 留出题实测，查看两道未通过的自然语言任务](retail_review_agent/output/playwright/retailpilot-phase6.png)

下载仓库后，双击 [dashboard.html](retail_review_agent/output/evaluation/dashboard.html) 即可离线筛选题目和查看工具调用。GitHub 页面可直接阅读[结果表](retail_review_agent/output/evaluation/report.md)。

[打开 8 月月报样例（TXT）](retail_review_agent/output/retailpilot-2011-08.txt)

![RetailPilot 从 11 月追问到 8 月，复核方向反转并编辑带来源的主管月报](retail_review_agent/output/playwright/retailpilot-phase5.png)

在“智能问数”中选择“模型问数”，看到“本机推理 · Qwen3 4B”后输入问题并提交。切到“本地示例”可以对照固定流程，两种方式都使用真实数据。

**演示路径**　在同一输入框里依次问“11 月增长全靠大单吗？”、“那 8 月呢？”、“能写成促销有效吗？”、“生成一份给主管的月报”。核对 8 月方向反转提示、促销因果限制和报告中的两期来源。试着改写一个数字，再检查下载文件里的“待复核”标记。

[阶段 1 数据工作台](retail_review_agent/output/playwright/retailpilot-phase1.png) · [阶段 2 经营分析](retail_review_agent/output/playwright/retailpilot-phase2.png) · [阶段 3 月度复盘](retail_review_agent/output/playwright/retailpilot-phase3.png) · [阶段 4 单轮问数](retail_review_agent/output/playwright/retailpilot-phase4.png)

应用位于 `retail_review_agent/`。同级的 `online_retail_project/` 仅包含交接数据快照。原始数据为 Chen, D. (2015), [UCI Online Retail](https://doi.org/10.24432/C5BW33)，按 [CC BY 4.0](https://creativecommons.org/licenses/by/4.0/) 授权。已筛选正向交易，按月、固定订单金额阈值和客户所在国家或地区汇总。
