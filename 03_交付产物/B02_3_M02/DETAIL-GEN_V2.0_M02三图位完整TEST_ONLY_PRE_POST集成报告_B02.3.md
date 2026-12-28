# DETAIL-GEN V2.0 M02 三图位完整 TEST_ONLY PRE/POST 集成报告 B02.3

日期：2026-12-11（Asia/Shanghai）。基线：`385d08a949726d9754ae62258f1a3eab9eca69a4`（B02.2）。分支：`codex/b02-3-m02-testonly-execution`。

## 结论

**在负责人正式决议R02授权的注册、封闭、M02三图位GENERATED_TEST_ONLY范围内，已实际完成3次原生PRE、1次包含三个图位的原生POST、原生SVG及独立标准渲染器PNG导出。限定PrdPrefill状态为NOT_APPLICABLE_VERIFIED。13项范围/原生/时效负向及4项补充Schema负向均正确拒绝。**

这证明当前合成测试执行包可运行，不证明真实商品生产能力。所有图片都是明确标记的合成色块，商品不出镜、无外部参考素材消费；PRODUCT_FIDELITY仅检查合成任务身份，不是实际商品外观保真。production_authorized=false，NOT_AUTHORIZED始终保留。没有真实模型、真实商品审批或生产发布。

证据：[acceptance.json](acceptance.json)、[native_calls.json](native_calls.json)、[gate.json](gate.json)、[outputs_summary.json](outputs_summary.json)。

## A. 决议、合同和技术冻结

负责人R02已录入 [负责人正式决议_R02.md](负责人正式决议_R02.md)，为当前会话条款归并的工程转录记录，不是外部签名原件。E01/D01—D03及既有P02/S02均作为本批依据，未再请求确认。

新合同为 [M02_THREE_SLOT_TEST_ONLY_CONTRACT_R01](M02_THREE_SLOT_TEST_ONLY_CONTRACT_R01.md)。联合合同由封闭Schema、范围验证代码、原生关系检查及SHA锁定共同组成；不能单独凭Schema通过签发执行许可。Schema描述当前注册执行包，不是任意M02任务的通用生产Schema；没有把B01.5单图位Schema改名使用。

所有已声明字段必填、未知字段拒绝、数组数量/位置固定；本R01没有未定义的可选扩展。缺失与null区分，只有明确type=null的字段接受null；身份、引用、SHA、版本及权限关系继续交给原生检查和范围检查。字段路径/类型及函数映射见 [field_native_mapping.json](field_native_mapping.json)，原生源/模板/Validator/scene及本机输入SHA见 [source_locks.json](source_locks.json)。

最终Schema SHA：`a37c9e0516fb7a53d67f207c0e0960d772dc34b9f7af9070c9f05c9711d49338`。冻结记录：[contract_freeze.json](contract_freeze.json)。状态是本批独立自审核及实际验证后的TEST_ONLY技术冻结，不是正式生产架构发布。

本批首次真实PRE暴露了此前局部检查未覆盖的原生双路径要求：Native Reader用绝对path/SHA，guard.resolve另外要求path_base=V2_ROOT和relative_path。已在新派生输入中同时补齐，并在合同验证器内调用原resolve核对；没有修改任何原生算法或旧输入。

## B. PrdPrefill适用性与新Plan

母模板原始身份SHA `36542952c1775383a5abca8c6c27f15c12ee989e09560fea2c39b0e7a540b158`及历史来源保留；原件没有被脱敏件替代，也没有宣称找回。依据E01，本次限定链无PRD字段/来源，母模板原件不是其执行前置。

范围检查限定M02_T01、MOCK_TEST、三个摄影图位，PRE/POST均无PRD字段或PRD路径来源，approval_instructions严格为空，禁止外部真实素材消费和生产权限。原生调用跟踪显示PRE/POST没有prd_source调用。NOT_APPLICABLE_VERIFIED只在整个封闭包、原生关系及POST用途/质量前置检查实际通过后签发。

未改B02.1 `receipt_integration_r01.py`。新执行器复用其live签发/登记/源码与上下文SHA/TTL/消费前重验，增加**Owner R02的固定范围验证策略**。原R01传输容器仍为R01，其策略验证器身份与源码SHA、新合同SHA、决议SHA均记录在回执中，不应把传输版本标签误读为旧的未批准合同。

