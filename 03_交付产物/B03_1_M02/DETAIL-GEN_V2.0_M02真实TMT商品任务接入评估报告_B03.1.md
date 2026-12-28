# DETAIL-GEN V2.0 M02 真实 TMT 商品任务接入评估报告 B03.1

日期：2026-12-11（Asia/Shanghai）
范围：M02_T01 / TMT_WARM_KNEE / 三摄影图位 / 接入评估。
状态：ASSESSMENT_COMPLETE_WITH_BLOCKERS；production_authorized=false；NOT_AUTHORIZED。
本报告完成资料核验、候选关联与兼容性评估，不执行真实生图、商品审批、真实 PRE/POST 或生产发布。

## 1. 结论

真实商品资料已具备接入准备基础：商品主档、固定测试授权、当前结构约束、强制覆盖规则及四张固定参考图均找到精确字节，SHA 与历史锁一致。四图可解码，并已逐张查看。新增三图位候选索引和18项独立审核待办，没有把合成测试 PASS 转给真实商品。

**尚不具备新真实任务的原生执行条件。** 当前 V2 Profile/TaskPlan 和 receipt R01 为 TEST_ONLY 接口；真实任务合同、完整 Task/Binding/Manifest、真实 Registry/路由、PRD 字段血缘和新任务审核回执尚未完成。旧摄影候选模板与 B02.3 模板存在全部三图位几何差异。不能通过把真实商品改成 is_mock=true，或手改 BLOCKED，绕过这些条件。

本批评估交付通过9项独立证据测试。真实任务 TaskPlan 未构建，真实 PRE/POST 未执行，真实 SVG/PNG 未生成；未作 PRODUCT_FIDELITY 或 PHOTOGRAPHY_QUALITY 真实商品批准。生产授权继续关闭。

## 2. 基线、来源与覆盖边界

- 基线提交：523d56e58ed7b76243cd28ae47ccc1000217f60c；已核对 GitHub B02.3 同名远端分支完全一致。父提交为 B02.2 的385d08a949726d9754ae62258f1a3eab9eca69a4。
- 独立分支：codex/b03-1-m02-real-tmt-assessment。未修改 main，未合并历史分支。
- PRIORITY：桌面/08_DETAIL_TMT优先准备集_R01.zip，98,918,681字节。
- HISTORY：桌面/08_迁移包_R01.zip，5,574,871,695字节。
- 精确来源路径、原始大小、原始/包内/实算 SHA、原件或脱敏属性均在 [sources.json](sources.json)。两包完整 SHA 清单本身的 SHA 也已记录。只按商品锁、M02 历史任务与已知 SHA 定向读取，未重复全盘搜索，未声称整包已验收。
- 本批读取41个“包＋成员”记录，30个精确复制记录、11个脱敏派生记录；跨包同图会分别留出处，不把记录数当作独立素材数。脱敏件仅供关系研究，未作为可执行原件。
- 原始成员保存在本批 local/PRIORITY 与 local/HISTORY，保留包内目录及原字节；local/ 已忽略，不上传照片、原始商业资料或本机绝对路径配置。Git 交付只含工具、测试、来源索引及评估报告。
- 原生快照复用公司工程/03_交付产物/B02_3_M02/local/run_R07/local/runtime/runtime_v1；8个原生源码 SHA 与 B02.3 锁逐一相符，见 [code_native_locks.json](code_native_locks.json)。未改原生代码或历史 SHA。

S001 等编号均可在 sources.json 定位到真实压缩包成员、源逻辑根与全部 SHA。交付目录中的 local/ 是保存的原字节副本，不是新的权威来源。

## 3. 商品身份、事实与 PRD

