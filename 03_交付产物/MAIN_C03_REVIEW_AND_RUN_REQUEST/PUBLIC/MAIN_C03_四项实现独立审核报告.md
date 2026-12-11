# MAIN C03 四项实现独立审核报告

裁决：**REVIEW_PASS**。在下面限定的代码与证据范围内，未发现须修复后才能继续申请技术联调的缺陷。本裁决不是浏览器运行、PNG生成、正式路由或商品生产批准。

审核者是独立审核代理，未参与 C03 开发；本裁决由审核者独立作出。开发代理只负责后续封存和 Git，不代替本审核者裁决。

固定代码提交：`357647fba5025df51625b4b5d8fb09a84574b16c`。

比较基线：`76eabb2404981a03d3fbb9d4322ffaebf81a31da`。

## 范围与方法

只审核四项实现差异，以及证明其行为所必需的冻结调用边界：

| 实现文件（相对仓库根） | 审核范围 |
| --- | --- |
| `02_代码骨架/src/ecommerce_visual/adapters/legacy/main/c03_browser_render.py` | 原始 Playwright renderer 的允许差异、版本/SHA、资源/字体/稳定帧、关闭与临时目录边界 |
| `02_代码骨架/src/ecommerce_visual/production/candidates/main_c03.py` | 唯一入口、Grant/审查/请求绑定、单根装配、现有状态门禁与原生 Job、PNG 后验和清理 |
| `02_代码骨架/tests/adapter/test_main_c03.py` | 本批 37 项测试的实际覆盖与限制 |
| `.gitattributes` | 只追加上述三个文件的字节保护规则；附加空行和注释无行为改变 |

提交另含同批 `03_交付产物/MAIN_C03_IMPLEMENTATION/` 文档与证据，共 17 个 Git 路径；其中实现/配置只有上述四项。工作树字节与固定提交相同，工作树干净。基线到固定提交没有修改 C01/C02、原始核心源码或正式路由。

已核负责人记录：方案 A，复用原始 MAIN Playwright。**取消动态命令行沙箱审计是明确批准的保障差异，不列作缺陷。** `chromium_sandbox=True`、固定 Edge .61 EXE SHA、实际版本检查及原生 Job 归属仍须保留。回执明确写 `NOT_PERFORMED_C03_OWNER_APPROVED`，未声称与旧命令行审计等价。

只读检查源码、提交差异、开发申请、SOURCE_CHANGESET、ACTUAL_SOURCE_ASSEMBLY、负责人授权及 Normal/Optimized 原始与公开证据。必要阅读冻结模块只为验证被调用函数的实际语义，未重审 C01/C02 已通过的 17 项、历史 Profile、20+21 性能或全工程。

## 关键判断与代码定位

以下行号均对应上述固定提交；下表的 PASS 是静态实现/组件边界判断，不是引擎集成 PASS。

