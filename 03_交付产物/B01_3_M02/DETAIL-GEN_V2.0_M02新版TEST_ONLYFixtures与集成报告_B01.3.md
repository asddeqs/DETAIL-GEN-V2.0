# DETAIL-GEN V2.0 M02 新版 TEST_ONLY Fixtures 与集成报告 B01.3

日期：2026-12-10。分支：`codex/b01-3-m02-test-fixtures`。

**本批已建立独立 R01 的 GENERATED_TEST_ONLY 依赖测试数据，并实际通过 V1 Registry 原生 Validator 和原生 scene_gate 的独立正反测试。七项完整原生 Fixtures 的合法结构仍缺权威 Task/Binding/Manifest 完整合同，按本次任务要求保持 BLOCKED，没有编造或生成可执行的七文件套件，没有进入 TaskPlan、PRE/POST 或 SVG/PNG 验收。**

## 1. 五类成果分别记录

| 类别 | 本批实际状态 |
|---|---|
| 历史七项原件恢复 | 未进行，已停止历史目录搜索；原账本和七项 SHA 保留 |
| 新版测试数据创建 | 已创建独立 `generated_test_only/R01/`，仅供依赖探针；不是历史原件 |
| 七项原生 Fixtures 创建 | **0/7**；已形成七项字段消费证据和缺口方案，不是合法 Schema |
| 合同验证 | Registry 原生 Schema、scene 独立检查通过；PrdPrefill 与完整原生 Task 合同仍阻断 |
| TaskPlan / 原生 PRE/POST / 成品验收 | 未执行，不能以依赖探针通过替代 |

本批从 B01.2 Commit `bec8634e179864cb09b2ce0c6ec3a7ebacd0cee7` 建立独立分支，没有修改 main、合并历史分支、修改 M09 或现有生产逻辑。

## 2. 七项文件的最小合法结构研究

结果详见 [fixture_design.R01.json](fixture_design.R01.json)。该文件记录每项观察到的字段、实际消费函数、源文件 SHA 和代码行号；字段名已与对应函数 AST 中的字符串常量逐项核对。

**这是代码消费清单，不是完整、最小合法合同。** 没有把代码未检查的字段视作可随意填写，也没有自行决定 unknown-field、可选字段和跨文件语义规则。

| 目标文件 | 已有代码消费证据 | 当前缺口/状态 |
|---|---|---|
| binding.json | `task_context`、`check_request`、`build_task_plan`；商品/Task/request/资源引用、MOCK_TEST、test_only 等 | 完整原生 Binding 合同缺失，BLOCKED |
| input.json | `compile_task`、`build_task_plan`；task、manifest_path、request、photos、approval_instructions | 完整嵌套 Task 合同缺失，BLOCKED |
| manifest.json | `task_context`、`prepare`、`build_task_plan`；binding_ref、templates、task_data、text_mapping | 完整 Manifest 和跨文件引用合同缺失，BLOCKED |
| requests/projection.json | `check_request`；摄影槽、完整槽引用、内容/映射引用、商品/图片对象、geometry、角色 | 消费约束可列出，但与完整 Task 合法性的绑定未定义，BLOCKED |
| reviews/semantic_review.json | `check_request`；事实/selector 来源、reviewer、evidence、projection_ref、四项 checks | 不能凭空填四项 PASS；审核者/证据权限及完整 Task 适用范围未确认，BLOCKED |
| task_data.json | `prepare`、`build_task_plan`；photo_tasks 及其模板/身份绑定 | 内容字段和引用图不能由 JSON pointer 的可读取性推定完整合法，BLOCKED |
| text_mapping.json | `prepare`；business_objects、template_ref、source、target_node_id、value、content_required | 未形成完整合同，不猜内容或来源字段，BLOCKED |

### 关键合同证据

完整迁移包中已有文档：

`assets/V2/03_交付产物/20261209_DETAIL原生Reader上层接入_R01/02D-3B/IMPLEMENT_R01/02_TaskPlan接口合同.md`

该文档明确说明：这是局部接口实现，不是新增权威 V1 Schema；完整 Task/Binding/Manifest 合同及验证入口未交付/执行；局部一致性不能替代原生合同。

同目录《负责人正式批准记录_R01.md》（SHA `0c396120f4ef8347346ccc2025dbb20ecdd441f0fdf7e98b9d7f9a353e73338b`）批准的是 RuntimeProfile/TaskPlan 开发，并要求对 Registry 原生合同、PrdPrefill、scene_gate 等未验证项明确记录 BLOCKED，未提供完整原生 Task Schema。

当前代码也一致：`02_代码骨架/src/ecommerce_visual/production/detail/runtime_profile.py:360` 的 TaskPlan 保持 BLOCKED/NOT_AUTHORIZED，`build_task_plan` 末尾明确加入 TASKPLAN_NATIVE_CONTRACT_UNVERIFIED。本批没有删掉或改写这些状态。历史文档用于核查合同证据；本批执行范围以本次用户任务为准。

