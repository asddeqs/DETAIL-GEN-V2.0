
# MAIN C03 最小链路方案

建议选择 A：沿用原始 MAIN 的 Playwright 渲染链。只改 C03 的进程边界，不继续修复或扩展 C02。负责人确认本方案和四项文件范围后直接开发，不再另开架构设计批次。

本轮只有方案，未创建C03运行代码、未启动Edge/真实引擎、未生成PNG。G3.1在写入修复代码前已被新决定替换。C01/C02和原始引擎全部冻结；C02的G3-F01作为历史候选阻断保留。

## A/B实际改动比较

| 要求 | A：原始 MAIN Playwright | B：DETAIL Edge CLI |
|---|---|---|
| 图片、文字、SVG合成 | 原始create_png_pipeline原样复用 | 可复用create_composer，但渲染/保存交接需另适配 |
| 字体真正加载 | 已有document.fonts.load/ready和CDP实际字形证据 | 原历史命令只等固定virtual-time-budget，没有逐字体确认 |
| SVG图片资源 | 已有图片decode、资源SHA及DOM核对 | 需增加资源就绪证据；等待若干毫秒不能替代decode确认 |
| Edge实际运行版本 | 已有context.browser.version和Browser.getVersion | 历史命令未记录API运行版本；须另补同次运行证据 |
| 800×800及PNG完整性 | 原有DPR/viewport、解码、保存及SHA回读 | CLI可指定window-size，但仍须验证PNG解码、DPR及真实尺寸 |
| 输出防覆盖 | 原始png_output已具备 | CLI直接写最终目标会绕过原保护，须改写入方式及发布适配 |
| 当前结构兼容 | 原始functions和PNG保存入口保持不变 | PNG保存要求真实RenderedPngResult，CLI没有现成字体/稳定帧/CDP回执，不能伪造填入 |
| 进程超时与退出 | 复用原生Job的无观测分支 | 同样需要本次Job/直接进程退出保护，历史DETAIL清理不足以直接套用 |
| 最小新实现 | 一个薄入口、一个renderer派生件、一个测试文件 | 除CLI启动还需字体/资源/版本检测及结果/发布适配，验证面更大 |

DETAIL真实成功命令已定位，不重新搜索：比较证据固定在406b0d8，源命令item为exec-808b63f6-963e-405a-aff0-305f1803451f。其关联目录Last Version为.45，缺少同次EXE SHA/CDP证据，不能据此宣称MAIN在.61上已经可用。

