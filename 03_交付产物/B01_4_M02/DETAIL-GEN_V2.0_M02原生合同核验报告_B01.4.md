# DETAIL-GEN V2.0 M02 原生合同核验报告 B01.4

日期：2026-12-10（Asia/Shanghai）
范围：M02，零生图、非生产；基线 `eea2b5bcbb019f45d089ae96464ff5f80d9d78c2`（B01.3），分支 `codex/b01-4-m02-contracts`。

## 结论

**本批完成定向合同核验和 PrdPrefill 独立函数验证，尚未达到构建完整 TEST_ONLY TaskPlan 的条件。** 在已检查的原始交付文件、批准记录和实现中，找到了五类任务合同的部分约束，未建立覆盖完整类型、必填/可选/未知字段及审核权限的权威合同。不能把函数消费字段表提升为正式 Schema，也不能把 Registry Schema 当作 Task Schema。

新确认的事实是：**PrdPrefill 有精确原件、原生路由 SHA 引用和实际 reader/caller 链。** 它并非仅因存放在“阶段A候选”目录就没有实际用途。但当前 M02 的适用范围、母模板版本组合和运行依赖处置仍待确认；已发现的字段审批入口有明确的 M09 专用限制，不能移植为 M02 通用审批。

因此没有创建 R02 七文件、完整 overlay，没有构建 TaskPlan，没有执行原生 PRE/POST，没有 SVG/PNG 输出，也没有真实生图或正式生产。`BLOCKED_UNVERIFIED`、`NOT_AUTHORIZED` 保持原状。未恢复历史七原件，未覆盖 B01—B01.3，未修改 M09。

## 1. 证据范围与来源可靠性

本批复用 B01.3 的七项字段消费证据、R01 隔离探针、Registry Validator 和 scene_gate 结果；只补查对应合同和 PrdPrefill 调用链。检查对象包括迁移包 `08_迁移包_R01.zip` 中 12 个定向成员、当前原生代码和一份已知历史 R09 原生路由。没有重复全盘或历史 Fixtures 搜索。

- [source_evidence.json](source_evidence.json)：S01—S12 的包内路径、文件大小、原始 SHA、实际包成员 SHA、复制类型及本批本地副本路径。
- [scope_and_sources.json](scope_and_sources.json)：归档位置、清单位置、12 个实际字节核验及有限索引查找范围。没有宣称其他未检查位置不存在合同。
- [traceability.json](traceability.json)：本次读取的实现路径、实际 SHA 和行范围。
- 原始副本仅存本批 `local/sources_R01/`，已被 `.gitignore` 排除。公开提交保留来源索引，不上传原始业务资料或审批原件。

S01—S07、S11—S12 为 `EXACT_COPY`，实际字节 SHA 与迁移清单一致。S08（M01 合同）、S09（README）、S10（最新迁移路由）是 **SANITIZED_DERIVATIVE**：仅作为标明限制的辅助证据，绝不视为历史原件。S10 的原始 SHA 为 `4c64633d56ce337cb635e815e0d459778adbdaf8818cc45d0b95683608aa72fc`，本批读到的脱敏件 SHA 为 `00096e7c6dba3ac74801052abdebe138e8a74956c2971f47cca5b34acadaac6f`，两者明确区分。

S11《TaskPlan接口说明》开头与“尚未验证的合同”明确：这是局部适配接口，完整原生合同未交付/执行，不能替代原生验证。S12 的负责人批准记录是**会话摘录**，授权 Profile/Plan 开发并要求保留依赖 BLOCKED，没有批准新的完整 M02 Schema。

## 2. 完整 Task 合同

**结果：部分约束有原生实现；完整合同未在本次定向材料中确立，BLOCKED。**

原生 `compile_task.py:91–192` 已有编译、引用检查和登记能力，应继续复用。`m02_m04_prepare.py:699–726` 检查显式 task、商品/SKU、module、technical/mock 边界、授权 task 引用、任务内容全等、模板身份和摄影对象。`runtime_profile.py:378–510` 是局部一致性构建器，保留嵌套结构、引用和阻断，不是正式原生 Task Validator。

`m01_data_R02.py:13–28` 中，`fields` 校验被要求的键/类型；`read` 拒绝重复键和非有限常量，但保留其他键。这只能证明相应函数行为，不能据此宣布整个 Task 的未知字段策略为允许或拒绝。S08 的 M01 数据合同明确限于 M01-A 运行及 M01-B 只读回归，不能跨模块沿用。

缺口：完整对象定义、递归类型、必填/可选、缺失与 null、未知字段、group/task/run/module/photo/SKU 身份及依赖索引；应由哪个原合同/验证入口与版本负责。负责人确认项 **T01、T02**。

