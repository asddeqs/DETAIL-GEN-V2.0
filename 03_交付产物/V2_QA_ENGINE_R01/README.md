# V2-QA-ENGINE-R01 交付审阅说明

申请状态：**READY_FOR_REVIEW**。版本：`v2-qa-engine-candidate/0.1.0`。这是独立候选QA核心，未接入任何生产线，不代表图片使用、商品发布或生产验收已获批准。

公司电脑权威工程的已核实基线为 `33858772b85f026f53a53f59e6b954d3d884114c`。本批次在独立克隆 `V2_QA_ENGINE_R01/DETAIL-GEN-V2.0`、分支 `codex/v2-qa-engine-r01` 开发，保留原工程的未提交及并行工作。没有切换、清理或提交原工程，没有修改G0.2分支；没有提交或推送本批次。

已实现：受配置控制的文件存在/读取、PNG/JPEG格式及扩展名、严格完整解码、像素尺寸、比例、最低像素量、可选DPI、SHA核对、命名、目录、数量、顺序、任务/商品/SKU/图位绑定、报告原子落盘及结果新鲜度核验。四类Profile是独立模板，具体尺寸及图位必须由任务输入；没有虚构统一电商尺寸。

复用迁移包MAIN-GEN的严格图片解码纯函数，保持函数体逐字一致；未搬入其API调用、业务流程或审批机制。原始记录和SHA见 REUSE_PROVENANCE.json。已参考并适配其APNG与严格解码测试方法，未重复执行迁移工程整套测试。

**功能边界：** OCR、实际Logo定位、文本内容、遮挡、模糊、变形及产品结构/颜色/材质/细节/穿戴/参考一致性均没有内置实际检测器。逐项返回 `NOT_CHECKED`、原因 `NOT_IMPLEMENTED`；必检项转为 `BLOCKED`。默认产品结构为必检，因此未接检测器的默认配置无法得到整体PASS。测试中的“技术检查PASS”通过显式将产品结构设为可选来验证技术范围，报告仍保留所有未检查项。

默认配置无检测器、无外部调用。测试替身只在测试文件中，标注SYNTHETIC，不属于运行模块。正式商品事实需要正式资料与负责人确认引用；一致的引用/SHA只是可追溯输入，不能替代来源真实性或权限审批。

## 审阅入口

- `01_REUSE_AND_GAPS.md`：迁移包、现有能力与真实缺口。
- `02_ARCHITECTURE_AND_API.md`：统一接口、数据字段、状态及检测器合同。
- `03_TEST_COVERAGE.md`：用户16项要求与39项测试映射。
- `TEST_RESULTS.json`、`TEST_NORMAL.log`、`TEST_OPTIMIZED.log`：实际运行记录与受测字节SHA。
- `PROTECTED_BASELINE.json`、`ORIGINAL_WORKSPACE_BEFORE.json`、`PROTECTION_REPORT.json`：既有文件保护证据。
- `FILE_LIST.json`、`SHA256_MANIFEST.json`、`GIT_DIFF.patch`、`GIT_REVIEW.json`、`SENSITIVE_INFORMATION_CHECK.json`：范围、完整性、补丁和检查。

从本仓库根目录执行（使用已装Pillow的Python，无需安装）：

```powershell
python -B 02_代码骨架/tests/service/test_qa_engine_r01.py
python -B -O 02_代码骨架/tests/service/test_qa_engine_r01.py
```

本次环境为Python 3.12.10 / Pillow 13.0.0；两个模式各39项全部通过。日志为原始子进程输出字节，不为修饰结果而重写。

完整交付ZIP置于独立克隆之外，包含全部新增文件。SHA256_MANIFEST.json覆盖除自身之外的全部交付文件；ZIP SHA保存在外部sidecar与包装核验报告中，避免自引用。GIT_DIFF.patch包含全部源码、测试、文档和当时证据，仅排除补丁自身与最终SHA清单这两个派生文件；它们随ZIP提供。补丁以固定基线为准，未纳入原工程其他工作。

## 未解决事项及下一批建议

1. 由负责人批准候选接口、四类任务的具体Profile及必检范围；本批不写死真实商品规格。
2. 选择并独立评估实际视觉/OCR检测器的准确率、失败边界、部署依赖与代码版本，再添加局部适配器。
3. 对接正式商品资料及审批来源验证。目前只核对传入资料的关联和SHA，不认证负责人身份或复用权限。
4. 在真实调用方消费报告时强制调用 `is_report_current` 并检查整体状态、必检覆盖与权限。当前没有自动接入或发布行为。
5. 本地原子写入使用同目录临时文件、flush/fsync和replace；未声称具备目录fsync、断电级保证、分布式存储事务或防恶意篡改签名。
6. 当前仅支持静态PNG/JPEG、EXIF方向缺省或1。其他格式、自动旋转、多帧、超大长图需独立论证；超过资源上限阻断，不静默降级。
7. 真实素材、真实商品、真实生产线接入及负责人最终审批均尚未执行。

## 架构变更影响与兼容性

新增独立quality/engine_r01命名空间解决四线共用技术检查与报告绑定问题。现有业务模块、导出入口、依赖清单及生产调用均保持原样；无调用方自动迁移。唯一运行依赖为已安装Pillow；当前只验证Python 3.12.10/Pillow 13.0.0。原有专用审批不迁入公共核心。39项普通及-O合成测试覆盖本候选边界；发布新版本和真实接入须负责人单独批准。

新增三份局部.gitattributes仅覆盖本批新增代码、测试与交付目录，保留源文件、日志和JSON的原始换行字节，避免Git自动换行转换破坏SHA核验；不修改根属性文件或任何既有规则。
