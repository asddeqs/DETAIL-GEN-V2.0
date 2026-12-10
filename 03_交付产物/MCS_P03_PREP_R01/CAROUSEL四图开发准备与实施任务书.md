# MCS-P03-PREP-R01 CAROUSEL 四图独立调度开发准备

日期：2026-12-10。只读核对代码/既有资料并新增准备文档；没有实现调度器、执行测试或调用生图。独立文档分支codex/mcs-p03-prep-r01，基于743ee2d；公司主工作树在其他开发任务中，未切换/覆盖。

P01_FINAL=BLOCKED；P01 R04=AWAITING_PROVIDER；P02=NOT_STARTED。准备材料可审核，不表示P03正式开发或真实生产通过。

## 当前四图实际入口

当前V2中可调用的是身份/快照候选函数，不存在已绑定的四图执行门面。四图模板与业务资料在已知迁移包，不能把资料目录写成执行入口：

|图位|真实资料位置（08_迁移包_R01.zip内）|当前能证明的能力|
|---|---|---|
|CAR-01|assets/MAIN_V1/MAIN-GEN/templates/carousel/CAR-01.svg；business/carousel/CAR-01/BUSINESS_BRIEF.md|已有模板/对象身份、材质暖护草案；不是任务runner|
|CAR-02|同上CAR-02路径|已有模板；业务草案中床边双膝与局部结构两个方向尚有差异|
|CAR-03|同上CAR-03路径|已有独立模板、业务草案；具体表达须依商品已批准图位资料|
|CAR-04|同上CAR-04路径|已有独立模板；阅读居家草案，模板本身不固定人物/场景|

模板完整前缀为assets/MAIN_V1/MAIN-GEN/；模板版本G1-03-R01，metadata为READY_FOR_REVIEW、UNFILLED_NOT_FOR_PRODUCTION。真实object_id是mg-car-0n-photo/headline/subline/canvas-logo。不能因布局已可用而自动扩大为所有商品的正式准入模板。

历史HX57四图资料位置是portable_review/VISUAL_RULES/runs/主图轮播SKU_R03/HX57/CAROUSEL-01～04/{scene_input.json,actual_request.json,visual_QA_expected.json}。它们只有审阅用途；不执行脱敏件。

本次读取显示：四图scene_input共用task_id=HX57_GLOBAL_VISUAL_R01_TECH，均无run_id；actual_request只有prompt、referenced_image_paths、transparent_background；没有独立Task/Run回传合同。四个Prompt哈希不同、场景有差异，但不代表四次真实调用/回传已建立。QA期望均待确认，generation_authorized=false、formal_release=false。

HX57历史表达分别为：CAR-01沙发侧面穿戴；CAR-02商品上口/织纹细节；CAR-03沙发阅读穿戴；CAR-04离腿平铺完整商品。与TMT旧brief的图位内容不同，不能跨商品照搬。CAROUSEL-0n到CAR-0n只作来源别名映射，不冒充Task ID。

## 已核实可复用接口（真实签名）

源码：02_代码骨架/src/ecommerce_visual/production/candidates/mcs_identity.py，源提交2deb883，现有分支已包含。

|接口|真实签名/输入|已有作用|不具备的作用|
|---|---|---|---|
|TaskIdentity|TaskIdentity(product_id, task_id, run_id, module, slot, sku_id=None)|CAROUSEL模块及CAR-01～04图位验证|不是商品/素材/审批验真|
|validate_batch|validate_batch(identities)|Task、Run、商品/模块/SKU/slot重复拒绝|不要求恰好四图；不限制同一商品；不调度|
|freeze_candidate|freeze_candidate(identity, inputs)|JSON快照与内容SHA，复制输入|不验证Prompt、场景、素材、READY；不授予生图权限|
|FrozenTask.read|read(self)|检查快照SHA并解析身份|不是持久化检查点/恢复控制器|
|verify_return_identity|verify_return_identity(frozen, returned)|完整身份及frozen_sha256关联|明确host_authenticated=false、production_status=BLOCKED；不是宿主真实性或QA通过|

既有tests/unit/test_mcs_identity.py的test_four_independent_carousel_slots只证明身份重复拒绝与另一快照仍可读，不是四个真实任务调度/中断恢复测试。沿用原normal/-O各5项历史组件通过记录，本轮不重跑。

### R03实际调度器核对结果

当前V2 production相关实现仅含mcs_identity及DETAIL环境/门禁模块；定向文件名及代码接口检查未找到已接入R03调度器。迁移包索引的R03命中多为模块修订/审核资料，不能用目录名“主图轮播SKU_R03”冒充公共R03调度器。

