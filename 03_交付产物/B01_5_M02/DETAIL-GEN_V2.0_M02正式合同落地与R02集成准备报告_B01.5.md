# DETAIL-GEN V2.0 M02 正式合同落地与 R02 集成准备报告 B01.5

日期：2026-12-10（Asia/Shanghai）

基线：B01.4 `f5202df4afda8d4db1b516031994f6e1bfb67856`。独立分支：`codex/b01-5-m02-r02-prepare`。范围：M02、零生图、合成 TEST_ONLY。

## 1. 交付结论

**10项明确选择已落实为独立 TEST_ONLY 合同草案与技术映射；R02 七文件及额外依赖已实际创建；现有 TaskPlan 已实际构建1个步骤，但状态仍为 BLOCKED / NOT_AUTHORIZED。本批不具备进入完整原生 PRE/POST 的条件。**

P02 的容差数值、单位、范围和阻断标准仍待确认；继续原生严格相等检查。S02 的四项证据认定及能否统一判定仍待确认；四份独立机器证据分别保留，`semantic_review.checks` 四项全部为 `BLOCKED_PENDING_S02`。没有生成四项 PASS，没有把初步意见升级为正式生产授权。

本批形成的是**新建、封闭、单图位、无素材消费的 TEST_ONLY 子集合同草案**，不是找回历史完整合同，也不是已批准的通用生产 Schema。历史原件恢复数量仍为0；不改变 B01—B01.4 结论的历史事实。

证据：[integration_gate.json](integration_gate.json)、[taskplan_result.json](taskplan_result.json)、[owner_decisions.B015.R01.json](owner_decisions.B015.R01.json)。

## 2. 负责人决议与技术落地

来源为本次负责人在当前对话中的明确答复，草案并未单独保存到电脑。本批没有继续搜索该文档，也没有重新询问已明确选择。完整选择原文和两项待确认内容已存入独立 [决议草案 R01](owner_decisions.B015.R01.json)。该记录明确标注初步 TEST_ONLY 范围，不伪装签名原件或生产批准。

| 编号/选择 | 落实方式 | 实际证据 |
|---|---|---|
| T01 A | 复用原生 Reader、task_context、check_task_prerequisites、check_request、scene_gate 和现有 Profile/TaskPlan；编译/prepare源码保留，未调用完整PRE/POST | [native_checks.json](native_checks.json)含实际函数记录；[rule_native_mapping.json](rule_native_mapping.json)含路径、SHA、行范围 |
| T02 A | 本子集所有声明字段必填；sku_id及独立首图的depends_on_photo_index显式为null；其他类型不以null代替；已定义对象递归拒绝未知字段 | [合同草案 Schema](contract/M02_TEST_ONLY_SUBSET_DRAFT_R01.schema.json)、[field_rules.json](field_rules.json)、[contract_validation.json](contract_validation.json) |
| B01 A | 明确合成商品/task/run/group/module/photo身份；引用逐字节SHA；空素材消费、无生产权限；对应原生绑定核验 | [reference_graph.json](reference_graph.json)、native task_context实际返回 |
| B02 A | 可移植输入使用运行根相对路径；原生所需绝对路径只在新建本机隔离overlay中映射；记录两套新数据SHA | [overlay_mapping.json](overlay_mapping.json)、本机 `local/attempt_R05/local/native_overlay_R02/device.local.overlay.json` |
| M01 A | 当前只验证scene-photo-1；原始模板仍含scene-photo-1/2/3，三图完整验收未做 | [R02清单](generated_test_only/R02/dataset_manifest.json)、TaskPlan的steps=1 |
| M02 A | Manifest仅允许binding_ref/templates/task_data/text_mapping；R04版本、路径、模板SHA明确；不允许calls等未定义扩展；文本源指针与SVG文字对象实际核对 | Schema、负向结果、native_checks.text_mapping |
| P01 A | STYLE/VISUAL/PRODUCT/CHARACTER/COPY/IMAGE/TEXT/FINAL完整八键，值为非空字符串；原生prompt_slots实际解析，投影与引用接受原生检查 | [slots.json](generated_test_only/R02/fixtures/requests/slots.json)、Projection、native_checks |
| S01 A | 四份独立机器结构观察，标识machine_test；分别SHA；审核类别唯一且完整；禁止在机器证据或review中写PASS | [四项证据](generated_test_only/R02/fixtures/reviews/semantic_review.json)、Schema负向用例 |
| PR01 A | 保留Common精确SHA，原件复制前后核验；依赖与调用范围沿用B01.4证据；没有调用或公共化M09字段审批 | native_checks、environment、R02 external_dependencies |
| PR02 B | 只记录“本批已执行结构准备路径不消费PRD字段”的有限事实；不扩大为未执行PRE/POST全部不适用；Profile中Common引用、依赖检查和阻断保持原样 | native_checks.executed_functions、TaskPlan blockers |

