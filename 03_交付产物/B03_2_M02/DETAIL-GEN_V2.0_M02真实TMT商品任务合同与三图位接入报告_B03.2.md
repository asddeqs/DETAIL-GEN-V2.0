# DETAIL-GEN V2.0 M02 真实 TMT 商品任务合同与三图位接入报告 B03.2

日期：2026-12-11（Asia/Shanghai）。
分支：codex/b03-2-m02-real-contract。
基线：07b4eb3d0a553294a6f91f5cb16b66bd3cc440e9（B03.1），已重新核对GitHub远端一致。
范围：TMT_WARM_KNEE / M02_T01 / REAL_TASK只读候选。生产授权NOT_AUTHORIZED，production_authorized=false，execution_allowed=false。

## 1. 本批明确结论

| 交付问题 | 实际结论 | 证据 |
|---|---|---|
| 真实商品合同是否建立 | 已建立独立技术合同候选，含封闭Schema；未标记为正式原生或通用生产合同 | M02_REAL_TASK_READ_ONLY_CONTRACT_R01_CANDIDATE.md及.schema.json |
| 四图用途是否完整绑定 | 四图目录、SHA、职责与既有固定测试许可已完整绑定；不等于每个R06图位都消费四图，也未扩大许可 | data/binding.json fixed_reference_catalog |
| 三图位精确几何 | 三个image_box/clip均与所选R06原SVG精确相等，通过只读检查；没有容差 | 三个data/projection_scene-photo-*.json、readonly_plan_final.audit.json |
| PRD来源是否明确 | 五个候选字段已明确JSON来源、pointer及拟消费阶段；真实PRE/POST的PRD适用性仍UNVERIFIED，不签N/A | data/prd_lineage.json |
| 18项审核 | 18项独立待办全部建立；真实审核完成0/18，批准0/18；没有自动PASS | data/review_todos.json |
| 只读计划条件 | 已实际构建并验证独立RealCandidatePlanR01 | 状态READ_ONLY_VALIDATED_EXECUTION_BLOCKED |
| 生产条件 | 不具备；模板执行确认、原生完整执行合同、真实Registry/路由、PRD及真实质量审核仍阻断 | 计划execution_blockers |

本批不调用真实模型、不发送生图请求、不执行真实PRE/POST、不生成商品生产图片、不做正式商品审批。没有修改旧RuntimeProfile/TaskPlan、receipt R01或原生算法；没有修改M09、main、历史SHA及旧交付。

## 2. 实际实现及合同边界

新增代码：

- 02_代码骨架/src/ecommerce_visual/production/detail/m02_real_candidate_r01.py：只读候选校验、不可变候选计划、会话新鲜性检查。
- 02_代码骨架/tools/b032_prepare.py：复用B03.1来源，生成仅本批新数据和显式定义的候选Schema，不从样本推断通用合同。
- 02_代码骨架/tools/b032_validate.py：运行只读验证并导出别名化审计，记录源码/输入/模板/环境SHA。
- 02_代码骨架/tests/service/test_b032_real_candidate.py：独立正向及负向测试。

复用原receipt的sha/digest、RuntimeProfile的不可变数据工具和PowerShell Test-Json。没有重写编译、摄影、准备或审批逻辑。数据结构采用受控根＋工程相对路径，绝对设备路径只在忽略的local/device.json中映射。

合同规则逐项说明见 [合同候选](M02_REAL_TASK_READ_ONLY_CONTRACT_R01_CANDIDATE.md)，机器规则见 [.schema.json](M02_REAL_TASK_READ_ONLY_CONTRACT_R01_CANDIDATE.schema.json)，与原生消费函数对应关系见 [contract_rule_mapping.json](contract_rule_mapping.json)。所有对象递归拒绝未知字段；R01每个定义字段均必填，没有隐含可省略字段。SKU必须显式null；未确认规格/成分在specification_fields空对象中保持缺失。请求/图片/执行回执和审核者等未产生内容必须显式null，审批指令必须空数组。