| 项目 | 实际结果 | 来源 |
|---|---|---|
| 商品身份 | TMT_WARM_KNEE，黑色保暖护膝；主档状态 DRAFT | S001 product.json |
| SKU | null；不得补造或认定肤色与黑色同一 SKU | S001、S002 |
| 固定测试许可 | USER_CONFIRMED_LOCKED；后续测试复用该商品与四张素材既有职责，无需重复确认测试启动 | S002 12_固定测试产品.json |
| 生产许可 | 测试不等于正式上架、规格性能确认；本批没有授予生产权限 | S002 commercial_release、本批任务 |
| 规格/成分 | 尺寸、围度、重量、材质成分、型号及正式 SKU 未确认 | S001 product_specifications、S005 商品规格.md |
| 功能 | 保暖、防滑、弹性、舒适是既有方向，不构成性能测试证据 | S006 商品功能说明.md |
| 结构职责 | 肤色定结构、轮廓与织纹；黑色仅定颜色与明暗 | S001 visual_reference_policy、S003 rules |
| 特征约束 | 中央为连续细密针织区，不画独立硬垫/粗孔；硅胶点只在靠大腿的上收口贴肤内侧；未见细节不猜画 | S003、S004 |

主档 SHA：ab317d187b5346a0f662f7126914676149a068cc9ffc58836553ca13adcf12c3。
固定测试锁 SHA：9627540e7acfd3204b125eefcfa8399cf60ca61a1cf2120004d0709f828e8a67。
当前结构 SHA：8c7c787f4027a060b1e4f9b8c4ecae05476088ed9825ff04337e2c706399f8c6。
硅胶覆盖 SHA：59736faeb3e272e17447ce20aed098d6643be3b4e99d909f0d66366201f971d5。

锁→主档/结构/覆盖/四图，以及结构→三张结构参考的 SHA 均匹配，见 [source_relations.json](source_relations.json)。主档 DRAFT 不取消既有固定测试许可，也不能被该许可升级为已确认的规格或商业审批。

**PRD 结论为 UNVERIFIED_FOR_REAL_M02，不签发 NOT_APPLICABLE_VERIFIED。** 已有颜色、结构规则的直接来源是 JSON 主档/有效结构/负责人位置覆盖，不是已经验证的 PRD 字段授权。新完整真实 Task/Binding/Manifest 尚未冻结，不能仅凭旧简化输入未写 prd_field，就推定整条真实链不消费 PRD。结构准备、PRE、POST 分别列为待核验，见 [prd_field_inventory.json](prd_field_inventory.json)。历史 MAIN/CAROUSEL/SKU PRD 不直接授予 DETAIL 审批。

原生 product_field_approval.py:126–159 对 PRD 来源、母模板、锁定状态、值 SHA、身份、单位/范围及批准证据都有检查；:162–169 将相应 grant 限定于 M09。本批未扩大该范围。B02.3 E01/D01 的无 PRD 豁免明确限 M02_T01/MOCK_TEST，不能迁移到 REAL_TASK。母模板身份与缺口沿 B02.2/B02.3 保留，未再做全盘搜索。

## 4. 四张真实参考图及权限

以下均为 PRIORITY/assets/V1_DATA/ 下成员，完整路径、字节数与 asset_id 见 [real_photo_index.json](real_photo_index.json)。四图许可源均为 S002 固定测试锁，不是新生产授权。

| 来源 | 文件/尺寸 | 原始及实算 SHA256 | 允许职责 |
|---|---|---|---|
| S009 | 穿戴视觉参考/8b14…png；540×720 | 8b14a537cee5048e93d5575b876cb88588cecb3be95c63e25de79c7f46eadd33 | 可见穿戴比例、上下口、正前织区 |
| S010 | 离腿整体与手提结构参考/肤色_正面.png；540×720 | 417c405553a7c64766f0bbd5a2ae53ca865669d5be666404515f0430b4d5905e | 可见正面细密织纹及椭圆织区 |
| S011 | 弯曲腿模侧面参考/02_肤色_膝尖朝左_侧前近景.png；540×720 | 13302c8026447b796ca85fbe356565afd7e417a4fc355026c489ffa153e06c1d | 可见侧前弯膝透视和对应结构 |
| S012 | 商品事实素材/01_正面图/正面 (2).png；1448×1086 | f304f3d1b69ec3c88dc1fb1afa78dd555039f72dc98ab6613443a97242630773 | 仅黑色颜色与明暗，不提取结构 |

