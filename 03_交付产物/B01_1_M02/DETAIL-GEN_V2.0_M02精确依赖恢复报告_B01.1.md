# DETAIL-GEN V2.0 M02 精确依赖恢复报告 B01.1

日期：2026-12-10。范围：M02 精确依赖恢复与 TEST_ONLY 前置检查。

**结果：原缺失 10 项中找回并恢复 3 项；另外找回 V1 Registry Schema 精确原件，建立了符合现有版本要求的独立 Python/Pillow 环境。7 项原始 Fixtures 在本轮已检查的可读范围内仍未定位，完整 overlay 和 TaskPlan 未通过，因此没有进入原生 PRE/POST。**

本批不修改业务算法、历史 SHA、RuntimeProfile 合同或 M09。所有恢复发生在本批新目录，B01 原材料和原始数据包均保留。

## 1. 版本与目录

- 独立开发分支：`codex/b01-1-m02-dependencies`。
- 起点 Commit：`e98405bd47b87aff7e005d3db02cd9f99dfc63f5`。
- 本批本地材料：`03_交付产物/B01_1_M02/local/`，已排除 Git。
- 新运行准备根：`local/runtime_R01/`；原生运行副本：其下 `runtime_v1/`。
- 新独立环境：`local/python314_R01/`。
- 原始路径、错误全文及恢复前后记录保存在 `local/`；下述公开记录使用 `<USER_HOME>` 等路径别名去除设备个人信息。

## 2. 10 项精确依赖逐项结果

以下 SHA 是原锁定值，均未修改。完整来源、全部同 SHA 候选和恢复后 SHA 见 [exact_dependency_ledger.json](exact_dependency_ledger.json)。

| 文件（相对 runtime_v1） | 原始 SHA256 | 本批结果 |
|---|---|---|
| engine/m01_photography.py | `95212a12b1d1c063c1a622b4d237b34b6abed66907d3d5f22828383aac5b5a03` | 精确恢复 |
| engine/素材职责与摄影审核来源.json | `32db4b1572d1e41f8a039e61dcc9410f6093b543aaf72c95fbf0e2a4468718ab` | 精确恢复 |
| schema/registry.v2.schema.json | `d0f64ec17e4e910eebcd4207b2ce2343f559ddba3d0037b04f357c7c2d240bc7` | 精确恢复 |
| fixtures/binding.json | `971daabf7774994f9b02b147f2ff984fd9deb84571e99e68441dcae9fa706e1d` | 未找到精确原件 |
| fixtures/input.json | `4153b7a992af5986a88b3320ba0ecbecd425933a9eaa313abbdd613918f06777` | 未找到精确原件 |
| fixtures/manifest.json | `ff326d17bb196799fa6115e636aa9cdd1769cc992827b42437a2f1e072cd3d05` | 未找到精确原件 |
| fixtures/requests/projection.json | `ff1083cba68f197dbf6fd90aae0367834b7cd04cab7a626d67e680abc2230b77` | 未找到精确原件 |
| fixtures/reviews/semantic_review.json | `39ca147c0139cd893bed9e2ec9dca2c8f3d3c067649c4d732dc97d0f582d73d6` | 未找到精确原件 |
| fixtures/task_data.json | `14cc5ca5e6526daa5c2b41275e80dc1ba3f0c166936543541dcfa17f8efe028e` | 未找到精确原件 |
| fixtures/text_mapping.json | `6f717b365ba66a19e1f6a21be58f7d52520b5d825dc689a7b1cc72e11200b4a1` | 未找到精确原件 |

前两项来自：

`<USER_HOME>/Documents/Codex/2026-12-05/files-pasted-by-the-user-detail/work/R09_extract_173218791314/GLOBAL_PRODUCTION_ORCHESTRATOR_R09/runs/optimized/native/`

另有 normal、历史解包和交付副本提供相同 SHA 的交叉证据。目录名称或修改日期没有被用来替代版本判定；采用的是 B01 锁定 SHA 的字节身份。用途仅限 M02 所需的原生读取/准备依赖，未继承历史商品或审批用途。

第三项直接来自当前仓库：

`02_代码骨架/src/ecommerce_visual/schemas/asset/registry.v2.schema.json`

其 SHA 与迁移清单中该运行副本的原 SHA 完全相同。本批只复制，没有修改该权威资料或新增第二份权威定义。

