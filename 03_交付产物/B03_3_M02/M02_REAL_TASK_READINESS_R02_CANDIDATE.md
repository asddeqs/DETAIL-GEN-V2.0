# M02 REAL_TASK 执行准备视图 R02 候选合同

标识：M02_REAL_TASK_READINESS_R02_CANDIDATE。
范围：TMT_WARM_KNEE / sku_id=null / M02_T01 / 三图位只读准备。
状态：候选；完整真实原生执行合同仍BLOCKED。production_authorized=false，execution_allowed=false。

本视图复用B03.2的身份、受控路径/SHA、不可变计划及会话失效设计，新增真实Registry/路由、结构1.2.1、实际BBox、原生八槽和scene_gate输入、18项独立机器证据。它不修改B03.2合同，不冒充通用原生Schema，不授予生产权限。

## 文件及字段约定

| 文件 | 内容及身份 | 规则与边界 |
|---|---|---|
| data/task.json | contract_id、identity、mode、scope、specification_fields、approval_instructions、两个权限false、photos | product固定TMT_WARM_KNEE，module固定M02_T01；SKU显式null；task/run/group为本批新身份；未确认规格/成分/性能不填入空specification_fields |
| photos | photo_id、sequence、scene_id、activity、history_input/history_review、references、slots_ref、scene_input_ref、scene_snapshot_ref、request_ref/output_image/execution_records | 三项按scene-photo-1/2/3顺序；原R06动作与场景保留；请求/新输出/回执均null，不复用历史输出审批 |
| 八槽文件 | STYLE、VISUAL、PRODUCT、CHARACTER、COPY、IMAGE、TEXT、FINAL | 原生prompt_slots实际解析R06 base_prompt，不重写完整Prompt；原生规则要求八槽完整、非空且无重复 |
| binding.json | identity、task_ref、主档/固定许可/selector/1.2.1/覆盖/四图目录、真实Registry/路由、权限、Projection、审核、PRD阶段引用 | 受控根＋相对路径＋原SHA；四图既有测试职责不扩大；历史参考未登记或待审核不提升权限 |
| manifest.json | identity、binding_ref、template_ref、registry_ref、route_ref、合同候选状态、权限false、原生依赖/裁切/沿革引用 | R06为本批指定只读模板；原路由R04身份保持；完整原生执行合同未确认 |
| Projection | identity、photo_id、task_ref、template_ref、geometry | image_box/clip_box由R06原件精确读取；新BBox来源绑定；产品语义安全区仍UNVERIFIED，不设容差 |
| PRD阶段 | 五项JSON事实来源及pointer、结构准备/PRE/POST分别状态 | 结构准备只读取JSON；PRE/POST未执行、适用性未核验；不得产生MOCK豁免或M09专用grant |
| 审核证据 | 独立evidence_id/check/输入及SHA/任务身份/模板/检查器源码SHA/时间/结果/原因 | 共18项，机器身份明确；没有新图时质量不得PASS；不将有限输入检查升级为完整语义/质量审核 |
| packet.json | 合同ID及Task/Binding/Manifest引用 | DAG关联；实际只读构建验证当前引用SHA；所有最终执行条件不满足则BLOCKED |

R02只读视图的路径/身份及SHA验证不等于权威全量Task Schema验证。已找到原始路由的data_contract_policy明确automatic_global_validator=false；历史示例Manifest/Binding只证明既有合同容器和消费入口，不能据此推断完整必填、可选、null及递归未知字段规则。正式原生合同尚未确认的部分继续BLOCKED，不自行补规则后宣称通过。

## 阶段依赖

| 阶段 | 实际依赖/检查 | 当前结果 |
|---|---|---|
| 结构准备 | 主档、固定许可、selector、1.2.1、覆盖、四图原件、原路由/Registry、R06模板、R06输入 | 原件已找到；Registry原生Schema失败；新增未登记/待审引用仍阻断 |
| 八槽与场景输入 | 原生prompt_slots、scene_gate.expand、全局规则/模块索引 | 三图位实际执行通过；generation_authorized=false，未运行PRE |
| PRE执行 | 完整真实原生Task/Binding/Manifest/Projection、权限、正式路由、PRD阶段适用性、有效独立审核 | BLOCKED；本批不调用compile_task/prepare |
| POST执行 | PRE有效输入、同task/run/group/module/photo的真实图片/用途/request_ref/execution_records、独立质量及语义证据、输出条件 | BLOCKED；无新图、无新请求/回执，不生成SVG/PNG |
| 发布/生产 | 独立生产授权、正式商品审批、全部适用门禁通过 | NOT_AUTHORIZED；本批无此权限 |

## Registry沿革与权限

原路由全库快照SHA为b204430b…，当前原始迁移快照为61ecf521…。原生m02_m04_prepare.registry_metadata忽略assets与updated_at，只比较库级规则元数据；ASSET_FIELDS比较消费记录。实际验证两快照库级规则和8个本任务涉及的已登记资产消费字段不变，因此不把全库SHA变化本身当作失败。原始SHA全部保留。

这不放过当前Registry的原生Schema失败：74项错误、32条无效记录，不能删无效行或选旧库隐藏失败。15项历史参考中6项未登记、3项CANDIDATE/REVIEW_REQUIRED；已登记固定素材只证明既有测试职责。revoked字段未声明不等于当前撤销状态已独立证实；本批不创建新grant。

## 模板、裁切及失效

模板SHA d2a473a245205032fe453128fd8187d9f264125aa6e262565fde95f44b5bd623，画布1124×1944。三个image_box/clip_box精确核验，P02不加容差。六个文字对象已用实际加载内嵌字体的Edge DOM getBBox重新测量，文字排除区沿实测BBox及0.6px描边重建。

参考输入保持原全幅字节，本批没有发送请求或裁切预处理。原模板三个历史内嵌图的中心slice映射仅作旧输出诊断，不能代替新图位商品ROI/结构/裁切审核。没有新任务输出，所以产品语义安全区不确认，模板不进入真实执行计划。

新计划为M02ReadinessPlanR02，继承B03.2已测试的build/check_fresh机制，不重写算法。仅本会话不可变对象可用，最长300秒；使用时重算所有观察文件SHA。导出JSON不作为可信PASS导入，源码/依赖/输入变化须重新构建、重新检查受影响证据。原生完整合同、Registry或权限失败不得通过手动改状态解除。
