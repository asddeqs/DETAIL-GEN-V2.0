# DETAIL-GEN V2.0 M02 真实 TMT 任务执行前置闭环报告 B03.3

日期：2026-12-11（Asia/Shanghai）。
分支：codex/b03-3-m02-real-task-readiness。
基线：7d5caaf7ffc2557b1ff0af44bfe9c0965190d7f8；开工时已核对B03.2远端最终SHA一致。
结论：新增前置验证已实际执行，**执行前置闭环未通过，真实计划保持BLOCKED**。
权限：production_authorized=false，execution_allowed=false，NOT_AUTHORIZED。

## 1. 七项最终结论

| 问题 | 实际结果 | 证据 |
|---|---|---|
| 权威来源完整？ | Registry、路由、Schema、结构1.2.1精确原件已定位；可执行权威链不完整：当前Registry原生验证失败，部分素材权限/撤销状态未闭合 | authority_sources.json、registry_validation.json、source_links_targeted.json |
| 模板正式确认？ | R06原件SHA、三图位精确几何及六个文字BBox通过技术检查；产品语义安全区/新输出裁切未确认，原生路由仍是R04，不进入真实执行计划 | bbox_measurement.json、三Projection、data/crop_assessment.json |
| 真实合同完整？ | 已形成R02执行准备视图、八槽及阶段依赖；完整权威原生Task合同仍未确认，不能将只读视图升级为正式生产Schema | M02_REAL_TASK_READINESS_R02_CANDIDATE.md、data/task/binding/manifest.json |
| 18项审核？ | 18项独立机器证据已实际生成；完整审核PASS 0/18、BLOCKED 18/18、正式批准0/18 | data/review_results.json及18份evidence_*.json |
| PRD适用性？ | 结构准备按JSON来源读取；真实PRE/POST适用性仍UNVERIFIED，未签发NOT_APPLICABLE_VERIFIED | data/prd_stages.json |
| 新真实只读计划满足执行？ | 实际构建M02ReadinessPlanR02，引用SHA闭合；8项执行阻断未满足，不能执行 | readiness_plan_final.audit.json |
| 生产限制？ | 生产、真实模型、正式商品审批、原生PRE/POST均未授权/未执行；M09、历史SHA、main不变 | 本批代码范围及review.json |

本报告不将差量测试通过、原件存在、输入门禁通过、真实图像审核或生产授权混为一个PASS。

## 2. 新恢复来源与版本

仅按已有B01.1来源记录和明确文件名查找Documents/Codex/2026-12-05/files-pasted-by-the-user-detail/work内的恢复材料，未重做全盘扫描或历史Fixtures搜索。精确本机路径映射保存在local/device.json；公开引用使用根别名和相对路径。

| 来源 | 原始/实算SHA256 | 用途与结果 |
|---|---|---|
| V1_ORIGINAL/02-全局资产与数据/02-统一资产索引/asset_registry.json | 61ecf5213da3112b6348846b4a6234b09218597c5ec6dd05145a2bae6d5725c0 | 621432字节、577条；匹配迁移清单原SHA，非商品索引或脱敏件 |
| ROUTE_READBACK/当前显式任务执行入口_GLOBAL_R01.json | 4c64633d56ce337cb635e815e0d459778adbdaf8818cc45d0b95683608aa72fc | 40439字节；匹配B01.4原始锁；只读接入，不改其中设备路径 |
| V1_SCHEMA/02-全局资产与数据/02-统一资产索引/asset_registry_schema.json | 07c9bbe55f97f9a47e3ba518c49025736f3c452609af8c554be019bca3fe9d25 | 与原路由Schema引用相符，复用原生Validator |
| V1_ORIGINAL/03-商品资料/TMT保暖护膝/06_产品视觉约束/releases/TMT_DETAIL_12P_VISUAL/1.2.1/constraint.json | a3e2395ca469fc54cadacbaca07bbfbe87ec5172c998db73dc7d2434ca0493e6 | 8930字节；找到两份相同精确原件，状态USER_APPROVED_FIXED_PRODUCT_TEST_SCOPE |
| ROUTE_REGISTRY_SNAPSHOT/asset_registry.json | b204430b7434edf5052888bf6415119bb5eefba1b1cbc2e6ee7a325b72c6942e | 437条；找回原路由记录的历史快照，仅作沿革，不替换577条当前迁移快照 |

