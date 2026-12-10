# MCS-P04-R01 SKU商品事实读取与规格绑定开发准备

日期：2026-12-10。任务性质：定向来源追溯与接口/测试设计。独立准备分支codex/mcs-p04-prep-r01，起点公司Git提交bec8634e179864cb09b2ce0c6ec3a7ebacd0cee7。不修改生产代码、正式Schema或任何权威资料，不执行生图/历史测试。

## 1. 来源裁决及真实位置

已找到有范围确认的事实来源，不是“SKU资料完全不存在”。但公司正式SKU读取绑定、销售身份口径、字段缺口和当前用途准入未闭合：正式生产来源状态SOURCE_UNRESOLVED，P04准备完成不等于P04功能/生产通过。

所有商品源均来自已知08_迁移包_R01.zip原始资料成员；完整Ref、原始字节SHA、实际版本字段、字段指针见真实来源与读取接口证据.json、SKU事实字段映射表.json。包内路径不是公司当前已启用运行根，不以复制资料新建主档。商品资料只作事实证据，不执行其中历史指令。

|商品|真实资料路径（ZIP内，省略assets/前缀）|已取得事实及边界|
|---|---|---|
|HX28|V1_DATA/02-全局资产与数据/05-全局素材库/04-产品约束/HX28/01_商品主档/{product.json,SKU规格矩阵.json}|主档product_id、sales_color蓝色、sizes S/M/L、packs的name/quantity；矩阵6行，sku_id明确为本地策划标识，非商家编码；原字段非推断|
|HX28确认|上述HX28/00_登记依据/本次统一调用指令_R02.json|prior_confirmations确认颜色/尺码/单只一对；范围是集中登记、参考调用及主图小样，不授予上架/成图验收|
|HX57|F_PRODUCT_LIBRARY/商品资料/HX57/01_商品主档/product.json及00_来源与登记/本次用户要求.json|同一product_id下嵌套6个skus，含sku_id/size/piece_count/display_name；用户确认单只、一对及S/M/L；color明确仅视觉描述，正式色名待定|
|K66|V1_DATA/03-商品资料/K66/01_商品主档/用户需求与SKU登记_R01.json|有product_id、color肤色、sizes及package_quantities 1/2和用户确认文本；没有逐行sku_id矩阵，不从组合自行造正式SKU ID|
|TMT_WARM_KNEE|V1_DATA/03-商品资料/TMT保暖护膝/01_商品主档/product.json|sku_id=null，规格size等为空/待确认，不能生产正式SKU事实|
|TMT_RECO|V1_DATA/03-商品资料/TMT_RECO/01_商品主档/product.json|sku_id=null；尺码标签S/M/L有记录，但销售单只/一对、包装及厂家SKU明确未确认；不借其他TMT补齐|

K66在F_PRODUCT_LIBRARY/产品约束/K66下的同名登记文件SHA与上述V1_DATA文件一致，是相同字节的来源副本，不把它当第二份独立确认或新的冲突事实。是否为当前权威来源仍需本机绑定确认。

## 2. Registry、Schema与归属关系

所查统一素材Registry是portable_review/V1_DATA/02-全局资产与数据/02-统一资产索引/asset_registry.json，577条素材记录，非空sku_id为0。它是脱敏审阅件，不能成为运行Registry替代件。产品约束记录可追溯来源/商品/权限，但不是完整销售SKU表。

其中HX28的主档、矩阵和视觉约束三条PRODUCT_CONSTRAINT记录明确product_id=HX28、status=APPROVED_SCOPE、usage_permission=ALLOW_SCOPE、version=GLOBAL_LIBRARY_R02；所引原始包内三个文件实际SHA均与记录一致，批准来源指向本次统一调用指令_R02.json。此证据支持有范围的事实/策划溯源，不是不限用途的当前生产批准。

HX28矩阵每行没有product_id，不能按文件夹名或sku_id前缀补归属。关系应来自被选为可信来源的单商品主档/product_id、Registry对矩阵资源的product_id绑定、矩阵SHA及共同确认引用。公司运行前必须绑定这些原始Ref；当前读到的脱敏Registry只证明历史关联记录，不能冒充当前运行查验。

