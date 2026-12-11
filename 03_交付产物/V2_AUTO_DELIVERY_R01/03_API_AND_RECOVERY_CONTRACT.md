# 接口、QA、授权与恢复合同（候选）

真实源码接口位于ecommerce_visual.delivery.engine_r01，实际符号/行号从AST提取登记在API_SYMBOLS.json。

```python
prepare_delivery(task_context, assets, qa_results, delivery_profile) -> dict
commit_delivery(delivery_plan) -> dict
inspect_delivery(delivery_plan) -> dict   # 补充只读对账入口
```

## 输入合同

### task_context

| 字段 | 约束 |
|---|---|
| product_id/task_id/production_line | 明确身份；一计划一商品、一任务、一线（MAIN/CAROUSEL/SKU/DETAIL） |
| delivery_version | 显式便携目录组件，如v001；禁止复用已有版本/未对账版本占位 |
| sku_ids | SKU线非空、有序、不重复且无大小写碰撞；其他线为空 |
| expected_assets | 按批准交付顺序列出的资产规格；不从文件名反推，不根据实际扫描自动补齐 |
| qa_bindings | 以原QA report_sha256为键；值为context（原QA完整任务上下文）和profile_sha256，必须由可信任务提供方选定 |
| document_approvals | 相关资料按asset_id登记sha256、source_ref、approval_ref；缺失不能夹带交付 |
| retry_of | 可选上次delivery_id，只作血缘记录，不赋予重试或清理权限 |

expected_assets每项必须正好包含：asset_id、slot_id、sku_id、sequence（正整数）、role（IMAGE/DOCUMENT）、extension（带点小写）、expected_sha256（预先批准的原字节64位小写SHA）。资产数量和有序身份与输入assets逐项对应；同SKU/角色下slot及sequence唯一；图片按SKU配置顺序、再按sequence升序。

assets为list[dict]：上述asset_id/slot_id/sku_id/sequence/role，另加product_id、task_id、production_line、source_path。source_path由设备/调用方提供绝对路径，必须位于input_roots；同名不同商品不合并。

### delivery_profile

DeliveryProfile的配置入口：delivery_root、input_roots、name、allow_warnings、naming_templates（四线分别配置）、line_directories、sequence_directories、required_qa_rules（四线分别配置）、accepted_qa_versions、image_extensions、document_extensions、max_file_bytes/max_total_bytes/max_metadata_bytes/max_files。

默认警告不放行；默认每文件32MiB、每任务源文件合计256MiB、元数据8MiB、最多100个批准源资产。默认图片扩展.png/.jpg/.jpeg；资料扩展.json/.txt/.md/.pdf/.csv/.svg。核心不执行文档，不对文件格式替QA重新作视觉判定。

默认必要QA包含技术规则和product_structure；DETAIL不强制固定aspect。identity、sha256、integrity、input_unchanged不可从交付必要规则中删除。任务可明确配置其他必检范围，但不能把无检测器的结果当PASS。配置只是候选，须负责人审核后正式选用。

## QA收件校验

qa_results必须是已核实版本的原始QA完整JSON对象列表，不接受只有“PASS”字符串、截图或文件名。

- 核验报告自校验SHA、input_binding SHA、完整原QA context SHA、Profile配置SHA及任务固定绑定。
- 核验顶层与每图商品/任务/生产线；SKU线还核对原context.sku_id和每图SKU；每图slot、asset_id、原路径及预期/实际SHA必须一致。
- 所有IMAGE恰好覆盖一次，无额外QA图片、重复回执或缺少图片。
- 不盲信overall_status：同时核验实际规则及计数，FAIL/BLOCKED一律拒绝；mandatory NOT_CHECKED拒绝；必要规则缺失拒绝。NOT_CHECKED不计通过。
- WARNING默认阻断，仅allow_warnings=True且整体为WARNING/允许规则满足时放行；完整警告code/reason/asset/报告SHA保留在计划和最终资料中。
- 每图原字节重新有界读取，与任务expected_sha256和QA SHA一致；commit再次校验，途中改变阻断。打包成功不能冲掉QA失败。
- qa_bindings是可信上游给出的准确证据选择，不是数字签名。引擎不从图片推断产品事实，也不自行认证提供方审批身份。

未修改/复制现有QA代码。测试直接只读调用上批QA候选生成报告，版本v2-qa-engine-candidate/0.1.0；后续其他版本需显式适配审核，不能默认兼容。

## prepare输出与commit授权

prepare只读：不建交付根、不复制、不写Manifest、不打ZIP，不创建授权，更不自动调用commit。全部条件满足才PREPARED；任何身份/文件/QA/配置/历史版本异常返回BLOCKED及具体errors。计划封存整个输入、Profile快照、目标文件映射和plan_sha256，authorization为null。

