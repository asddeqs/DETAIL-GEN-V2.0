# R08-E Edge .61独立兼容合同设计 R01

性质：只做设计，等待负责人批准后开发。本文件不是正式运行合同，不宣布兼容通过。

## 决策生效

EDGE_DOWNGRADE=CANCELLED；EDGE_TARGET_VERSION=158.0.4370.61；EDGE_COMPATIBILITY=UNDETERMINED；P01_FINAL=BLOCKED。负责人当前决定取代历史安装.45的计划，停止准备该安装窗口，不再把.45当作兼容失败后的自动恢复方案。A原备份、两份MSI和全部安装/回退资料保留，旧报告不覆盖或改写。本轮没有安装、浏览器启动、引擎调用或PNG。

## 已核对的真实接口与限制

- `src/ecommerce_visual/adapters/legacy/main/runtime_binding.py:RuntimeBinding(root, python, source_pins, interpreter_sha256, browser, browser_sha256, profile_json, provenance, version=...)` 的 `verify()` 接受显式八项source_pins，并检查源码、解释器、EXE和环境。它不强制调用B1固定SOURCE_PINS，因此独立且获批的源码版本可用新manifest传入，既有适配器不必修改。此处的provenance只是调用方字符串，不是审批系统；新合同层必须另外验证固定manifest和批准引用。
- 旧 `postprocess_bridge.process(binding, *, identity, expected_product_id, pipeline_config, photo_identity, image_bytes, image_sha256, texts, filename, timeout=180)` 已隔离子进程导入，并复用原 `functions.create_png_pipeline`，但WORKER回传摘要未包含完整字体、SVG/帧和实际运行版本证据。外层subprocess.run超时只记录子进程超时，不能据此证明所有浏览器后代已清理。不能把旧接口静态能力写成新要求已满足。
- 原 `browser_render.py` 的 `_PROFILE` 为36字段，输入等值校验、EXE SHA和实际运行版本校验均严格；冻结原件对.61不直接准入。不是普通外部JSON变更即可兼容。

## 独立版本方案

拟议 engine_id=MAIN-GEN-EDGE61-C01，version=0.1.0-candidate；contract_id=MAIN-EDGE61-CONTRACT-C01；profile_id=G2-06-A-EDGE61-C01。它是原MAIN-GEN的独立候选派生版本，不把未修改原版冒称支持.61。

批准后在独立engine根建立八项版本快照：七项逐字节沿用已核验原件，唯独候选 `modules/browser_render.py` 的_PROFILE常量中profile_id/browser_version/browser_sha256三值变更；原渲染算法和所有安全检查保持，其他33字段逐值保留。原文件和原Profile仍在冻结目录，不覆盖。快照来自原始运行件，禁止取portable_review；八项必须来自同一受控版本树，不做动态混装或sys.modules替换。

单独的profile.json须与该候选源码内36字段一一匹配；多字段、少字段、类型不符、未知版本、其他字段漂移均拒绝。新EXE目标pin为a650903e4105d1524e5e71aa19a38879699a803e9393bb60be5a5238c5ed85bd，路径保持当前系统msedge.exe；当前文件签名Valid。实际运行版本仍必须在本次真实浏览器会话读取，不以FileVersion代替。

八项快照是八项源码集合这一既有约束所需，并非重写七项成熟能力。新manifest记录原件来源Ref/SHA/版本、新版本每文件SHA、父版本和允许的三字段差异、Profile文件SHA、解释器/依赖锁Ref/SHA、浏览器版本/EXE SHA/签名要求、审批Ref/SHA和版本。新renderer/manifest尚未开发，SHA必须留未产生状态，不能用旧SHA批准新内容；发布审核后由调用方固定manifest SHA，不能自证信任。

## 最小运行接入

新增候选contract层验证独立版本、审批与manifest固定SHA，构造既有RuntimeBinding并调用verify，保持旧适配器不变；不能修改B1的SOURCE_PINS来装入新版本，也不能用空provenance代替批准依据。

独立候选bridge派生既有P01参数/worker协议，继承TaskIdentity MAIN/MAIN-01、商品/素材SHA、模板和文本身份检查，不另建身份组件。实际子进程执行候选版本的api/functions，仍通过create_png_pipeline执行原图片、文字、合成、浏览器和PNG保存链，不实现替代renderer。为什么新bridge必需：同一真实调用需完整回传原render_result中的实际版本、driver/CDP信息、字体使用/文本框、DOM/SVG稳定、帧和退出证据；旧bridge摘要丢失这些字段。不得通过替换WORKER字符串、猴子补丁或修改旧P01实现获得证据。

子进程使用-I -B，源码pin在import前和结束后核验；api/functions/modules来源须属于独立runtime根。正常导入路径绑定允许，禁止sys.modules赋值/替换、全局hook或从另一个源码树拼装模块。数据root_bindings与代码runtime_root分离，MAIN-01模板、字体及R07技术文案/摄影输入继续按原Ref/SHA/用途批准绑定，不复制成另一套商品事实。

独立supervisor在Windows创建并验证本次worker专属Job对象；拟采用挂起创建worker→成功分配Job→恢复执行，确保其Playwright/node/浏览器后代均在Job内。分配失败、嵌套Job限制或权限不足则阻断，不降级为全局PID杀进程。正常路径优先原引擎finally退出；超时先请求协作清理，截止后仅清理本Job拥有的测试进程。测试须证明PID+创建时间、Job成员和退出状态；不能清理既有Edge/WebView2或其他用户会话。新监督代码不在本批实现。

## 运行身份与版本安全

执行前核对EXE SHA及微软有效签名，启动后读取同次浏览器实际版本并严格比对.61，必要时同时保留原CDP版本证据；结束后重算EXE SHA/签名、八项源码和Profile SHA，防止运行间更新漂移。任何不一致保留失败证据并阻断。既有Profile版本、SHA、字体/资源准入、sandbox、禁外网、SVG稳定、超时和PNG防覆盖全部保留，不能降低检查来制造兼容。

不更改Windows/Edge更新策略，不冻结服务或关闭防护。若公司浏览器后来升级或同版本EXE SHA变化，则暂停并提交新目标合同审批；不降级浏览器、不自动更新pins。源文件完整性检查不能被夸大为对并发更新的原子保护，窗口中的稳定性不明时不执行。

每次测试独立Task/Run、输出目录和临时用户目录，不读个人User Data。超时后即使已有PNG落盘也不能直接重试；先以UNKNOWN_EXECUTION保留真实状态、检查产物/回执身份与Job清理，再人工对账。不能删除产物/阻断记录来制造PASS。

## 审批与执行分段

本批只提交设计、最小文件清单和验收计划。负责人需批准：候选版本快照及三字段变更范围、三个候选薄接口/进程监督、两份新测试、manifest审批信任链和真实技术集成的授权阶段。批准前不创建任何候选.py、运行profile.json、manifest或空实现。

后续先隔离开发和新边界组件normal/-O测试，再根据明确授权安排真实技术后处理集成。R08-C的历史安装窗口不再准备；未来仅按兼容测试的当前实际系统安全、相关占用和版本稳定条件判定是否可测，不将管理员用户名或历史进程数当作通行证。待重命名队列等尚未解释的安全影响也不因取消降级而自动解除。

组件通过、候选真实集成通过、真实商品生产和正式交付分别记录。真实商品生图不在本轮或技术集成默认授权内；最终生产路由与P01_FINAL变更必须另经完整审核。本设计不改变DETAIL/M09/Registry/Schema/ApprovalStore等合同。