根别名对应：V1_ORIGINAL在home_r05_original_inputs/整理副本-V1.0；V1_SCHEMA在r06_r07_recovered/整理副本-V1.0；ROUTE_READBACK在home_r05_source_recovery_readback的关联证据原DETAIL/05-Codex生成执行文档/04-数据交接；历史Registry在同一关联证据的R04_04_S02_FINAL/candidate。实际路径详见本机映射，原件没有复制覆盖到业务工程。

新恢复根中的product.json、当前结构、硅胶覆盖分别与B03.1的ab317d18…、8c7c787f…、59736fae…完全相同。该恢复根的11-全局前置约束/12_固定测试产品.json缺失，因此继续通过独立资源根引用B03.1已核验精确原件；没有伪造根目录中的许可文件。SKU仍null，未确认规格、成分和性能不新增。

四张固定参考及锁/主档继续复用B03.1/B03.2原件；本批引用其原SHA及既有测试职责，不再次请求固定商品测试许可，也不把许可扩大为正式生产。

## 3. Registry实际原生验证与权限

实际调用原registry_schema_check.ps1，源码SHA 9394bd9b0c67259e782ea8ff71fa4f831517fd63dc81d181ef79e7ef4026cc61，PowerShell7.7.0。输入为上述577条原Registry及原Schema。

结果：进程exit_code=0，但native_valid=false、valid=false。共有74项约束错误、32条无效记录；分类为48 enum、18 const、6 type、1 format、1 calendar。**按valid字段阻断，不能将退出码0或脚本已运行写成通过。** 原始完整日志仅在local/registry_native_result.json，公开摘要及日志SHA见[registry_validation.json](registry_validation.json)。没有修复、删除或过滤任何权威记录，也没有进行素材库全局重构。

原路由的全库SHA与迁移快照不同，另作原生消费依赖核对：调用原m02_m04_prepare.registry_metadata，比较ASSET_FIELDS的14项消费字段。两个快照的库级规则元数据相同，本任务涉及的8个已登记资产消费字段也相同。依据原生代码m02_m04_prepare.py:174–193、593–595及m01_data_R02.py:92–100，全库SHA是来源记录，不是阻止无关合法新增的永久库锁，因此**没有仅因全库SHA变化而阻断**。实际比较结果在[data/registry_lineage.json](data/registry_lineage.json)。当前整库Schema失败仍独立保留，不能用旧库遮蔽。

15项R06实际引用逐项对当前原Registry核对：

- 6项可匹配APPROVED_SCOPE/ALLOW_SCOPE记录；只支持已有测试职责，不构成新生产授权。
- 6项没有匹配到登记记录，为取景/光色类历史引用，保持未登记阻断。
- 3项动作引用仍为CANDIDATE/REVIEW_REQUIRED，没有继承R06临时测试许可为新任务grant。

四图目录已登记职责保留。相关记录没有显式revoked字段，不等于已验证当前绝未撤销；新任务审批/撤销链尚未取得有效完整依据。见[data/reference_permissions.json](data/reference_permissions.json)。没有生成正式商品审批。

## 4. 模板、BBox与裁切

继续使用B03.2指定R06原件：d2a473a245205032fe453128fd8187d9f264125aa6e262565fde95f44b5bd623，画布1124×1944，没有改原SVG。

实际用Edge158.0.4370.61隔离headless测量，等待document.fonts.ready，确认内嵌ModuleSans加载，执行SVG DOM getBBox。测量页仅本地原件、无外部资源；没有输出商品生产图片。实际执行的JS在02_代码骨架/tools/b033_bbox_measure.js，完整本地测量页/DOM/日志SHA在[bbox_measurement.json](bbox_measurement.json)。六个对象的测量值与历史一致：

| 对象 | x,y,w,h |
|---|---|
| scene-title-line-1 | 140,217,336,74 |
| scene-copy-line-1 | 140,324,280,38 |
| scene-copy-line-2 | 140,372,280,38 |
| scene-caption-1 | 439,1293,90,29 |
| scene-caption-2 | 1007,1293,90,29 |
| scene-caption-3 | 1007,1893,90,29 |

三个image_box与clip_box分别精确为[0,536,556,808]、[568,536,556,808]、[0,1356,1124,588]，继续xMidYMid slice。文字排除区按实测BBox及原0.6px描边确定；未增几何容差。