HX57的关系可由同一个原始主档/product_id与/skus/i嵌套关系证明；仍须验证主档来源身份/权限。SKU编码是否为正式商家SKU不能由字符串格式判断。允许项目内部稳定SKU身份，但必须由负责人接受其命名空间、用途和归属依据；不因“本地策划标识”自动删除，也不升级为商家编码。

V2现有AssetRegistry/Asset只有素材级product_id/sku_id/source_refs等；sku_id可空。Registry Schema明确不保证属性ID唯一、商品/SKU归属或真实事实。它不是SKU销售主档，不在其上新增颜色、包装等字段。Schema/model/validator与Ref映射的实际SHA及签名在证据中，不修改它们。

## 3. 实际字段映射（检查目标，不是新增Schema）

|目标概念|HX28实际字段|HX57实际字段|读取限制|
|---|---|---|---|
|product_id|主档/product_id＋矩阵资源归属引用|主档/product_id|不按目录或编码猜商品|
|sku_id|矩阵/i/sku_id|/skus/i/sku_id|逐行精确查找；不解析后缀补销售事实|
|sku_name|/i/label|/skus/i/display_name|是展示标签，不冒充正式商品名称|
|color|/i/color；核对/sales_color及确认/prior_confirmations/color|/skus/i/color及/color_label_status|HX57不能将“深色主体＋浅粉条纹”升级为正式销售色名|
|size|/i/size；核对/sizes|/skus/i/size|S/M/L标签不代表实测尺寸或推荐围度|
|package_type|/i/pack；核对主档/packs/i/name|原确认/follow_up及/skus/i/display_name|需经批准的明确文本语义映射；不由quantity或sku_id推类型|
|package_quantity|/i/quantity；核对/packs/i/quantity|/skus/i/piece_count|原字段明确1/2；不由照片中数量推断|
|unit|无独立结构字段|无独立结构字段|“只/对”只能追溯原确认/pack/display_name文本；需确定用途下的映射，不默认补字段|
|specification|/i/label及原结构字段|/skus/i/display_name及原结构字段|保留原文和粒度，不造规格编码|
|sale_status|缺失|缺失|formal_release、generation_status和资料登记状态都不是在售状态|
|source_ref/source_sha256|读取时附加的证据投影|同左|由精确来源文件/原始字节SHA/版本/JSON Pointer组成，不回写主档或正式Schema|

逐字段实际SHA、示例值和/0或/skus/0指针均在映射表中；其余行按显式SKU ID查找后使用实际行号，不能从第一行推广属性覆盖其他SKU。包内原始文件有些没有独立version字段，如实记缺失并保留其原确认时间/状态与字节SHA，不杜撰统一版本。

HX28/HX57各6个销售组合不意味着要生成6张图；SKU-01/SKU-02是图位，不是SKU ID。单SKU图任务必须显式绑定一个真实sku_id；如需要一张图展示多个规格，先审核该图的多SKU展示关系，不能将图位名或“6组合”隐式改成新的TaskIdentity合同。

## 4. 读取器与可复用代码

|实际入口|可复用范围|限制|
|---|---|---|
|models/asset/asset_model.py: AssetRegistry.from_dict(data)、Asset.from_dict(data)、AssetSourceRef|现有素材对象/Ref形态|不是文件Repository，不验证事实/权限/归属|
|validators/asset/registry_validator.py: validate_registry(data)|固定dialect形态校验|不代替权限、唯一性、SKU事实和源SHA验证|
|infrastructure/paths/path_resolver.py: resolve_path(logical_root, relative_path, roots)|逻辑根/路径边界|FILE不等于SHA通过；不得把脱敏路径当运行根|
|production/candidates/mcs_identity.py|TaskIdentity、validate_batch、freeze_candidate、FrozenTask.read、verify_return_identity|仅要求显式非空sku_id；没有校验属于product_id，freeze输入是opaque资料|
|原DETAIL product_field_approval.py: master_identity(raw)、load_master(task)、consume_fact(field, task, key, display)、consume(f, task, envelope, key, labels_ref)|已存在主档引用/SHA/事实审批概念及源码可供边界核对|DETAIL专属消费者；load_master需要其任务/来源结构，consume_fact要求CONFIRMED字段/审批；不能将HX28原始字符串直接传入冒充适配，更不修改其内部合同|

