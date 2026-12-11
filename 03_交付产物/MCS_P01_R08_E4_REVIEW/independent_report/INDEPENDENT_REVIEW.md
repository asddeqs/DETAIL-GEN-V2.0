# MCS-P01-R08-E4 独立复审报告

结论：**REVIEW_PASS**。E2-F01（P1 持久 UNKNOWN 门禁）与 E2-F02（P2 结构化 Job 清理证据）在下述范围内关闭，未发现新的阻断项。

审核者：未参与 E1/E3 开发的独立 AI 审核代理 `/root/e4_independent_review`。这是独立代理复审，**不是外部自然人签名**。根代理仅负责版本和文档交付，不代作 P1/P2 实质审核或自签。

固定审核对象：`codex/mcs-p01-r08-e3-fix` 的 `ce0596c2f0b8c3b38b48e2d145a7d412afe8825e`；E2 父提交 `429a13ac862dcb8cae73104fb417b02290ad95d7`；E1 `3be27dfdc057b73b15e40bd438677919409daf8e`。Manifest SHA-256：`64e85293d398c1fa358cd5abad5ae4200d009b9e0c04d35d19934e1326a77821`。

## 六项判定

| 项目 | 判定 | 独立核对依据 |
|---|---|---|
| P1_REVIEW | PASS | 实际入口强制确切 RunStateStore、固定登记 anchor；RUNNING 先提交；UNKNOWN/陈旧 RUNNING 阻断；对账固定身份、attempt、请求、产物与回执 |
| P2_REVIEW | PASS | 正常和异常共用 Job 审计；原异常及原始字节保留；清理/查询/落盘失败不能标通过 |
| SOURCE_INTEGRITY | PASS | 原始八源码匹配原始 pins；候选八源码与 E1 字节相同；Profile、原 P01 三适配器及 TaskIdentity 的 Git blob 未改；四模块 pins 一致 |
| TEST_EVIDENCE | PASS | E3 最终 47+47 和受影响回归 53+53 的日志、摘要及 SHA 核对一致；本代理另写 11 项，Normal/-O 各 11/11 |
| PROCESS_OWNERSHIP | PASS（限定范围） | 挂起创建、加入自有 Job 后恢复；成员 PID+创建时间及活性核验；无害 Python 后代实测清理且自有哨兵仍存活 |
| GITHUB_INTEGRITY | PASS | 独立读取 GitHub branches 与固定 commit API；远端 E3/E1 SHA、E3 父提交和 tree 与本地一致 |

`EDGE_COMPATIBILITY=UNDETERMINED`、`P01_FINAL=BLOCKED` 保持不变。REVIEW_PASS 仅为这两个代码阻断项的复审结论，不是现实运行、生产、上线或视觉验收通过。

## E2-F01 关闭证据

源码位置均相对固定提交。下称 S/B/J/C 分别为 `02_代码骨架/src/ecommerce_visual/production/candidates/` 下的 `main_edge61_state.py`、`main_edge61_bridge.py`、`main_edge61_supervisor.py`、`main_edge61_contract.py`。

1. S:47-52、95-110、139-143：外部固定 SHA anchor、DB 文件身份和 runtime grant 登记绑定；缺失/替换不自动初始化。S:115-137 使用 FULL synchronous、BEGIN IMMEDIATE，事件链复核后提交。S:171-188 的 RUNNING 事务必须结束，B:255-259 才调用 operation。
2. S:152-165 的查询键是 task_id 或 run_id，不依赖 filename；同 Run 必须 RETRY_ALLOWED，同 Task 其他 Run 必须 RECONCILED_CLOSED。B:293-297 强制真实 RunStateStore 类型及授权绑定；B:342 通过同一门禁调度，不能绕过为仅 validate_request 的提示检查。
3. B:260-281：异常持久 UNKNOWN；UNKNOWN 写失败保留已提交 RUNNING；完成写失败不返回成功、不删产物。S:190-209 将 Job 审计与最终状态写到同一运行日志。
4. S:221-255：人工记录及执行回执分别固定 SHA，核对 identity/store/anchor/request/attempt、人工核验声明和 VERIFIED_EMPTY；产物存在必须回读 SHA，只能 CLOSE_NO_RETRY；ALLOW_RETRY 限同请求、同目标。不存在 reset/delete 自动解除路径。
5. 独立 probe 01/02：跨 Python 进程读取 RUNNING/UNKNOWN，改名仍在启动前阻断；同 Task 换 Run 阻断；三个进程争用仅一个 reserve 成功。probe 03/04：DB 原位截断和事件链内容损坏分别失败关闭。probe 05：真实无害 worker 写出 .dat 后返回坏 JSON，状态为 UNKNOWN，原产物保留，改名不能重发，人工 ALLOW_RETRY 仍被 OUTPUT_EXISTS 拒绝；正确对账可关闭，旧 Run 不可重跑。probe 06：错误 SHA/attempt 不能解除；允许重试后换 payload/目标仍被阻断。

