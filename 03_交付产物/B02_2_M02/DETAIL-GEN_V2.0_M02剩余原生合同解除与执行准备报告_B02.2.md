# DETAIL-GEN V2.0 M02 剩余原生合同解除与执行准备报告 B02.2

日期：2026-12-11（Asia/Shanghai）。基线：B02.1 `0679ae905091b41568dc463e7ff14054a962b9eb`；分支：`codex/b02-2-m02-native-contracts`。

## 1. 结论

**本批未解除两项合同阻断，不具备进入B02.3原生PRE/POST的条件。** 已进一步确定PrdPrefill精确母模板版本及原件缺口，完成三图位原生任务/投影/审核/模板关系检查，并复用未修改的R01重新签发、消费当前上下文回执。新的Profile/Plan仍为BLOCKED / NOT_AUTHORIZED，production_authorized=false。

不是“没有进展”：Common/Reader原件SHA已验证；配置与版本记录共同锁定当前母模板SHA，但现有母模板只有脱敏件；三个图位原生check_request现已实际返回，审核与冻结请求关联成立。以上均不等于完整原生合同验证通过。

证据：[prd_identity.json](prd_identity.json)、[three_slot_checks.json](three_slot_checks.json)、[receipt_integration.json](receipt_integration.json)。

## 2. PrdPrefill版本组合

| 文件 | 原始/当前锁定SHA256 | 实际核验 |
|---|---|---|
| Common | `e2d9c30c6538bb4f09a58347a9242537d5a90ab5b2029fefbc7b69b613d2ef06` | 原件字节一致 |
| prd_field_reader.ps1 | `54dcd15e6f06bc6cc784a6fcb01575fe6cc3374ef0ee15449e5f802d3852cdf9` | 原件字节一致 |
| 当前母模板PRD_FRAMEWORK_V1.0_current.md | `36542952c1775383a5abca8c6c27f15c12ee989e09560fea2c39b0e7a540b158` | 配置和版本登记一致；**原件字节未核验通过** |

定向读取迁移包中的prefill-config.json（原始SHA `4e49e737…`）与template-version.json（原始SHA `7222e1a6…`），两份均EXACT_COPY；它们共同锁定36542952…，预期77变量。机制状态仍为“待人工审核”、gate0_definition=null，版本登记状态为ISOLATED_CANDIDATE_NOT_PRODUCTION_SWITCH。这些内容不能证明当前M02完整链已正式批准使用该组合。

当前母模板包成员是SANITIZED_DERIVATIVE，实际SHA `c7455e5564e01ebaf73415ef30c6c40a765c715f706765f5955bd3a7c57cecb0`，不能冒充36542952…原件。另有EXACT_COPY的旧docs/PRD_FRAMEWORK_V1.0.md，实际SHA `cfc403ba5d7f68393db08e87ab3fad97f2e345f2f972c9d8090c8bf0fc2999ad`，也不是配置指定版本，没有用它替代。

所有包成员大小、原始SHA、包内实际SHA、复制类型和原路径见prd_identity。原件副本/脱敏材料分别保留在本批ignored local，未上传业务母模板内容。

仅检查上述精确包成员、优先准备包中的精确母模板文件名（未找到）及六个已知原工程锚点下的精确母模板路径（未找到）。无全盘搜索，无历史七项Fixtures重复搜索；不能据此宣称其他未检查位置没有原件。范围记录见 [targeted_lookup_scope.json](targeted_lookup_scope.json)。

## 3. 结构准备、PRE、POST的依赖区别

| 阶段 | 本批实际状态 | PrdPrefill结论 |
|---|---|---|
| 结构准备 | 实际运行Reader、Adapter、Profile/Plan、原生局部检查 | 当前pin住的合成输入未消费PRD字段；只证明这条已执行路径 |
| PRE | 未调用compile_task或prepare执行PRE；对调用入口做静态核验 | M02 prepare主体无直接PRD调用；但compile_task在阶段分支之前处理approval_instructions，不能据主体无调用宣告通用不适用 |
| POST | 未执行；当前photos为空、photo_uses[M02_T01]为空 | 同一编译前置与图片审核分支仍需适用合同；现有任务还没有POST图片/回执范围，不能宣布完整链不适用或通过 |

具体调用关系和行范围见 [phase_dependencies.json](phase_dependencies.json)、[code_sources.json](code_sources.json)：

- compile_task.py:91–98读approval_instructions并调用ApprovalStore.apply，发生在PRE/POST分支之前；本批实际输入该数组严格为空，没有执行审批。
- approval_store.py:44–54、147–159可分派product_field_approvals；product_field_approval.py:126–159通过原路由original_common调用Reader；:164要求module_id=M09，:168按prd_field决定是否读取PRD。**这是共享入口中的技术分派路径及M09专用范围，不是M02 PRD正式授权。** 本批只读这些位置，没有执行或修改M09审批。
- m02_m04_prepare.py:699–744的PRE路径读取当前TaskData/TextMapping/模板及原生前置/请求检查；:458–535、:744–794的POST还消费用途、图片、执行回执和质量审核。

因此，原PRD字段链在合法实际消费时需要Common/Reader/匹配母模板；是否对限定M02 TEST_ONLY链正式“不适用”，仍须冻结其完整条件和依据。当前不能给所有M02阶段统一贴必需/不适用标签。PR02的条件原则已经接受，本批缺的是其具体权威范围附件，不能自行将原则转为生产链豁免。

## 4. 完整原生Task/Binding/Manifest合同

已有权威实现和执行流程入口是原compile_task.py及m02_m04_prepare.py。已有R03编制工作流说明指向这些原生入口，但同时明确：任意新商品/职责/摄影回执的通用权威审核归档未完成，普通binding或PASS文件不能替代。B01.4保存的TaskPlan接口说明明确自身是局部适配合同，不是完整V1 Schema；负责人历史批准记录要求未验证项保持BLOCKED。