已检查 PNG 可解码与尺寸，并查看可见内容；不据照片推断纤维成分、性能数值、不可见结构、人物授权或同 SKU 关系。见 [visual_observations.json](visual_observations.json)。真实素材替代了接入研究中的合成色块，但没有被塞入旧合成合同冒充 MOCK 成功。

## 5. 三图位绑定候选及历史成果保护

[three_slot_binding_candidates.json](three_slot_binding_candidates.json) 为评估索引，明确 candidate_only=true。没有生成可执行真实 Binding/Manifest，没有发送请求。三图位均指向 TMT_WARM_KNEE、sku_id=null；新 task/run/group 与原生审批身份留待完整合同冻结后建立，不继承旧 run。

| 图位 | 已发现的 R06 原任务与场景 | 历史审核状态 | 接入处理 |
|---|---|---|---|
| scene-photo-1 | M02_T01_R06_A / HOME_MORNING_WARDROBE；S015 | S016 NOT_FULL_PASS，human_review=PENDING | 保留原动作/来源；不退回早期办公草案当作当前批准 |
| scene-photo-2 | M02_T01_R06_B / HOME_OPEN_WINDOW；S026 | S027 NOT_FULL_PASS，human_review=PENDING | 保留通风场景与原参考次序；新图重新审核 |
| scene-photo-3 | M02_T01_R06_C / HOME_LOW_STORAGE；S035 | S036 PASS_INITIAL_PENDING_HUMAN | 保留髋前倾收纳活动；不是正式全项通过 |

R06 A/B 商品高度初审约36%±2%和33%±2%，未达当时50–60%候选目标；C 约50%±3%，接近当时48%候选目标。它们是历史人工估计记录，非本批精确测量或新容差标准。

每图位的历史“实际参考顺序与 SHA”保留5项，共15项引用；每项图片的精确字节均从 HISTORY 清单按 SHA 定向定位并重算。关系清单自身 S017/S028/S037 是脱敏派生件，不能当原生执行原件。历史实际传入、历史候选测试许可与新任务生产许可是三个不同状态；每项都标记新任务权限未继承。

四张固定参考已形成三图位的最低参考集合提案，含明确图片身份/SHA/职责及商品约束；这不覆盖 R06 的实际选图。历史新增的动作、其他商品取景及生成图光色参考保留各自职责，不能升级为商品事实，不能因文件存在自动纳入新生产输入。production_inputs=[]。

### 模板与对象冲突

早期 L3 卡 S013/S024/S033 的模板 SHA 为319a59a1a48768b2c1949203fbce5dc59a9dd227f84d82f649e8dd0aedeb7350；B02.3 实际执行模板 SHA 为e52ee186bfb1078ef6c4bfed231177f4742030fba65f99e002f8721e0e0581c6。

| 对象 | 早期候选 x,y,w,h | B02.3 模板实读 x,y,w,h | 精确一致 |
|---|---|---|---|
| scene-photo-1 | 0,536,556,808 | 0,555,556,810 | 否 |
| scene-photo-2 | 568,536,556,808 | 568,555,556,810 | 否 |
| scene-photo-3 | 0,1356,1124,588 | 0,1377,1124,597 | 否 |

实读结果见 [template_compatibility.json](template_compatibility.json)。必须选定新任务模板版本，重新绑定 image_box、clip、安全区、文字排除区与 Projection；P02 保持精确一致，不增加容差。旧候选安全框不是新模板批准，B02.3 模板也仅提供已跑通的测试执行基线。

### POST 用途预案

每图位只在新任务合同、素材职责与输出审核满足后用于对应 M02 合成对象。预案逐项保留 image/request_ref/execution_records 空值，尚未实际返回图片；不得将原参考照片或 B02.3 色块当作新摄影成果。输出应绑定 product/SKU、task/run/group、module/photo、request、template、文件 SHA 与用途；关联审核和任何输入变化使对应旧证据失效。见各图位 post_plan。