逐条输入、输出、验证方式和实际代码位置见 [rule_native_mapping.json](rule_native_mapping.json)。[field_rules.json](field_rules.json)逐字段列出本子集约束；它们是本批新设计的测试合同，未冒充历史正式规则。原生 Registry/scene 输入继续使用各自原有合同，未用本子集替换。

### 尚未确认的两项

- **P02 BLOCKED**：没有采用“合理误差”的数值或单位。原生 `m02_m04_prepare.py:219` 的image_box精确比较继续执行；负向输入对坐标加1个SVG属性数值单位会被拒绝。这只验证现有严格边界，不是未来容差验收。
- **S02 BLOCKED**：四项机器结构观察分别由合成身份、空参考职责、COPY/TEXT/FINAL标记和模板坐标导出；各自为独立文件，不能视为已认定的事实/角色/文案/视觉审核。四项decision和review.checks都为BLOCKED_PENDING_S02。整体测试通过没有替代四项审核。

## 3. 合同验证与 R02 创建顺序

新增工具 [b015_m02_r02_prepare.py](../../02_代码骨架/tools/b015_m02_r02_prepare.py)先在内存构造候选包，在本批local中保留验证输入，调用标准 PowerShell Test-Json 验证封闭 Schema。**只有17项预期结果全部符合，才写入新的 R02 七文件及额外依赖。** 候选包验证不等于完整生产合同已确认。

Schema验证17/17符合预期：1项正向，16项负向。负向覆盖必填缺失、null/字符串区别、根/递归未知字段、错误类型、缺槽/槽类型、Manifest扩展、绝对/越界相对引用、审批指令、伪造PASS、机器证据未知字段/缺项/类别重复。完整结果与原生Schema引擎错误文本见 [contract_validation.json](contract_validation.json)。使用现有 PowerShell/JsonSchema.Net 实现，没有新增通用验证器引擎。

工具是本批独立准备与验证编排，未复制原生编译、摄影、准备算法。原生 `compile_task.py:91–192` 可能处理审批指令并执行PRE/POST，故本批未调用；子集禁止任何approval_instructions，也未调用ApprovalStore.apply。

## 4. R02 实际文件与引用链

独立版本：`GENERATED_TEST_ONLY / B01.5_R02`。可移植目录：[generated_test_only/R02](generated_test_only/R02)。共22份生成JSON输入/证据（不含汇总清单本身），26项外部原始依赖按SHA索引。完整大小、SHA和来源位置见 [dataset_manifest.json](generated_test_only/R02/dataset_manifest.json)。