本次建立的是独立REAL_TASK只读数据接入视图，不是原生compile_task.py可直接执行的输入，也没有让既有MOCK_TEST RuntimeProfile接受真实商品。正式原生转换/执行合同、新Profile或生产入口需后续独立版本及审核，不由本候选自动发布。

## 3. 真实原件复用与商品身份

直接读取B03.1工作树03_交付产物/B03_1_M02/local中的既有原字节，不重新制作或覆盖商品主档、锁、结构、位置覆盖、四图或R06历史资料。来源及原始SHA继续以B03.1 [sources.json](../B03_1_M02/sources.json)和[real_photo_index.json](../B03_1_M02/real_photo_index.json)为准；本验证器另固定两份B03.1来源/历史索引的SHA，不能由调用者替换成自制账本。

商品固定TMT_WARM_KNEE、黑色，SKU=null；主档DRAFT和规格/成分未确认状态保留。固定许可仅允许已确认的测试参考职责，不是生产批准。四图为：

| 资产 | SHA256 | 职责 |
|---|---|---|
| AST-929bee13-183c-478a-b168-d6e372138382 | 8b14a537cee5048e93d5575b876cb88588cecb3be95c63e25de79c7f46eadd33 | 穿戴全长比例、上下口、正前织区 |
| AST-5ac58bed-568c-5906-b389-a2ec0a4574a9 | 417c405553a7c64766f0bbd5a2ae53ca865669d5be666404515f0430b4d5905e | 离腿正面细密织纹、椭圆织区 |
| AST-e9395902-a2cd-5b4c-bd42-a16ca3a7309c | 13302c8026447b796ca85fbe356565afd7e417a4fc355026c489ffa153e06c1d | 可见侧前弯膝透视及对应结构 |
| AST-b53fdb4a-a2e5-4d2a-b0b6-8527e7c3aeb7 | f304f3d1b69ec3c88dc1fb1afa78dd555039f72dc98ab6613443a97242630773 | 仅黑色颜色与明暗，禁止结构职责 |

校验实际重读文件SHA及图片可解码性，逐项核对锁中的资产/角色/来源。不从图像推断同SKU、纤维成分或性能。肤色定结构、黑色只定颜色；中央连续细密针织、上收口贴肤内侧硅胶与未见细节不猜画规则仍由原结构/覆盖来源提供。

## 4. 原模板来源及几何适配

从08_迁移包_R01.zip按已知M02成员定向读取、与包内原始清单核验EXACT_COPY、大小及SHA，未改模板。不是全盘搜索。

| 原件 | SHA256 | 字节 | 本批用途 |
|---|---|---|---|
| M02-T01_三场景测试_R06/M02_T01_R06候选.svg | d2a473a245205032fe453128fd8187d9f264125aa6e262565fde95f44b5bd623 | 19,259,074 | 真实历史任务的只读模板候选；未获执行确认 |
| M02-T01_SVG设计还原_R04/空白模板.svg | e52ee186bfb1078ef6c4bfed231177f4742030fba65f99e002f8721e0e0581c6 | 11,020,692 | 与B02.3相同原件，仅作版本对照 |
| R06/实际文字BBox.json | 6a99524a6b2ab5e9d05d43231aa80c64dd6e83bbc504886f1a18ed6dc0fd2f03 | 1,344 | 冻结的历史文字测量依据，非本次重新测量 |

完整ZIP成员路径见 [template_sources.json](template_sources.json)，原字节仅保存在本批local/templates，不上传原模板及其内嵌照片。

R06画布1124×1944；B02.3空白R04画布1124×1974。所谓坐标冲突实际是两个不同SHA版本混用，本批通过显式绑定R06原件与逐对象读取解决只读候选中的冲突，没有把R04改成R06或覆盖任何旧模板。

| 对象 | R06 image_box及clip_box | B02.3 R04对照 | 本批精确检查 |
|---|---|---|---|
| scene-photo-1 | [0,536,556,808] | [0,555,556,810] | PASS，仅坐标/clip |
| scene-photo-2 | [568,536,556,808] | [568,555,556,810] | PASS，仅坐标/clip |
| scene-photo-3 | [0,1356,1124,588] | [0,1377,1124,597] | PASS，仅坐标/clip |

