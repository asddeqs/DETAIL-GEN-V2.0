# DETAIL-GEN V2.0 M02 Registry兼容性与素材权限专项报告 B03.4

日期：2026-12-11（Asia/Shanghai）。
分支：codex/b03-4-m02-registry-permissions。
基线：95836e1d71ec2e900216d90690c4a4b6987b830c；已重新核对B03.3本地/远端一致。
结论：专项定位、候选方案和验证已交付，**真实执行阻断尚未解除**。production_authorized=false，execution_allowed=false。

## 1. 最终结果

| 交付项 | 实际结果 |
|---|---|
| 74项错误 | 已逐项提取位置、字段、实际值、记录身份、约束及处理去向；权威原件修复0项 |
| 32条记录 | 全部HX57，与M02四图及15引用无ID/SHA交集；保持原样，交资料维护负责人处理 |
| 权威Registry最终验证 | 577条；native_valid=false、valid=false；仍74错、32条无效记录 |
| 独立兼容性候选 | 577条记录完全不变，仅新文档时间元数据试验；剩72错、32条无效，未生效、未验收 |
| 9项素材权限 | 9个引用申请已准备，实际8张不同图片；新增登记0、新授权0；尚未闭合 |
| 四图既有许可 | 找到4个正式来源决定，原生快照撤销检查通过；仅保留原固定商品测试范围，非实时生产许可 |
| R06路由 | 独立版本候选已形成，三图位坐标/clip及新BBox验证一致；未发布，语义安全区仍未核验 |
| 真实TaskPlan | 按前置条件停止：本批没有创建新REAL_TASK合同、Binding、Manifest、Projection或TaskPlan；B03.3计划仍BLOCKED |

没有修改权威Registry/Schema、原路由、M09、main或B03.1—B03.3，没有运行真实PRE/POST、模型或正式商品审批。

## 2. 权威输入与新增代码

Registry原SHA：61ecf5213da3112b6348846b4a6234b09218597c5ec6dd05145a2bae6d5725c0，577条。
Schema原SHA：07c9bbe55f97f9a47e3ba518c49025736f3c452609af8c554be019bca3fe9d25。
原路由SHA：4c64633d56ce337cb635e815e0d459778adbdaf8818cc45d0b95683608aa72fc。
原生Validator SHA：9394bd9b0c67259e782ea8ff71fa4f831517fd63dc81d181ef79e7ef4026cc61。

输入均沿用B03.3已定位的原字节；实际设备路径在本批local/device.json，公开引用用V1_ORIGINAL、V1_SCHEMA、ROUTE_READBACK、NATIVE等受控根及相对路径。[source_protection.json](source_protection.json)记录原件未变；[native_code_identity.json](native_code_identity.json)记录编译器、准备器和审批快照代码身份。没有读取签名私钥或创建签名。

新增02_代码骨架/tools/b034_registry_permissions.py处理本批诊断/隔离候选/权限申请/路由候选；新增tests/service/test_b034_registry_permissions.py，只覆盖本批差量。不替换原Registry Validator、审批算法或几何算法。

## 3. 74项错误逐项处理

完整可追溯清单：[errors_74.json](errors_74.json)、[errors_74.csv](errors_74.csv)。每项有ERR编号、JSON Pointer、记录索引/资产ID/商品ID、字段、实际值、原Schema位置/约束、错误类型、与M02关联及处理状态。索引按JSON数组从0开始。

| 类型 | 数量 | 原因与本批处理 |
|---|---|---|
| enum | 48 | 22条REAL_PRODUCT_PHOTO各有evidence_level/status两错；另4条通用类型status各一错。字段值在全局枚举已存在，但不满足该asset_type的allOf条件分支。保留，不扩枚举、不自动提升审批状态 |
| const | 18 | 6条PRODUCT_PRESENTATION_REFERENCE的evidence_level、usage_permission、status各一错。类型角色/批准语义冲突，不能靠伪造APPROVED值修复 |
| type | 6 | 同6条展示参考的product_id为HX57，而该类型要求null。不能为了通过清空商品身份 |
| format | 1 | /updated_at为12/04/2026 17:07:42，没有规范ISO格式与显式时区。原值不转换 |
| calendar | 1 | 同一字段被严格日历/时区检查拒绝；不表示已证明历史日期本身不存在，不能猜测日/月或时区 |

48/18/6/1/1全部保留处理去向，无遗漏。72个记录约束错误不属于M02消费记录；另2个是共享文档元数据错误。

## 4. 32条无效记录及版本判断

逐记录清单：[records_32.json](records_32.json)，含32个资产身份、诊断摘要、关联ERR编号、类型分类、ID/SHA交集及处理去向。