## 6. 原生链兼容性及需新版本的合同

完整矩阵见 [compatibility.json](compatibility.json)。

| 能力 | 可复用部分 | 新真实任务的缺口/依据 |
|---|---|---|
| Native Reader、DetailAdapter、NativeReadBridge | 原生只读与 SHA 核验 | 真实根别名、主档/结构/Registry及来源重新绑定；不重写 Reader |
| RuntimeProfile / TaskPlan | 锁定输入、依赖、模板及不可变计划设计 | runtime_profile.py:234、398–399、425–426 明确要求 TEST_ONLY/MOCK_TEST；新真实范围需独立审核版本，不能改标签强通 |
| receipt_integration_r01 | 源码/Profile/Plan/输入 SHA、活会话注册、TTL和使用时再验 | :62–87、180–216 限三图位 MOCK；旧导出审计 JSON 不是可导入执行凭据；真实范围需独立回执策略版本 |
| 原生准备/编译 | m02_m04_prepare.py:147–193 已有 REAL_TASK；:205–228 校验 Projection/审核；:612–669 校验任务；原 PRE/POST 算法保留 | 完整真实 Task/Binding/Manifest/八槽/映射与真实源记录尚未建立；compile_task.py:91–99 会处理 approval_instructions，本批未调用 |
| Registry / scene_gate | 原 Validator 与 scene_gate 源码锁一致 | 新真实引用、场景、权限、撤销状态均需新回执；旧合成 Registry PASS 不可用 |
| SVG / PNG | 原 POST 与 resvg2.6.2 可保留 | 新模板几何、裁切及真实图片审核必须重新验证；本批未渲染商业输出 |

本批所复用 B02.3 runtime/engine 中不存在 当前显式任务执行入口_GLOBAL_R01.json；原生 REAL_TASK 分支 :169–193 需要它取得权威 Registry、schema 和项目根。原始商品 asset_manifest 的包内副本也是脱敏件，不能把该商品索引冒充权威 Registry。这里的缺口仅指已检查资料与当前测试运行快照，不声称公司电脑全局不存在。

**五类原阻断对新真实任务全部需要重新判定，不能继承 B02.3 的已满足结果：**

- PRDPREFILL_UNVERIFIED：新真实任务各阶段字段来源未冻结，未发新 N/A 结论。
- SCENE_GATE_UNVERIFIED：R06 旧场景可追溯；新 Task/Binding/实际请求尚未形成，未签新回执。
- V1_REGISTRY_CONTRACT_UNVERIFIED：原 Validator 可复用，但当前真实路由和权威消费记录未接入，不以商品索引派生件代替。
- OUTPUT_WRITABILITY_UNVERIFIED：未建立新真实输出根；旧测试输出目录探针不覆盖新环境。
- TASKPLAN_NATIVE_CONTRACT_UNVERIFIED：旧独立合成合同不适用于真实任务，当前 V2 计划接口仍限定 MOCK。

B02.3 的原五条 Issue/基础 BLOCKED、生产 NOT_AUTHORIZED 均未手工删除。也未重跑已通过的无关依赖探针。

## 7. 真实质量审核准备

[review_readiness.json](review_readiness.json) 建立3图位×6项=18个独立待办，全部为 PENDING_NEW_REAL_TASK_EVIDENCE，不是已通过审核。每项分别保存商品/结构/参考及模板 SHA；Task/Binding/Manifest/真实输出 SHA、审核者和证据仍空置，避免假造 PASS。

- PRODUCT_FIDELITY：对应可见面核对长度/收口/连续针织/弯膝透视/中性黑；上收口贴肤内侧硅胶位置；不混用动作/设计/光色图作事实。
- PHOTOGRAPHY_QUALITY：真实返回文件解码、尺寸/清晰度、构图、裁切/遮挡、文字安全区、三个图位独立性与输出完整性。四张参考可解码不是商业成图质量批准。
- facts：逐条绑定主档与有效约束；规格/成分/性能未确认内容不得补写。
- reference_roles：每图位真实顺序/角色/用途与请求完全一致，检查素材权限及撤销状态。
- copy_separation：图像请求与 SVG 文字职责分开，映射与文案版本独立；不拿旧整体成功替代。
- image_geometry：以所选模板实际对象精确相等检查，无容差；模板变化重新审核。