历史内嵌三图的原始尺寸和中心slice可见源区已读取：前两图1024×1536，垂直裁去各约23.94源像素；第三图1734×907，水平裁去各约0.105源像素。见[data/crop_assessment.json](data/crop_assessment.json)。它们只是旧R06内嵌图诊断，不能变成新任务图片审核。

本批参考输入保持原字节，无新请求/参考裁切预处理；没有新任务图片或产品ROI，无法验证新成图上下口、织纹、硅胶部位与文字区是否安全。因此产品语义安全区未确认，真实输出裁切不通过验收。

原始显式路由的M02模板仍锁R04/e52ee186…；负责人本批指定R06只读候选已落实，动作不改。但没有改写原路由、冒充原R04或发布新的正式原生路由。当前模板不能进入真实执行计划。

## 5. 新任务、合同与原生只读调用

新身份：task=TMT_M02_B033_READINESS_R02，run=B033_READ_ONLY_RUN_R02，group=TMT_M02_B033_GROUP_R02，module=M02_T01，product=TMT_WARM_KNEE，SKU=null。

scene-photo-1/2/3保留R06的晨起取衣、开窗通风、髋前倾收纳场景及逐字动作，保留各自5项真实参考的原顺序/SHA/角色。未退回早期办公/蹲起方案，未重新人工编写完整Prompt。

实际调用原m02_m04_prepare.prompt_slots解析三套八槽；实际调用原scene_gate.expand核验三套本批新task_id输入，均PASS、generation_authorized=false、visual_review=NOT_RUN。函数、输入/输出SHA见[native_readonly_calls.json](native_readonly_calls.json)。这六次是只读解析/场景检查，**不是compile_task或prepare的PRE执行**。原生依赖见data/native_dependencies.json。

[data/task.json](data/task.json)、[binding.json](data/binding.json)、[manifest.json](data/manifest.json)及三Projection已形成当前SHA引用DAG；八槽、场景快照、权限、18项证据、PRD阶段、裁切及原件来源均可追溯。请求、图片、execution_records保持null。

合同说明见[M02_REAL_TASK_READINESS_R02_CANDIDATE.md](M02_REAL_TASK_READINESS_R02_CANDIDATE.md)。这是独立执行准备视图，不是完整通用生产Schema。新恢复的原路由data_contract_policy仍声明automatic_global_validator=false；精确历史TMT示例Manifest虽包含原Binding，但模板只选择M03，Binding中的M02示例只有一个图位，不能冒充本次R06三图位完整合同。没有根据函数消费字段推定完整必填/可选/null/未知字段规则。

## 6. 18项独立机器审核

每个图位分别生成PRODUCT_FIDELITY、PHOTOGRAPHY_QUALITY、facts、reference_roles、copy_separation、image_geometry，共18份。每份有独立ID、check、输入来源列表及SHA、task/run/group/module/photo身份、模板、检查器源码SHA、UTC时间、输入摘要、结果/阻断原因，明确human_review=false、production_approval=false。见data/evidence_*.json。

| 检查 | 有限输入结果 | 完整审核结果 |
|---|---|---|
| PRODUCT_FIDELITY ×3 | 无新图可与商品对比 | BLOCKED ×3 |
| PHOTOGRAPHY_QUALITY ×3 | 无新图可测清晰度/构图/输出完整性 | BLOCKED ×3 |
| facts ×3 | JSON声明来源可追溯，未认证完整Prompt事实审核 | BLOCKED ×3 |
| reference_roles ×3 | 原顺序保留，但未登记/待审素材未取得新任务许可 | BLOCKED ×3 |
| copy_separation ×3 | 八槽结构可解析，未进行新图/文字合成审核 | BLOCKED ×3 |
| image_geometry ×3 | 模板精确坐标通过，产品语义安全区未核验 | BLOCKED ×3 |

9项有限输入检查通过，不等于9项完整审核通过。完整PASS为0/18，批准0/18。没有把机器检查称作人工审核，没有把R06或B02.3 PASS转给新任务。检查器完成原生版本沿革适配后，按最终源码SHA刷新了本批证据；历史初始证据/源码由首个B03.3提交保留。

## 7. PRD分阶段结论