| 记录位置 | 条数 | 类型与关系 | 处理 |
|---|---|---|---|
| /assets/514–535 | 22 | HX57真实产品照片，44个条件enum冲突 | 原样保留，非M02必要记录，不代改 |
| /assets/560、564–565、571 | 4 | HX57约束/风格/动作，4个条件status enum冲突 | 原样保留，不统一提升REFERENCE_ONLY |
| /assets/561–563、572–574 | 6 | HX57展示参考，18 const＋6 type | 原样保留，不改类型语义/商品身份冒充合格 |

全部32条与M02四图、15项历史引用均无资产ID或SHA交集。这里只分析导致M02门禁失败的字段及登记沿革，没有展开HX57业务开发。

在B03.3明确的恢复工作区内，仅定向核对4份同名Schema快照，SHA均为07c9bbe5…，见[schema_snapshot_comparison.json](schema_snapshot_comparison.json)。没有发现已批准的兼容新版依据。不能据此断言Schema全局永不过期，也不能把问题简单归为缺少新enum。

已证实的是“历史登记载荷与当前类型合同不一致”；仅凭记录存在，不能证明其商品事实错误，或证明应当放松Schema。部分记录登记说明还包含R04否决后转R05的沿革，不能将历史REFERENCE_ONLY统一升级为批准。实际原授权、资产角色及正确字段组合需资料维护负责人核定。

## 5. 最小候选及实际原生复验

没有创建HX57记录修复，没有修改枚举、常量、类型或Schema。为提供具体可审方案，仅建立本批local/registry_577_document_timestamp_candidate.json：

- 复制全部577条资产，保持数组顺序及每条记录所有值完全一致。
- 唯一变化为新候选文档updated_at，记录本次候选实际创建UTC时刻。
- 原历史字符串保持原样；此操作不是修复/转换历史时间，也不是新的权威发布。
- 独立候选采用前必须批准元数据语义；候选仍不合格，不能替代当前权威源。

详见[timestamp_candidate_proposal.json](timestamp_candidate_proposal.json)。实际两次调用同一原生Validator及同一原Schema，结果在[native_validation_results.json](native_validation_results.json)：

| 输入 | 条数 | enum/const/type | format/calendar | invalid_records | native_valid / valid |
|---|---|---|---|---|---|
| 当前权威原件 | 577 | 48 / 18 / 6 | 1 / 1 | 32 | false / false |
| 独立新文档时间候选 | 577 | 48 / 18 / 6 | 0 / 0 | 32 | false / false |

候选中只消除了2个元数据约束错误；**不能写成权威Registry已修复2项或已通过**。原生进程两次退出码均0，仍按结果字段false处理。没有用437条旧库替代577条当前库，也没有删无效行。

## 6. 四图、15引用和9项申请

完整逐引用结果：[permissions_15.json](permissions_15.json)。每项记录图位/次序、商品/SKU、资产ID、源文件SHA/位置、职责、Registry状态/范围、原生正式来源覆盖、撤销状态及后续处理。

[permission_counts.json](permission_counts.json)区分引用次数和文件数：6个未登记引用实际只有5个不同SHA，其中B/C重复使用同一张R06 A光色图；另3项待审动作引用为3张不同图。因此9个待处理引用合计8张不同图片，不能重复登记同一原字节。

[permission_requests_9.json](permission_requests_9.json)逐项绑定B03.3真实候选task/run/group/module/photo、源文件、SHA、角色和selector。5张未登记图只有PROPOSED_ONLY身份建议，没有冒充正式资产ID；3张动作图保持原asset_id/CANDIDATE/REVIEW_REQUIRED。现有动作记录的native记录digest已附，所有申请grant_ready_for_signature=false、PENDING_NOT_APPROVED。

| 对象 | 本批取得的证据 | 实际状态 |
|---|---|---|
| 6个未登记引用 | 原图SHA、历史次序/职责、当前申请身份 | 登记申请已准备，未登记生效，无新执行授权 |
| 3个候选动作引用 | 原ID/记录digest、动作角色、申请范围 | 未改APPROVED，未升级为商品事实，无新授权 |
| 4张固定图 | 当前记录digest、正式来源决定digest、原路由允许摘要、原生legacy撤销断言 | 全部匹配；原测试许可保留，不是新生产许可 |
| C图位额外结构图AST-1060702d-4fd0-5e45-8dd8-a3c220e6df87 | Registry有TMT结构用途，正式reference_decisions匹配数为0 | 新任务正式决定绑定缺口单列，不因APPROVED_SCOPE单字段就放行 |

四图详细角色/批准用途见[fixed_references_4.json](fixed_references_4.json)：穿戴比例、离腿正面、侧前弯膝结构与黑色仅颜色职责保持。R06简写角色与正式决定的role/kind/purpose/selector必须精确匹配；本批未伪造新的原生绑定或grant。

