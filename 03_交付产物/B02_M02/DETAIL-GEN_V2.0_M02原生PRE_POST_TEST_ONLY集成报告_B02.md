# DETAIL-GEN V2.0 M02 原生 PRE/POST TEST_ONLY 集成报告 B02

日期：2026-12-11（Asia/Shanghai）。分支：`codex/b02-m02-native-pre-post`。基线：`b423fadacfe80837c7ab7cca82f0ec9a71493217`。

## 结论与验收边界

**本批完成 B01.5 远端交付恢复、R02完整性复核、三图位准备、12份独立机器审核证据及真实三步骤TaskPlan构建；完整原生PRE/POST集成未通过。** TaskPlan仍实际返回BLOCKED / NOT_AUTHORIZED，已按负责人要求停止下游。PRE/POST实际调用次数均为0，SVG/PNG均未输出，输出SHA为null。不存在真实生图或正式生产验收。

这不是完整B02成功交付：A/B已通过限定范围验证，C仍BLOCKED，D—G未执行，H仅适用于本批合成无参考素材任务，I仅有前置证据失效测试，POST等负向测试未执行。不得用三图位结构有效或12项机器PASS替代完整合同和执行门禁。

## 1. Git历史与 B01.5 交付恢复

已确认历史链：B01.4 `f5202df…` → B01.5开发 `f0766a27032c1c94c59d4dd1b4e535dac92adbed` → 上传失败记录 `b423fadacfe80837c7ab7cca82f0ec9a71493217`。本批首先恢复推送 `codex/b01-5-m02-r02-prepare`，退出码0；随后ls-remote返回SHA与本地b423fad完全一致。旧失败记录保留，新增恢复回执说明其后续状态，没有改写历史。

实际记录：[git_B015_recovery.json](git_B015_recovery.json)。B02从该完整历史创建独立分支，未合并其他分支、未改main、未强推。

## 2. 负责人P02/S02的落实

依据本次负责人指令，独立记录为 [owner_decisions.B02.R01.json](owner_decisions.B02.R01.json)。

- P02：保持原模板image_box精确一致，无容差值、单位或新几何算法。比较仍采用原SVG x/y/width/height浮点值与Projection四值精确相等；错误坐标在独立证据中BLOCKED。
- S02：facts、reference_roles、copy_separation、image_geometry分别计算，各有独立机器证据文件，含检查版本、完整任务身份、输入角色/路径/SHA和独立PASS/BLOCKED。四项全PASS后才组装该图位的TEST_ONLY整体review，明确机器身份，无生产权限。

四项机器判定的具体边界：facts核对合成身份、mock与不可见商品、PRODUCT身份槽；reference_roles仅允许零参考图/零角色消费；copy_separation核对冻结槽与测试文案层标记；image_geometry核对当前摄影对象与原模板精确坐标。**这是合成、商品不出镜、无真实素材消费的窄范围检查器，不是任意商品事实或商业视觉的语义审核器。**

实现、输入和判定位置见 [b02_m02_stage1.py](../../02_代码骨架/tools/b02_m02_stage1.py) 的review/revalidate，具体行范围及工具SHA见 [code_trace.json](code_trace.json)。没有重写原生编译、摄影、准备算法。

## 3. R02完整性和三图位

只读复核B01.5清单中的22份生成输入、26项外部依赖，逐项SHA匹配；29条原始path/SHA引用全部核对。结束再次核对原R02和外部原件SHA，未修改历史锁定值。没有全局盘点、历史搜索或重跑独立Registry/scene探针。

证据：[integrity.json](integrity.json)、[history_protection.json](history_protection.json)。

在全新本机运行副本中创建B02三图位版本，没有覆盖旧R02：

| 图位 | 独立任务 | 共享与独立引用 |
|---|---|---|
| scene-photo-1 | GENERATED_TEST_ONLY_B02_SLOT_1 | 原R04模板、当前TaskData/TextMapping；本图Task/Projection/请求/快照/四项证据 |
| scene-photo-2 | GENERATED_TEST_ONLY_B02_SLOT_2 | 同上，绑定第二SVG摄影对象和其精确坐标 |
| scene-photo-3 | GENERATED_TEST_ONLY_B02_SLOT_3 | 同上，绑定第三SVG摄影对象和其精确坐标 |

TaskData顺序、task_refs/request_refs、routing.photo_objects及显式TaskPlan输入顺序都是1/2/3。三个任务属于同一合成group/run，无上游摄影依赖（depends_on_photo_index=null）；没有验证跨图连续性、锚图继承或真实摄影回执。

本机完整材料：`local/run_R02/local/three_slot/runtime_v1/fixtures/b02/`；每图四项证据位于`slots/1|2|3/evidence/`。本机配置为`local/run_R02/local/three_slot/device.json`，输入、输出及配置SHA见 [packet_index.json](packet_index.json)。绝对路径只存在隔离运行配置/副本中；公开证据使用`@B02_RUNTIME`路径别名，公开reviews是定位审阅件，实际原生消费文件及原始SHA以本机packet索引为准。

复用NativeReadBridge对精确源码预检及原生read，DetailAdapter逐个读取job→Manifest→Binding，未将其只读定位结果标为生产批准。见 [bridge.json](bridge.json)、[taskplan.json](taskplan.json)。