因此R03路径、版本、拥有者和真实调用签名=尚未定位（INTERFACE_UNRESOLVED）。本报告不编造submit/run/resume签名，也不据此断言其他工程中不存在R03。正式实现前须提供实际代码路径、版本/commit、源码SHA、函数签名、异常/检查点格式和许可范围；优先验证复用，避免再建一套已有调度器。

### 后处理边界

现有MAIN-GEN functions.py:create_composer/create_png_pipeline属于可复用技术后处理入口；真实运行件仍由P01交接。当前P01 postprocess_bridge.process明确只接受MAIN/MAIN-01，不能原样调用CAROUSEL，也不能删除保护判断强行共用。CAROUSEL适配须另行批准薄封装，成熟引擎不重写。

## 已有与缺失清单

|已有，保留|缺失或待核实|
|---|---|
|身份、重复身份拒绝、冻结、回传关联候选组件|四图同商品、图位齐全校验；独立Task/Run/Prompt及授权输入绑定|
|四模板与photo/headline/subline对象|各商品模板准入、独立素材Ref/SHA/用途权限及场景/构图正式绑定|
|不同图位的历史Prompt/参考及场景资料|真实编译输入输出、请求/回传身份、宿主验真、实际单图QA|
|成熟MAIN-GEN技术后处理与现有测试资产|CAROUSEL独立调用边界；原始运行件/完整配置缺口仍属P01|
|已有简单身份测试|真实调度、失败隔离、持久化检查点、断点恢复、幂等及竞争控制|
|每图可以描述独立内容|有序交付、重复摄影/最终成品检测、缺图阻断及Manifest身份关联|

## 下一批最小实施任务书（待负责人批准）

### G0：公共调度接口定位与复用裁决

先完成R03接口交接，不改代码。若R03已有调度/存储/续跑则只做CAROUSEL映射；若确无可用实现，须负责人明确批准有限范围候选runner，不能将“本轮未找到”自动当作重建授权。只做合成执行器组件时可独立于P01开发；真实后处理集成仍依赖P01及后续CAROUSEL调用授权。P02未开始，不能伪称生图前半链已接通。

### G1：四任务薄编排

候选新增02_代码骨架/src/ecommerce_visual/production/candidates/carousel_runner.py；如需适配已确认R03，再新增adapters/legacy/carousel/r03_bridge.py。两者不是同时必需，选取复用最小实现；不修改mcs_identity.py，不创建新TaskIdentity。

预检必须是同一商品、module=CAROUSEL、无隐式SKU、CAR-01～04恰好各一张；然后调用validate_batch。每图独立TaskIdentity、FrozenTask、Prompt/参考/场景/构图Ref-SHA-版本、模板身份、请求、回传和QA。共同的产品资料可引用同一权威记录，不能共用最终成品或复制MAIN成品作摄影参考。

任务输入合法性与候选调度状态分开；局部缺字段/图位授权问题标记对应图失败，其他已合法独立任务仍可执行；批次身份结构不合法则执行前阻断整批。用户主动取消要停止所属批次新调度，不当成普通单图故障继续偷偷执行。

### G2：检查点和恢复

优先复用R03的已有检查点实现。仅在确有缺口且获授权时新增production/candidates/carousel_checkpoint.py。采用独立候选存储格式，不修改正式Schema/Registry；至少记录batch/product/slot/task/run、冻结SHA、阶段、事件序号、请求/回传引用、输出路径/SHA、QA状态、错误码及重试血缘。持久化完整且验证后才确认阶段完成；原子发布检查点，保留前一版本，限制写入目录且不覆盖陌生文件。

明确的候选运行状态：PENDING、RUNNING、SUCCEEDED、FAILED、UNKNOWN_EXECUTION、CANCELLED；这是调度候选状态，不替代COMPONENT_PASS/INTEGRATION_PASS/REAL_PRODUCTION_PASS/DELIVERY_PASS验收状态。

成功图恢复必须重新核对冻结输入、输出SHA及QA关联；不能只看checkpoint里的SUCCEEDED。输入变化必须生成新修订/快照，旧成功结果不得静默复用。Task保持逻辑任务身份；真正重试用新的Run ID，生成包含新Run ID的新FrozenTask；旧run、快照和证据保留。不能在旧冻结身份中直接修改Run ID，也不能将同一Task的多次尝试同时放进validate_batch。

在外部请求已发出而回执未落盘的断点，先标记UNKNOWN_EXECUTION，凭原请求关联查询/对账；不能自动重发图像生成请求。没有宿主幂等或查询能力时维持该图BLOCKED，不声称exactly-once。失败恢复只重试确定失败阶段及其下游，不自动重做已有合法摄影。

