# Codex 新旧工单日常入口 R01（候选）

保留现有两个日常命令，根据明确的工作目的和原始冻结工单进行分流。两种入口均使用可信宿主独立提供的原始文件与 SHA256。当前适用 MAIN、CAROUSEL、SKU。

## 检查已有成图

调用现有 `entrypoints/cli/codex_daily_quality.py --host <host.json> --host-sha256 <SHA256>`。

新版 host 版本 `codex-daily-quality/2-legacy-router-candidate`，purpose 为 QA_EXISTING_OUTPUT。基础字段仍为 work_order（原 TaskIdentity）、request_pin、execution_receipt_pin、image_path、quality_root；CAROUSEL/SKU 的 planned_output 为原计划 expected_size、input_root、filename_pattern。

- 新版工单提供原 manifest_dir，继续使用原日常 PC04 信息及原 QA。缺失或损坏清单不会自动退到历史路径。
- 旧版已完成工单提供原 observation_pin 与 legacy_evidence。legacy_evidence 需要 expected_output_sha256、checklist_pin、reference_pin、reference_image_pins，可选 expected_content_binding。历史 MAIN 存在已独立确认的原寸复核时，可提供 size_review_pin（现有 main-local-review-size-decision/1）；只适用于原图、原冻结工单和该次本地审阅，不授权交付或改变原尺寸记录。
- 输出原工单身份、QA、统一报告、待审或 BAD CASE 返修草案。历史清单不会作为事后生成的原始新版冻结清单使用。缺真实正式审批的旧图仍待审。

原 codex-daily-quality/1-candidate 入口保持兼容。

## 旧工单重新生成新任务

调用现有 `entrypoints/cli/codex_daily_assets.py --replacement-host <host.json> --replacement-host-sha256 <SHA256> --work-root <现有绝对工作目录>`。

host 版本 `codex-daily-replacement/1-candidate`，purpose 为 REGENERATE。字段：

| 字段 | 用途 |
|---|---|
| work_order | 原 TaskIdentity |
| request_pin | 原冻结请求路径及外部 SHA256 |
| conversion_id | 新任务意图的唯一标识；重复同一意图复用对应草案身份 |
| product_catalog | 当前商品配置路径及摘要 |
| catalogs | 当前各库配置路径及摘要 |
| visual_plan | 当前角色要求及 image_set_id |
| carousel_order_pin | 轮播原工作单独立路径和摘要 |
| historical_fact_roots | 如需旧色名兼容，由设备提供原主档及旧用户确认目录，使用原冻结 SourceRef 核验 |
| visual_rule_plan | 如已有当前新工单的视觉规则计划，按新身份传入 |

所有 pin 均为 {path,sha256}。引用路径可以相对本 host 文件目录，根目录由本机提供。旧批准只保留为历史证据。

入口保存同一转换意图的新版草案，调用现有规格、AssetDispatcher 和当前 PC01—PC04 预检。源资料或当前规格不一致时停止。返回新的 Task/Run、当前素材选择、PC03 审阅清单和 PC04 待输出检查表。未具备当次审阅、素材用途确认和 Prompt 时，退出状态为 2 且保留详细待审/阻断结果；尚未派发、没有生成图片。未来实际出图仍依据现有各产线原生入口。

正常新工单的 `--pc03-host --pc03-host-sha256 --work-root` 调用保持兼容。详情页正式入口继续暂缓。所有新增接口版本为候选，待负责人审核。