## 3. 新版数据目录、版本及来源

可移植输入：[generated_test_only/R01/dataset_manifest.json](generated_test_only/R01/dataset_manifest.json)。

- `data_origin=GENERATED_TEST_ONLY`，`dataset_version=B01.3_R01`。
- 10 个输入文件：4 个 Registry 正反例、5 个 scene 正反例/快照、1 个复用的合成输入 PNG；另有独立清单。
- Registry 和 scene 输入均用新的 GENERATED_TEST_ONLY 身份，不使用真实 TMT 商品事实或历史 Task ID。
- Registry 正例 asset 为 CANDIDATE / UNVERIFIED / DENY，usage_scope 为空，没有继承历史批准。
- 原生 Registry Schema 不允许未登记顶层字段，因此 origin/version 的额外记录放在独立清单；原生输入内使用合法的测试 ID、source、provenance 等字段标识来源，不扩展 Schema。
- 输入 PNG 是已知 TEST_ONLY 合成图的逐字节复用，保留来源 SHA；它不是本批生图结果或新的商品事实。
- 每个新 JSON 有自己的 SHA；与七项历史锁定 SHA 没有重合。没有将原 pin 改成新数据 pin。
- `.gitattributes` 仅为本批生成 JSON 固定 LF、输入 PNG 固定二进制处理，避免 Windows 检出改变新版数据 SHA。
- 原生依赖和原始运行日志位于 `local/`，可移植数据不含设备绝对路径。公开清单与私有原始探针结果的 SHA 对应关系已记录。

SHA 和路径完整性在**此依赖测试集**内通过，不代表完整七项 Task 引用图通过。

## 4. V1 Registry 原生 Validator

**实际结果：4/4 独立原生 Schema 探针达到预期。**

| 输入 | 实际 valid | 预期 |
|---|---|---|
| 新版 DENY Registry，1 条 GENERATED_IMAGE 合成素材记录 | true，单条 record 也为 true | 接受 |
| 非法 usage_permission 枚举 | false | 拒绝 |
| 非法真实日历日期 2026-02-30 | false | 拒绝 |
| Schema 未登记顶层字段 | false | 拒绝 |

复用原件：

- V1 Schema SHA：`07c9bbe55f97f9a47e3ba518c49025736f3c452609af8c554be019bca3fe9d25`。
- `registry_schema_check.ps1` SHA：`9394bd9b0c67259e782ea8ff71fa4f831517fd63dc81d181ef79e7ef4026cc61`。
- 实测 PowerShell 7.7.0，原脚本报告使用 JsonSchema.Net 7.0；格式断言及真实日历检查标志均为 true。

直接调用未修改的原生 Validator，没有把 V2 Schema 替代成 V1 Schema，也没有重写校验算法。原始 JSON stdout/stderr 在 `local/probe_R01/results/`；公开结果见 [dependency_probe_results.json](dependency_probe_results.json)。

**边界：此处通过的是独立新 Registry 的原生 Schema/日历校验，不是完整当前 M02 Task 下 validate_registry_contract 包装链的验收，也不是使用授权。** 非法权限枚举被拒绝不能代替真实审批/越权语义验证。

## 5. PrdPrefill 权威依赖

**BLOCKED_AUTHORITY_UNVERIFIED。** 本批没有新的正式 M02 PrdPrefill 合同证据，未把 B01.1 已识别的阶段 A 候选/历史兼容脚本升级为正式依赖。

来源记录见 `03_交付产物/B01_1_M02/authority_sources.json`：`阶段A候选/scripts/PrdPrefill.Common.ps1` SHA 为 `e2d9c30c6538bb4f09a58347a9242537d5a90ab5b2029fefbc7b69b613d2ef06`，清单标记为 `NO_HISTORICAL_OR_CANDIDATE`，不是当前 M02 正式依赖合同。

没有为使 RuntimeProfile 放行而移除该依赖或设置假 PASS。

## 6. scene_gate 当前任务适配

**独立新版合成场景的 Schema 与原生 gate 测试通过；完整 M02 Task/Binding 适配仍 BLOCKED。**

复用源文件 SHA：

- gate：`d32361051731e052dd29afdd173dfb644c8a655abb3abe726e879415b04842e4`。
- 场景绑定 Schema：`f1b161ae4dc3d0f0c66d4aac44a6e2261c0fef8035c7236eded0ccc025810f6b`。
- 场景规则：`41785ce5e021bbcdff3ae9be18984c22a8bf250ccd95963b3038d0e33161683a`。
- 模块索引：`402b2342f5633274d890001623fe399dd5ea86004d52f97ec3c051fbaf707f6f`。

新版 scene_binding 的字段和枚举来自原 Schema；场景是明确标识的虚构单椅测试，不是商业策划批准或真实商品事实。规则正文由原生 gate 展开，未人工重复编写完整生产 Prompt。

实际执行：

