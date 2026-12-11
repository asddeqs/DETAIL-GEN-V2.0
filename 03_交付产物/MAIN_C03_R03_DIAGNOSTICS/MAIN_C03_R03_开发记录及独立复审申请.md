# MAIN-C03-R03 最小诊断增强交付及独立复审申请

本批完成候选诊断代码，不执行真实浏览器或引擎。实现文件严格为SOURCE_CHANGESET.json中的2项：C03候选c03_browser_render.py及已有test_main_c03.py；其他新增文件均是本批开发记录、测试结果和复审材料。原C03分支及固定运行源码不覆盖。

基线724e013979b31cd21c10562ca12a2851a52acce6（实际C03代码357647fba5025df51625b4b5d8fb09a84574b16c）；独立开发分支codex/main-c03-r03-diagnostics。来源为负责人本次MAIN-C03-R03明确授权；没有新运行Grant、Task或Run。

## 新增诊断内容及解释边界

- Python准备：expected_dom构造、svg参数准备和摘要计算的monotonic耗时。
- 参数：语义紧凑UTF-8 JSON的大小/SHA、SVG UTF-8大小/SHA；不输出字体、图片Base64或文本内容。语义JSON摘要不冒充Playwright真实wire payload。采用iterencode摘要并仅编码一次source字符串；摘要CPU开销计时，计入原截止预算。
- 文档阶段：set_content、INSTALL evaluate、DOM校验的开始/结束、剩余共享预算、成功/异常/取消状态；fonts_and_images资源等待只有真正进入后才计时，不提前归因。
- 页面事件：Console、PageError、frame navigation、close、crash。任意Console/错误消息只记录长度、SHA和固定错误分类（例如DOM_MISMATCH/CSP_REPORTED），不记录URL、私人路径或原始内容。新诊断行前缀C03_DOCUMENT_DIAG；最多128条普通记录加1条结束摘要，溢出计数保留。
- INSTALL：start、XML解析、importNode、语义签名比较、DOM观察初始化、append、complete标记；每条携带页面performance.now、readyState和body_present，不包含SVG内容。JS标记用try/catch包住，原安装语句及执行顺序逐字保留。readyState=complete不表示字体/图片已完成加载。
- 异常：记录原类型、取消/超时标志、cause/context链摘要；同一异常对象bare raise，保留原链。原有Worker完整堆栈仍由既有链路留存本地；新诊断不复制带私人路径的原始堆栈。日志sink失败不会替换原业务异常，结束记录只移除监听器，不对超时页面再evaluate。

不增加额外page.evaluate readyState探测，避免把第一次上下文准备提前“预热”。INSTALL首条JS标记内采集readyState；若该条尚未收到，last_ready_state保持null，明确未取得。

公开Page.evaluate没有提供传输/上下文等待的独立计时接口。本批只能记录host evaluate聚合等待，以及收到JS标记后的浏览器内部相邻阶段耗时；protocol_transfer_ms及execution_context_wait_ms明确为null，不虚构分项数字。第一条JS标记之前仍可能包含SDK准备、协议发送及上下文/UtilityScript等待，不能从Console接收时刻反推出各自耗时。若还停在标记之前，根因仍需负责人决定后续诊断范围；本批不改SDK、不加服务/IPC。

## 保护及兼容性

36字段Profile、60秒总预算、document共享10秒、worker90秒和清理5秒均不变。标记及参数摘要耗时也消耗原截止时间，不给予额外时间；同一次INSTALL的诊断会带来可测CPU/日志开销，这是观测代价，不可将R03耗时视为旧版本纯执行耗时。标签路径使用原绝对deadline重新计算剩余时间；timeout=0仍将原协程交给wait_for关闭，避免未await协程泄漏。

原图片/文字/合成/PNG算法、Playwright启动调用及chromium_sandbox=True、SHA/实际版本/身份/Job门禁不变。SourceAssembly回归比较原成熟函数AST与启动调用，INSTALL去掉诊断标记后等同原代码。没有修改C03 runner、原始MAIN、C01/C02、Profile、P01适配器、DETAIL、M09、Registry、Schema或正式路由；R02的19项窄范围源码/日志/状态SHA封存仍匹配。现有两个UNKNOWN保持不变，没有重提或对账操作。

新候选renderer字节SHA已经变化；本批不更新旧装配目录、不修改已有Grant或审批记录。原Review只覆盖原固定版本，新诊断代码待独立复审；未来真实技术运行必须另行固定新代码/renderer SHA并获负责人新授权。

## 测试及样例

Normal：48/48；Python -O：48/48，各含新增23项诊断边界和25项受影响的C03准入/源码装配回归，跳过0。无原生Job测试、无浏览器、无真实pipeline、无PNG、无生产状态库API调用。没有重跑C01/C02、G2性能样本或全部历史测试。最终原始执行日志、测试ID、时长及测试前后源码SHA见NORMAL/OPTIMIZED_TEST_REPORT.json与对应log。

执行命令：既有独立MAIN解释器，`-I -B run_c03_r03_tests.py normal_release`及`-I -B -O run_c03_r03_tests.py optimized_release`。runner仅选择DocumentDiagnosticTests、AdmissionTests、SourceAssemblyTests。包含摘要脱敏、Console/PageError固定分类、异常对象/cause保持、CancelledError和TimeoutError原因链、0剩余预算、事件封顶、readyState及标记校验、无额外evaluate和算法/启动调用保留。

DIAGNOSTIC_SAMPLES_TEST_ONLY.json来自纯诊断helper和显式Console事件夹具；其中页面readyState、JS时间为夹具值，绝不作为实际浏览器、字体、SVG或集成通过证据。运行既有真实INSTALL需要后续新授权，本轮未执行。

## 独立复审申请

请未参与本批开发者只审核2个实现文件及其证据：1) 无渲染算法/预算改变；2) 标记前无法分离的耗时明确为空；3) 摘要/事件不输出资源或私人路径；4) sink、超时、取消不覆盖原异常；5) 无额外页面探测/服务/IPC；6) 新旧运行源码与Grant隔离；7) 两种模式48/48证据和前后SHA一致。

当前COMPONENT_PASS=PASS；独立复审=REQUESTED_NOT_PERFORMED；真实运行=NOT_AUTHORIZED_NOT_EXECUTED；EDGE_COMPATIBILITY=UNDETERMINED；P01_FINAL=BLOCKED。完成后停止，等待独立复审和新的负责人运行授权。
