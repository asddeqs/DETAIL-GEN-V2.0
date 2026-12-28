# MCS-P01-R08-F 授权申请交付

状态：NOT_AUTHORIZED。请先阅读[运行授权申请](运行授权申请.md)，固定参数见FIXED_BINDINGS.json，未来验收见《验收与证据计划.md》。

本批只有申请文档和只读环境/素材核对。另在本机独立目录完成零任务状态登记及候选ACL准备（runs/events均0），不构成运行授权。没有启动浏览器、真实MAIN-GEN worker、create_png_pipeline或生成PNG。

仍待负责人确认：明确运行Grant、有权人工对账人、受保护目录接受、绝对起止时间、单独技术集成准入记录及附加负向Job范围。E4 REVIEW_PASS原文不改；两份DRAFT全为NOT_AUTHORIZED，所有运行allow标志False。

原始八源码、原始Profile、E3候选全部代码/36字段Profile及E4报告均未改。Edge不安装不降级，M02_TEST_ONLY、DETAIL、M09、Registry、Schema、ApprovalStore及生产路由未改。

原始本机路径、账号/SID、ACL、FontBinding trusted_source、空DB和anchor仅留本地，不上传。前期Set-Acl保护标志未确认后以原生icacls完成新目录专用权限并逐项回读；没有改父目录或系统ACL。状态库已登记后未删除或重建。准备报告曾因无pyee元数据报错，保留原失败日志；实际锁及Playwright Requires-Dist不要求pyee，async_api导入通过，未安装任何依赖。

GitHub仅此目录；E3/E4固定提交不变。AUTH_REQUEST_ORIGINAL_BYTES.zip保全申请原始文本和内部SHA；可读文本在其他机器可能受Git换行转换，精确字节以ZIP为准。GitHub提交及远端回执在提交后本地单独记录，避免预填自身Commit。

EDGE_COMPATIBILITY=UNDETERMINED，P01_FINAL=BLOCKED；其余真实集成/清理/输出项目NOT_EXECUTED。完成申请即停止等待负责人决定。
