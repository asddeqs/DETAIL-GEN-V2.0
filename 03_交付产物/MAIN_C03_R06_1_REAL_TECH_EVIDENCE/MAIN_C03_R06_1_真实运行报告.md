# MAIN-C03-R06.1　MAIN-01 单次真实技术联调

**结果为失败，已停止。** 候选调用一次，重试零次。页面内部已发出 INSTALL complete，Python 等待这个 evaluate 时发生文档超时。独立输出目录为空，未生成 PNG，无 PNG SHA256。没有进行正式商品生产。

## 运行身份与边界

- 固定提交 121eb5a9080e2cf3a832f6148b0a46cf1405a077，独立审核 91d8df556cb42f96f2774f52d77cc78ad9ba769b7fa9099a38f86c5260474fcc。工作树和隔离运行根的候选渲染器均符合固定 SHA，运行根八项与 Grant 逐一匹配。
- 授权申请 MAIN-C03-R06.1-ONE-TECH-20261212-01。本次新 Grant SHA256 为 eafa894144f66b73177027815216e33aec365f45785051289c2d3110bc6e42ba。有效窗口以本次授权后的首个本地核验时间为起点，从 2026-12-12T08:54:07.100396+08:00 至 2026-12-12T09:24:07.100396+08:00。单次调用额度已用完。
- 技术素材 HX57，模板 MAIN-01，字体 Regular 与 Bold，沿用批准的三条技术文案。请求摘要为 eecd0b5e594db4ba386259ebcffbb7d89b1cc4f2b16ec67a21924ce0bbc41293。
- Task MCS-P01-C03-R06-1-MAIN01-TECH-20261212-01
- Run MCS-P01-C03-R06-1-MAIN01-TECH-RUN-20261212-01
- 从 2026-12-12T08:55:28.793914+08:00 至 2026-12-12T08:55:47.956031+08:00，入口总耗时 19.163 秒。Worker 上限 90 秒，文档共享 10 秒，外层清理 5 秒。
- 独立环境 Python 3.14.7，Playwright 1.65.3。执行入口为现有 main_c03.run_c03，经原生 Job 调用隔离运行根的 functions.create_png_pipeline。仅在仓库外沿用一次性数据绑定命令，未更改引擎、候选、Profile、依赖或生产路由。

## 浏览器和资源

实际 CDP 产品 Edg/158.0.4370.61，协议 1.3，浏览器观测版本 158.0.4370.61。运行前后 EXE 签名均为 Valid，签名主体为 Microsoft Corporation，运行前、运行时及运行后 SHA256 一致。

- EXE SHA256　a650903e4105d1524e5e71aa19a38879699a803e9393bb60be5a5238c5ed85bd
- SVG 参数 SHA256　c3b44fd32eee1aa046da4457278ca6586415236cd967b4d6587381635d26becf。长度 24,611,117 字节，与 R04.2 实际参数相同。该值是去掉 XML 声明的传入参数摘要，未取得成功渲染回执中的原合成 SVG 摘要。
- 参数语义 JSON 从 49,224,921 字节降至 24,626,106 字节，减少 49.9723%。本次参数 SHA256 为 72a0e8b848861a63384f505f5ac576c2e719accb32e6f16fd8e206ae143e2ccb。未测量协议线上字节数。
- 收到 14 个页面阶段标记。所有标记的 readyState 为 complete，body 均存在。已观察到 resource_sha.end、signature_compare.end、append.end 和 complete。说明本次浏览器内资源摘要、精简树比较和节点插入已走完。未观察到后续 Python 完整树校验，不能认定文档阶段通过。

## 同次计时证据

| 主机计时 | 毫秒 |
|---|---:|
| set_content 返回 | 35.27 |
| 期望 DOM 去重 | 426.20 |
| 参数摘要 | 439.49 |
| 进入 INSTALL 前的剩余共享预算 | 9096.20 |
| evaluate 等待开始到主机收到 start | 6784.84 |
| 主机收到 complete 时距预计截止 | 41.81 |
| 收到 complete 到主机记录等待失败 | 312.19 |
| evaluate 等待总计，含取消及调度 | 9366.35 |

| 浏览器 performance.now 阶段 | 毫秒 |
|---|---:|
| XML 解析 | 1078.30 |
| importNode | 12.60 |
| 资源 SHA 区间，含实际签名生成 | 792.90 |
| 签名比较全段，包含上一行 | 793.50 |
| DOM 初始化 | 0.20 |
| 插入页面 | 384.20 |
| INSTALL start 至 complete | 2270.80 |

主机和浏览器计时独立。主机等待首个标记的区间包含序列化、传输、页面执行上下文及事件回传等可能环节，无法独立归因。complete 是页面内标记，没有证明 Playwright 调用已完成。主机等待耗时包括超时后的取消调度，未延长预算。没有证据定位具体的协议阻塞点。

## 失败及后续阶段

隔离运行根 modules/browser_render.py 第 712 行 document.install_evaluate 等待失败。第 669 行调用 diagnostics.observe，第 203 行既有 asyncio.wait_for 在等待 evaluateExpression 期间取消任务。原始异常链为 asyncio.exceptions.CancelledError → builtins.TimeoutError → api.RenderExecutionError（document: EXECUTION_TIMEOUT）→ ENGINE_FAILURE。原始 Worker 栈、父进程异常及日志保留在本地。Worker 返回码 0 仅表明成功返回了错误回执。

| 后续检查 | 本次证据 |
|---|---|
| document.verify_dom | 未进入 |
| 字体显式加载及字形使用核验 | 未进入，无法确认真实加载 |
| 图片显式 decode | 未进入，无法确认解码 |
| SVG 连续稳定帧及截图后复检 | 未进入，无帧证据 |
| PNG 保存、尺寸、解码、磁盘 SHA、防覆盖运行验证 | 未进入。执行前目标不存在，结束后仍无文件 |

## 进程与持久化状态

context.close 和 driver.stop 均完成，Worker 已退出，原生 Job 记录 15 个后代进程，最终成员为空，清理错误为空，结果 VERIFIED_EMPTY。只处理本次 Job。失败现场的独立临时目录按原机制保留，不随公开报告上传。

本次状态从 RUNNING 进入 UNKNOWN_EXECUTION，事件序号 59 至 80。人工对账标记为 true，未重置或重试。原有 3 条 UNKNOWN 记录与 58 条既有事件逐条保持不变，anchor 未变化。当前 4 条均为 UNKNOWN_EXECUTION。

| 判定 | 状态 |
|---|---|
| EDGE_COMPATIBILITY | UNDETERMINED |
| CANDIDATE_INTEGRATION_PASS | FAIL |
| PROCESS_CLEANUP_PASS | PASS |
| OUTPUT_INTEGRITY_PASS | BLOCKED_NO_OUTPUT |
| P01_FINAL | BLOCKED |

本次结束。未经新的明确决定，不重试、不对账、不签发新的运行授权。