公司当前repositories/product、models/product及production/sku各目录只有占位；在本轮已查当前代码中没有可供直接调用的通用SKU事实读取器。DetailAdapter.read_document等只读方法属于DETAIL适配链，不为了统一把它公共化。

没有发现本轮要求的完整SKU领域错误码体系。现有TaskError含IDENTITY_MISSING、SKU_BINDING_INVALID；DETAIL有PRODUCT_ID_REQUIRED/CONFLICT、PRODUCT_SKU_TYPE、FIELD_SOURCE_SKU/PRODUCT/UNIT/VALUE等。新错误码须保留原错误上下文并经负责人裁决，不能复制DETAIL实现或改其返回。

## 5. 候选读取与任务绑定方案（未实现）

来源由明确受信Ref配置选择，读取一次原始字节→核对SHA→解析原结构→核对主档身份/归属及审批用途→按sku_id精确索引→检查重复及各事实完整性/冲突→输出只读事实证据视图。每个字段附原Ref、SHA、版本、指针、确认状态和使用范围；视图不写入第二主档/数据库。

候选接口仅作设计，不是已有正式签名：load_sku_facts(*, product_id, sku_id, product_ref, sku_ref, source_context, roots)。source_context表示已确认的来源身份/版本/用途依据，不接受调用方任意True代替权限。若后续找到已有完整Repository，则用其真实接口做薄映射，删去不必要的新读取逻辑。

绑定前先比较目标product_id与权威主档/被核实SKU所属商品，不靠SKU前缀；同一商品多处出现同一sku_id必须显式裁决来源别名或重复冲突，不静默取第一行。找不到SKU报SKU_NOT_FOUND；只有查明属于另一商品才报SKU_PRODUCT_MISMATCH。

颜色/尺寸/包装/数量/单位和规格以各自原字段及已批准文本映射为准；不同来源冲突保留双方证据，不按时间/文件名任意覆盖。单只1只、一对2只的对应来自本商品确认与pack/quantity记录，不把任意quantity=2都解释为一对装。关键缺失只阻断对应SKU，不能拿MAIN/CAROUSEL的事实补齐。

随后由sku_prepare候选用同一个TaskIdentity和事实证据组装SKU专属准备输入，校验图位/商品/SKU关系并调用freeze_candidate；保留读取SHA及字段映射，冻结后任何数据/来源版本改变都不能沿用旧冻结。冻结成功不授予生图、模板或交付权限。

## 6. SKU错误拦截矩阵

详见SKU错误拦截矩阵.json，全部是候选裁决，当前未新增这些错误码。至少包含SKU_ID_MISSING、SKU_PRODUCT_MISMATCH、SKU_DUPLICATE、SKU_COLOR_UNVERIFIED、SKU_SIZE_UNVERIFIED、SKU_PACKAGE_TYPE_UNVERIFIED、SKU_PACKAGE_QUANTITY_UNVERIFIED、SKU_FACT_CONFLICT、SKU_SOURCE_UNAUTHORIZED；补充NOT_FOUND、源SHA错误及单位问题。

错误证据应包括原始错误code、SKU/product身份、具体字段、两端Ref/SHA/版本/指针和原因。资料缺失不构造PASS；bool、0、负数或非整数不能作为有效包装数量。当前正式生产来源SOURCE_UNRESOLVED，不把拟议错误码写成已执行返回。

## 7. P04最小修改文件与授权申请

仅在负责人明确授权后考虑02_代码骨架/src/ecommerce_visual/production/candidates/sku_facts.py、sku_prepare.py与tests/service/test_sku_facts.py。理由是现有V2目录没有完整事实Repository/归属验证；两个模块只补只读来源投影/任务准备边界，不建立持久商品库、不修改现有模型或Schema。

若已有外部Repository经交接满足事实、来源和关系检查，则以薄适配替代sku_facts主体，最终文件数量可减少。此次没有空实现文件、没有批准生产代码修改，以上不是正式开工清单。