每slot原子占有执行租约/锁或复用R03等价机制，防双恢复进程重复派发；失效锁回收需可审计，不凭时间随意重跑不明外部请求。

### G3：有序交付与重复检测

候选新增production/candidates/carousel_delivery.py；若已有可复用Manifest能力则只补CAROUSEL映射。完成顺序可以不同，但交付固定CAR-01、02、03、04，保留历史别名字段和真实Task/Run。缺一张或QA未批准只能提供明确PARTIAL状态，不能DELIVERY_PASS。

比较每图原摄影字节SHA与最终PNG SHA；同一摄影换文案也要触发复用检查。不同编码但视觉相同的图不能靠SHA不同宣称已排除重复，可加入感知相似提示并经视觉QA裁决，不能凭未校准阈值自动宣布合格。模板布局相同不是成品重复。

摄影参考核对来源、素材角色/用途及派生血缘，明确拒绝MAIN最终合成品冒充轮播摄影素材；不为此擅自新增Registry枚举。每图QA、请求、回传、模板及输出SHA必须与身份关联，verify_return_identity通过后仍需独立宿主真实性校验。

### 最小测试文件（仅新边界）

- tests/service/test_carousel_runner.py：身份齐全、分图执行、失败隔离及取消。
- tests/service/test_carousel_checkpoint.py：恢复、篡改、未知外部状态、双恢复互斥；若复用R03则只测适配边界。
- tests/service/test_carousel_delivery.py：固定排序、缺图、QA/身份错绑、摄影/成品重复和MAIN来源误用。

不改成熟引擎、P01既有适配器、DETAIL、M09或正式路由；不为准备阶段创建空实现文件。

## 四图失败隔离测试方案与验收标准

|情景|注入位置|必须观察到的结果|
|---|---|---|
|正常四图乱序完成|合成执行器04→01→03→02|四个独立调用和回传；交付排序01→02→03→04|
|CAR-02输入/参考权限失败|预检|02有明确错误码且不调用执行器；合法的01/03/04独立执行|
|CAR-02运行抛异常|执行器|02失败，其他三图完成；异常与该图Task/Run关联，不吞掉|
|CAR-02回传串到CAR-03|身份校验|02拒收RETURN_IDENTITY_MISMATCH；03自身正确回传不受影响|
|CAR-02后处理失败|合成/落盘边界|不覆盖其他图；保留02摄影回执供后处理恢复，不重新生图|
|执行器失联/超时|外部调用|02进入UNKNOWN_EXECUTION；其他图可独立推进，对账前不重发02|
|主动取消|批次控制|停止该批次后续派发；保留已有输出及检查点，不冒充单图失败继续|
|缺QA/QA错绑|交付|可保留成功文件，禁止整批DELIVERY_PASS|

上述错误码除现有TaskError外均为下一批需明确制定的候选错误体系，不冒充当前已实现返回。

## 断点续跑验收标准

1. 01/03/04成功、02确定失败后终止进程；新进程恢复仅执行02失败阶段，已有三图执行计数不增加。
2. 在检查点写入前后、请求发送前后、回传落盘前后、PNG发布前后分别注入崩溃；每个窗口有确定状态或UNKNOWN_EXECUTION，不丢证据、不盲目重发。
3. 检查点截断、SHA错、版本不识别、跨商品/图位、输出丢失或被改、QA串绑均明确阻断对应恢复；不能删除问题记录制造通过。
4. 两个恢复进程竞争同一slot只允许一个派发；锁冲突和陈旧锁处置有记录。重复回传幂等且不重复发布；矛盾回传保留为冲突待核。
5. 重新输入不同Prompt/参考/场景/SHA时不得继续使用旧快照；新Run与新快照、旧Run血缘可追溯。
6. 成功判断同时检查身份、源引用/冻结、真实回执、输出完整性/尺寸/SHA和QA；有序Manifest四图齐全才可判交付通过。
7. normal/-O运行新边界测试，结果一致；不复制或重跑不受影响的历史引擎全套测试来扩充数量。

## 放行与版本管理

负责人首先批准G0范围并指定R03实际拥有者/源码；随后批准G1～G3最小文件集合和状态/恢复策略。批准后独立codex开发分支实施，逐批记录文件前后SHA、来源、测试与commit；精确添加、测试通过后push并核对远端SHA，不夹带其他任务提交。

本轮只准备并提交文档证据，不执行组件测试、真实调度、生图或真实交付。候选合成执行器验证未来只能COMPONENT_PASS；接入真实R03/宿主/后处理后才评估INTEGRATION_PASS；真实商品及最终交付分别验收。P01资料等待与P02未启动状态保持，不由本任务解除。
