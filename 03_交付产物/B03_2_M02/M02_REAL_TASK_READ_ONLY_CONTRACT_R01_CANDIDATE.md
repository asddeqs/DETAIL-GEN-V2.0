# M02 REAL_TASK 只读接入合同 R01 候选

合同标识：M02_REAL_TASK_READ_ONLY_CONTRACT_R01_CANDIDATE。
适用范围：TMT_WARM_KNEE / M02_T01 / 三图位 / READ_ONLY_CANDIDATE。
状态：技术合同候选；未冻结为通用原生合同或生产 Schema。
生产授权：NOT_AUTHORIZED；production_authorized=false；execution_allowed=false。

## 来源、原因与兼容性

依据本次负责人 B03.2 任务、B03.1 已核验商品及 R06 任务、B02.3 原生链边界建立。真实资料不能放入 MOCK_TEST 合同，也不能复用其 PrdPrefill 豁免，因此新增独立候选接口。

新增 RealCandidatePlanR01/CandidateSession 仅执行只读验证，不修改原 RuntimeProfile/TaskPlan/receipt R01。复用原 receipt 的 SHA/digest、RuntimeProfile 的不可变数据工具与 PowerShell Test-Json；不重写原生编译、摄影、准备、审批或渲染算法。不调用原生 PRE/POST、ApprovalStore、模型或渲染器。

本合同是数据接入视图，不是 compile_task.py 可直接执行的原生输入。以后若建立转换器、正式原生合同或新执行入口，须独立审核版本和权限；本候选不自行发布为批准架构。

## 文档结构与规则

正式的机器可检查结构见同名 .schema.json；手工明确声明类型与规则，没有从样本自动推断“完整原生 Schema”。每个对象递归 additionalProperties=false，每个已定义字段均 required。R01 没有可省略字段；可选内容用下述明确的 null 或空容器表达，不接受缺失与 null 混淆。

| 文档/规则 | 必填及类型 | null / 未知字段 / 用途 |
|---|---|---|
| packet.json | 合同标识、task/binding/manifest 三个引用 | 只允许这四个键；引用为受控根＋相对路径＋SHA |
| task.identity | product_id、sku_id、task_id、run_id、group_id、module_id | 商品固定 TMT_WARM_KNEE；模块固定 M02_T01；SKU必须显式null，禁止补造；其他身份非空字符串 |
| task.mode/scope | REAL_TASK / READ_ONLY_CANDIDATE | 不接受 MOCK_TEST；这不授予执行权限 |
| task.specification_fields | 空对象 | 尚未确认的规格/成分字段保持缺失，不用空串或推测值补齐 |
| task.photos | 固定3项、顺序1/2/3 | photo_id严格scene-photo-1/2/3；分别绑定原R06场景和逐字动作来源 |
| actual_references | 每图位原顺序5项 | asset_id可null（保留原记录），来源/角色必填；实际SHA/角色/顺序与R06核验记录匹配 |
| 历史引用权限 | HISTORICAL_SCOPE_EVALUATION_ONLY；UNVERIFIED_NOT_TRANSFERRED | 历史已传入不等于新任务执行批准；新增请求不可自动使用 |
| task.request_ref/execution_records/output_image | 显式null | 本批不造请求、回执或生产图；未来有真实值需要新合同版本 |
| approval_instructions | 固定空数组 | 不允许任何审批指令或继承历史生产批准 |
| binding | identity、task_ref、主档、许可、结构、覆盖、B03.1来源/历史索引、四图目录、三Projection、lineage、reviews引用 | 每个引用同时校验受控路径及当前文件SHA；不接受脱敏件替原件 |
| fixed_reference_catalog | 4项完整目录、资产ID、原件SHA、职责、固定测试许可引用 | 保留穿戴/离腿/弯膝结构与黑色仅颜色职责；允许用途仅既有固定商品测试参考 |
| manifest | 同一identity、binding_ref、template_ref、contract_ref、候选状态、两个权限false | 模板必须R06原件锁；不能手填APPROVED |
| projection | identity、photo_id、task_ref、template_ref、geometry | 绑定同一task/模板；三图位顺序一致 |
| geometry | image_box/clip_box四数值、clip_id、preserveAspectRatio、排除区、安全区、BBox来源 | 与模板原始数值精确相等，无容差；排除区和安全区是候选，不表示批准 |
| prd_lineage | 5个指定字段及JSON pointer、来源类型、三个消费阶段；prd_sources空数组 | 本候选只声明JSON字段血缘，真实执行适用性UNVERIFIED；not_applicable_verified=false |
| review_todos | 固定18项：每图位6项 | task/template引用必填；status只能PENDING_NEW_REAL_TASK_EVIDENCE；evidence_ref/reviewer/output_image_sha256必须null |
| 权限 | production_authorized/execution_allowed固定false | 不允许通过数据文件获得真实执行、M09、生产发布或商品审批权限 |