既有优先包的 24 项精确副本也恢复到本批新目录，因此指定 34 项中目前有 **27 项精确副本、7 项仍只有隔离审阅件**。另复制包内两份 TEST_ONLY 审批文件，没有创建或应用批准。

## 3. 已检查的本机范围及限制

本批没有等待外部文件。逐轮覆盖见 [search_coverage.json](search_coverage.json)，原始搜索记录在 `local/exact_search_R*/search.json`。

| 检查范围 | 结果和限制 |
|---|---|
| 当前 DETAIL-GEN-V2.0、桌面历史双主干工程、桌面数据包 | 已检查；当前业务骨架内没有发现另外的原始 Fixtures 资料区 |
| `<USER_HOME>/Documents`、Downloads、Desktop | 第一轮校验 375 个同名普通文件、打开 112 个 ZIP、校验 256 个候选 ZIP 成员，找回上述 3 项 |
| `C:/Backup`、`C:/.temp`、`C:/~Temp`、`D:/temp`、`D:/新品独立生产`、OneDrive | 没有新增精确匹配；部分旧软件缓存以 ZIP 为名但不是可读 ZIP，已记录异常，不能称全盘无异常 |
| 本机 Codex 附件/临时/历史工作区、Public | 有旧摄影源码同 SHA 副本，未找到剩余 7 项 |
| 本机 Local/Temp、WorkBuddy 本地资料目录 | 无新增精确匹配 |
| Codex 应用本地包目录 | 校验 28 个同名文件，无新增精确匹配 |
| 大小写、Windows ZIP 路径及 SHA 对象名补充搜索 | 第六轮覆盖 Desktop、Documents、Downloads、Backup、附件和历史 blob；396 个普通文件、117 个 ZIP、256 个 ZIP 候选成员，仍仅匹配上述 3 项；与前轮重叠，数量不能相加当作去重总数 |
| Documents/Codex 和 Downloads 的改名 JSON 补充搜索 | 枚举 5,115 个 JSON，对原始大小相符的 19 项计算 SHA，没有找回剩余 7 项；见 renamed_json_coverage.json |
| 完整迁移包 `08_迁移包_R01.zip` | 对其 12,986 行来源/交付清单检查原 SHA 与交付 SHA，10 项目标均没有交付 SHA 精确匹配；实际 ZIP 候选成员另做字节核验，非只信文件名 |
| 优先包 `08_DETAIL_TMT优先准备集_R01.zip` | 已复核 240 个清单文件；剩余 7 项仍属于 SANITIZED_DERIVATIVE，不当作原件使用 |
| `…/outputs/RAR_MIGRATION_PACKAGES/A_整理副本V1.0_完整原件_迁移候选.rar` | 只读列出 6,249 项；36 个目标同名成员均为其他历史 PRD 数据，大小无一匹配目标原文件，未冒充 M02 Fixtures；见 rar_coverage.json |
| Documents/GitHub/ecommerce-visual-platform-v2 | 默认访问受限；通过审批通道只读检查，目录只有 .git，HEAD 无有效对象，未找到可恢复提交树 |
| `D:/Users/Administrator` | 默认和审批通道均被 Windows 拒绝读取；未改 ACL/所有者，不能声称检查完毕 |
| `D:/作图` | 路径不存在；桌面的“作图”目录另已检查 |

结论严格限定为“本轮已检查的可读范围尚未找到这 7 个 SHA”，不是认定文件在公司电脑上不存在。

## 4. Registry Schema、PrdPrefill、scene_gate 来源和合同

详见 [authority_sources.json](authority_sources.json)。

### V1 Registry Schema

取得精确原件：

`<USER_HOME>/Documents/Codex/2026-12-05/files-pasted-by-the-user-detail/work/r06_r07_recovered/整理副本-V1.0/02-全局资产与数据/02-统一资产索引/asset_registry_schema.json`

SHA：`07c9bbe55f97f9a47e3ba518c49025736f3c452609af8c554be019bca3fe9d25`。

此 SHA 同时匹配完整迁移清单原 SHA，以及 DETAIL 原生路由的 `asset_source.schema_ref.sha256`。已单独保存到 `local/authority_V1/`，不覆盖原件。

