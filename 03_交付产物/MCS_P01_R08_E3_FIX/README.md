# MCS-P01-R08-E3 P1/P2 修复交付

记录时间：2026-12-11T14:06:26.822566+08:00。修复分支：`codex/mcs-p01-r08-e3-fix`。

本批完成候选组件修复，申请独立复审。P1/P2 新增测试 Normal **47/47**、Python -O **47/47**；受接口影响的 E1 测试两种模式各 **53/53**。这是组件证据，**不构成 REVIEW_PASS、真实引擎集成或生产通过**。

|项目|状态|
|---|---|
|P1持久化门禁组件|COMPONENT_PASS|
|P2结构化Job证据组件|COMPONENT_PASS|
|E2独立审核历史结论|REVIEW_BLOCKED，保留待复审|
|EDGE_DOWNGRADE|CANCELLED|
|EDGE_TARGET_VERSION|158.0.4370.61|
|EDGE_COMPATIBILITY|UNDETERMINED|
|P01_FINAL|BLOCKED|
|真实浏览器/MAIN-GEN/PNG/商品生产|NOT_EXECUTED|

原始八项源码、候选八项源码、原始字段定义和候选36字段Profile均未改。旧P01适配器、source_pins、TaskIdentity及E1测试文件未改。没有安装依赖、改变Edge、读取个人User Data、修改正式路由、DETAIL、M09、Registry、Schema或ApprovalStore。

本地执行路径和完整失败日志保存在本批独立证据目录；原始字体、二进制、私有审批与运行配置、SQLite数据库及anchor不提交GitHub。当前Commit以提交后本地远端核验回执为准，避免在被提交文件内伪造自己的Commit SHA。

阅读：`P1_P2根因及修复报告.md`、`持久化状态与人工对账.md`、`Job审计与异常语义.md`、`测试报告.md`、`独立复审申请.md`。所有修改和保护文件SHA见JSON及`SHA256SUMS.txt`。