| 七项目标文件 | 当前用途/引用 |
|---|---|
| [fixtures/binding.json](generated_test_only/R02/fixtures/binding.json) | MOCK_TEST、test_only；绑定商品、selector、Registry、Task、六类request_refs、scene_gate及来源说明；无素材消费权限 |
| [fixtures/input.json](generated_test_only/R02/fixtures/input.json) | 显式Task、Manifest路径、未发送请求；photos和approval_instructions为空 |
| [fixtures/manifest.json](generated_test_only/R02/fixtures/manifest.json) | 引用Binding、原始R04模板、TaskData和TextMapping |
| [requests/projection.json](generated_test_only/R02/fixtures/requests/projection.json) | 完整八槽、TaskData/TextMapping、商品/摄影对象/严格几何/参考角色引用 |
| [reviews/semantic_review.json](generated_test_only/R02/fixtures/reviews/semantic_review.json) | 绑定事实源、selector、Projection和四份机器证据；四项审核继续BLOCKED |
| [fixtures/task_data.json](generated_test_only/R02/fixtures/task_data.json) | 首图摄影任务及明确合成test_copy；绑定原模板/对象 |
| [fixtures/text_mapping.json](generated_test_only/R02/fixtures/text_mapping.json) | `/test_copy`源指针、模板及实际叶子文字节点；没有真实商品文案 |

额外输入包括Task、合成主档/selector、八槽、请求、scene_input/scene_snapshot、四项证据、空资产哈希索引、两种Registry和来源说明。引用图实际复核29条path/SHA边，不将文件名存在当作验证通过。模板、原生源文件、权威场景规则等只在ignored运行副本中复用，不上传重复权威资料。

本轮特意使用**零素材/零参考图消费**；因此不能声称测试了真实商品摄影、素材许可、复杂参考职责或真实数据接入。两个Registry职责明确：V2 Registry供原Profile读取；V1 Registry供原生task_context及原生Validator读取，二者均为空合成测试集合。

本机复现环境位于 `local/attempt_R05/local/run_R02`，原生绝对路径overlay位于 `local/attempt_R05/local/native_overlay_R02`。本机配置显式传入Python、运行根和routing；不在业务代码硬编码用户盘符。可移植R02与本机overlay是**两套独立新文件/新SHA**，不修改历史锁定值。

## 5. TaskPlan 和原生前置检查实际结果

| 检查 | 实际结果 | 限制 |
|---|---|---|
| 可移植输入的load_runtime_profile/build_task_plan | 实际返回1步骤，structure_valid=true | status=BLOCKED，native_contract_status=BLOCKED_UNVERIFIED，approval_status=NOT_AUTHORIZED |
| 本机native overlay的TaskPlan | 实际返回1步骤，仍BLOCKED/NOT_AUTHORIZED | 未改变现有Plan类型或状态字段 |
| 原生task_context | RETURNED | 仅本批MOCK任务绑定 |
| 原生check_task_prerequisites | RETURNED | 不包括摄影输出或完整审批链 |
| 原生pointer与TextMapping/SVG文字节点核对 | RETURNED | 合成test_copy，不是商业文案验收 |
| 原生scene_gate.expand/verify | RETURNED | 当前合成任务；generation_authorized=false |
| 原生V1 Registry Validator | valid=true，严格format/calendar检查保留 | 空TEST_ONLY集合，不授予任何素材用途 |
| 原scene Schema验证 | valid=true | 原始Schema，非替代实现 |
| 原生check_request | **按预期阻断**：Business/source review incomplete | S02四项不是PASS；完整请求门禁未通过 |

证据：[taskplan_result.json](taskplan_result.json)、[native_checks.json](native_checks.json)、[v1_registry_validation.json](v1_registry_validation.json)、[scene_schema_validation.json](scene_schema_validation.json)。两个实际plan_sha256及Profile SHA已保留；Plan指纹包含本机运行根，不能承诺迁移设备后仍为同一Plan SHA。

现有Profile/TaskPlan仍报告PRDPREFILL_UNVERIFIED、SCENE_GATE_UNVERIFIED、V1_REGISTRY_CONTRACT_UNVERIFIED、OUTPUT_WRITABILITY_UNVERIFIED和TASKPLAN_NATIVE_CONTRACT_UNVERIFIED。本批外部检查已提供部分实际证据，**原Profile没有消费这些新回执的能力**，其固定阻断文本仍保留；不能将固定文本解释为“本批没有运行过原Validator”，也不能手工删除阻断冒充原接口已集成。