保持xMidYMid slice，核对父图层clip-path及对应rect。文字排除区分别为[438.7,1292.7,90.6,29.6]、[1006.7,1292.7,90.6,29.6]、[1006.7,1892.7,90.6,29.6]，来自锁定的历史文字BBox加SVG 0.6px描边。安全区候选为clip区域减对应排除区，不擅自追加百分比安全边框或几何容差。

**文字测量没有重新运行，产品语义安全区没有获批。** 两者状态分别为HISTORICAL_PINNED_NOT_RERENDERED和CANDIDATE_NOT_APPROVED。模板更换、文字/字体变化或新实图裁切必须重新验证。三个坐标通过不等于模板批准或真实成图通过。

## 5. 新身份、完整引用及历史保护

新候选身份为task=TMT_M02_B032_CANDIDATE_R01，run=B032_READ_ONLY_RUN_R01，group=TMT_M02_B032_READ_ONLY_GROUP_R01，module=M02_T01。这些只用于本批只读计划，不继承R06运行授权。

| 顺序/对象 | 原任务/场景 | 动作及历史状态 |
|---|---|---|
| 1 / scene-photo-1 | M02_T01_R06_A / HOME_MORNING_WARDROBE | 原步行动作/手持衣物逐字保留；NOT_FULL_PASS，待人工 |
| 2 / scene-photo-2 | M02_T01_R06_B / HOME_OPEN_WINDOW | 原近腿承重、远腿屈起及开窗动作逐字保留；NOT_FULL_PASS，待人工 |
| 3 / scene-photo-3 | M02_T01_R06_C / HOME_LOW_STORAGE | 原髋前倾伸手收纳动作逐字保留；PASS_INITIAL_PENDING_HUMAN |

每图位原输入、原审核、原5项参考的次序、SHA、角色及资产身份都与B03.1核验索引比较，共15项历史引用。完整动作在[data/task.json](data/task.json)，没有退回早期办公/蹲起草案，也没有重新编写完整Prompt。

四图事实目录与每图位“实际参考顺序”分别保存，不强行把每个R06图位改成固定四图。R06中的取景、动作、旧生成图光色参考只作为历史用途研究，逐项写HISTORICAL_SCOPE_EVALUATION_ONLY、UNVERIFIED_NOT_TRANSFERRED；不能作为当前请求许可或商品事实。其中R06 C采用的结构图与固定四图之一不是同一张，继续保留实际SHA，执行时需核验其适用职责，不静默替换。

引用DAG：原件/模板→task→三Projection/lineage/18待办→binding→manifest→packet。各层均含来源SHA，所有重复task/run/group/product/module身份严格相等，消除循环引用。request_ref、execution_records、output_image均为null，未伪造POST返回或用途批准。

## 6. PRD字段血缘与审核待办

[data/prd_lineage.json](data/prd_lineage.json)明确五项来源：商品身份/sku/黑色分别取product.json相应pointer；结构规则取有效结构/rules；硅胶位置取覆盖/rule。每项同时声明结构准备及PRE_PLANNED、POST_PLANNED。

结构准备已验证这些JSON字段可读取、可追溯。真实PRE/POST未执行，完整实际字段消费尚未闭合，因此两阶段仍NOT_EXECUTED_APPLICABILITY_UNVERIFIED；prd_sources=[]不表示通用链无PRD依赖。not_applicable_verified=false，不继承MOCK豁免，也不移除Common/Reader/母模板等历史检查或扩大M09专用审批。

[data/review_todos.json](data/review_todos.json)包含三图位各自PRODUCT_FIDELITY、PHOTOGRAPHY_QUALITY、facts、reference_roles、copy_separation、image_geometry：18项全部建立，完成0、批准0。每项绑定新task和模板SHA，审核者/证据/返回图SHA为空。Schema拒绝人为把状态填PASS或继承旧批准。后续真实审核必须有独立输入、来源、任务和输出SHA证据，四项语义检查不能替代两项图片质量审核。

## 7. 实际只读计划、验证与失效机制

