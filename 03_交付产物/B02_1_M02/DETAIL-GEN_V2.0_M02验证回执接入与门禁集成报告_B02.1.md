# DETAIL-GEN V2.0 M02 验证回执接入与门禁集成报告 B02.1

日期：2026-12-11（Asia/Shanghai）。基线：B02 `67324e531b7840e209a8e9d3d1220c38d059a253`。分支：`codex/b02-1-m02-receipt-integration`。

## 1. 结果

**已建立并实际运行独立R01回执接入候选接口：三类实际通过的验证结果可被识别、验证和消费，另外两类缺合同的项目仍BLOCKED。27项测试符合预期。新的回执感知TaskPlan仍BLOCKED，execution_ready=false、NOT_AUTHORIZED、production_authorized=false。未执行PRE/POST、未输出SVG/PNG、未调用真实模型。**

本批解决的是“外部验证结果无法被Profile/Plan读取”的受限技术问题，不宣称补齐缺失的权威合同，也不宣称达到原生PRE/POST或真实生产验收。R01是候选接口，尚未冻结或发布为生产架构版本。

实际证据：[integration.json](integration.json)、[tests.json](tests.json)。设计先行记录：[接入方案_R01.md](接入方案_R01.md)。

## 2. 实际代码变更及兼容性

- 新增 [receipt_integration_r01.py](../../02_代码骨架/src/ecommerce_visual/production/detail/receipt_integration_r01.py)：固定验证器白名单、live receipt登记、上下文/源码/时效复核、只读ReceiptProfileR01/ReceiptTaskPlanR01及执行前重验门禁。
- 新增 [b021_receipt_trial.py](../../02_代码骨架/tools/b021_receipt_trial.py)：复用B02数据、隔离路径映射、实际验证和27项测试；不重新生成业务/摄影数据。
- `.gitignore`仅增加本批local排除；`.gitattributes`给新增接口/工具及原B02审核器固定LF。B02审核器当前字节与原SHA一致，此规则防止跨设备换行漂移，不改历史源码或锁定值。
- 原 `runtime_profile.py`、TaskPlan类、NativeReadBridge、DetailAdapter、原生编译/摄影/准备逻辑、V1 Validator、scene_gate、M09及B01—B02成果均未修改。新接口须显式调用，旧调用行为保持原样。

源码SHA、函数/类行范围见 [code_trace.json](code_trace.json)。保护记录见 [history_protection.json](history_protection.json)。本批在用户授权范围内实现候选接口；生产冻结发布仍须按工程规则另行审核。

## 3. 回执合同与来源信任

每份回执固定版本`M02_RECEIPT_R01_CANDIDATE`和模块`M02_T01`，包括：

| 内容 | 实际字段/处理 |
|---|---|
| 验证器身份、版本、源码SHA | verifier.identity/version/path/sha256；原生文件无独立语义版本时使用SOURCE_SHA256作为精确源码版本，另记录adapter_sha256 |
| Profile身份与SHA | config路径身份、config/profile/plan SHA、运行根、routing和fixture evidence SHA |
| 三图位Task/Binding/Manifest | 每项完整商品/SKU/group/task/run/module/photo身份；输入及Task引用SHA、Binding引用SHA、Manifest路径和SHA。没有原生独立ID的文档以路径+SHA作为资源身份，不编造历史ID |
| 模板和全部依赖 | 每步template_version/template_sha256；Profile全部pin集合；消费前重新逐字节核验 |
| 范围和实际结果 | TEST_ONLY三图位范围、kind/issue_code、native_result、原生结果/失败原因；不允许调用方传入PASS |
| 时间和环境 | UTC开始/完成时间、TTL、Python/exe SHA、Pillow、平台、PowerShell路径与SHA；Registry原生返回含PowerShell7.7.0及严格校验标志 |
| 阻断和权限 | 记录原base_blockers；test_only=true、production_authorized=false；缺合同的回执给出BLOCKED和原因 |

默认有效期300秒是本批候选策略，不是历史正式合同。测试可缩短，不可延长。单调时钟校验时效，UTC用于审计，避免时钟回拨延长可信窗口。源码、模板、输入或上下文变化都必须重新签发实际执行回执。

**JSON不是许可。** 持久化文件仅供审计，不提供“读取JSON后信任PASS”的入口；即使人工重算SHA，也不能取得当前会话登记的live receipt。重新启动须重新运行验证器。会话登记、对象身份、不可变内容摘要、当前输入与验证器SHA均通过后才接收。

该来源控制针对可信应用进程，不承诺隔离能任意修改Python进程内存的恶意代码；没有新增RSA、密钥、账号或生产审批体系。此边界避免把普通SHA包装成数字签名。

## 4. 实际接入与五种状态分离

调用顺序为`ReceiptSession.issue(kind)` → `accept` → `integrate_m02_receipts`。接口返回新的只读Profile/Plan包装快照，包含observations、original_issues、unresolved；旧对象及其五条Issue完整保留。

`require_m02_test_execution`是使用时门禁，会重新调用接入与时效/输入检查。历史快照、旧审计文件或曾经的execution_ready值不是执行许可。当前该门禁实际拒绝执行，原因是仍有合同阻断。