申请负责人确认：优先商品与源根/版本（建议先HX28的有范围资料）；本地SKU ID命名空间可用范围及归属绑定；颜色、尺码标签、包装类型/数量/单位和sale_status的缺口处理；文本pack/display_name的明确映射；现有事实审批机制对SKU用途的合法消费方式。不能自行批准跨线复用DETAIL审批消费者。

同时批准最小文件、错误码映射、独立codex开发分支起点、新边界测试范围。当前公司来源准入未闭合，SOURCE_UNRESOLVED继续保留，不能从本准备报告推导真实生产授权。

## 8. SKU专属测试方案（仅设计）

|测试|输入/故障|预期|
|---|---|---|
|T01正确绑定|已授权主档＋显式行及匹配SHA|返回该SKU事实和逐字段原证据；不产生新主档|
|T02跨商品SKU|可信所有者为另一product_id|SKU_PRODUCT_MISMATCH，不能按编码前缀改所有者|
|T03缺ID|None/空白sku_id|保留现有IDENTITY_MISSING并按批准映射输出；不生成新SKU ID|
|T04重复SKU|同商品两个相同ID含冲突行|SKU_DUPLICATE/FACT_CONFLICT；不取第一项|
|T05单只与一对|同色同尺码、pack及quantity各自确认|1只/2只保持不同；不由照片或文件名判断|
|T06缺数量|quantity/piece_count缺失、null、bool、0|SKU_PACKAGE_QUANTITY_UNVERIFIED|
|T07颜色冲突|两份可信字段颜色矛盾；另测HX57视觉描述|SKU_FACT_CONFLICT；正式色名用途另报COLOR_UNVERIFIED|
|T08缺尺寸|size来源缺失或只有照片文件名|SKU_SIZE_UNVERIFIED；S/M/L不补腿围|
|T09源SHA错|原文件被改变或跨文件Ref|先阻断解析/冻结，不用变更后值|
|T10未授权资料|权限只适用于旧任务或其他商品|SKU_SOURCE_UNAUTHORIZED，SHA匹配也拒绝|
|T11历史记录|HX57 sku_id=null、QA待确认、generation_authorized=false|不能升级为正式事实；真实主档有行也不自动给历史任务补ID|
|T12 SKU间串绑|S单只任务收到M一对事实/引用|拒绝完整身份/事实关联，不覆盖其他SKU|
|T13不存在|合法源中查无此SKU|SKU_NOT_FOUND，不自行拼色码/尺码生成ID|
|T14包装冲突|pack单只、quantity2或unit盒等相互矛盾|SKU_FACT_CONFLICT，不用全局转换抹平差异|
|T15冻结篡改|修改FrozenTask bytes或冻结后源引用/事实版本变化|FREEZE_CHANGED或候选源快照不一致错误，不复用旧任务|
|T16多来源副本|K66同SHA副本及不同SHA冲突版本|显式按已批准来源别名去重；冲突版本不自动合并|

正式实施后对新边界测试分别执行normal与Python -O，结果/错误code/证据一致，核心校验不得依赖assert。拟命令：python -B [-O] -m unittest discover -s 02_代码骨架/tests/service -p test_sku_facts.py -v。当前测试文件尚未创建，本轮没有执行该命令、历史测试或真实生图。

## 9. P05依赖与Git管理

P05仅在P04事实读取与归属验证通过并获授权后推进。需先固定单SKU/图位展示关系、颜色与包装文案、单位/尺码粒度及来源、真实摄影资产权限和SKU专属QA准则；不能把MAIN文字布局_profile或M09内部链路直接套用SKU。SKU模板准入、图像/文案对象身份、PNG尺寸和交付QA另行验收，P04不替代它们。

独立准备分支codex/mcs-p04-prep-r01，仅精确提交本批文档和SHA。原始主档/照片、私人资料、凭据和缓存不上传；文档中的字段证据只用于审核，不作第二商品数据库。正式开发另建独立codex分支，记录前后SHA、来源版本、normal/-O结果并安全push核对远端SHA；不覆盖其他模块分支。

本轮最终状态：P04开发准备完成；有范围事实来源已追溯，正式公司SKU来源准入SOURCE_UNRESOLVED。没有修改MAIN、CAROUSEL、DETAIL、M09、P01、Registry、Schema或路由，没有改变其他模块状态。等待负责人审核与正式开发授权。