新策略只在prdprefill专用分支接受NOT_APPLICABLE_VERIFIED；其他项目仍必须有真实PASS。由有效回执逐项计算新的只读ReceiptProfile/ReceiptTaskPlan；本次scope_status=TEST_ONLY_CONDITIONS_MET、execution_ready=true。旧Plan仍BLOCKED，五条历史Issue原样保留，approval_status=NOT_AUTHORIZED、production_authorized=false。不修改通用PrdPrefill检查，不向其他模块/任务或真实生产扩展。

每次实际PRE以及POST之前均重新消费live回执，过期或任何pin变化就停止。原始回执保存在`local/run_R07/local/receipts/`，公开 [receipts](receipts)是路径别名化、不可导入的审计件，分别记录原始文件SHA与规范内容摘要。

## C. 三图位POST图片与回执

在新隔离副本中复用B02基础数据，不覆盖旧数据。原B02配置及全部core/fixture锁定值在复制前核验，结束再次确认原件不变。为符合原check_current_photo_request要求，三个Task/Run分别独立，group一致；原B02的同run不直接继承。受影响的四项语义证据重新绑定SHA并由原B02算法重验。

每图原生source_task身份包含product/SKU/group/task/run/template_id/photo_object_id（template_id即M02模块身份）；PNG内嵌同一身份，每图独立SHA。native用途为MOCK_TEST / GENERATED_TEST_ONLY_COMPOSITE；有request_ref、execution_records、actual_request、图片回执及质量引用。

图片回执的execution=MOCK_TEST_ONLY，来自本地合成输入制作；**它不是模型返回回执**。真正PRE/POST结果由原compile_task/prepare实际执行后生成，两者区分保存。

原V1 Registry仍按原Validator严格验证，集合为空，未授予真实素材权限。合成图片是Owner D03批准的隔离直接测试输出，未注册成真实商品照片或生产素材，也未开发素材库业务。

输入图/回执/原生输出及SHA见 [input_output_sha.json](input_output_sha.json) 和source_locks中的fixture_pins。本机输入位于`local/run_R07/local/runtime/runtime_v1/fixtures/b02/post/1|2|3/`。

## D—E. 原生执行

| 阶段 | 实际调用 | 结果与证据 |
|---|---|---|
| PRE | 原compile_task(...technical=True,stage='pre')，内部原prepare，分别三个Task | 3份原preflight.json；status=PASS_PREFLIGHT_NOT_SENT；没有发送生图请求。见 [PRE.json](PRE.json) |
| POST | 原compile_task(...technical=True,stage='post')，原prepare一次消费三个图位 | 原post.json、composite.svg；status=PASS_PREPARE_NOT_VISUAL_APPROVAL。见 [POST.json](POST.json) |

调用跟踪记录3组PRE compile_task/prepare及1组POST compile_task/prepare；源码SHA均为原锁定值：compile_task `34da061b…`，prepare `b7c3d3ae…`。原生算法未复制或重写，原始完整回执在local保留，审阅JSON只替换路径别名；SHA仍指向原文件。详见native_calls、execution_log和input_output_sha。

POST用一个页面任务处理三个已独立绑定的图位，不是把单图位结果重复算三次。POST输入JSON本身也在签发前进入Profile的pin集合。

## F—G. SVG与PNG

- [本机SVG](local/delivery_R01/M02_B023_TEST_ONLY.svg)：原生POST真实输出，SHA `ee93c9666c96bd93e35de21af03902d9d6a56afeaf185360217fcee9f8a81bbb`。
- [本机PNG](local/delivery_R01/M02_B023_TEST_ONLY.png)：1124×1974，SHA `589af33393e736c44c531c9ff43b6a1df7a03154feacaacbb6786e6a874054e3`。

原POST不提供PNG，原回执png字段仍为null；PNG由独立resvg2.6.2实际渲染同一SVG生成，没有冒充原POST直接产出。PNG已完整解码、核对尺寸与三个图位中心颜色，并查看图像：三块合成色板及TEST_ONLY标签可见，原模板占位文案/透明背景保留。这是技术渲染结果，未做商业视觉验收。