负责人通过可信调用方批准具体计划后，将以下授权对象放入plan.authorization，再明确调用commit：

```json
{
  "action": "COMMIT_DELIVERY",
  "authority_kind": "EXPLICIT_TASK_APPROVAL",
  "approved_by": "<经上游认证的负责人身份>",
  "approval_ref": "<原始批准记录引用>",
  "delivery_id": "<准确计划ID>",
  "task_id": "<准确任务>",
  "product_id": "<准确商品>",
  "production_line": "<准确生产线>",
  "delivery_version": "<准确版本>",
  "plan_sha256": "<被批准计划SHA>"
}
```

authorization不属于待批准计划自身的hash，避免授权自引用；其中plan_sha256覆盖除此字段和plan_sha256本身之外的完整计划。没有授权、授权范围错误、计划变化均在写文件前BLOCKED。仅authorized=True或给了某商品泛化授权都不满足接口。任务批准只允许本地文件提交，不等于素材使用或商品发布许可。

## commit事务与防覆盖

1. 核验计划和授权，目标目录或历史版本已存在时不能写入；同计划已成功时先inspect核验成品后返回原回执。
2. 创建唯一.attempts/delivery_id，写入不可覆盖start记录；已有尝试不自动继续。
3. 重新校验全部输入和QA；以商品/任务/版本casefold键mkdir获取版本排他占位。占位不自动删除/复用。
4. 新candidate目录中以xb写入已批准字节副本；资料和原QA副本均来自准确白名单，不递归采集来源目录。
5. 用复用verify_tree核对完整目录及SHA，生成精确成员ZIP；核验CRC、顺序、大小及逐成员SHA。
6. 封存ZIP外最终回执，重核完整候选目录/来源快照，写ready-to-promote记录，再同文件系统rename到正式版本目录；不用replace，不覆盖已有目录。
7. 发生异常保留candidate、占位、start/error记录；磁盘连诊断都拒写时，返回错误及diagnostic_path=null，不能声称诊断已落盘。

运行目录不可由不可信进程写入。当前阻断已存在的symlink/junction/reparse路径，并在操作点复核；没有声称对具有同目录写权限的恶意并发替换提供内核级防护。测试覆盖普通并发竞争与已存在reparse检测，未宣称验证分布式/网络共享存储。

## 输出报告与状态

四状态共同字段：delivery_id/task_id/product_id/production_line/sku_id/delivery_version/file_count/file_list/sha256_manifest/qa_summary/zip_path/zip_sha256/created_at/delivery_status/errors/warnings。

PREPARED的file_count为批准源资产数；COMMITTED的file_count为确切ZIP成员数，另有asset_count与asset_list保留原资产身份及映射。sku_id为本计划明确SKU列表（非SKU为空）。COMMITTED增加committed_at、verification、authorization、report_sha256、archive_exclusions、retry_of。publication_authorized始终False。

| 状态 | 进入条件 | 后续 |
|---|---|---|
| PREPARED | 全部只读预检通过，计划封存 | 审阅后提供准确授权并显式commit；不自动交付 |
| COMMITTED | 正式版本目录存在，ZIP/目录/回执与批准计划完整一致 | 只读inspect或同计划幂等回执，不改写历史 |
| BLOCKED | 缺输入/身份或QA/授权/历史冲突/待对账等安全前置不满足 | 明确原因处理；失败/未知尝试不得自动重放 |
| FAILED | 已授权执行中出现IO等运行异常 | 保存诊断，不认定交付完成；新计划/版本另行批准 |

## 中断、恢复与重试

inspect_delivery只读，重新核验最终回执与原计划身份、资产映射、QA摘要、完整生成成员清单、目录、ZIP CRC/SHA，不只信回执自报checksum。

- 进程在rename之前退出：最终目录不存在，inspect返回BLOCKED/INCOMPLETE_ATTEMPT；原尝试保留，不自动resume或释放占位。
- 进程在rename之后、客户端收到结果之前退出：若全部最终字节匹配，inspect返回原COMMITTED回执；不再复制或生成ZIP。
- 正式包损坏、增添文件或回执身份变更：BLOCKED，不自动修补覆盖。
- 重试使用新delivery_version、唯一新delivery_id、新plan_sha256与新批准；retry_of记录旧尝试。原图相同且QA仍准确绑定时可复用QA证据，不能为重试篡改旧报告。
- 本批没有原地重写/自动断点续拷、强制锁清理或历史归档清理。恢复能力为可信成品对账、保留失败、明确版本化重试。
