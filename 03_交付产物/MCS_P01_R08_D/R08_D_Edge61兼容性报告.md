# MCS-P01-R08-D Edge .61兼容性核验报告

版本R01；当前系统观测 2026-12-11T10:36:36.1671248+08:00，环境/配置探查 2026-12-11T10:37:46.093407+08:00（Asia/Shanghai）。

## 裁决

状态 BLOCKED，运行兼容性 UNDETERMINED。没有实际启动Edge或调用原始MAIN-GEN链；不能宣称.61渲染失败，也不能宣称.61兼容通过。本轮按用户要求，在系统/接口阻断存在时仅做只读核验。

## 当前系统与文件身份

Edge固定路径 `C:\Program Files (x86)\Microsoft\Edge\Application\msedge.exe`，FileVersion 158.0.4370.61，SHA256 `a650903e4105d1524e5e71aa19a38879699a803e9393bb60be5a5238c5ed85bd`，Microsoft Authenticode=Valid。这里是文件元数据，实际运行版本证据为 null。

当前令牌未提升，CBS=False，WU=False，PendingFileRenameOperations仍非空；Edge进程10，WebView2进程19，msiexec进程0。未清理队列或结束任何现有会话。未提升本身不证明Playwright需要管理员权限；系统队列影响和相关占用仍未获解除审核，不能绕过R08-C保留的状态直接执行渲染。

## 原始引擎固定合同阻断

从原件AST读取全部36个原始字段，无默认值补齐，无字段改写；该提取件只作源码观察，绝非正式运行配置。原Profile为G2-06-A-R02，driver_version=1.65.3，browser_version=158.0.4370.45，browser_sha256=`7b8f341751a1b3ccf73858cf5a5813616976b849748ea3ac6fc796cd93516c0f`，固定系统路径与当前相同。

`modules/browser_render.py:182` 比较 `asdict(profile) == _PROFILE`，`:191-192` 比较磁盘EXE SHA，`:446` 比较实际运行版本。`render_composition():529-532` 在 `_render` 前先调用 `_inputs`。原 `functions.py:create_png_pipeline():173` 返回的链先compose，再进入该渲染边界。

保留原Profile调用时，当前EXE SHA与原pin不同；若单独把外部Profile版本/SHA改成.61，则与源码内36字段等值检查不符。两条路径均存在原始PROFILE_MISMATCH拒绝条件；这是本轮静态源码/二进制身份推导，未用模拟组合对象调用私有函数，未捕获或伪造原引擎运行异常。

因此当前冻结版本没有可直接批准的“.61配置替换”入口；必须先解决合同准入问题，不能只换配置JSON、跳过校验、修改sys.modules或套用模拟渲染器来测试。

## 环境、字体和模板

独立MAIN_ENV_R01，以 `python.exe -I -B probe_readonly.py` 实测Python3.14.7、Pillow12.3.0、FreeType2.14.3、RAQM=false、Playwright1.65.3、greenlet3.5.6，均匹配。未启动Playwright驱动/浏览器，不以包版本相符声称实际驱动兼容。

R07批准记录SHA、技术用途限定、四个模板对象身份、三条批准技术文本、既有HX57输入SHA及Regular/Bold三处对象绑定均核对通过。原模板XML能解析，四个对象节点存在，文件SHA相符；字体文件SHA相符且FreeType可打开读取字体名称。仅是文件/本机字体打开证据，不能替代浏览器实际字体加载、布局、SVG稳定或视觉QA。

## 运行与产物证据

12项实际兼容测试全部NOT_EXECUTED，详见RUN_STATUS.json。本地 ENGINE_INVOCATION_STATUS.json 明确原始调用未发生；没有原始引擎运行日志、运行版本、浏览器字体/SVG证据、PNG或PNG SHA。不存在用其他结果补填PASS的情况，也没有新建测试浏览器进程可作清理验收。

未来测试必须在解除阻断并完成新合同审批后使用独立临时用户数据目录；本轮没有启动浏览器，因此未创建或访问个人User Data。未动原Profile/源码/P01/M02_TEST_ONLY/策略/生产路由。

## 失败原因分层与下一步

已证实的是原始浏览器身份准入不匹配；驱动运行、字体浏览器渲染、SVG布局、系统队列实际影响尚未实测，不能归咎于.61。当前证据不足以认定降级必要，不执行或自动恢复.45。保留现有.61和原备份。

兼容合同审批准备见本目录申请文档；这是审核请求，不是将未运行的兼容版本提交生产准入。P01_FINAL继续BLOCKED。本轮结束暂停，等待负责人决定后续兼容验证范围。
