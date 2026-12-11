# MAIN-C03-R04 独立审核报告

结论：**REVIEW_BLOCKED**。有 1 项 P2 阻断发现：新增异常摘要会把 Playwright 自身的超时标记为 `timeout=false`。本结论只针对本次最小诊断增强，不推翻已有组件历史审核，也不授权任何运行。

审核者为新建独立审查代理，**未参与 R03 开发**。审查对象固定为提交 `efc03c27ab51479892e907c392547277eb76f949`，父基线为 `724e013979b31cd21c10562ca12a2851a52acce6`。仅审核以下两文件及 `03_交付产物/MAIN_C03_R03_DIAGNOSTICS` 的 R03 证据：

- `02_代码骨架/src/ecommerce_visual/adapters/legacy/main/c03_browser_render.py`
- `02_代码骨架/tests/adapter/test_main_c03.py`

审查做了固定提交 diff、AST/原字节/SHA、日志与报告关联检查，以及纯 helper 和实际 Playwright 异常类的对象夹具检查。**没有重跑 48+48，没有启动 Edge、真实 renderer、MAIN-GEN、create_png_pipeline、PNG、状态 API、对账或重试，没有创建运行授权。** 未重审 C03 完整架构及 C01/C02 历史组件；仅比较本次改动是否保留既有语句/算法。

补充执行数量：**3 个纯 helper 夹具**（Python 内建超时、Playwright 超时、安装中断标记）和 **1 项异常类型继承检查**；这些不计入 R03 原有 48+48，也不是浏览器测试。

## 逐项判定

| 项目 | 判定 | 证据与边界 |
|---|---|---|
| PARAMETER_DIAGNOSTICS | PASS（汇总摘要范围） | renderer 128–138、210–219、596–606：摘要使用实际传入 evaluate 的 `[svg, expected_dom]`，SVG 已去掉 XML 声明，大小与 SHA 基于其 UTF-8 字节；语义 JSON 明示 `SEMANTIC_JSON_NOT_WIRE_PAYLOAD`，没有冒称协议字节。只输出长度、SHA 和固定标签，不输出 SVG、素材、字体或图片 Base64、私人路径。**未实现每张图片/每个字体的原始二进制、Base64 文本大小或两者分项 SHA；这些值不能从现有总量直接认定，也不属于本 PASS 的覆盖范围。** |
| STAGE_TIMING | PASS（可观测范围） | 194–208、545–566、595–609：Python 准备、set_content、INSTALL evaluate、DOM 校验与资源等待各自有标签；共享阶段 deadline 未重置，诊断日志与摘要消耗原 deadline。传输/上下文分项均为 null，不冒充测量值。host duration 是聚合等待，JS performance.now 是浏览器标记时钟，不能相减推导传输。取消/失败有结束事件；Playwright 超时分类缺陷列入下方阻断项。 |
| PAGE_EVENT_CAPTURE | PASS（脱敏、有限记录范围） | 223–277、592：Console、PageError、导航、close、crash 在文档安装前注册；内容按长度/SHA/固定错误分类保留，既不输出原始 Console 消息，也不能称完整原文留存。readyState/body_present 在 INSTALL 自身执行内获取；未到 JS 首标记即保持未知，不额外 evaluate 预热上下文。导航事件与错误文本中的 `CONTEXT_DESTROYED_REPORTED` 区分；前者不能证明上下文销毁。host elapsed/sequence 可关联本地 await 区间，不能证明事件在浏览器内部恰好属于同一阶段；没有独立的协议上下文销毁事件。普通事件最多 128 条，丢弃计数可见，不能宣称无损采集。 |
| INSTALL_MARKERS | PASS（最后观察标记范围） | 314–349：start、parse/import/signature_compare/dom_init/append 的 begin/end 及 complete 位置符合执行顺序，complete 只在 append 成功后。移除标记行后 INSTALL 与父基线逐字一致。异常会中断后续标记，不会仅靠 `last_install_step` 判定业务成功。`last_install_step` 是最后观察到的标记，可以是 `import.begin`；其前的 `parse.end` 才是最后已观察到的完成阶段。纯夹具已验证这种中断形态；字段本身不等于 last_completed_stage，丢事件时也不能将缺失标记当未发生。 |
| CANCELLATION_HANDLING | **BLOCKED** | 173–185 的 `timeout` 只检查 Python 内建 TimeoutError，误标 Playwright 自身 TimeoutError，见 R04-DIAG-01。194–208 的 bare raise 保持 helper 原异常对象、cause 和取消传播；649–665 的既有清理与主异常规则未改。未发现因新增诊断把取消返回成成功的路径，但错误超时分类使本项不通过。 |
| ORIGINAL_RENDER_PRESERVATION | PASS | 除 `_render` 外，父基线所有既有顶层函数 AST 均未变，包括 `_cleanup`；Profile AST 未变。INSTALL 去标记后与父基线相同；diff 中 `_render` 仅增加诊断/标签及同 deadline 的 observe 路径，原启动调用、DOM/字体/图片/几何/截图/清理语句与顺序保留。没有增加 page.evaluate 探针、服务或 IPC。计时增加观测开销，不能称新旧耗时无差异。 |
| TEST_EVIDENCE | PASS（所记录范围） | Normal 与 -O 各 48 条唯一 ID、48 条 ok，23 新增+25 受影响，失败/错误/跳过均 0，模式字段分别 0/1。公开 log/json 与本地 release 原件逐字节一致，报告前后源码 pin 匹配固定 commit，解释器 SHA 匹配，runner SHA 匹配封存命令回执；9 条 SHA 清单、ZIP CRC/内部原件与 sidecar 验证通过。**这不代表新缺陷已有测试覆盖**：现有 331–349 只覆盖 asyncio/builtin 超时与 CancelledError，缺实际 Playwright TimeoutError 类型。未重跑完整测试。 |
| SOURCE_INTEGRITY | PASS | 两源码工作树字节等于固定 Git blob，前后 SHA 等于 SOURCE_CHANGESET，工作树 clean；基线到目标仅两实现文件+12 个 R03 证据文件变化，未发现其他源码变更。 |
| GITHUB_INTEGRITY | PASS（只读远端核验） | 协调代理实际 `git -c http.sslBackend=openssl ls-remote origin refs/heads/codex/main-c03-r03-diagnostics` 回执精确返回目标 SHA，等于本地 HEAD。独立审查者读取原回执并核对其目标/分支/输出。远端读取由协调代理完成；代码裁决由本独立审查者作出，未用开发自述替代源码审查。脱敏回执摘要与原回执 SHA 见 GITHUB_INTEGRITY.json。 |

