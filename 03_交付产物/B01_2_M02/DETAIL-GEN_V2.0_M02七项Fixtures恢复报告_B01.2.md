# DETAIL-GEN V2.0 M02 七项 Fixtures 恢复报告 B01.2

日期：2026-12-10。范围：七项原始 TEST_ONLY Fixtures 的定向寻找及恢复门槛核查。

**本批找回 0 项、仍未定位 7 项。已解决 D:/Users/Administrator 的正常授权读取问题，并实际完成该目录的定向检查；没有将脱敏件、合成单元测试文件或历史其他任务文件充作原件。完整引用链恢复验收未达到。**

“未定位”仅限本报告明确检查的范围，不等于认定文件在公司电脑上不存在。

## 1. 分支和保护边界

- 从 B01.1 Commit `89c8119c47966f171915e0855088775253e48528` 新建 `codex/b01-2-m02-fixtures`。
- 没有合并此前开发分支，没有修改 main。
- B01/B01.1 报告、恢复原件、环境及历史 SHA 均保留。
- 没有修改 Adapter、Bridge、RuntimeProfile、TaskPlan、原生编译/摄影/准备逻辑或 M09。
- 当前其他任务对 `test_path_resolver.py` 的未提交修改不属于本批，未修改、未暂存。
- 本批私有访问记录和临时测试数据位于 `03_交付产物/B01_2_M02/local/`，不上传 GitHub。

## 2. D:/Users/Administrator 的授权访问

普通工具及审批通道最初仍被 Windows 拒绝读取；当前普通令牌不是管理员。没有使用 takeown、icacls 授权、Set-Acl、Set-ExecutionPolicy 或所有者修改。

已向用户说明具体目录、目的和只读边界，用户明确回复“允许只读管理员检查”。随后通过 Windows UAC 启动管理员读取。

首次使用 Windows PowerShell 5.1 启动后未产生结果；普通会话复现显示该解释器在加载脚本时被执行策略阻止。这一次不记为读取成功，也未更改其策略。之后使用本机已有 PowerShell 7.7.0，按原有 RemoteSigned 策略运行相同 SHA 的脚本，实际返回结果。

读取脚本：`02_代码骨架/tools/b012_read_fixtures.ps1`。

执行时 SHA256：`246e9f5d7f44b8c590db0229f6bcce5a7205db5aa02f4157dd1bf116513e52ea`。

实际记录：[administrator_read.json](administrator_read.json)。未脱敏原始记录：`local/admin_read_R02/read-result.json`；实际执行上下文：`local/admin-execution-R02.json`。

| 检查项目 | 实际结果 |
|---|---:|
| 遍历目录 | 14,233 |
| 七项同名普通文件候选，逐项计算 SHA | 233 |
| 尝试读取 ZIP | 632 |
| ZIP 内七项同名候选 | 0 |
| 精确 SHA 匹配/恢复 | **0** |
| 未跟随的重解析点 | 35 |
| 无法解析的旧应用 dump ZIP | 2 |

2 个 ZIP 错误属于旧应用转储，不包装成全部 ZIP 通过；原错误全文留在 local，不上传其中的应用用户标识。

执行后再次以普通令牌读取该目录，仍然得到拒绝访问。这与本批只使用临时管理员读取、未给普通账号永久授权的行为一致；不是对全部 ACL 的独立审计证明。脚本源码和 AST 检查均未发现安全设置修改命令。

## 3. 未覆盖材料的定向补查

没有重做 B01.1 的全盘普通文件哈希扫描。补查目的分别为重解析目标、非 ZIP 容器、改名备份及嵌套交付包。

### 3.1 D 目录的重解析目标和非 ZIP 材料

通过同一授权只读方式，仅记录前一次未保存的元数据，见 [remaining_materials.json](remaining_materials.json)。原始详细清单为 `local/remaining-metadata.json`。

- 35 个重解析点未被跟随；可解析目标主要指向旧 `C:/Users/Administrator` 配置/兼容路径，而当前该根目录不存在。另有不能取得目标的条目，未宣称已验证其内容。
- 200 项非 ZIP 文件按路径/文件名分类：192 个应用运行库 gzip 资源、7 个阿里工作台应用 TAR、1 个 WPS 图片应用 7z。没有发现以 DETAIL、Fixture、迁移或备份命名的项目容器。
- 这些软件容器只完成目录用途分类，没有声称逐成员完成项目数据验证，也没有为搜索项目数据展开无关软件包。
- 1 个类似改名 Fixture 的文件实际为 Edge webapp manifest；已计算 SHA，不匹配七项锁定值，未恢复。
- 元数据补查没有目录枚举错误。

### 3.2 历史交付 ZIP 的嵌套内容缺口

只检查 Desktop、Documents/Codex、Downloads 中 113 个 ZIP 的成员元数据，寻找此前未递归检查的嵌套包，没有重复普通文件哈希。

唯一嵌套 ZIP 是 B01.1 官方 Python 嵌入包中的 `python314.zip` 标准库，不是项目交付数据。未发现嵌套的项目数据包。见 [nested_archive_check.json](nested_archive_check.json)。

## 4. 七项文件、原 SHA 和大小

逐项账本：[fixture_ledger.json](fixture_ledger.json)。SHA 继续采用 B01/B01.1 锁定值，没有更新或降级。

下列大小来自完整迁移清单的**原文件声明大小**，不是本批读取到原件的实测大小。由于没有找到原件，每项实际来源路径、实测大小和恢复后 SHA 均为 null；不能用包内脱敏件的大小填充。