PR02 的条件落实到本次封闭结构路径：Schema不允许加入PRD字段对象，实际执行记录为Profile/TaskPlan、原生Reader/绑定/前置/投影检查及scene_gate，没有执行PrdPrefill或M09字段审批。本批仅确认这条已执行路径不消费PRD；没有把尚未执行的M02 PRE/POST整体判为不适用，也没有删除Common引用或依赖检查。

## 6. 负向测试、运行环境和异常记录

除17项Schema预期验证外，另有6项真实TaskPlan/原生负向检查全部按预期拒绝：

| 输入问题 | 实际拒绝 |
|---|---|
| 错误Binding商品身份 | PRODUCT_ID_MISMATCH |
| 缺Task.task_id | IDENTITY_INVALID |
| 错模板版本 | TEMPLATE_REFERENCE_MISMATCH |
| 非测试Task请求 | TASK_NOT_TEST_ONLY |
| 非本批模块M09请求 | MODULE_NOT_DETAIL；未执行M09业务 |
| 错误几何值 | 原生IMAGE geometry/object mismatch |

每个负向变体使用独立新目录与自己的SHA，不篡改正确R02或历史数据。证据：[negative_results.json](negative_results.json)。

环境为既有Python3.14.7、Pillow12.3.0、PowerShell7.7.0；Python exe SHA `4942b86a6597e5aee0128daa00050ed79bc21f6e709a78eb19cbfeb0c2f39ac9`。未降低版本，全部原始依赖复制前后SHA相同。见 [environment.json](environment.json)。

首轮原生调用因相对路径被`m01_data_R02.resolve:65–70`拒绝，记录为失败并保留。随后按B02建立新隔离overlay；后续迭代补充独立机器证据约束、Registry索引、文本映射及证据类别负向检查。最终以attempt_R05结果交付，前期记录未删除或覆盖，见 [attempt_history.json](attempt_history.json)。

## 7. 修改、保护和 GitHub 交付边界

仅新增两项本批工具、B01.5报告/合同草案/生成数据/验证记录；`.gitignore`新增本批local排除；`.gitattributes`为新工具及R02 JSON固定LF，避免新SHA跨设备漂移，不修改历史规则或锁定值。

没有修改业务src、Profile/TaskPlan、原生编译/摄影/准备代码、M09或B01—B01.4。旧账本原始字节SHA与B01.4记录一致；保护路径Git差异为空，见 [history_protection.json](history_protection.json)。现有其他任务的test_path_resolver.py修改和无关目录保持原状，不纳入提交。

本批提交是**受限TEST_ONLY准备成果**；对应检查通过不代表完整M02集成通过。提交审核及敏感信息扫描见 [review.json](review.json)，交付文件SHA见 [file_sha256.json](file_sha256.json)。原始运行配置、绝对本机路径、历史原始依赖和早期试运行副本均在ignored local中。推送独立分支并核对远端SHA，以最终Git回执为准；不修改main、不合并历史分支。

## 8. 剩余阻断与下一步验收条件

1. 负责人确认P02的数值、单位、范围与拒绝边界；确认前保持严格相等。
2. 负责人确认S02四项证据认定规则及聚合规则；确认前四项独立证据保留BLOCKED，不生成PASS。
3. 按确认结果推进有版本的TEST_ONLY合同，并明确如何让既有Profile/Plan读取隔离验证回执；不得直接删依赖或硬改状态。本批合同草案不替代完整原生生产合同。
4. 单图位准备通过后仍须覆盖三个摄影图位，复核依赖顺序、引用与摄影对象；本批尚未验证多图任务链。
5. 上述条件满足后再进入原生PRE/POST TEST_ONLY：实际运行原编译与准备逻辑、隔离测试图回填和SVG/PNG条件验证，记录输入/依赖/模板/输出SHA及全部异常。真实生产、真实生图和正式验收另行判断。

**本批达到“已确认意见的技术草案落地、R02单图位结构准备、真实TaskPlan构建及受限负向验证”状态；完整原生PRE/POST验收仍BLOCKED。**