## 7. 撤销状态：已核验快照，未证明实时生产许可

实际调用原ApprovalStore.snapshot及四次assert_record，并调用原effective检查正式来源决定；没有调用apply。结果见[authority_revocation_snapshot.json](authority_revocation_snapshot.json)：

- 正式来源文件SHA与原路由32db4b15…锁一致，四个记录digest和决定digest均匹配。
- 生产域策略test_only=false，但approvers=0；状态revision=0、events=0、active_records=0，原生快照重放通过。
- 对四个legacy ID，在这份有SHA的快照内未见revoke/replace，不要求重造既有固定商品测试审批。
- 该文件是恢复快照，不是实时撤销服务；没有证明当前外部权威状态永远未变化，也没有新增签名生产grant。

因此区分“快照撤销检查通过”“原测试范围有效证据”“新任务执行权限”“实时生产授权”。后三者不能由空事件表自动推导。

## 8. R06正式路由版本候选

已形成[route_R06_candidate.json](route_R06_candidate.json)：M02_R06_EXPLICIT_ROUTE_CANDIDATE_R01，版本R06-CANDIDATE-1.0，仅M02/TMT_WARM_KNEE、SKU=null；active、execution_allowed、production_authorized均false，状态CANDIDATE_NOT_RELEASED。保留父路由SHA、R04模板SHA与R06原模板SHA，不覆盖原路由。

编译/准备源码与原权威路由相符，模板为R06 d2a473a245205032fe453128fd8187d9f264125aa6e262565fde95f44b5bd623；旧R04仍为e52ee186bfb1078ef6c4bfed231177f4742030fba65f99e002f8721e0e0581c6。

本批针对新路由候选重新读取模板并验证三图位image_box/clip：[0,536,556,808]、[568,536,556,808]、[0,1356,1124,588]。P02精确相等，不增加容差。复用已保存的测量JS，在本机Edge隔离headless页重新加载字体/getBBox，六个文字BBox与B03.3一致；本次浏览器/JS/DOM SHA在[route_validation.json](route_validation.json)。未生成商品生产图片。

语义安全区和实际成图裁切仍未核验，见[semantic_and_crop_status.json](semantic_and_crop_status.json)。规则保留xMidYMid slice，待任务绑定的新图及产品ROI审核后才能应用；历史裁切证据仅作为来源，不升级为新任务PASS。三个R06场景动作未改。

路由技术引用匹配不是正式发布。没有Registry合格版本、有效素材范围、产品语义安全区及正式合同，不激活路由。

## 9. 第五阶段严格停止

[phase5_gate.json](phase5_gate.json)记录：Registry=false、权限依据未完整、路由未发布，phase5_allowed=false。

因此没有创建新REAL_TASK合同、Binding、Manifest、Projection或TaskPlan，没有签发可供执行的新鲜回执。状态NOT_REBUILT_PRECONDITIONS_FAILED；B03.3旧计划仍BLOCKED。没有复制旧PASS、删除Issue或手改production_authorized制造通过。

## 10. 测试、保护与下一步

本批14项差量测试全部通过，详见tests_delta_final.json。没有重跑B03.1/B03.2/B03.3已通过的测试套件；对尚未通过的Registry及新候选、针对新路由的测量属于本批必要验证。

代码自审、敏感信息及暂存字节SHA检查见review.json/file_sha256.json。权威原件、隔离577条候选、浏览器配置和原始日志保存在忽略的local，不上传；仅上传诊断台账、申请、路由候选、代码及报告。生产授权继续false，M09/main/历史版本不变。

需要负责人决定的具体事项已独立成文：[资料维护负责人待决事项_B03.4_R01.md](资料维护负责人待决事项_B03.4_R01.md)。建议下一阶段顺序及验收标准：

1. 资料维护负责人在独立维护范围解决32条记录的类型/角色/原授权语义，确定元数据更新时间依据；发布兼容版本后，对完整577条权威源运行原Validator，native_valid和valid均true。
2. 对9个引用申请、C额外结构图和当前撤销状态逐项取得适用依据；不改四图既有测试职责，不把动作/光色提升为商品事实，不将申请当作授权。
3. 完成R06产品语义安全区/裁切及正式路由审核；保留R04/原路由和所有历史SHA。
4. 只有前三类依据满足后，进入新REAL_TASK合同和只读TaskPlan构建；真实生图、PRE/POST及商品正式审批仍需另行授权。

本批完成了专项分析、受限候选和验证交付，没有实现Registry及素材权限的正式解除。阻断来自共享非M02记录和未取得的授权/模板依据，不能在M02批次中靠放宽Schema或伪造批准解决。

GitHub分支为codex/b03-4-m02-registry-permissions。推送后的本地/远端SHA核对回执保存在local/github_delivery_verified.json，最终聊天同步报告实际上传结果。
