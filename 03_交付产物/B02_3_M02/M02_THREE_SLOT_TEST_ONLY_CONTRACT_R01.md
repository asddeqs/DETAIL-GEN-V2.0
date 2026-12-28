# M02_THREE_SLOT_TEST_ONLY_CONTRACT_R01

范围：M02_T01 / MOCK_TEST / GENERATED_TEST_ONLY / scene-photo-1、2、3。依据：[负责人正式决议R02](负责人正式决议_R02.md)。本文件为联合合同说明，不是历史V1 Schema或通用生产Schema。

合同由四部分共同组成，不能只凭JSON Schema通过授权执行：

1. 同名`.schema.json`：完整注册执行包的封闭字段集合、类型、显式null、三图位数组形状。
2. `b023_execution.scope_check`：M02/Mock/图位顺序、无PRD字段及来源、空审批指令、零真实素材消费、禁止生产授权。
3. 原生Reader、Profile/Plan及guard检查：实际文件SHA、身份/引用/模板版本、严格几何、冻结请求、图片回执及质量角色关系。
4. Owner决议、原生锁定SHA、新合同及策略源码SHA：登记进新Profile，R01 live receipt消费前复核，过期或输入/源码变化即失效。

本R01针对当前注册执行包，Schema字段集合从复用的M02原生输入及D03新增POST定义编译并固定；不宣称允许任意M02生产任务。每个已声明字段均必填，无额外可选字段；只有Schema明确type=null的字段可为null（如sku_id、无父图依赖），缺失与null不等价；对象unknown字段拒绝，数组数量及位置固定。新字段/新范围须新版本，不自动扩展。

| 输入/规则 | 验证输出 | 原生/新增依据 |
|---|---|---|
| Task、商品、group/run/task/module/photo身份 | 三图独立Task/Run，group一致 | 原check_task_prerequisites、bound_photo_task；新范围过滤 |
| Binding来源、Task/request引用 | 字节SHA和内容一致 | 原task_context/check_request；Profile pin核验 |
| Manifest、TaskData、TextMapping | R04模板/三个image对象/叶子文字绑定有效 | 原prepare/resolve/pointer；同时提供Reader绝对path/SHA及V2_ROOT相对引用 |
| 八槽、Projection、scene输入/快照 | 槽/角色/顺序/精确image_box一致，scene verify | 原prompt_slots/check_request/scene_gate |
| 四项语义证据 | 每图四份独立机器PASS且输入SHA有效 | 原B02 review/revalidate，原check_request；不得替代摄影质量审核 |
| POST图片 | 三张独立PNG、SHA、任务身份、用途/请求/执行回执绑定 | D03新合成数据；原check_commercial_photos/check_current_photo_request |
| PRODUCT_FIDELITY | 读取PNG内合成任务身份并与声明身份逐项比较 | 新合成夹具检查器，PASS_MOCK_ONLY，不代表真实商品外观保真 |
| PHOTOGRAPHY_QUALITY | PNG真实解码、RGB、尺寸符合图位 | 新文件质量检查器，PASS_MOCK_ONLY，不代表真实摄影视觉质量 |
| 两项质量结果消费 | 两份独立结果文件；原接口要求的共同bundle含两个独立结果 | 原guard要求receipt.quality_review与两种role source相同；独立叶证据仍分别保留 |
| PRE | 无photos，实际原compile_task→prepare | 返回原生PRE_PHOTOGRAPHY_NOT_SENT回执，不调用模型 |
| POST | 3图、MOCK_TEST用途、独立source_task/run、质量证据 | 原compile_task(stage=post)→prepare，生成SVG |
| PNG | 原SVG完整解码渲染，尺寸及三色图位验证 | 独立resvg2.6.2；不冒充原POST自带PNG |

逐字段JSON路径及函数族见`field_native_mapping.json`。原始源码、模板、Validator、场景规则和本机输入pin清单见`source_locks.json`；冻结SHA见`contract_freeze.json`。既有基础数据不覆盖，只在新隔离副本中补齐双路径metadata与各图独立run，并让原B02算法重验受影响语义证据。

PrdPrefill在PRE和POST包均实际通过联合合同之后，才可签发NOT_APPLICABLE_VERIFIED。母模板原始身份36542952…保留，脱敏件没有替代原件；通用R01检查保留。新策略仅接受已签发live回执的PASS，及prdprefill专用的范围内NOT_APPLICABLE_VERIFIED；旧Plan及五条历史Issue不修改，新的只读TEST_ONLY Plan由有效证据计算执行条件。所有production_authorized恒false，approval_status恒NOT_AUTHORIZED。

本文及JSON/代码的技术冻结是本批TEST_ONLY范围的实现和自审核，不授予正式生产架构发布或真实商品验收权限。