| 项目 | 原生/实际验证结果 | 回执有效 | 新Profile接收 | 新Plan全部执行条件 | 生产授权 |
|---|---|---|---|---|---|
| scene_gate | 三输入原verify通过，12份原B02机器证据重新核验 | 是（测试当时） | 是 | 未全部满足 | 否 |
| V1 Registry | 原Validator通过，format/calendar严格标志均true | 是（测试当时） | 是 | 未全部满足 | 否 |
| 隔离输出写读 | 新目录测试标记写读及SHA通过 | 是（测试当时） | 是 | 未全部满足 | 否 |
| PrdPrefill | 仅精确身份核验；完整M02适用合同未验证，BLOCKED | 是，记录有效不等于合同通过 | 是，作为阻断记录 | 未满足 | 否 |
| 完整原生Task合同 | 权威完整验证入口未取得，未执行正式合同Validator，BLOCKED | 是，记录有效不等于合同通过 | 是，作为阻断记录 | 未满足 | 否 |

每种记录见 [receipts目录](receipts)。这些公开审计件用`<WORKSPACE>`路径别名，标记audit_only/not_importable；不能用作live receipt。原始未脱敏回执保存在`local/trial_R04/local/*.raw.json`。`raw_document_sha256`表示规范JSON内容摘要，不是文件原始字节SHA；两种SHA均分别记录在 [execution_log.json](execution_log.json)。

## 5. 五类阻断的独立处理

| 原Issue | 本批消费结果 | 仍需处理 |
|---|---|---|
| SCENE_GATE_UNVERIFIED | 新Profile判为证据已满足；原Issue保留在original_issues | 不扩大到真实场景/生产授权 |
| V1_REGISTRY_CONTRACT_UNVERIFIED | 新Profile判为证据已满足；原Issue保留 | 本次仅B02空资产集合；不代表真实素材用途批准 |
| OUTPUT_WRITABILITY_UNVERIFIED | 新Profile判为隔离目录证据已满足；原Issue保留 | 未验证生产目录权限或PNG渲染 |
| PRDPREFILL_UNVERIFIED | 留在unresolved | 原始Common SHA已确认，但完整M02适用合同没有依据；不能把“不消费PRD的结构路径”直接升级为M02生产链不适用 |
| TASKPLAN_NATIVE_CONTRACT_UNVERIFIED | 留在unresolved | 完整权威三图位Task/Binding/Manifest合同及原生验证入口仍缺；结构检查及B01.5候选Schema不能替代 |

新Plan实际包含三个步骤，status=BLOCKED、execution_ready=false、approval_status=NOT_AUTHORIZED，剩余正好两条上述Issue。不是批量删除五类阻断，也没有改变旧Plan的BLOCKED。

## 6. 数据复用和实际验证

使用B02原始三图位数据及其12份独立审核证据；B01.5 R02和外部依赖保留。为测试实际输入篡改且不触碰历史原件，建立隔离路径overlay：仅映射本机路径并级联更新引用SHA，保留原数据语义、任务身份和审核算法，不重新制作Fixtures。源副本所有原始文件在测试前后SHA一致，见 [protection.json](protection.json)。

NativeReadBridge实际委托原生read；DetailAdapter读取三个任务；原RuntimeProfile/TaskPlan实际构建；scene验证调用原scene_gate.verify，B02证据重新调用原review/revalidate；Registry调用原`registry_schema_check.ps1`及原V1 Schema，非Mock。只允许新输出标记在隔离work目录创建，保留标记作为证据。

## 7. 测试与异常记录

最终`local/trial_R04`：**27/27项符合预期**，原生结果未Mock。包括五类live回执可接收（两类内容仍BLOCKED），原生结果与缺合同状态不混淆；手写JSON PASS、修改源码SHA后重算摘要、错误摘要、跨任务/模块/模板版本/Profile、Binding SHA上下文、删除原blockers、重复回执、跨会话、真实输入字节变化、真实验证器文件变化、过期、输出标记篡改均拒绝；缺合同/缺回执不能就绪，生产标记不可设置，执行门禁会重验过期状态。

测试逐项观测和拒绝原因见 [tests.json](tests.json)。真实源码/输入篡改仅发生在独立负向副本，不执行被篡改代码，不污染B02原件或正向副本。过期测试用0.01秒TTL和0.03秒等待，没有伪造原生验证结果。

早期trial_R01将生产标记修改的预期TypeError误判为测试失败；trial_R02的测试脚手架无法深拷贝MappingProxy。两者已修正，原记录保留；trial_R03为25项通过，新增源码稳定性及执行时重验后，trial_R04为最终27项通过。过程见execution_log，不删除失败材料，不将早期失败写成通过。

## 8. Git交付与后续顺序

独立分支从B02已上传SHA创建，未合并历史分支、未改main、未强推。仅本批新接口/工具、设计与报告、审计记录和本批排除/LF规则进入提交；其他任务的test_path_resolver.py及无关目录不提交。范围与敏感信息自审核见 [review.json](review.json)，文件SHA见 [file_sha256.json](file_sha256.json)。远端实际SHA以最终Git核对记录为准。

下一步先取得完整原生任务合同及明确M02 PrdPrefill适用合同，再为相应白名单验证器建立真实执行依据；不能让调用方补写PASS或绕过本接口。两个项目没有充分依据时继续BLOCKED，无需重复历史全盘搜索或重做R02。

**本批回执接入与失效门禁的受限实现已通过对应测试；原生PRE/POST条件仍未全部满足，故调用次数均为0，SVG/PNG均为null。未达到完整TEST_ONLY链路验收，更未达到真实生产验收。**