## 引用与阶段

DAG：原始资料/模板 → task → 三Projection/lineage/18待办 → binding → manifest → packet。SHA自叶子向上锁定，无循环引用。主档、固定许可、结构和覆盖直接复用B03.1 local原字节，不再制作商品副本。

五个字段映射：product_id→主档/product_id；sku_id→主档/sku_id；primary_color→主档/primary_color；structure_rules→有效结构/rules；silicone_location→位置覆盖/rule。每项声明STRUCTURE_PREPARATION、PRE_PLANNED、POST_PLANNED。后两者只表示后续需要这些事实，不代表原生阶段已经执行或PRD已验证。

当前没有选择PRD来源或PRD授权字段，不能由此推定完整真实链无PRD依赖。结构准备仅允许读上述JSON；真实PRE、POST均继续UNVERIFIED，不签NOT_APPLICABLE_VERIFIED。不删除通用PrdPrefill检查、不扩大M09专用grant。

## 模板、文字与安全区

只读主候选为历史R06 SVG原件，SHA d2a473a245205032fe453128fd8187d9f264125aa6e262565fde95f44b5bd623。B02.3空白R04原件仅作为版本对照，SHA e52ee186bfb1078ef6c4bfed231177f4742030fba65f99e002f8721e0e0581c6。均不修改、不重新命名成旧版本、不自动取得执行许可。

image_box与对应clipPath内rect实读精确匹配，保留xMidYMid slice。文字排除区采用R06原实际文字BBox加SVG规定的0.6px描边（每侧0.3px）；安全区域表示clip区域减该排除区。这是几何候选，不是原模板自带批准的产品安全框，也不是新图片质量或新字体测量结果。文字内容或字体变化必须重新测量；关键产品结构能否完整显示仍需新实际图片审核。P02没有增加任何坐标容差。

## 证据与失效

真实六项审核始终独立待办，历史R06 A/B未全过、C待人工的状态逐项保留；不继承B02.3机器PASS，也不填人工审核者。

只读计划由当前验证器实际计算，状态READ_ONLY_VALIDATED_EXECUTION_BLOCKED。会话只识别自身签发的不可变对象，最长300秒；使用时重算packet、引用、源码和环境文件SHA。输入变化或过期即拒绝；JSON审计、dataclass复制或人工拼接PASS不能作为有效会话对象。该机制只保证当前只读观察的新鲜性，不是安全签名、正式审核、执行凭证或生产授权。

失败返回CandidateError并停止，不删除旧Issue。六项持续执行阻断：PRDPREFILL_REAL_APPLICABILITY_UNVERIFIED、REAL_NATIVE_EXECUTION_CONTRACT_UNVERIFIED、REAL_REGISTRY_ROUTING_UNVERIFIED、TEMPLATE_EXECUTION_NOT_CONFIRMED、REAL_REVIEWS_PENDING_18、PRODUCTION_NOT_AUTHORIZED。

候选验证器还固定B03.1来源索引/历史索引及本候选Schema的SHA；调用者不能通过提供一份更宽松Schema或自制来源索引取得只读通过。修改合同规则必须新版本并重新审核。