四项语义证据不能替代两项图片质量审核。任一相关输入、图片、模板、任务身份或依赖变化时重新执行受影响检查；新证据需绑定任务与完整 SHA。真实商品审核未执行，也没有把机器检查冒充人工商品审批。

## 8. 测试、变更与保护

新增：02_代码骨架/tools/b031_intake_assessment.py；02_代码骨架/tests/service/test_b031_intake_assessment.py；本批评估索引/报告；.gitignore 增加本批 local/；.gitattributes 仅为本批新增工具/测试/报告/JSON固定LF，防止Windows检出改变新证据SHA。

9项测试全部通过：损坏包成员拒绝、脱敏件不能满足原 SHA、跨商品/SKU拒绝、41项副本重算、历史锁引用精确匹配、三图位历史和空执行绑定、18项审核不继承 PASS、无执行/生产权限、8项原生锁一致。见 [test_results.json](test_results.json)。新增工具加身份检查后另生成隔离复核副本，7个确定性索引逐字节一致；原始副本没有覆盖。

首次运行因 B01.1 快照缺 scene_gate.py 中断，未执行原生链；改为复用已有 B02.3 完整快照后评估通过。失败与恢复均已记录，未把首次失败隐藏成一次成功。测试通过只表明本批评估数据和隔离约束正确，不是原生真实 TaskPlan、质量或生产通过。

未修改 Adapter/Profile/Plan/receipt R01、原生源码、历史锁/Fixtures账本、M09或其他模块。照片和历史原始材料均不进入 Git。审核与敏感信息检查记录见 review.json；Git 提交历史提供本批版本记录；推送后的本机核对回执为 local/github_delivery_verified.json（故意不纳入其自身对应的提交，避免自引用 SHA），最终聊天交付同步列出已核对的远端 SHA。

## 9. 下一阶段顺序及完成标准

| 顺序 | 工作 | 完成标准 |
|---|---|---|
| 1 | 真实来源闭环 | 从现有权威路径定向接入 Registry/路由、结构1.2.1原件；SHA精确匹配、权限及撤销状态可查；不将派生件替原件，不再盲扫 |
| 2 | 明确真实任务及模板版本 | 保留R06动作/来源和未通过项；确认本次场景与模板，冻结三图位精确几何/clip/文字区及参考次序；不足不得猜补 |
| 3 | 独立真实资料合同与PRD适用性 | 给出各字段来源/消费阶段/权限、缺失/null/未知字段规则，独立审核版本；若需要PRD则核验正式链；若拟判不适用须在新范围有完整依据，不继承MOCK豁免 |
| 4 | Task/Binding/Manifest及只读计划接入 | 三图位 product/SKU/task/run/group/object/template和全部SHA一致；原Validator/scene_gate验证通过；错绑、旧回执、错误模板、越权均阻断；生产授权仍关闭 |
| 5 | 实际输入与审核准备评估 | 新图位facts/reference_roles/copy_separation/image_geometry独立证据完整；输出用途及两项真实质量审核方案可执行；不把旧R06或合成PASS迁移 |
| 6 | 单独授权后评估真实执行 | 真实模型调用、商品审批和生产发布须后续独立授权与验收；本批不执行。SKU/规格/性能的未确认状态继续显式保留 |

最终判断：M02 已从纯合成执行验证推进到**真实 TMT 资料及历史成果可追溯的接入评估完成阶段**。可以开始下一批受限真实资料合同/路径/版本适配开发；尚不能把当前合成 TaskPlan 直接转换为真实生产计划。第一批应先闭合权威源、模板几何与真实字段合同，保护现有原生算法、固定测试许可、四图职责、R06历史任务以及B02.3完整执行证据，避免重做或覆盖。