人工对账的权限边界：固定 SHA 参数是可信宿主的外部授权输入，reviewer 文本不是身份认证。S:4、E3《持久化状态与人工对账》明确要求受保护目录、外部 pin 及负责人指定有权审核人。测试中的人工记录均为 TEST_ONLY，不构成真人授权。真实联调授权申请中必须落实审核人和保护目录；本审核没有创建运行 grant。此边界与既有文件 SHA 授权模型一致，不声称抵抗管理员写库、离线回滚或物理硬件持久性失效。

## E2-F02 关闭证据

1. J:396-445 对整个运行边界捕获 primary，统一形成结构化审计。J:399-404 定义 Job/worker/后代/成员/退出/清理/人工对账字段，J:415-424 保留成员创建时间、原始 stdout/stderr base64 及原异常。Unicode 不再直接丢出无审计错误。
2. J:314-393 观察终止、等待及关闭结果；关闭 Job 前重新核验成员，关闭 worker 前核验退出；J:419-444 只有空 Job、已验证 worker 退出且无清理错误才 VERIFIED_EMPTY。永久成员查询失败、清理失败或审计落盘失败都返回需对账状态，不能据空列表或仅返回 WorkerResult 宣称通过。
3. J:454-461 与 B:314-322 将同次审计接入持久状态；B:242-252 将协议/身份/SHA 等后置错误附带同一 Job 审计，B:260-273 再持久 UNKNOWN。public run_worker 在 J:448-451 固定原生 Job API，故障 backend 仅在私有边界显式注入。
4. 独立 probe 07 同时触发非 UTF-8 和最终 TerminateJobObject 返回失败：保留 UnicodeDecodeError、`/w==` 原始字节及 cleanup_errors，cleanup_result=FAILED_OR_UNVERIFIED。probe 08 持续拒绝成员查询：保留 primary、worker 退出核验，job_members=null，不能标 VERIFIED_EMPTY。probe 09 对自有 Python 后代硬超时：空 Job 验证通过，未纳入该 Job 的自有哨兵仍存活。probe 10 覆盖正常、非零退出和加入 Job 失败不恢复；probe 05 覆盖协议后置错误与审计持久化。

浏览器后代的判定仅来自 Job 归属机制源码与无害 Python 后代证据，**没有运行真实浏览器、WebView2、MAIN-GEN 或 create_png_pipeline**。没有生成 PNG，没有结束其他用户进程。采样成员不能保证列出寿命极短的所有后代；清理依赖整个 Job 的活性查询。挂起 CreateProcess 与 Assign 之间监督进程被强杀的原子性不在实现保证内，持久 RUNNING 仍阻断后续调用；此限制在 E3 文档已明确。

## 测试与版本核验范围

本代理独立编写 `independent_probes.py`，以隔离 MAIN Python 3.14.7 执行，Normal 与 -O 各 11 项全过、0 failure/error/skip。命令见 `COMMANDS.md`，日志为 `normal.log`、`optimized.log`，完整本机原始审计只保存在 LOCAL_EVIDENCE；可发布摘要见 `JOB_AUDIT_EXCERPTS.json`，原始文件 SHA 可追溯。

这 11+11 项不是 E3 47/53 的重跑。另对 E3 已提交日志做只读核验：normal_final / optimized_final 各 97 个 ok（当时 44 项新边界+53 受影响回归），normal_p1p2_final / optimized_p1p2_final 各 47 个 ok。28 条交付 SHA 全部一致。原 73 中其余 20 项保留历史，本轮没有冒称重跑。精确结果见 `source_and_test_verification.json`。

源码原始八份和 pins 逐项回读，候选八份与 E1 Git blob 相同；browser_render 候选历史三字段差异由 load_contract 实际验证，未执行源码引擎。Profile 36 字段的合同解析核验通过。E3 相对 E2 的改动只含四模块/Manifest/新增定向测试/交付文档，以及 .gitattributes 新增三条局部字节保护，既有规则前缀保留；没有修改 DETAIL/M09/Registry/Schema 或原工程。原 P01 适配器在 checkout 与 Git blob 仅有既有换行差异，E1/E3 blob 相同，未把两种 SHA 混为一谈。

GitHub 只读 API 回执见 `github_independent.json`：E3 tree 为 `3bd743d51e60c7b6bc6a631424e2013cb6a776a5`；E3 parent 为上述 E2；E1 分支未改。GitHub commit 为 unsigned，不将分支/SHA 一致性等同自然人签名或负责人批准。命令行远端查询曾因沙箱 DNS 不可用失败，独立 connector API 随后成功；没有关闭 TLS、改分支、提交或写远端。

## 提交负责人审阅的真实联调授权申请

建议负责人依据本报告，单独决定是否授权固定 E3 commit/Manifest 的一次 MAIN-01 真实技术联调。申请应固定 TaskIdentity、技术素材记录、独立 MAIN 解释器/lock、候选 Profile、独立输出目录、state store ID+anchor SHA、期限、超时及审计留存，并明确批准有权人工对账人和受保护状态目录。

本申请**不授予运行权**，本报告 JSON 的 decision 为 REVIEW_PASS，不伪造合同需要的 APPROVED_FOR_TECHNICAL_INTEGRATION。只有另有明确负责人运行 grant 才能进入真实浏览器/原始链/PNG。授权和成功联调后仍需另判 EDGE_COMPATIBILITY，仍不构成生产、商品上线、视觉验收或 P01_FINAL 通过。