本批定向复核这些已知来源及当前原代码，**没有取得涵盖完整三图位PRE/POST、必填/可选/null、未知字段与全部摄影审核范围的正式原生任务合同及独立验证入口**。没有拿Asset Registry Validator替代Task Validator，也没有拿B01.5单图位候选Schema冒充通用生产合同。

原生局部检查实际执行结果：

| 图位 | task_context | check_task_prerequisites | check_request | 请求已发送 |
|---|---|---|---|---|
| scene-photo-1 | RETURNED | RETURNED | RETURNED | false |
| scene-photo-2 | RETURNED | RETURNED | RETURNED | false |
| scene-photo-3 | RETURNED | RETURNED | RETURNED | false |

三项均读取原模板SHA `e52ee186…`，精确几何、Projection、Semantic Review、冻结八槽/请求与scene快照关系由原check_request实际核验，12份独立证据又由R01 scene回执执行器调用原B02 revalidate重验。原Registry Validator由R01固定执行器实际调用，未重跑独立探针套件。

但这组局部函数检查没有执行prepare的完整PRE/POST，也未解决正式字段合同缺口。三个图位POST_photo_scope_count均为0。原check_commercial_photos:458–535所需的图片用途/source_task/execution_records/request_ref/质量审核关系尚无本批有效输入，不能根据当前空photos宣称POST合同通过。

## 5. 回执接入和门禁

未改动B02.1 receipt_integration_r01.py。沿用其已测试的路径overlay构建器复制B02原数据，仅重绑定隔离路径和级联SHA，不改任务语义，不重新制作Fixtures。原B02全部输入和依赖前后字节不变。

旧回执只有短期live有效性，不能导入历史审计JSON，本批因此实际重新签发五份回执；这不是重复运行B02.1的27项负向套件或历史独立探针。

回执绑定本次Profile/Plan/config、三个Task、Binding、Manifest、模板版本/SHA、全部输入/依赖及执行器源码；新增核验的配置、版本登记及母模板材料也已加入本批隔离Profile的core pins。脱敏母模板以SANITIZED_REVIEW_ONLY命名，不作为原件或可执行PRD输入。原始文件和审阅件分别保存，见 [receipts目录](receipts)。审阅件不可导入；canonical_raw_document_sha256与raw_file_sha256分别记录。最终运行/配置路径见 [execution_log.json](execution_log.json)。

| 回执 | 本批原生/依据结果 | Profile接收 | 执行条件 |
|---|---|---|---|
| scene / Registry / 隔离输出写读 | 实际PASS | 接收并逐项认定证据满足 | 仍缺两项合同 |
| prdprefill | BLOCKED：身份与阶段观察不足以认定完整M02适用性 | 接收阻断记录 | 未满足 |
| task_contract | BLOCKED：完整权威合同未取得 | 接收阻断记录 | 未满足 |

R01两个固定处理分支本来就不接受手工合同PASS；必须取得依据后以有版本的固定验证器实现真实验证，不能改JSON或Issue字符串。三个原生局部检查RETURNED没有被强行写入task_contract的PASS。

实际新Plan：三个步骤，status=BLOCKED，execution_ready=false，NOT_AUTHORIZED，production_authorized=false；require_m02_test_execution实际拒绝。原历史Issue仍完整保留。PRE/POST调用均为0，SVG/PNG文件及SHA均为null，模型调用0。

## 6. 需要负责人批准/补齐的具体事项

详见 [负责人待批准事项_B02.2_R01.md](负责人待批准事项_B02.2_R01.md)：

1. E01：指定36542952…母模板精确原件来源/受控路径或正式新版本组合；不能用脱敏件抵旧SHA。
2. D01：冻结“仅M02 TEST_ONLY、无PRD来源、无审批指令、无M09、PRE/POST均受封闭合同约束”的具体适用范围，明确是否正式有依据地不适用PrdPrefill。不是重新询问既定PR02原则。
3. D02：指定完整权威合同/验证入口；如历史无独立Schema，明确批准建立并审核冻结新的三图位TEST_ONLY完整执行合同及其原生来源SHA，保留通用生产边界。
4. D03：明确POST合成测试图/图片回执/两项摄影质量审核的合法用途与验收附件。S02四项语义证据不能替代这些输出回执。

不重新要求确认已定的P02严格几何和S02四项独立证据；不重复要求提供历史七项Fixtures；不再扩大搜索范围。

## 7. 测试、保护及Git交付

本批实际检查：4份定向包成员SHA、Common/Reader原始SHA、三图位原生上下文/前置/请求关系、12项原审核证据重验、R01新回执消费及门禁拒绝、原B02文件字节保护。当前母模板原件未验证成功、完整任务合同未通过，应如实记录为未满足而非测试PASS。具体见 [tests.json](tests.json)、[history_protection.json](history_protection.json)。B02.1的27项测试仅作为历史接口证据复用，没有计为本批新执行结果。

仅新增本批核验编排、报告/清单/回执和local排除规则；没有修改历史SHA、M09、旧Schema、原生算法、Profile/Plan或R01接口。自审核与敏感信息检查见 [review.json](review.json)，文件SHA见 [file_sha256.json](file_sha256.json)。本地原件/隔离运行数据不上传；独立分支推送后以实际远端SHA核对为准，不改main、不强推。

**B02.2完成的是剩余阻断的精确取证与执行准备复核，解除目标未达成。下一步先落实E01/D01—D03的具体依据，再实现固定合同验证器的有版本接入；在新Plan真正满足全部条件前，不进入B02.3。**
