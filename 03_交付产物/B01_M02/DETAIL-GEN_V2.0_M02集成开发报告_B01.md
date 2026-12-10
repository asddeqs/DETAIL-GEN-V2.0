# DETAIL-GEN V2.0 M02 集成开发报告 B01

日期：2026-12-10。批次：B01-M02。状态：**部分完成，TEST_ONLY 原生 PRE/POST 集成验收未通过**。

本批仅完成依赖精确恢复、源码字节修复和 M02 集成前置阻断检查。没有运行原生 PRE/POST，没有 SVG/PNG 产物，没有调用生图服务，没有真实生产或正式验收通过。新增入口是 readiness inspection，不是已接通的生产执行器。

## 1. 版本和边界

- 开发分支：`codex/b01-m02`。
- 本批起点：`2deb8837385c5b244d0f83bcc973f3859c5e4552`；保留该提交及更早历史。
- 仅修改 M02 接入所需文件；没有修改 MAIN、CAROUSEL、SKU 或解除 M09 保护。
- 未修改 `DetailAdapter.NATIVE_SHA256`、`NativeReadBridge.SOURCE_PINS`、RuntimeProfile 或 TaskPlan 的既有规则。
- 原始 ZIP 未修改。`local/` 保存公司配置、恢复副本和修复前字节；该目录被 Git 忽略。

## 2. 已恢复和未恢复的依赖

优先包：桌面 `08_DETAIL_TMT优先准备集_R01.zip`。

SHA256：`18e6bae8a40bf4c20472ed262a5e283be989ae2bbfff9a408a3347ae780e0f5f`。

恢复工具先验证包清单中全部 240 个文件，再恢复；不执行包内脚本、不安装依赖。

34 项运行副本/Fixtures 中：24 项精确恢复到 `local/recovery_R02/runtime_v1/`，10 项只恢复到 `review_only/`。另外保留两份包内测试审批文件，不创建或应用批准。

已取得精确副本：compile_task.py、m02_m04_prepare.py、m01_data_R02.py、m01_photography_R02.py、审批辅助代码、M02 R04 SVG 模板和部分 TEST_ONLY 数据。逐项 SHA 及来源见 [recovery.inventory.json](recovery.inventory.json)。

10 项仍缺原 SHA 精确副本：

1. engine/m01_photography.py
2. engine/素材职责与摄影审核来源.json
3. schema/registry.v2.schema.json
4. fixtures/binding.json
5. fixtures/input.json
6. fixtures/manifest.json
7. fixtures/requests/projection.json
8. fixtures/reviews/semantic_review.json
9. fixtures/task_data.json
10. fixtures/text_mapping.json

完整迁移包额外核验并单独保存了 6 项补充材料：scene_gate 精确代码、PrdPrefill 候选公共脚本及说明、脱敏 V1 Registry Schema、脱敏历史 Fixtures 清单及运行副本核验记录。来源和 SHA 见 [supplemental_inventory.json](supplemental_inventory.json)。PrdPrefill 仍是候选，Schema 和历史记录仍是审阅件，均未冒充权威运行依赖。

公司配置：`local/recovery_R02/device.company.json`；M02 独立路由：同目录 `routing.B01.json`。均为本批新建文件，不是历史批准文件。声明缺失依赖的原始 SHA，不用衍生件替换。RuntimeProfile 可读取该配置并正确返回 BLOCKED。

## 3. CRLF/LF 修复

迁入源码 `02_代码骨架/src/ecommerce_visual/adapters/legacy/detail/native/m02_m04_prepare.py` 的修复仅改变换行字节，业务内容不变。

- 修复前：`9df6eda84c27e236d2363506615d93779dd99f86f20b183435de5ff816e44761`
- 修复后：`b7c3d3aed62c088c393b985679df6f6027a4c70b8fe69d0e538d4f87d9a24cc0`
- 修复后与包内权威精确副本及既有锁定值一致。
- `.gitattributes` 仅为该文件指定 LF，避免新检出再次改变字节。
- 修复前原字节保存在 `local/m02_m04_prepare.before.bin`。

证据：[source_integrity.json](source_integrity.json)。Git 规范化后的源码内容与已有提交相同，因此此文件可能不产生内容差异。

## 4. 实际新增代码