## 4. 实际TaskPlan和五类阻断

现有load_runtime_profile/build_task_plan实际返回三个有序步骤，structure_valid=true；status=BLOCKED，approval_status=NOT_AUTHORIZED，production_authorized=false。具体plan_sha256和原始blockers见 [taskplan.json](taskplan.json)。

| 项目 | 本批证据/当前限制 |
|---|---|
| PRDPREFILL_UNVERIFIED | 保留Common精确源码与依赖检查。当前合成结构路径无PRD字段消费，不能据此宣告未执行的完整M02生产链不适用 |
| SCENE_GATE_UNVERIFIED | 当前三个scene_input均实际调用原expand/verify，generation_authorized=false；原Profile仍不接收此独立验证回执 |
| V1_REGISTRY_CONTRACT_UNVERIFIED | 复用B01.5原Validator回执，并核对回执字节及当前同一空Registry/Schema依赖；未将V2 Registry验证冒充V1验证 |
| OUTPUT_WRITABILITY_UNVERIFIED | 新隔离work目录实际写入、读取测试标记并记录SHA，保留标记文件；仅证明本机测试目录，不代表生产写权限 |
| TASKPLAN_NATIVE_CONTRACT_UNVERIFIED | 三图位结构/引用与独立审核不等于完整权威Task/Binding/Manifest原生合同验收；现有Plan仍固定保留该阻断 |

复用与新观察见 [dependency_receipts.json](dependency_receipts.json)。代码位置：`runtime_profile.py:312–334`固定记录依赖未验证；TaskPlan类`:360–369`固定保留BLOCKED/NOT_AUTHORIZED；build_task_plan末尾`:508–510`添加原生合同未验证。**这些接口没有接收本批独立回执的机制。** 本批没有手工删Issue、强改冻结对象、设置旁路许可，或把依赖固定文本当作外部实际验证没有发生。

下一步需要有版本的验证回执接入方案与完整三图位合同验收依据：回执必须绑定当前Profile、输入/依赖/模板SHA及检查版本，输入改变即失效；未验证项保留阻断。不能仅调整布尔值或删除五项字符串。本批没有发布架构改版，也没有通过未审核接口解除执行门禁。

## 5. 审核证据和变更失效测试

[reviews.json](reviews.json)提供12项机器证据的审阅索引：3图位×4项，各自含任务身份、11类对应输入/来源SHA、独立结果。最终消费前revalidate重新读SHA并重算四项；任一相关输入变更先拒绝旧证据，不能复用旧PASS。

实际负向检查4项均符合预期：分别改商品身份、参考职责、COPY测试约束、几何值；旧证据被STALE_EVIDENCE_INPUT_SHA拒绝，重新计算对应项得到BLOCKED。另验证公共商品源变化会使三个图位的证据都失效。见 [negative_evidence_tests.json](negative_evidence_tests.json)、[shared_source_invalidation.json](shared_source_invalidation.json)。

本批没有用整体脚本成功替代四项判定。尚未执行原生PRE/POST所需的完整错误绑定、错误版本、缺图/摄影回执失败、SVG/PNG等负向验收，不能将I写成全部通过。

## 6. A— I 分项记录与输出

| 验收项 | 结果 |
|---|---|
| A R02完整性 | PASS：22输入、26外部依赖及29引用 |
| B 三图位引用 | PASS：限定合成三图位，顺序1/2/3 |
| C TaskPlan | **BLOCKED**：实际构建三个步骤，但五类阻断仍在 |
| D 原生PRE | NOT_EXECUTED，调用次数0 |
| E 原生POST | NOT_EXECUTED，调用次数0 |
| F SVG输出 | NOT_EXECUTED，文件=null、SHA=null |
| G PNG输出 | NOT_EXECUTED，文件=null、SHA=null |
| H 四项独立审核 | 12项PASS，仅限定合成、不可见商品、零参考消费范围 |
| I 全部负向测试 | 未达到；仅证据变更及失效负向通过，下游未执行 |

实际记录：[stage_results.json](stage_results.json)。模板SVG只是输入，不能冒充输出。测试目录写读标记也不是图片或生产输出。

首轮新副本缺work目录，被原Profile以RUNTIME_DIRECTORY_MISSING拒绝；已保留失败材料，在新副本创建目录后重新运行，没有放宽目录检查。最终以local/run_R02为准，见 [attempts.json](attempts.json)。运行使用既有Python3.14.7（exe SHA见code_trace）；旧依赖没有升级或降级。

## 7. 修改范围与最终判断

只新增B02阶段一编排工具、证据和报告；.gitignore增加B02 local排除。业务src、原Profile/TaskPlan、原生编译/摄影/准备算法、M09、B01—B01.5均保持原状。现有无关test_path_resolver.py及其他任务目录不纳入提交。敏感信息/范围自审核见 [review.json](review.json)，交付文件SHA见 [file_sha256.json](file_sha256.json)。

**不具备进入M02真实任务生产的条件，也未达到本批完整PRE/POST TEST_ONLY验收。** 下一步从“真实验证回执如何按当前SHA进入原Profile/TaskPlan及完整原生合同验收”继续；TaskPlan未满足前置门禁前，不调用compile_task或prepare执行PRE/POST。真实模型、真实商品审批与生产权限均保持关闭。