| 检查 | 判断与依据 |
| --- | --- |
| 默认无 Grant 拒绝 | PASS。`main_c03.py:109-151,248`：先要求外部 SHA 固定的 Grant；缺省在任何 Store/worker 操作前拒绝。MAIN/MAIN-01 身份、技术范围、生产 false、最大一次、重试零均严格比较值和类型。 |
| 单次授权及独立审查绑定 | PASS。`main_c03.py:119-150`：有时区、当前有效且不超过 30 分钟；绑定 runner/renderer SHA、完整八件源码 SHA、36 字段 Profile 与其 SHA、请求 SHA、解释器/依赖锁、既有素材批准；独立 REVIEW_PASS 必须绑定同一 Commit、engine_id 和两个源码 SHA。已有 Store ID/anchor 由冻结 `RunStateStore.bind_runtime_grant` 核对。 |
| 请求与素材 | PASS。`main_c03.py:95-106,251-255,266-268`：请求摘要覆盖身份、配置、素材身份/SHA、文案、文件名、各独立根、解释器/依赖锁和 C03 代码/Profile；复用冻结输入与既有技术素材纯校验，随后原始管线再次校验模板/字体/文案/摄影字节。 |
| 原子 RUNNING 与不盲重试 | PASS。`main_c03.py:249-250,269-276,293`：绑定既有 Store 后核可用性，以 `_with_run_gate` 包围实际执行。冻结 `main_edge61_bridge.py:264-293` 和 `main_edge61_state.py:171-209` 证明 reserve 事务提交 RUNNING 先于 operation；失败写 UNKNOWN，状态写失败时已提交 RUNNING 仍阻止重试。C03 不 create/reconcile/reset Store，不解除或重提旧 UNKNOWN。 |
| 路径、SourceSet 与原件保护 | PASS。`main_c03.py:36-92,256-265`：绝对本地路径、拒绝上跳/重解析/个人 User Data，与受保护根隔离；先核八件原始 pins，再按固定列表复制七份原件及候选 renderer；独占新根用排他创建。已有部分根不修复，额外导入文件不接受，原件不覆盖。原始根的其他支撑文件不复制、不导入。 |
| 单根导入与环境 | PASS。`main_c03.py:175-193,205-209,257-261`：worker 用 `-I -B`，根目录只能有八件源码，逐件 SHA/重解析检查；仅插入这一根，检查 modules 命名空间与八件 spec 源位置，执行后再核源码/已加载引擎模块来源。解释器/浏览器 SHA、固定 Python/Pillow/FreeType/RAQM 和 Playwright 版本有对应核对。源码装配不是引擎集成验证。 |
| 固定原生 Job，无 observer | PASS。`main_c03.py:275-276`：只有一次冻结 `run_worker` 调用，显式 `observation=None`，固定 90/5 秒预算和既有审计持久化回调；未调用 C02 `process_edge61`、`load_contract` 或观测服务。冻结 Job 在恢复 worker 前完成归属，退出/后代清理由原生 Job 证明。 |
| 退出前不删 TEMP | PASS。`c03_browser_render.py:313-332,349-352,444-455`：renderer 只关自身 context/driver，不枚举全局进程、不删 profile；profile 显式建于本次 Run 根。`main_c03.py:277-292`：删除只位于 `_with_job_evidence` 的成功后验回调内，冻结 helper 在 Job 已验证为空、NORMAL 且 returncode=0 后才调用它。执行/回执/后验失败均保留 Run TEMP。 |
| 仅删除本 Run 新建目录 | PASS。`main_c03.py:230-241,262-273,286`：根由父入口排他新建，记录设备/文件身份；删除前复核根身份、子项重解析和最终身份。删除路径来自父入口闭包，不来自 worker 回执。检查/删除失败抛错，保留未解决状态；不按进程名清理。 |
| PNG、同次身份与防覆盖 | PASS。`main_c03.py:210-220,274,278-284`：worker 实际 PNG 完整解码；父入口核同次 Task/请求/目标、环境/源 pins、渲染/稳定帧证据及内存/磁盘/renderer SHA、CRC、尺寸与解码标志，再核漂移。复用原始 `functions.create_png_pipeline` 与 `png_output.save_rendered_png`，保留原无覆盖发布；前置已有目标即拒绝，失败不删已发布产物来重试。 |
| 实际 Edge 版本与沙箱启动 | PASS。`c03_browser_render.py:34-49,176-192,371-382`：36 字段只有 profile_id、.61 版本和 EXE SHA 三项改变。Playwright launch 调用 AST 与原始件完全一致，包含 `chromium_sandbox=True`；实际 `context.browser.version` 必须匹配固定 .61，CDP 版本信息保留在同次日志。 |
| 资源、字体、DOM 与稳定帧 | PASS。与经原始 SHA 约束的比较基准核对，14 个成熟函数 AST 全部相同；`c03_browser_render.py:384-432` 保留外部资源拒绝、字体加载/实际字形证据、图片 decode、DOM/几何、两帧一致、截图前后稳定及 PNG 解码。 |
| 架构与业务隔离 | PASS。实现只位于 MAIN 候选目录及一个 MAIN 测试文件；未增加 observer、常驻服务、Contract、Bridge、DB、调度器或独立 Profile/Manifest 文件。一次 stdin/stdout 请求/回执沿用既有隔离 worker 方式。未改正式路由。 |

## 测试证据及其边界

开发方已执行的 Normal 37/37 和 Python `-O` 37/37：测试 ID 集合相同，无失败、错误或跳过，四项源码前后 SHA 一致。公开结果所载原始 SHA 与本地 `final2_normal.json` / `final2_optimized.json` 字节匹配。该批包含无 observer 的无害 Python Job 成功、失败、超时和自有句柄边界；本审核没有重跑整套，也没有重跑原生 Job。

本审核另独立执行 Normal 30/30、`-O` 30/30 静态/纯函数检查：固定提交/工作树与四项范围、字节 SHA、仅三项 Profile 差异、14 个成熟函数/launch AST、worker 仅编译、不调用 C02/调和入口、原始测试证据一致性；并补充现有测试未单列的 Review Commit/runner/renderer 错配、外部 Grant SHA 篡改、source_pins 篡改、Profile 布尔类型替换、未来/超长窗口、非十六进制请求 SHA 的拒绝。

补充授权样例均为临时、明确 TEST_ONLY 的准入纯函数夹具，从未交给 run_c03、Store、worker 或真实资源；执行后已自动清理。没有产生真实运行批准。

PNG 组件用例只有内存拒绝样例，**不是成功 PNG、实际解码、浏览器渲染或落盘证据**。装配记录和导入来源测试只证明文件集合/导入边界，**不是 create_png_pipeline 的引擎集成通过**。真实 Edge .61 启动、同次资源/字体/稳定帧、完整输出及 Job 行为还须以单独批准的一次真实技术联调证明。

本审核未启动 Edge，未调用 create_png_pipeline，未生成 PNG，未打开任何运行 Store，未改变旧 UNKNOWN，未安装或改变环境，未修改仓库源码或正式路由。

## 裁决与后续边界

阻断发现 0 项；须修复发现 0 项。无代码修复要求。

`REVIEW_DECISION.json` 提供以后新运行 Grant 所需的 engine_id、固定 code_commit、runner_sha256、renderer_sha256。只有取得新的单次负责人运行 Grant、明确新 Task/Run 与技术素材新用途、既有 Store/anchor 和独立输出目录后，才可依固定实现申请/执行技术联调。

当前 `EDGE_COMPATIBILITY=UNDETERMINED`、`P01_FINAL=BLOCKED`；本次 REVIEW_PASS 不修改上述状态，不批准旧 UNKNOWN 重试，也不代表商品生产或视觉验收。