| 文件 | 实际作用 |
|---|---|
| `.gitattributes` | 为锁定的原生准备文件保留 LF |
| `.gitignore` | 忽略本批本地恢复副本、原字节备份和设备配置 |
| `02_代码骨架/tools/b01_m02_recover.py` | 验证包、拒绝已有目标目录、区分精确副本和审阅件、新建 M02 公司配置 |
| `02_代码骨架/src/ecommerce_visual/production/detail/m02_test_gate.py` | 复用 DetailAdapter、NativeReadBridge.preflight、RuntimeProfile、TaskPlan 收集前置阻断 |
| `02_代码骨架/tests/service/test_m02_test_gate.py` | 8 项负向检查，不模拟原生执行成功 |
| `02_代码骨架/tests/service/test_m02_recovery.py` | 4 项恢复安全检查 |

没有改写编译、SVG 合成或审批算法；没有增加假的 PRE/POST 成功分支。原生 compile_task.py 和 prepare.py 已恢复，但**尚未被执行接通**。新增 gate 始终明确保留 `NATIVE_PRE_POST_INTEGRATION_NOT_VERIFIED`，命令行退出码为 2。

## 5. 测试和实际运行

普通 `-B` 与优化 `-B -O` 两种模式，各运行以下 183 项，均 0 failure、0 error、0 skip：

| 测试组 | 每模式数量 |
|---|---:|
| DetailAdapter | 47 |
| Functions | 44 |
| API | 59 |
| ReadModel | 21 |
| M02 gate | 8 |
| 恢复工具保护 | 4 |

结果：[tests.normal.json](tests.normal.json)、[tests.optimized.json](tests.optimized.json)。每组同名 `.normal.txt` / `.optimized.txt` 保存完整测试日志。

本次真实环境：Python 3.12.10、Pillow 13.0.0、Windows；详见 [environment.json](environment.json)。未安装或伪装旧版本。现有 RuntimeProfile 要求 Python 3.14.7、Pillow 12.3.0，版本不一致仍记录为阻断。

真实恢复目录上的检查结果见 [gate.actual.json](gate.actual.json)：

- 迁入源码 SHA/AST：返回成功，但状态仍是 SOURCE_BYTES_AND_AST_ONLY。
- RuntimeProfile：已实际加载，config_status=BLOCKED。
- TaskPlan：实际调用后因缺失精确依赖报错，没有生成有效任务计划。
- NativeReadBridge：静态前置检查返回 BLOCKED，缺旧摄影源码；未导入/调用原生 Reader。
- Task 检查：缺少精确 fixtures/input.json，实际阻断。
- 累计记录 20 条阻断，其中含重复上游缺件传播及最终执行未验证提示；不是 20 个独立缺陷。
- PRE、POST、SVG、PNG：未执行/未生成；model_calls=0。

负向测试覆盖：非 M02/M09 请求、审批写指令、非 MOCK 请求、输入 SHA 改动、Binding 引用改动、任务模块错绑、路径逃逸、缺失依赖；恢复工具覆盖不覆盖已有目录、错误 SHA、重复 ZIP 成员和危险成员路径。

未验证：真实模板错绑的原生 PRE/POST 检查、完整 Task/Binding/Manifest 的原生合同、PNG 渲染条件、图片回执及视觉验收。现有 44 项 RuntimeProfile 历史测试依赖的原目录未伪造恢复，本批未声称它们通过。

## 6. 验收结论和下一阶段

| 层级 | 状态 |
|---|---|
| 精确恢复、字节修复及新增阻断入口代码 | 所列组件测试通过 |
| M02 TEST_ONLY 原生 PRE/POST 集成 | 未通过，缺精确依赖和原生运行证据 |
| 真实生产链 | 不具备执行条件 |
| 正式生产验收 | 未进行 |

下一步按顺序：

1. 取得上述 10 项原 SHA 文件，尤其旧摄影源码；或另立经审核的新版本适配方案，不能改旧 pin 规避校验。
2. 取得权威 V1 Registry Schema、PrdPrefill 和 scene_gate 的当前适配/审核证据；候选脚本不替代正式依赖。
3. 确认并建立满足既有合同的公司运行环境；不私自放宽版本规则。
4. 完成 TEST_ONLY 路径 overlay 和新引用图，保留来源映射，验证 RuntimeProfile/TaskPlan 后再接原生 compile_task/prepare。
5. 运行 M02 PRE、POST、SVG/PNG 及模板错绑等正反测试，保留输入/输出/异常 SHA，全部通过后再安排真实任务链。

本报告不构成架构冻结、依赖批准或生产授权。分支提交仅用于保存本批稳定的恢复和阻断检查成果，不代表 B01 整体完成；实际 Commit 和远端核对结果在交付回复中记录。