这是来源与字节身份确认，**不是当前 Registry 合同验证通过**。原生 Validator 为 `registry_schema_check.ps1`，使用 PowerShell Test-Json 与 Json.Schema 后端；当前未执行该原生 Validator，且 M02 任务输入未齐。没有用 V2 Schema 代替 V1 合同。

### scene_gate

精确代码位于完整迁移包的 `assets/V1_DATA/05-Prompt引擎/执行检查/scene_gate.py`。

SHA：`d32361051731e052dd29afdd173dfb644c8a655abb3abe726e879415b04842e4`。

该 SHA 与历史摄影继承合同 `sources.scene_gate` 一致。可确认原生来源和历史合同引用，尚未完成当前 M02 Task/Binding 下的适配核验。现有 MOCK Binding 审阅件引用的是 TEST_ONLY scene_gate_test.py，不能擅自替换成正式 gate。

### PrdPrefill

本机及完整包中发现的是阶段 A 候选/历史兼容目录的 `scripts/PrdPrefill.Common.ps1`。其验证说明明确写明机制待审核、静态验证不代表生成或视觉验证。没有找到足以建立当前 M02 正式依赖身份及适用合同的证据，继续保持 `PRDPREFILL_UNVERIFIED`，没有将候选批准为正式依赖。

## 5. 独立运行环境

已建立并实际执行：

- Python **3.14.7**，Windows AMD64 官方 embeddable 包。
- Pillow **12.3.0**，cp314-cp314-win_amd64 wheel。
- `PIL.Image` 和二进制模块实际可导入；`-B` 下禁止新字节码。
- Python exe SHA：`4942b86a6597e5aee0128daa00050ed79bc21f6e709a78eb19cbfeb0c2f39ac9`，与迁移环境元数据一致。
- 官方 Python 包 SHA：`d297e5ff019966817ad8502465176139f2d3d840fa4ed84b13bed399a6ab1f15`。
- Pillow wheel SHA：`fdafc9cce40277e0f7a0feabce0ee50dd2fa1800f3b38015e51296b5e814048d`。

下载先校验 SHA，再解包和执行。只修改新环境自己的 `python314._pth`，不安装到系统、不改 PATH 或现有 Python。嵌入环境的 isolated 标志为 true，已如实记录；没有关闭原测试脚本的独立模式限制或声称执行了这些受限脚本。

实测记录：[environment.actual.json](environment.actual.json)。来源和下载 SHA：[download_sources.json](download_sources.json)。

运行文件、设备描述符及环境二进制共 192 项 SHA 记录见 [runtime_file_sha256.json](runtime_file_sha256.json)；该文件数与下面的测试用例数无关。二进制和原始数据本身不上传。

