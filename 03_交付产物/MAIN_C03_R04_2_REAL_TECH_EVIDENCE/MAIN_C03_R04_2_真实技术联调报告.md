# MAIN-C03-R04.2 一次真实技术联调报告

结果：**FAIL，未生成PNG，已停止，自动重试0。**入口及真实MAIN-GEN后处理调用各1次；新Run持久化UNKNOWN_EXECUTION，不创建第二个Run或Grant，不解除历史UNKNOWN。

| 验收项 | 结果 |
|---|---|
| EDGE_COMPATIBILITY | UNDETERMINED：启动/CDP/真实版本通过，完整渲染未完成 |
| CANDIDATE_INTEGRATION_PASS | FAIL：document INSTALL evaluate超时 |
| PROCESS_CLEANUP_PASS | PASS，仅指原生Job最终回收VERIFIED_EMPTY；不能覆盖context.close超时 |
| BROWSER_GRACEFUL_CLOSE | FAIL：context.close超时，driver.stop完成；原始错误完整保留 |
| OUTPUT_INTEGRITY_PASS | BLOCKED_NO_OUTPUT；无PNG、尺寸/解码/SHA成功证据 |
| P01_FINAL | BLOCKED，不申请最终通过 |

固定代码`cab6cb1e37626eb7b1061092cab16e5323e76620`，独立R04.2复审报告SHA `45bdf7cb4b9b169acfd981e02552f542f3c3c5b7da6845aaf76aafdec6d22661`。实际接收的申请ID `MAIN-C03-R04.2-ONE-TECH-20261212-01`，申请SHA `27baa24d25c2d0538b9f9c1ec6af06034b4688e76dde83a8c0e4ea76456c66c1`。新Task `MCS-P01-C03-R04-2-MAIN01-TECH-20261212-01`，新Run `MCS-P01-C03-R04-2-MAIN01-TECH-RUN-20261212-01`。负责人本次明确批准后固化新Grant，SHA `b974a4144721771f787758cb69409d290b02b9ddd69561d04d807784d64e3f7e`，有效期2026-12-12T07:58:53.495624+08:00至2026-12-12T08:28:53.495624+08:00；max_runs=1、max_retries=0、正式生产=false。完整私人配置、素材Ref及Grant留在本次AUDIT目录，不上传。

运行根和输出目录沿用独立复审申请；TEMP作为容器，按既有入口要求绑定新建main-c03-*子目录，未改代码或安全门禁。申请原独立裁决字段reviewed_commit等按现有入口所需键形成数据引用绑定，保留原报告/结论/申请SHA，明确不是新审核裁决，也未覆盖原件。解释器、依赖锁、Profile、输入图片/模板/字体/文字、八源码及Task/Run请求均固定；未安装依赖、换Edge、改源码、切正式路由。

本次开始2026-12-12T07:58:53.546397+08:00，结束2026-12-12T07:59:15.976232+08:00，入口总耗时22.430秒。Edge实际版本158.0.4370.61，CDP product Edg/158.0.4370.61、protocolVersion 1.3；运行前后EXE SHA均a650903e4105d1524e5e71aa19a38879699a803e9393bb60be5a5238c5ed85bd，微软签名Valid，Playwright1.65.3门禁通过。运行前后源文件SHA保持固定，单根八文件运行件为7份批准原始源码加已审核候选renderer，未混用旧ACTUAL_SOURCE_SNAPSHOT。

## 同次文档阶段证据

| 项目 | 实测 |
|---|---:|
| expected_dom准备 | 270.004ms |
| SVG参数准备 | 100.447ms |
| set_content | 32.642ms，RETURNED |
| 参数摘要计算 | 828.581ms |
| INSTALL evaluate入口剩余共享预算 | 9136.830ms |
| INSTALL evaluate聚合等待 | 9141.996ms，FAILED |
| 实际SVG参数UTF-8大小 | 24,611,117字节 |
| 语义JSON参数大小 | 49,224,921字节（不是wire payload） |
| INSTALL页面标记 | 0条，last_install_step=null，readyState未知 |

SVG参数SHA `c3b44fd32eee1aa046da4457278ca6586415236cd967b4d6587381635d26becf`，语义JSON摘要SHA `daadf6cb608960084cf73ae4d6aad4eb98870002e940563d6b4ba49c71e28e5a`。SVG参数已去除XML声明，这不是未保存的Composition原始SVG SHA；JSON摘要不是Playwright真实协议报文。传输和上下文等待仍为null；没有JS标记不证明JS从未开始，也不能唯一归因于参数体积、字体、CSP或Edge版本。没有进入显式字体/图片decode、稳定帧或截图阶段，没有用测试夹具代替真实渲染。

原始异常为`api.RenderExecutionError: document: EXECUTION_TIMEOUT`，外层ENGINE_FAILURE；真实失败堆栈位于runtime modules/browser_render.py:608。诊断确认外层Python内建TimeoutError（timeout_source=PYTHON_BUILTIN、timeout=true），cause为asyncio.CancelledError（cancelled=true、timeout=false），在未改的document共享10秒截止时间下取消pending evaluate。约5ms的预算/返回耗时差是取消与调度观测差，不是增加超时预算；worker90秒总预算未触发。

## 清理、输出及状态

context.close记录TimeoutError，driver.stop完成；Worker RenderExecutionError.cleanup_errors保留`context: TimeoutError()`，原超时没有被覆盖。原生Job `28518c71-558b-4ba5-97b9-675a3604e353` 的结构化审计最终成员为空、worker_exit_verified=true、cleanup_result=VERIFIED_EMPTY、原生cleanup_errors为空；这些与浏览器优雅关闭错误分别记录。只操作本次Job成员，无全局PID清理。完整原始Job调用记录保留本地，公开摘要以原件SHA关联。

没有目标PNG，故没有PNG SHA、800×800成功解码或落盘后防覆盖测试；未为此追加负向Job或第二次引擎调用。新Run状态UNKNOWN_EXECUTION。原有2个Run及34条事件逐字保持，anchor未变；旧R08-F和C03首次Run仍UNKNOWN_EXECUTION。临时浏览器目录失败后保留，不手动删除，不涉及个人Edge User Data。

当前仅封存本次失败日志、参数/计时摘要、原始异常、Job审计和状态记录，并提交脱敏证据。代码无修改，不增诊断、不调预算、不重试、不新发Grant；等待负责人审阅决定。