## 3. Binding 合同

**结果：来源与冻结引用规则有原生实现；完整 Binding 定义和纯合成任务权限合同仍 BLOCKED。**

`m02_m04_prepare.py:147–193` 的 `task_context` 要求 `binding_ref`，核验引用 SHA，限制 mode 为 `REAL_TASK` 或 `MOCK_TEST`；MOCK 必须 technical。商品主档、selector、SKU、来源引用、Registry 等有对应检查。`check_request:205–228` 使用 `request_refs[module][photo_object_id]` 并逐项复核引用；`prepare:717–719` 使用 `task_refs` 并要求实际 Task 等于被引用文件。

S01《新商品任务编制与审核登记工作流 R03》:5–13 明确，普通 binding 或任意 PASS 文件不能代替权威审核；任意新商品/职责的通用权威登记尚未完成。由此不能将 TEST_ONLY 标签、路径存在或 SHA 自洽等同于审核权限。

缺口：Task/request_refs 的全部允许键、对象数量、asset_records/asset_uses/photo_uses/source_refs 的最小合法结构及适用权限；本机路径 overlay 与引用元数据的正式边界。负责人确认项 **B01、B02**。未生成能绕过这些限制的空数组或假批准。

## 4. Manifest 合同

**结果：已存在模板与文件绑定检查；完整 Manifest 合同仍 BLOCKED。**

`m02_m04_prepare.py:699–726` 原生核验 `binding_ref`、`task_data`、`text_mapping`、`templates[module]`，要求模板版本出现在 metadata 中，任务模板版本/SHA/path 一致，摄影对象存在且是 SVG image。投影还必须引用该 Manifest 的 task_data/text_mapping（:215）。

B01.3 已保留 M02 R04 模板及 `scene-photo-1/2/3` 的证据，本批不变更模板或重新制作。原生代码的逐对象检查不能自动确定 R02 最小测试任务是否必须覆盖三个图位，或是否允许单图位试验。

缺口：上述字段完整类型、可选扩展/未知字段政策、对象覆盖与唯一性、task_data/text_mapping 的完整上游合同。负责人确认项 **M01、M02**（这里是决策编号，不是模块名）。不引入 M04 直接复用或 M09 专用机制。

## 5. Projection 合同

**结果：引用、角色、顺序和几何精确一致性有实现；完整 Projection 对象合同仍 BLOCKED。**

`m02_m04_prepare.py:209–221` 要求完整八槽非空字符串；摄影槽与 scene_input 一致；full_slots_ref/task_data_ref/text_mapping_ref 与绑定一致；商品和 task 身份一致；photo_object_id/image_box 与 SVG 对象精确对应；reference_roles 和真实参考图路径保持原顺序。:225–227 再调用原生 scene_gate.verify，实际请求等于冻结请求和快照 prompt。

缺口：完整 Projection 的必填/可选/未知字段、嵌套槽值类型、COPY/TEXT/FINAL 投影边界与全链版本合同。原生 geometry 检查没有授权本批另设容差。负责人确认项 **P01、P02**。

scene_gate 的 B01.3 独立探针结果继续有效于其原范围；它没有替代当前七文件和 M02 Task 的完整验证。本批没有重复运行其测试，也没有把历史结果计为本批新增 PASS。

## 6. Semantic Review 合同

**结果：原生要求已定位；合法审核主体、证据完整合同和当前权限仍 BLOCKED。**

`m02_m04_prepare.py:208,222–224` 已校验审核文件引用 SHA，要求 product_source/selector_source 等于当前来源，reviewer/evidence 非空，projection_ref 等于当前投影，四项检查键精确为 `facts/reference_roles/copy_separation/image_geometry`，且值全为 `PASS`。

这些条件不能证明 reviewer/evidence 的完整类型、谁有权出具结论、证据如何对应当前任务或何时失效。S09 将语义审核交给 Codex，是辅助流程说明，不能把任意字符串或合成 PASS 变为有效审核。

`approval_store.py:10` 的现有 section 是 reference_decisions、photo_approvals、parent_uses、module_image_approvals、product_field_approvals，**没有 semantic_review 类别**。S02 的既有签署审批规则不能直接扩展为 semantic_review 新签名要求。本批既不创建新的 RSA/签名系统，也不把语义审核塞入其他审批类别。详见 [semantic_review_boundary.json](semantic_review_boundary.json)。

负责人确认项 **S01、S02**：GENERATED_TEST_ONLY 的合法 reviewer、evidence 格式与范围、是否允许确定性合成检查器、四项 PASS 各自证据与变更失效条件。确认前不得填写 PASS 审核文件。