官方来源：[Python 3.14.7 发布页](https://www.python.org/downloads/release/python-3147/)、[Pillow 12.3.0 元数据](https://pypi.org/pypi/Pillow/12.3.0/json)。

本批 RuntimeProfile 实测不再出现 PYTHON_ENVIRONMENT_MISMATCH 或 PILLOW_ENVIRONMENT_MISMATCH；不代表其余依赖或合同已满足。

## 6. TEST_ONLY 引用和 overlay

新公司描述符为 `local/runtime_R01/device.company.json`，由真实 3.14.7 解释器生成；新路由为 `routing.B01.json`。复用 B01 恢复工具，没有改写 Task/Binding/Manifest 解析算法。

对隔离审阅件做了只读关联核对，见 [reference_graph.json](reference_graph.json)：

- 审阅 Input 内嵌 Task 与精确 `fixtures/task.json` 的 JSON 内容一致。
- Binding 声明的 Task SHA 与精确 Task 文件 SHA 同为 `8425ac27a1c865b81f175f26d408d647f41d028ff03fe2ce5927dada30266125`。
- Manifest 模板 SHA 与精确 M02 R04 SVG 同为 `e52ee186bfb1078ef6c4bfed231177f4742030fba65f99e002f8721e0e0581c6`。
- Manifest 仍指向缺失的 Binding 原 SHA `971daabf…706e1d`。

这些仅是审阅关联证据。7 项原件尚缺，路径已脱敏的审阅件没有放入运行目录，也没有从这些审阅件构造替代原件。**完整 overlay 未完成，不能声称原生 Task/Binding/Manifest 合同通过。**

## 7. 实际前置检查及原生读取

[gate.actual.json](gate.actual.json) 为新环境、新恢复目录的实际检查结果：

| 检查 | 结果 |
|---|---|
| 迁入 m02_m04_prepare SHA/AST | 返回；权威 SHA 不变 |
| RuntimeProfile | 实际加载，BLOCKED；11 项 issue：7 项缺文件及 4 项既有未验证条件 |
| TaskPlan | 实际调用后在完整性检查报缺文件，未生成有效 Plan |
| NativeReadBridge 静态前置 | **READY_FOR_IMPORT**；三份固定源码均精确匹配 |
| 完整 M02 任务检查 | fixtures/input.json 原件缺失，阻断 |
| 原生 PRE/POST | **NOT_EXECUTED** |
| SVG/PNG | **未生成** |

另经现有公开 API → Functions → Adapter → NativeReadBridge 实际委托原生 Reader，成功读取精确的 TEST_ONLY `product_master.json`；证据：[native_read.actual.json](native_read.actual.json)。返回保持 `production_authorized=false`、`authority_status=BLOCKED_AUTHORITY_UNVERIFIED`。该次 native_execution=true 仅代表原生 JSON 读取，不能推导 PRE/POST 或生产成功。

整份 gate 保留 14 条阻断（包含缺件传播及 B01 gate 自身的“原生集成未验证”提示），不是 14 个独立缺陷。

RuntimeProfile 当前还固定保留 PRDPREFILL_UNVERIFIED、SCENE_GATE_UNVERIFIED、V1_REGISTRY_CONTRACT_UNVERIFIED、OUTPUT_WRITABILITY_UNVERIFIED。补齐文件不会自动移除这些状态；须以真实核验和适用合同为依据，在后续有范围的集成工作中处理，不能为了放行直接删掉。

## 8. 代码、测试和交付

新增：

- `02_代码骨架/tools/b011_m02_find_exact.py`：显式目录/ZIP 精确 SHA 搜索与新目录恢复；不改原件，不将脱敏件变成原件。
- `02_代码骨架/tools/b011_m02_environment.py`：固定 SHA 的离线独立环境构建；不解析浮动依赖或修改系统配置。
- `02_代码骨架/tests/service/test_b011_m02_dependencies.py`：9 项真实临时文件测试，覆盖精确普通文件/ZIP 恢复、大小写及 Windows ZIP 成员路径、脱敏拒绝、不覆盖、损坏包、路径逃逸和下载 SHA 失配。
- `.gitignore`：排除本批本地原件、配置、下载和二进制环境。

既有 Adapter、Bridge、RuntimeProfile、TaskPlan、编译、摄影和准备源码均未修改，M09 未修改。

在新 **3.14.7 / 12.3.0** 环境中，普通 `-B` 和优化 `-B -O` 两模式各 **192 项通过，0 失败、0 报错、0 跳过**。包含既有详情页 171 项、B01 12 项及 B01.1 9 项。详见 [tests.normal.json](tests.normal.json)、[tests.optimized.json](tests.optimized.json) 和对应测试日志。

这些是代码与恢复/阻断组件测试，不是完整原生 PRE/POST 集成验收。历史独立 Reader 测试套件、旧 RuntimeProfile 全套历史测试、原生 Registry Validator、PRE/POST 正向及视觉验收没有被冒充为本批通过。

## 9. 验收结论与剩余工作

- **已完成**：3 项精确文件恢复、V1 Schema 原件定位、匹配版本的独立环境、原生桥接前置和实际 TEST_ONLY 原生 JSON 读取。
- **未完成**：7 项精确 Fixtures 恢复、完整路径 overlay、有效 TaskPlan、PrdPrefill 正式合同、当前任务的原生依赖合同核验。
- **没有进入**：M02 原生 PRE/POST、SVG/PNG 正向集成或真实生产。

下一步针对本报告列出的 7 个原 SHA 继续在尚未核验的可访问历史原始资料位置定位；Windows 拒绝读取的目录保留明确范围记录，不改权限绕过。拿到原件后先验证 SHA 和引用图，再完成新 overlay、原生合同及前置检查，满足条件后才进入 PRE/POST。

本批只把经测试的搜索/环境工具和脱敏证据保存到独立开发分支，不合并主分支、不标记整体恢复完成。实际提交及远端 SHA 核对在交付回复记录。
