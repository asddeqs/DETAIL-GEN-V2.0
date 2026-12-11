# MAIN C03 一次真实技术集成运行报告

结果：未完成800×800 PNG。仅执行一次真实后处理调用，自动重试0次，已停止。新Run保持UNKNOWN_EXECUTION，禁止自动重提；旧R08-F Run和13条历史事件完整保留。

| 判定 | 结果 |
|---|---|
| EDGE_COMPATIBILITY | UNDETERMINED：真实启动及Playwright/CDP连接已成功，完整渲染兼容性未证实 |
| CANDIDATE_INTEGRATION_PASS | FAIL |
| PROCESS_CLEANUP_PASS | PASS：本次Job VERIFIED_EMPTY，Worker退出已核验，清理错误0 |
| OUTPUT_INTEGRITY_PASS | BLOCKED_NO_OUTPUT：没有PNG，无法解码、核对尺寸或产生PNG SHA |
| P01_FINAL | BLOCKED，不申请最终改判 |

固定代码：`357647fba5025df51625b4b5d8fb09a84574b16c`，未使用浮动HEAD作为运行版本。Grant SHA：`f82447813f5a2616a939e1c406b6de40fd1870232cbac4c9507141b6ed616fb4`，有效窗口2026-12-11T19:00:10.423461+08:00至2026-12-11T19:30:10.423461+08:00。新Task `MCS-P01-C03-MAIN01-TECH-R01`，新Run `MCS-P01-C03-MAIN01-TECH-RUN-R01`。固定请求SHA `7aa97504c2e020c2515187d1a141b65c16ec3831660b21b596ad1a529baed923`；沿用批准的原始素材、模板、字体、文案、Profile和现有Store/anchor。完整Grant及私人引用仅本地保留，公开摘要见AUTHORIZED_SCOPE.json。

真实调用开始2026-12-11T19:00:10.459740+08:00，结束2026-12-11T19:00:30.292236+08:00，入口耗时19.833秒。原始functions.create_png_pipeline()已被真实调用；图片/文字填充与SVG合成已将Composition交给真实渲染链。失败前没有独立保存这些中间产物SHA，不将其冒称完整中间验收。

同次stderr明确记录：Edge实际版本158.0.4370.61，CDP product Edg/158.0.4370.61、protocolVersion 1.3；EXE SHA为a650903e4105d1524e5e71aa19a38879699a803e9393bb60be5a5238c5ed85bd，运行前后相同，微软签名Valid。Playwright版本门禁1.65.3通过；chromium_sandbox=True，动态命令行沙箱审计按负责人批准不执行。这证明已越过历史PowerShell/CIM启动前阻断，不代表完整渲染通过。

原始异常是`api.RenderExecutionError: document: EXECUTION_TIMEOUT`，外层保留为ENGINE_FAILURE。堆栈精确停在候选browser_render.py第401行`await budget(page.evaluate(_INSTALL, [svg, expected_dom]), profile.document_timeout_ms)`。document阶段共享10000ms预算涵盖set_content/evaluate/DOM验证；不是Worker 90秒超时，也不是历史2秒CIM超时。实际已进入DOM安装阶段，但字体实际加载、图片解码、稳定帧、截图、PNG保存均未取得成功证据。根因尚不能归结为浏览器版本、字体、素材大小、CSP或主机性能；本轮不修改代码、不加时、不再运行定位。

Job `3735605c-5f1c-4ee7-9833-2c4b85019f35`，Worker PID 8252，原生创建时间134414604107852828。最终成员为空、退出已核验、清理错误0；结构化审计保留本次成员身份和清理调用，未执行全局PID清理。浏览器context及driver关闭日志均completed。本次临时Profile留在独立技术目录供审核，未手动删除；不包含个人Edge User Data。清理通过不能解除UNKNOWN。完整原始Job审计和数据库事件留在本地，公开JOB_AUDIT_SUMMARY.json以SHA关联。

PNG未落盘，因此没有PNG文件、800×800成功解码或PNG SHA；也没有为防覆盖另跑引擎或负向Job。执行前输出不存在，保留原入口现有防覆盖门禁；同次落盘后防覆盖验收未执行。

运行前包装脚本曾将历史runtime_binding.py的CRLF检出字节与LF Git blob直接比较而停止，尚未签Grant、调用入口或启动Worker。失败记录未覆盖；随后改为按仓库原有Git属性验证固定Commit，其余C03/八项源码/Profile/EXE字节SHA门禁不变。此为本地执行包装核对修正，不是候选代码修改或引擎重试。

本轮不改C03、原始MAIN-GEN、C01、C02、DETAIL、M09、Registry、Schema和正式路由；不降级Edge，不解除任一UNKNOWN，不执行第二次调用。已保留原始异常链、浏览器日志、Job审计、Task/Run事件与SHA索引。下一步等待负责人审阅本次失败证据及人工对账安排，不自行恢复或重试。