| 文件 | 原始锁定 SHA256 | 清单大小/字节 | 本批结果 |
|---|---|---:|---|
| fixtures/binding.json | `971daabf7774994f9b02b147f2ff984fd9deb84571e99e68441dcae9fa706e1d` | 5076 | 未定位 |
| fixtures/input.json | `4153b7a992af5986a88b3320ba0ecbecd425933a9eaa313abbdd613918f06777` | 815 | 未定位 |
| fixtures/manifest.json | `ff326d17bb196799fa6115e636aa9cdd1769cc992827b42437a2f1e072cd3d05` | 1371 | 未定位 |
| fixtures/requests/projection.json | `ff1083cba68f197dbf6fd90aae0367834b7cd04cab7a626d67e680abc2230b77` | 1476 | 未定位 |
| fixtures/reviews/semantic_review.json | `39ca147c0139cd893bed9e2ec9dca2c8f3d3c067649c4d732dc97d0f582d73d6` | 1207 | 未定位 |
| fixtures/task_data.json | `14cc5ca5e6526daa5c2b41275e80dc1ba3f0c166936543541dcfa17f8efe028e` | 764 | 未定位 |
| fixtures/text_mapping.json | `6f717b365ba66a19e1f6a21be58f7d52520b5d825dc689a7b1cc72e11200b4a1` | 993 | 未定位 |

版本来源记录仍为 `20261209_DETAIL_02D-3B前置环境准备_R01/runtime_v1/`。证据是完整包 `manifests/07_完整SHA清单_R01.csv` 的 source_root、relative_path、bytes 和 sha256，而不是本批假设出来的物理来源。

## 5. TEST_ONLY 完整路径 overlay

**BLOCKED_NOT_EXECUTED。** 七项精确原件未齐，不从脱敏审阅件重建替代品，不生成伪历史 Fixtures，不覆盖 B01/B01.1 路由或运行目录。

## 6. Task、Binding、Manifest、Projection 引用核验

**BLOCKED_NOT_EXECUTED。** 原始 Binding、Manifest、Projection 不可用，不能完成当前原生引用链核验。本批没有将 B01.1 的审阅关联检查升级成原件验证 PASS。

## 7. TaskPlan 实际构建

**BLOCKED_NOT_EXECUTED。** 用户指定“完成恢复后”才继续该步骤，本批未满足恢复前提，因此未调用 TaskPlan 来伪造进展。B01.1 历史构建报错记录保留，不能算作本批新运行。

## 8. V1 Registry 原生 Validator

**BLOCKED_NOT_EXECUTED。** 当前任务输入/合同链不完整，未运行原生 Validator。B01.1 找到精确 V1 Schema 的成果保留，文件身份确认不等于当前 Registry 验证通过。

## 9. scene_gate 当前任务适配

**BLOCKED_NOT_EXECUTED。** 原始 Binding 和 Projection 缺失，不能证明当前任务选择和绑定正确。既有 scene_gate 代码及其 SHA 未修改。

## 10. PrdPrefill 权威依赖合同

**仍为未验证。** 本次未找到新的当前 M02 正式依赖合同证据。B01.1 对候选/历史兼容脚本的分类不变，不把找到脚本或文件存在当作权威合同通过。

上述六项独立状态另见 [downstream_checks.json](downstream_checks.json)。原生 PRE/POST、生成、SVG/PNG 和视觉验收均未执行。

## 11. 代码和测试

本批只新增管理员只读恢复工具、其测试、local 排除规则和报告；`.gitattributes` 为该读取工具保留 LF，使审核时的脚本 SHA 在 Windows 检出后仍可复核。没有重写已有编译、摄影或准备逻辑。

读取工具行为：

- 必须在正常管理员会话运行，普通令牌在读取来源前被拒绝。
- 不跟随重解析点，文件和 ZIP 只针对七项同名候选。
- 仅 SHA 完全匹配时解析 JSON 并写到本批新目录；复制后再核对 SHA。
- 不覆盖已有不同内容；输出边界和 CreateNew 防止越界或覆盖。
- JSON 语法通过也不会被标记为原生结构合同或引用核验通过。

测试脚本：`02_代码骨架/tests/service/test_b012_read_fixtures.ps1`。

**本批新增 9 项测试全部通过**：源码解析、七项 pin 与 B01.1 一致、无安全设置修改命令、精确字节/JSON 复制、错误 SHA 拒绝、既有不同内容不覆盖、非法 JSON 拒绝、输出越界拒绝、普通令牌完整脚本拒绝。

测试为清晰标记的临时合成数据，只位于 `local/helper_tests_R01/`，使用 `fixtures/unit-test.json` 等专用测试名称；不是任何目标历史文件，也没有进入实际运行目录。测试通过不能算作找回文件。

证据：[helper_tests.json](helper_tests.json)、[environment.json](environment.json)。本批未重跑 B01.1 的 192 项历史组件测试，没有将旧通过结果计为本批新通过。

## 12. 验收结论与下一步

- **完成**：指定 D 目录的用户授权管理员读取；其七项候选及 ZIP 检查；重解析/备份元数据和嵌套交付缺口核对；恢复工具的 9 项测试。
- **未完成**：七项原始 Fixtures 恢复与 M02 完整引用链。恢复数量 **0/7**。
- **仍受阻**：完整 overlay、TaskPlan、当前原生合同核验以及后续 PRE/POST TEST_ONLY 集成。
- 没有调用真实生图服务，没有生成 SVG/PNG，没有正式生产或验收通过。

下一步应针对这七个 SHA 的特定原始资料版本继续定位，不再把已查 D 目录或当前两个迁移包作为有待重复扫描的线索。现有证据无法确认新的精确来源位置，本报告不虚构一个待搜索来源，也不要求用户重新上传。

本批提交仅保存已审核的只读工具和脱敏调查结果，不代表 Fixtures 恢复完成；实际 Commit 和远端 SHA 核对在交付回复记录。