## 7. PrdPrefill 正式依赖身份及适用范围

### 已确认的源码与调用事实

| 原始文件 | 实际 SHA256 | 已定位用途 |
|---|---|---|
| S04 PrdPrefill.Common.ps1 | `e2d9c30c6538bb4f09a58347a9242537d5a90ab5b2029fefbc7b69b613d2ef06` | PRD 章节、77字段、哈希、字段/身份审批与素材来源核验 |
| S03 prd_field_reader.ps1 | `54dcd15e6f06bc6cc784a6fcb01575fe6cc3374ef0ee15449e5f802d3852cdf9` | stdin 请求 reader，dot-source 指定 Common，校验固定正文、唯一字段并返回核验结果 |
| S05 New-PRDTask.ps1 | `3ec44d08641738132623483956035aeedcb933ed7de83d87cc999b49147a9f79` | PRD 初始化入口，:11 引用 Common |
| S06 Update-PRDTaskReport.ps1 | `d035fbe9650808e97eb5f9c5dc7b9d4150529bdd0af1e72c2f6e9fd82f07b074` | 既有任务报告更新入口，本批未执行 |

Common:7–42 要求 00—09 章节和 77 字段，章00/03/04/05/06分别为5/13/9/15/35；:64–78 核验批准值哈希、scope、绝对证据路径及证据/素材 SHA。reader:2–24 的请求消费 `common_path/manifest_path/source_path/field_id`，还原填写部分后要求正文等于母模板，返回字段/身份/资料核验结果。

`product_field_approval.py:126–159` 的实际调用链：原生路由 `field_authorization.original_common` → checked_ref → pwsh/prd_field_reader → 原始 Common；消费结果继续核验锁定状态、来源/单位/容差、商品/规格/usage/SKU 和当前证据。**:164 明确限制 grant.module_id 为 M09。** 本批仅只读此依赖入口以确认边界，没有执行或修改 M09。

另核验已知 R09 原生路由原件，实际 SHA `4c64c1e3470553ec8544b89b7013c15daed975b494b8aae8544667b109a63e5d`，其 `original_common.sha256` 精确锁定 S04。它与 S10 最新迁移路由不是同一版本，不能冒充最新原件。来源和实际结果见 [historical_route_check.json](historical_route_check.json)、[scope_and_sources.json](scope_and_sources.json)；S10 脱敏件中的同一 Common pin 仅作交叉辅助。

### 尚未确认的部分

S07《填写机制静态验证记录》自己标注机制与版本衔接待人工审核、正式 Gate 0 未找到；其中19项历史测试声明不能作为本批重跑结果或 M02 正式批准。目录名“候选”既不能否定真实调用，也不能证明已获 M02 批准。

本批检查的 M02 guard/compile/data/photo 入口未发现直接 Common 调用，但这不等于可自行宣告不适用。`runtime_profile.py:323–334` 仍将 PrdPrefill、scene_gate 及原生 Registry 合同等记录为未验证。需要负责人确认 **PR01、PR02**：权威版本组合、母模板身份、M02 是否在适用链内，以及不消费 PRD 字段的 TEST_ONLY 任务中该依赖是必需、条件必需还是有明确依据的不适用。未获确认前不移除阻断、不降低运行要求。

## 8. 本批实际验证、未执行项与环境

| 检查 | 实际结果 | 适用边界/证据 |
|---|---|---|
| 12份选定来源包成员实际字节 SHA | 12/12 一致 | [scope_and_sources.json](scope_and_sources.json)，脱敏件仍保持脱敏件身份 |
| PrdPrefill 原生独立函数探针 | 6/6 通过 | [prdprefill_native_probes.json](prdprefill_native_probes.json)：UTF8哈希、缺失审批、错误批准哈希、缺素材、错误章节、源码不变 |
| 探针工具错误源码 SHA 拒绝 | 通过，未创建输出 | [guard_tests.json](guard_tests.json)，不执行错误 Common |
| 探针工具已有输出拒绝 | 通过，既有字节未变 | [guard_execution.json](guard_execution.json)含两次实际拒绝诊断/退出码与前后SHA，CreateNew保护 |
| 新 PowerShell 工具语法解析 | 0错误 | [powershell_parse.json](powershell_parse.json) |
| B01—B01.3、src、项目骨架保护检查 | Git差异为空 | [history_protection.json](history_protection.json) |
| 完整六类合同确认 / 七文件链 / 错误绑定、缺字段、越权、错误模板运行 | BLOCKED / 未执行 | 合同未确定，不能把错误调用“跑不通”当成符合未确认合同 |
| R02 / 完整overlay / TaskPlan / 原生PRE / POST / SVG / PNG | 均未创建或未执行 | [integration_gate.json](integration_gate.json) |