## 阻断发现 R04-DIAG-01

**严重程度：P2。位置：renderer `error_summary` 第 183 行；相关测试缺口：test_main_c03.py 第 331–349 行。**

`timeout` 目前为 `isinstance(exc, TimeoutError)`。在本次锁定解释器/依赖环境中，`playwright.async_api.TimeoutError` 的实际类型为 `playwright._impl._errors.TimeoutError`，继承 `playwright._impl._errors.Error`，不继承 Python 内建 `TimeoutError`。

纯异常夹具把 `PlaywrightTimeoutError('Page.set_content: Timeout 10000ms exceeded.')` 直接交给本提交的 `error_summary`，得到：

```json
{"type":"TimeoutError","known_error":"UNCLASSIFIED","cancelled":false,"timeout":false}
```

相同 helper 对 Python 内建 TimeoutError 则给出 `timeout=true`。这里实际存在两类不同超时，但日志只保留无模块类名，且把前者明确标为非超时。文档安装中的 Playwright 自带 timeout 可以早于/独立于外层 asyncio 超时触发，因此这不是仅理论上的类型差异。它会误导本批重点排查的超时/取消来源；未发现该新增摘要改变原渲染返回或既有异常映射。

**最小修复范围**：只调整这两个已授权文件中的诊断异常分类和对应纯异常测试。识别 Python 与 Playwright 两类超时，避免同名类型丢失来源；对可证明的来源使用固定标签，不从模糊文本推断实测原因。补充实际 Playwright TimeoutError 对象的纯 helper 用例，同时保留 builtin timeout、CancelledError、原异常对象/cause、清理异常和脱敏回归。不得因此改变原 Profile/预算、启动真实浏览器、扩大生产链路或更新运行授权。本审查未修改实现。

## 证据说明与最终边界

`INDEPENDENT_CHECKS.json` 是本审查的独立静态核验及小范围复现结果。`REVIEW_DECISION.json` 是机器判定。公开材料仅有仓库相对路径、分支、固定 SHA、合成夹具标签；本地解释器、工作树、命令绝对路径及协调原回执保留于 LOCAL_PRIVATE。

本轮结果为 **REVIEW_BLOCKED**；不能将 R03 的 48/48、诊断样例、语义摘要或本审核解释为真实 Edge 兼容性、MAIN 技术运行、P01 最终通过或新 Grant。真实集成未执行，EDGE_COMPATIBILITY 仍为 UNDETERMINED，P01_FINAL 仍为 BLOCKED。