结构准备实际读取商品/结构/覆盖JSON，五项pointer来源沿用B03.2，新增精确1.2.1原件；没有消费PRD授权字段。此结论仅限本批只读准备，不是完整真实链的N/A。

真实PRE和POST均未执行，完整原生合同/实际字段消费未闭合，仍UNVERIFIED。没有继承MOCK_TEST豁免，没有删除Common/Reader/母模板历史依赖身份检查，也没有扩大M09专用审批。

## 8. 新真实只读计划与8项阻断

实际构建M02ReadinessPlanR02，最终审计为[readiness_plan_final.audit.json](readiness_plan_final.audit.json)。引用关系有效但状态BLOCKED，execution_allowed=false、production_authorized=false。

1. V1_REAL_REGISTRY_NATIVE_INVALID：当前原Registry的原生Schema失败。
2. NATIVE_ROUTE_R04_VS_REQUESTED_R06_NOT_RELEASED：原路由与所选候选版本未形成新的执行发布。
3. REFERENCE_RIGHTS_UNVERIFIED_FOR_NEW_TASK：未登记/待审引用及撤销链未闭合。
4. PRODUCT_SEMANTIC_SAFE_AREA_UNVERIFIED：没有新图/产品ROI，语义安全区未核验。
5. REAL_NATIVE_TASK_CONTRACT_UNVERIFIED：完整权威真实执行合同尚未确认。
6. PRDPREFILL_REAL_PRE_POST_UNVERIFIED：真实阶段适用性未验证。
7. REAL_REVIEWS_NOT_COMPLETE：18项完整审核均未通过。
8. PRODUCTION_NOT_AUTHORIZED：本批不授予生产权限。

复用B03.2不可变计划、会话build/check_fresh和最长300秒失效机制；引用输入、源码、依赖变动即拒绝旧对象，JSON审计不是可导入执行许可。没有修改既有RuntimeProfile/TaskPlan、receipt R01、原生算法或历史Issue。全库SHA差异的疑点经真实原生依赖比较得到解释，不是手工删除阻断制造通过。

## 9. 测试、版本与下一步

仅运行B03.3差量测试：最终9/9通过；没有重跑B03.1/B03.2测试套件。验证内容包括exit_code=0但valid=false必须阻断、真实Registry错误保留、精确原件、Registry沿革规则、未登记/撤销权限、实际BBox、原生输入检查不授权生图、18项独立阻断证据以及最终计划。详见tests_delta_final.json。测试通过表示阻断和证据记录正确，不表示准备就绪。

首提交27c8851a900b35555760d4f85e95e6e5a9b73704保存初始阻断证据/生成器；后续提交保存沿革核验、最终证据、报告和校验清单。全部新JSON按LF规范化并重新计算DAG SHA，历史SHA不变。原始Registry/路由/模板/照片、浏览器配置及完整日志不上传，代码、当前任务派生数据与审计索引纳入Git。最终推送及本地/远端SHA回执在local/github_delivery_verified.json，聊天交付同步报告结果。

下一步优先处理实际失败，不能直接进入真实生产：

| 顺序 | 所需工作 | 验收标准 |
|---|---|---|
| 1 | 权威Registry与Schema的兼容版本修正/发布，由资料维护负责人处理，本批不跨模块改库 | 对完整当前权威Registry重跑原Validator，native_valid和valid均true；不删无效记录或选旧库掩盖错误 |
| 2 | 闭合本任务额外参考许可、登记与撤销来源 | 每项引用有当前任务适用身份/职责/证据；6项未登记、3项待审得到有效结果；四图既有许可不重复造审 |
| 3 | 发布R06适用路由与完整真实三图位合同 | 保留旧版；明确完整字段规则、八槽/Projection、各阶段依赖及PRD适用性，经审核后验证，不能冒充通用Schema |
| 4 | 在后续单独授权范围取得有效图片/ROI并审核 | 三图位六项独立审核均有有效证据；安全区/裁切/质量真实验证，不能复用旧PASS；本批不生成新图 |
| 5 | 再构建执行前置计划 | 全部适用阻断有实际解决依据，回执绑定当前SHA且可失效；生产授权仍须单独决定 |

本批取得了此前缺失的原件并实际发现真实门禁失败，推进到“真实任务执行准备已验证、闭环受阻”阶段。它不是已完成真实执行资格。未经后续单独授权，不运行真实生图、原生PRE/POST或正式商品审批。