环境见 [environment.json](environment.json)：公司电脑既有独立 Python 3.14.7，exe SHA `4942b86a6597e5aee0128daa00050ed79bc21f6e709a78eb19cbfeb0c2f39ac9`；本批原生函数实际运行 PowerShell 7.7.0；未降低版本。原始依赖 SHA 见来源表和 traceability。

探针只调用 Common 的独立函数，使用明确 `GENERATED_TEST_ONLY` 字面量和故意错误记录，没有审批登记、ApprovalStore.apply、PrdPrefill完整reader正向运行或任何生产调用。**6/6不等于 M02 原生合同通过。** B01.3 的11项依赖探针和每模式9项单测仅作为历史范围内证据复用，不混入本批统计。

保护检查最初直接比较工作副本字节与 Git blob 时出现不相等，复查为既有 CRLF/LF 存储差异：过滤后 Git对象与基线一致，LF规范比较一致；实际原始字节 SHA 和 Git blob SHA 分开记录。没有改写任何历史文件或 SHA 来使比较通过。

## 9. 修改范围与版本交付

本批新增独立验证工具 `02_代码骨架/tools/b014_prdprefill_probe.ps1`、本批报告/来源账本/待确认项/隔离验证结果，`.gitignore` 仅新增本批原始副本与运行目录排除。没有修改业务 src、RuntimeProfile、TaskPlan、原生编译/摄影/准备算法、M09或历史账本；没有新增正式 Schema。

工作区已有与本批无关的路径测试修改及交付目录，本批不暂存、不提交。提交范围和敏感信息检查见 [review.json](review.json)，文件校验见 [file_sha256.json](file_sha256.json)。本批提交是**合同核验材料与独立验证工具交付**，不是 M02 集成验收版本。远端推送状态和 SHA 以最终实际 Git 核验为准，提交前报告不预写成功。

## 10. 下一阶段顺序与验收标准

完整待确认表见 [负责人待确认事项_B01.4.md](负责人待确认事项_B01.4.md) / [owner_decisions.json](owner_decisions.json)。这是缺口清单，不是新正式合同，也不要求重新提供已经检查过的历史 Fixtures。

| 顺序 | 后续任务 | 完成验收标准 |
|---|---|---|
| 1 | 确定 Task/Binding/Manifest/Projection/Semantic Review 的权威定义和 PrdPrefill M02 范围 | T01—PR02逐项有明确负责人决议；指定原始依据/入口、版本、SHA与适用边界；类型、必填/可选/null/未知字段及审核权限覆盖完整；不得仅批准消费字段表 |
| 2 | 按已确认依据建立合同验证方案 | 每条规则映射原始依据及原生验证入口；差异/兼容性/新增适配范围清楚；复用原 Validator/scene_gate/compiler，未覆盖部分保持BLOCKED |
| 3 | 创建独立 GENERATED_TEST_ONLY R02 | 独立目录/新SHA，无历史审批或生产授权；完整七文件与额外被引用的八槽、scene输入/快照、请求、来源和模板全部存在且pin正确；不以七个文件名齐全代替依赖完整 |
| 4 | 实测完整引用链和 TaskPlan | 原生 Registry、scene_gate当前任务、所有确认合同实际运行；Task/Binding/Manifest/Projection/Review/TaskData/TextMapping 身份与模板对象一致；记录实际返回状态、blockers、plan/input SHA；不强改TaskPlan状态为PASS |
| 5 | 执行针对性负向验证 | 错误绑定、必填缺失、非法/未知字段（按批准策略）、错误模板/版本/SHA/对象、越权审核/非TEST_ONLY请求、失效证据逐项按已确认合同阻断；日志可定位拒绝原因，无审批或生产副作用 |
| 6 | 下一批 M02 原生PRE/POST TEST_ONLY | 仅在前置合同和链路全部满足后开展；实际PRE/POST与SVG/PNG条件逐项验证，保留输入/依赖/模板/输出SHA和日志；使用隔离测试图，明确零真实生图；真实生产及正式验收另行判断 |

**下一步应先完成负责人对具体合同缺口的确认，随后创建 R02 和运行完整链；当前不具备直接开始完整 TEST_ONLY 原生 PRE/POST 的条件。** 已有编译、摄影、准备、Registry Validator、scene_gate、Profile/Plan和B01.3 R01证据均应保护复用，不能为绕过缺口重复开发。