初始环境无可用渲染器，本批在独立local目录安装标准resvg及Windows绑定，锁定tarball SHA256/SHA512，未全局安装或运行安装脚本。见 [render_dependencies.lock.json](render_dependencies.lock.json)。恢复脚本 [b023_install_renderer.py](../../02_代码骨架/tools/b023_install_renderer.py)已在全新目录验证，两包10个安装文件与实际使用版本逐字节一致。加载系统字体，未承诺跨设备像素完全一致或商业字体许可。

SVG、PNG及完整运行副本在公司电脑local交付，不上传含原模板原始内容的SVG或本机配置；GitHub保留代码、锁定值、脱敏审计和恢复信息。上述本机链接在GitHub网页上不直接提供文件下载。

## H—I. 两类质量与四项语义审核

每图有两个独立质量记录：PRODUCT_FIDELITY从真实PNG解码读取合成身份并逐项比较；PHOTOGRAPHY_QUALITY检查文件可完整解码、RGB及尺寸。六项结果PASS_MOCK_ONLY，不声称验证真实商品的外观、纹理、姿势或摄影质量。记录见 [quality.json](quality.json)。

原生接口要求两种role引用同一个quality_review bundle，已按原合同提供；bundle关联两份独立叶证据，各自检查与SHA保留。没有将一项整体成功拆成两项假审核，也没有用S02四项代替图片质量审核。

三个图位的facts/reference_roles/copy_separation/image_geometry各有独立文件和输入SHA，12项由原B02 review/revalidate及原check_request重新核验；不继承未经重验的旧PASS。各自身份、来源和内容在对应fixture及live scene回执中。

## J. 负向验证与完整性保护

13项主流程反例全部阻断：未知字段、缺字段、null、类型错误、审批指令、生产权限、PRD字段、原生缺图、错绑、失效图片回执、错误模板版本、质量不通过、live回执过期。另有4项标准Schema反例：嵌套未知字段、图片SHA为null、质量字段类型错误、嵌套缺少execution_records。见 [negative.json](negative.json)、[additional_schema_negative.json](additional_schema_negative.json)。

原生拒绝原因包括Photography object set mismatch、Output differs from task-bound image、Unbound photography receipt、Template metadata/version mismatch、Review lacks positive decision、RECEIPT_EXPIRED。未用Mock成功代替这些原生结果。负向测试仅使用新副本/新临时文件或明确无效参数，未修改历史数据。

最终以`local/run_R07`为准。早期Schema空prefixItems解析失败、双路径metadata缺失导致真实PRE拒绝、环境缺渲染器等均保留，后续按新副本修正并复跑，没有覆盖或隐藏失败。见 [execution_log.json](execution_log.json)。当前Python3.14.7/Pillow12.3.0，未降级；原Profile全部core与fixture pins在执行后仍匹配，环境、renderer恢复及SHA记录见 [environment_and_protection.json](environment_and_protection.json)。

## A—J汇总与下一阶段

| 项 | 限定TEST_ONLY结果 |
|---|---|
| A 合同冻结 | 通过：独立注册执行包联合合同及SHA技术冻结 |
| B PrdPrefill | NOT_APPLICABLE_VERIFIED，仅本范围 |
| C POST输入 | 3张独立合成图及回执通过 |
| D PRE | 3次原生成功 |
| E POST | 1次原生处理3图成功 |
| F SVG | 原生输出通过 |
| G PNG | 独立标准渲染器导出通过 |
| H 图片质量 | 6项PASS_MOCK_ONLY |
| I 语义审核 | 12项独立证据重验通过 |
| J 负向 | 13+4项全部正确拒绝 |

原始SHA、B01—B02.2、R01接口、M09、main均保持原状。代码仅新增本批合成输入/合同/受限策略/编排及渲染恢复工具，没有更改生产默认入口或原生算法。历史保护、自审核、文件SHA分别见history_protection/review/file_sha256。

**当前具备开展下一阶段真实任务接入方案评估的技术基础，尚不具备直接执行真实生产的条件。** 下一阶段需真实商品事实、真实参考素材用途、真实商品保真/摄影质量审核、文案及视觉验收、模型调用授权和生产放行依据；本批的空素材集合、商品不出镜及合成图结果不替代这些要求。

本批经对应测试和自审核后提交独立分支，不修改main、不强推。最终远端SHA以Git实际核对记录为准。production_authorized=false和NOT_AUTHORIZED继续有效。