官方Chromium CLI说明区分截图尺寸、抓取等待和虚拟时间；这些参数本身没有提供MAIN逐字体/资源验收。[Chrome Headless CLI](https://developer.chrome.com/docs/automation-and-testing/headless-cli)。这是CLI语义参考，不是Edge .61兼容证明。

## 唯一运行链

单一入口main_c03.py → 核对Product/Task、批准请求和素材SHA → 现有RunStateStore持久化RUNNING → 现有原生Job运行一个隔离worker（observation=None） → 原始create_png_pipeline → 原始图片填充/文字填充/合成 → C03版原有Playwright渲染 → 原始PNG保存 → 父进程确认Job退出、回读PNG/SHA → COMPLETED。

异常、超时、丢失回执或清理未证明完成：保留产物和证据，现有Store记UNKNOWN_EXECUTION或保留未解决RUNNING，自动重试为0。旧R08-F Task/Run不使用、不解除；真实技术联调另用新Task/Run。

不新增Contract、Bridge、数据库、调度器、常驻服务、READY生命周期、RPC或双向观测管道。worker只用一次标准stdin请求和stdout结果；这是现有隔离调用所需的参数/回执，不增加独立IPC协议服务。

## 最小文件清单：4项

| 路径（相对仓库根） | 唯一用途 |
|---|---|
| `02_代码骨架/src/ecommerce_visual/adapters/legacy/main/c03_browser_render.py` | 从R06原始browser_render.py派生；仅改C03版本绑定和进程观测/清理边界 |
| `02_代码骨架/src/ecommerce_visual/production/candidates/main_c03.py` | 一个薄入口，直接组织既有能力、一次worker和结果验真 |
| `02_代码骨架/tests/adapter/test_main_c03.py` | 只测C03新增边界和受影响路径，Normal/-O |
| `.gitattributes` | 仅追加以上三个文件的字节保护 |

不把七份未改源码重复作为新开发文件上传。运行准备时，在独立只读运行目录中装配七份R06原件和一份C03 renderer，逐项核SHA；原件不覆盖。worker的api/functions/modules只从这一个完整八件目录导入，不通过sys.modules替换或多源码树sys.path拼接。C03 renderer在V2中只作为待装配源码，不能直接import到V2主进程。

纯输入/PNG校验、RuntimeBinding、TaskIdentity、RunStateStore和原生Job函数按固定版本复用。C03不调用C02的process_edge61、load_contract或观测服务，不使用C02 Manifest。既有模块对通用错误/JSON工具的静态依赖不形成新的运行准入层；不修改这些冻结模块。

## renderer的精确允许差异

从R06原始件出发，不从C02的ProcessObserver版本出发。图片、文字、合成、字体/DOM/资源/稳定帧、截图和PNG保存算法不重写。

1. 源码内现有36字段字面量仅变更必要的C03 profile_id、Edge .61版本和EXE SHA绑定；无新增字段、默认值、Profile类、profile.json或compatibility_manifest.json。原始/C01/C02 Profile原字节保留。
2. 保留原有Playwright启动和chromium_sandbox=True。C03候选删除PowerShell/CIM查询及其驱动/浏览器命令行采集调用；不接入ProcessObserver。
3. 不再运行旧_sandbox(rows)的动态命令行审计。**这是明确待批准的C03保障差异**：保留沙箱启动参数和本次Job归属，不能把它称为与C01/C02命令行级沙箱证明等价。运行回执明确标注该项未执行；不伪造旧检查证据。C03自己的Profile一致性、EXE SHA及实际版本检查仍保留。
4. 引擎内清理只正常关闭本次context/driver；不查询全局进程、不在进程状态未知时删profile。父入口在原生Job证明本次进程全部退出后，才清理由本次Run独占创建的TEMP根。根路径不取自未经验证的worker回执，不接触个人User Data。清理失败或未知就保留目录和未解决状态。
5. 保留同次Edge实际版本、字体/资源及SVG稳定性结果日志。RenderedPngResult中的证据来自原有实际检查，不能用CLI猜测值或模拟渲染器补齐。

独立worker在导入引擎前只设置自身TEMP/TMP到本次专用目录；不修改系统/父进程环境。原始mkdtemp可继续使用，全部临时profile都落入该Run根，父进程无需额外观测服务或传递浏览器命令行。

## 六项必要保障如何落地

| 保障 | 直接复用/实现 |
|---|---|
| Product/Task | 既有TaskIdentity及输入纯校验；Product、MAIN-01、素材和模板绑定必须与批准请求一致 |
| 素材SHA | 输入字节SHA与批准Ref/SHA双核；字体/模板/文案使用已有合法绑定 |
| 单次防重复 | 现有受保护RunStateStore和anchor，原子reserve先于worker；不创建第二套DB，不调用reconcile |
| 本次进程退出 | 冻结原生Job的observation=None分支；只管本次worker/Node/Edge后代，不按名称全局查杀 |
| PNG完整性/SHA | 原始保存链＋父进程独立解码800×800、内存/磁盘SHA和回执身份核对 |
| 防覆盖 | 原始png_output的无覆盖发布保留；运行前已有目标即拒绝，异常后不删除已发布产物来重试 |

保留现有独立MAIN环境、固定Edge .61 EXE SHA和依赖锁引用；不安装、不降级浏览器。启动前只做必要漂移核对。worker90秒、外层清理5秒沿用既有上限；不再存在READY、CIM查询或观测RPC预算。

## 一次确认后的直接执行顺序

负责人一次确认路线A、4项范围，以及上述“取消动态命令行审计、保留沙箱启动/Job归属”的明确差异后，即在当前独立C03分支开发，不另起设计批次。

Normal/-O定向覆盖：正确/错误Product与Task、素材SHA错误、批准请求篡改、重复提交和跨重启未解决状态、已有目标防覆盖、worker异常/超时及自有Job清理、PNG解码/尺寸/磁盘SHA错误、C03保留代码差异和不启动观测服务。只回归受影响的既有函数；不重跑C02 55+56和20+21观测性能。

独立审核只核这4项及必要复用边界。审核通过后提交一次新Task/Run技术运行申请，一份批准请求同时固定Git Commit、八件运行源码SHA、实际36字段参数、输入/字体/模板/文案Ref和SHA、现有Store/anchor、独立输出目录及期限。源码字段提取只用于比较，不能代替负责人批准的配置；不再另包一层Manifest或Profile。旧素材批准若仅限旧Task，需在这份新请求中明确新技术用途，不扩成商品生产授权。

获该次真实运行授权后只执行一次：真实Edge .61启动 → 实际版本 → Regular/Bold字体及资源加载 → SVG → 一张800×800技术PNG → 完整解码/磁盘SHA → 防覆盖与本次Job退出证据。失败立即保留原始原因和未解决状态，不自动重试，不自动切到CLI，不回到ProcessObserver架构。

当前EDGE_COMPATIBILITY=UNDETERMINED，P01_FINAL=BLOCKED。方案确认不等于真实运行授权，也不等于正式商品生产验收。
