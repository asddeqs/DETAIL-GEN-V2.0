# V2-AUTO-DELIVERY-R01 独立候选交付包

申请状态：**READY_FOR_REVIEW**。候选版本：`v2-auto-delivery-candidate/0.1.0`。仅实现本地自动文件交付核心、接口和合成验证，不代表商品发布或生产线正式接入通过。

## 已完成范围

- 先盘点两迁移包与当前工程，再原文复用V1通用digest、relative_name、verify_tree函数；按原ZIP校验算法做必要参数适配，不新造另一套目录/SHA工具。
- 四线独立命名与目录配置；单商品、单任务、单生产线的版本化交付，可含多个SKU。
- 只读prepare与明确授权commit分离，任务/商品/SKU/图位/顺序/QA/原字节SHA关联预检。
- 白名单复制、Manifest/SHA清单、ZIP CRC和成员SHA核验；失败保留尝试与诊断，历史不覆盖，原图不改写、不删除。
- 同计划已成功提交时只读核验并返回原回执；中断先inspect，不自动重发。失败重试需要新版本、新delivery_id和新计划授权。
- 最终回执与全部ZIP成员清单锚定原批准计划；文件名不用于反推商品事实。

公司电脑权威工程固定基线 `33858772b85f026f53a53f59e6b954d3d884114c`；本批在独立克隆及分支 `codex/v2-auto-delivery-r01` 开发。未复制原工程的并行未提交文件，未切换/清理/提交原工作区。现有590个跟踪文件及QA候选源码保持原样，原有Path Resolver修改保留。没有创建Git提交、推送、调用生图或发布平台。

## 审阅资料

| 用户交付项 | 文件 |
|---|---|
| 迁移复用及缺口 | 01_REUSE_MAPPING.md、MIGRATION_INVENTORY.json、REUSE_PROVENANCE.json、SOURCE_INTEGRITY.json |
| 目录与命名 | 02_DIRECTORY_AND_NAMING.md |
| 接口及授权合同 | 03_API_AND_RECOVERY_CONTRACT.md、API_SYMBOLS.json |
| 测试及ZIP验证 | 04_TEST_COVERAGE.md、TEST_RESULTS.json、TEST_NORMAL.log、TEST_OPTIMIZED.log、ZIP_TEST_REPORT.json |
| 修改清单与完整补丁 | FILE_LIST.json、GIT_DIFF.patch、GIT_REVIEW.json |
| SHA前后/保护核验 | PROTECTED_BEFORE.json、PROTECTION_REPORT.json、SHA256_MANIFEST.json |
| 敏感信息检查 | SENSITIVE_INFORMATION_CHECK.json |
| 完整ZIP及ZIP SHA | 独立克隆外的V2_AUTO_DELIVERY_R01_DELIVERY.zip与.sha256及PACKAGING_REPORT.json |

运行核心只依赖Python标准库。本批测试使用已装Python 3.12.10 / Pillow 13.0.0，并**只读加载上批实际QA候选**，未复制或修改QA模块。41项普通、41项-O实际测试记录覆盖用户18项要求与安全边界。测试将产品结构明确设为可选、只验证合成技术范围；默认交付Profile仍要求product_structure实际PASS，否则阻断，不把未实现视觉检测当通过。

在具备同版本QA候选源码的设备配置测试依赖后，从本克隆根目录执行：

```powershell
$env:V2_QA_ENGINE_PACKAGE = '<设备配置提供的QA候选engine_r01目录>'
python -B 02_代码骨架/tests/service/test_auto_delivery_r01.py
python -B -O 02_代码骨架/tests/service/test_auto_delivery_r01.py
```

该环境变量仅为测试依赖定位，不进入运行代码。实际位置和依赖SHA记录在TEST_RESULTS.json，缺少依赖会明确失败，不跳过后标PASS。

本包没有修改任何已有依赖清单、Repository业务、Registry、Asset Model、Validator、Path Resolver、QA模块、四生产线或生产路由。新增局部.gitattributes只覆盖本批新增代码/测试/交付资料，保持原始换行字节与SHA一致，未修改根属性文件。

## 发布前真实限制

1. 结构化任务授权由调用方提供并须在上游认证：包含负责人及原批准引用、准确plan_sha256和身份范围。本引擎核对范围，未实现组织账号或数字签名认证，不把任意字符串解释为独立审批证据。
2. 本候选每计划只接受同商品、同任务、同生产线的文件。跨Task、跨线汇总不在本批；CAROUSEL既有四个独立任务如需聚合，应单独审阅上层适配，不能改写QA Task ID或冒用MAIN身份。
3. 本地同文件系统运行，使用mkdir排他占位、xb新文件和rename目录切换；没有分布式锁、自动租约清理或网络共享存储承诺。私有工作目录应由可信调用方管理，当前不声称能抵抗具有同目录写权限的恶意管理员替换路径。
4. fsync文件与目录切换不等于断电级事务；中断由inspect对账。未发布的旧尝试和版本占位不自动删除，重试另立版本。
5. QA来源与正式商品事实仍由QA提供方/负责人负责。本候选核验准确的QA字节、上下文、Profile及覆盖结果，不授予素材使用权或商品发布权。
6. QA报告存原来源路径作追踪，但交付包保存的是通过QA的相同字节副本。原来源在成功交付后变化，不改变既有包；消费成品前可inspect核验最终包和目录。

架构变更为新增独立delivery/engine_r01命名空间，解决受授权文件交付缺口；既有调用方零迁移、既有接口与批准版本未覆盖。合成验证通过后仍需负责人审核候选合同、实际Profile、授权入口及后续生产接入。

开发交付包SHA256_MANIFEST覆盖除自身外的全部新增文件；外部ZIP SHA与包装报告避免自引用。GIT_DIFF.patch包含全部源码、测试、文档、原始日志和当时核验证据，仅排除补丁自身与最终SHA清单；两者也完整收录在ZIP中。补丁以固定基线为准，不包含原工程的额外工作。