1. PowerShell Test-Json 对新版 scene_binding 的 Schema 检查通过。
2. 原生 `expand` 后 `verify` 通过，generation_authorized=false。
3. 错误 policy SHA、超量物品、清单外 marker 均被原生 gate 拒绝。
4. 改动快照 prompt 后，原生 verify 拒绝。

使用既有全局规则作为验证依据，不继承历史 Task、照片或生产批准。由于完整原生 Task/Binding 合同仍未确认，不将这些结果标记为“当前完整 M02 引用适配通过”。

## 7. M02 Task/Binding/Manifest 引用合同

**BLOCKED_FULL_NATIVE_CONTRACT_UNAVAILABLE。** 七项消费清单有代码位置和 SHA，但没有被包装成新 Schema、TaskEnvelope 或正式合同。

尤其没有创建一个自动填 PASS 的 semantic_review.json，也没有以已知 API 参数检查、JSON 能解析或 SHA 一致作为完整原生合同成立的证明。

## 8. 新版路径和 SHA 完整性

**PASS_GENERATED_PROBE_FILES_ONLY。** 新版可移植依赖输入全部用相对路径登记并逐文件核对 SHA。6 项权威输入源码在探针运行前后 SHA 一致。

历史保护：[history_protection.json](history_protection.json) 记录前三批账本的当前 SHA、保护范围 Git diff 为空、七项原 SHA 保留以及新旧 JSON 身份无重合。

**完整七文件路径 overlay 和引用闭环：未创建/未通过。**

## 9. 集成条件与 TaskPlan

[contract_verification.json](contract_verification.json) 分开记录五项依赖状态；[integration_gate.json](integration_gate.json) 记录本批实际运行的条件检查拒绝：B013_ALL_NECESSARY_CONTRACTS_REQUIRED。

该检查器只是本批诊断清单，不是新的正式生产入口；即便传入声称全 PASS 的字典，它也只返回“需要证据审阅”，不会授权或调用原生执行。现有 V2 gate 完全未修改。

按本次用户设定的顺序，必要合同未全部满足，因此：

- 完整 TEST_ONLY overlay：NOT_CREATED。
- TaskPlan 实际构建：NOT_EXECUTED。
- 完整 Task/Binding/Manifest/Projection 引用验证：BLOCKED。
- 原生 PRE/POST：NOT_EXECUTED。
- SVG/PNG 成品输出：未生成；输入合成 PNG 不计成品。
- 集成级错模板/越权请求验证：NOT_EXECUTED，不以独立 Schema 或诊断器测试替代。

## 10. 测试、代码及 Git 交付

本批执行 11 项真实依赖探针（Registry 4 项、scene 6 项、源码保护 1 项），全部达到预期；负例“通过”表示原生实现确实拒绝输入，不表示该负例数据合法。

新增 9 项工具单元测试在 Python 3.14.7 普通 `-B` 与优化 `-B -O` 两模式均通过，0 FAIL/ERROR/SKIP。覆盖生成数据来源/权限、缺失/阻断/未知合同、假 PASS 不能授予执行、权威 SHA 改动拒绝、不覆盖已有数据及文件。

证据：[unit.normal.json](unit.normal.json)、[unit.optimized.json](unit.optimized.json)、[environment.json](environment.json)；完整原始依赖日志在 local，未上传设备路径。

新增代码：

- `02_代码骨架/tools/b013_m02_contract_probe.py`：独立新版依赖探针和诊断条件检查，不是完整七文件生成器。
- `02_代码骨架/tools/b013_scene_schema_probe.ps1`：只委托现有 Test-Json，不定义替代规则。
- `02_代码骨架/tests/service/test_b013_m02_contract_probe.py`：9 项工具边界测试。
- `.gitignore`：排除本批本地源副本和原始日志。
- `.gitattributes`：保持本批生成输入的跨设备字节身份，不修改历史 pin。

本批没有重复运行历史目录搜索，没有改动历史账本、原生逻辑或既有 RuntimeProfile/TaskPlan 的 BLOCKED 状态。B01.1/B01.2 的测试不会计入本批新通过数量。

## 11. 下一阶段最合理的任务

阻断已从“必须恢复七个历史文件”转为“必须具备可审阅、完整的原生任务合同”。下一阶段应以本批七项消费证据为基础，补齐并确认 Task/Binding/Manifest 的完整字段及可选/未知字段规则、引用/模板/摄影对象关系，以及 semantic_review 的审核者和证据权限定义，明确实际权威验证入口。

同时解决 PrdPrefill 的正式依赖身份及适用范围。之后才能按独立 R02 版本创建完整七项 GENERATED_TEST_ONLY Fixtures、overlay，实际构建 TaskPlan，再安排原生 PRE/POST 和输出正反验收。

本批是有实际独立依赖验证的研究和测试成果，**不是完整 M02 TEST_ONLY 集成通过，更不是生产批准**。Git 提交仅用于保存该范围的代码、独立新数据及报告；实际 Commit 和远端核对在交付回复记录。