最终审计见 [readonly_plan_final.audit.json](readonly_plan_final.audit.json)。商品/SKU、五字段来源、四图职责/原SHA、15项历史引用、三图位精确几何已实际核验。

状态是READ_ONLY_VALIDATED_EXECUTION_BLOCKED。它与原生完整合同通过、原RuntimeProfile接受、真实PRE/POST可执行、生产授权是不同状态；本批没有声称原RuntimeProfile/TaskPlan已支持REAL_TASK。

计划只在创建它的会话内、最长300秒内可验证；使用时重算所有观察文件SHA。源码、Schema、packet、依赖或输入变化失效；JSON审计及人工构造对象不能导入为有效会话。导出审计只留追溯记录，其成功状态不是永久凭证，也不是生产审批。合同Schema和B03.1索引另有固定SHA，调用者不能换成宽松Schema取得通过。

六项执行阻断继续存在：

1. PRDPREFILL_REAL_APPLICABILITY_UNVERIFIED：真实阶段依赖未闭合。
2. REAL_NATIVE_EXECUTION_CONTRACT_UNVERIFIED：本候选不是正式原生执行payload。
3. REAL_REGISTRY_ROUTING_UNVERIFIED：未接入真实权威Registry/路由并执行其当前任务验证。
4. TEMPLATE_EXECUTION_NOT_CONFIRMED：R06模板只读候选；文字/语义安全区待重新验证。
5. REAL_REVIEWS_PENDING_18：真实六项独立审核尚未执行。
6. PRODUCTION_NOT_AUTHORIZED：本批明确禁止生产。

原生五类历史Issue、BLOCKED及NOT_AUTHORIZED没有删除或改写。原生Validator、scene_gate和PRE/POST代码均保持原成果；本批没有重复运行已通过的独立原生依赖探针。

## 8. 测试、审核与版本交付

独立测试最终27/27通过，日志SHA及范围见 [tests.json](tests.json)。覆盖正向计划、错商品/补造SKU/缺失/null/类型/递归未知字段、错run、0.001坐标误差、错clip、参考乱序/职责变化、历史动作改变、PRD指针或豁免改变、越权生产/审批、伪造PASS、错模板/SHA、过期/输入变化、伪造计划，以及调用者自行放宽Schema。

首次Schema调用因PowerShell控制台编码处理中文JSON而阻断；原Test-Json文件诊断通过，修复为显式UTF-8后验证成功，没有放宽Schema。初期24项、补充26项及最终27项测试记录均在本机local保留。代码自审与敏感值检查见review.json，不冒充外部或负责人生产审核。

修改只涉及新增候选代码/测试/本批交付及两项忽略/换行规则。原始模板、照片、本机配置、负向副本及原始商业资料不上传。仅为本批新代码/JSON/文档固定LF，并核对暂存字节SHA，避免Windows检出漂移。Git核对回执保存在local/github_delivery_verified.json，最终聊天同步给出本地/远端一致的Commit SHA。

## 9. 下一阶段与验收标准

第一步应审核真实原生执行合同及R06模板候选的适用性，确认真实Registry/受控路由和各阶段PRD消费；不是直接发送真实请求。标准：来源原件/版本/SHA完整、真实任务合同字段与原生函数逐项一致、PRD适用性有独立依据、模板/文字区/产品安全区明确，越权继续阻断。

之后才考虑独立只读Profile/TaskPlan适配及新范围的验证回执：既有只读候选可供输入研究，但不得改成MOCK逃过限制。标准：新原生任务绑定与独立合同实际验证通过；回执绑定当前全部输入/源码/模板并可失效；全部执行阻断有真实解决依据。

真实图片、六项审核及真实执行需要后续单独授权和验收。当前可以继续进行真实任务只读计划研究与合同完善；不能进入真实模型、原生PRE/POST或正式生产。本批按候选只读开发目标完成，生产权限继续NOT_AUTHORIZED。

交付前另提交一条仅清除新增验证器空行末空格的维护记录，保留首提交历史；规则/Schema/候选数据不变，并按新源码SHA实际重建最终只读审计。此前release审计保留作前一源码字节版本证据。
