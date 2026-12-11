
# 分支与授权范围

本轮设计分支 `codex/mcs-p01-r08-g1-design`，父提交 `406b0d8da88485109bc9e70b32d45e2b5272fe1b`。只提交本批文档及来源/完整性证据，不切换公司主工作区分支，不夹带其他开发人员工作。

拟实施分支 `codex/mcs-p01-r08-g1-implementation`，当前不创建。负责人批准方案后，从固定基线建立；不得从浮动HEAD取候选。E3代码来源固定 `ce0596c2f0b8c3b38b48e2d145a7d412afe8825e`，C01原树保持冻结。

批准范围应包含：17实现路径、C02身份和新Manifest合同、同Job常驻观测服务、受限匿名管道、显式观测参数转接、READY预算与帧/成员上限、定向Normal/-O及无浏览器Job测试。此授权不包含真实浏览器、create_png_pipeline真实执行、PNG、新商品生产、旧Run解除或重试。

稳定批次必须：精确git add → 敏感信息检查 → 原始/C01/候选SHA及差异检查 → 受影响定向测试 → 独立Commit → 普通Push → ls-remote核对同一SHA；不强制推送，不覆盖他人分支。每次记录实际命令、结果和版本。

真实运行需独立复审及新运行Grant，保留旧UNKNOWN_EXECUTION。当前设计完成不改变EDGE_COMPATIBILITY=UNDETERMINED或P01_FINAL=BLOCKED。
