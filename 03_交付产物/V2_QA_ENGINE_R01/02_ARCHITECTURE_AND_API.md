# 统一QA候选架构与接口合同

版本：`v2-qa-engine-candidate/0.1.0`，候选审阅，未冻结为正式生产合同。

```mermaid
flowchart LR
    A[任务上下文与图片清单] --> C[run_qa]
    B[四线独立QAProfile] --> C
    C --> D[有上限的字节快照与SHA]
    D --> E[复用MAIN严格PNG/JPEG解码]
    E --> F[配置化文件与批次规则]
    E --> G[可选Detector边界]
    H[正式事实及确认引用] --> G
    F --> I[逐规则状态与汇总]
    G --> I
    I --> J[原子JSON报告]
    J --> K[消费前is_report_current]
```

默认没有任何实际视觉检测器、网络服务或自动发布路径。产品事实来源与使用审批由调用方及负责人负责，不由图像推断替代。

## 公共入口与实际字段

```python
run_qa(task_context, image_assets, qa_profile) -> dict
is_report_current(report, task_context, image_assets, qa_profile) -> bool
```

入口位于 `ecommerce_visual.quality.engine_r01`。输入须是JSON兼容对象；本机路径由调用方传入，公共代码没有用户目录/盘符常量。不存在对Registry、Asset Model、Validator或Path Resolver的修改/导入。

`task_context`：

| 字段 | 约束 |
|---|---|
| task_id / product_id / production_line | 非空字符串；production_line为MAIN/CAROUSEL/SKU/DETAIL；与Profile一致 |
| slot_id | 可选。单图任务传入时必须与图片slot一致；批次可不传，由expected_slots约束 |
| sku_id | SKU线必需，与asset一致；本候选非SKU线不接受sku身份字段 |
| facts | 可选正式事实包。含record对象、source_ref、record_sha256、approval_ref；SHA按UTF-8、sort_keys、compact、ensure_ascii=False、allow_nan=False的JSON计算 |
| facts.record | product_id必须匹配；SKU检查还要求sku_ids为列表且包含当前sku_id；其他产品事实只能从正式资料及确认输入 |

`image_assets`：按交付顺序排列的list[dict]。每项必需 `asset_id`、`slot_id`、`product_id`、`image_path`（字符串）、`expected_sha256`（任务计划预先绑定的64位小写SHA）；SKU项还有 `sku_id`。不得为通过检查而把实际新SHA自动覆盖原计划SHA。

`qa_profile`：`QAProfile` frozen dataclass。四个导出模板为 `MAIN_QA_PROFILE`、`CAROUSEL_QA_PROFILE`、`SKU_QA_PROFILE`、`DETAIL_QA_PROFILE`。用 `dataclasses.replace` 生成每任务配置，未配置必检规格时BLOCKED，不使用默认猜测值。

| 配置 | 含义 |
|---|---|
| name / production_line | Profile身份及隔离 |
| expected_slots | 精确图位及顺序，不允许重复配置 |
| expected_size | 精确(width,height)，无全局默认尺寸 |
| expected_width/min_height/max_height | DETAIL可替代精确尺寸的长图规格，三者齐备 |
| aspect_ratio / ratio_tolerance | 显式比例；未给时可由expected_size推导；DETAIL未给比例为可选未检查 |
| min_pixels / min_dpi | 前者最低像素量必配；后者可选DPI元数据，不能相互替代 |
| allowed_formats | 当前仅PNG/JPEG，可缩小允许集合 |
| filename_pattern / delivery_root | 文件名正则fullmatch与解析后目录包含关系；不是素材权限校验 |
| report_dir | 独立报告目录，必需；不得传生产输入目录作为默认写入地点 |
| max_file_bytes / max_decode_pixels | 默认32MiB / 4000万像素；超限FAIL/BLOCKED，不默许跳过 |
| regions | 声明的logo/text等框(x1,y1,x2,y2)；只检查边界，绝不冒充内容检测 |
| modes / detectors | 按rule_id覆盖规则等级/接入检测器；未知规则或无来源检测器拒绝 |

最小调用示例仅为合成技术范围：

```python
from dataclasses import replace
from ecommerce_visual.quality.engine_r01 import MAIN_QA_PROFILE, run_qa
profile = replace(MAIN_QA_PROFILE,
    expected_slots=("MAIN-01",), expected_size=(100, 100), min_pixels=10000,
    filename_pattern=r"SYNTH_MAIN_01\.png", delivery_root=delivery_directory,
    report_dir=qa_report_directory, modes={"product_structure": "optional"})
report = run_qa(context, assets, profile)
```

实际商品不能从合成规格复制尺寸或必检豁免。默认product_structure为必检；其余视觉规则默认可选未检查，负责人可配置为必检。必检选型须经任务Profile审阅。

## 输出与状态

每批次和每图片报告均包含task_id/product_id/production_line/slot_id/asset_id/image_path/input_sha256/qa_profile/rule_results、pass_count/warning_count/fail_count/blocked_count/overall_status/report_path；增加not_checked_count避免遗漏。多图批次顶层单asset字段为null，每图片assets[i]保存具体值。批次rule_results保存数量/顺序/唯一身份/报告持久化规则，assets[i].rule_results保存该图规则。顶层计数覆盖两者，每图片计数仅覆盖该图。

每条规则包含rule_id/mode/status/code/reason、asset_id/slot_id/input_sha256/evidence。技术检查错误保留具体code及原因。整体优先级：FAIL > BLOCKED > WARNING > PASS；全未检查为NOT_CHECKED。技术范围PASS仍可含可选NOT_CHECKED，必须同时呈现覆盖范围，不能称“所有画面内容通过”。`release_authorized`与`usage_authorized`始终False。

| 原检测结果 | required必检 | optional可选 | warning警告 | blocking阻断 |
|---|---|---|---|---|
| PASS | PASS | PASS | PASS | PASS |
| FAIL | FAIL | WARNING | WARNING | BLOCKED |
| WARNING | WARNING | WARNING | WARNING | WARNING |
| BLOCKED / NOT_CHECKED | BLOCKED | NOT_CHECKED | NOT_CHECKED | BLOCKED |

NOT_IMPLEMENTED是原因码，不是第六个结果等级。identity/exists/sha256/integrity/input_unchanged/report_persistence不能降级为可选或警告。规则是否强制失败由mode决定；调用方不得修改整体状态来绕过必检项。

错误策略：配置结构不合法、未知规则、来源不完整的检测器配置及执行中Profile变更抛出 `QAConfigError` 或输入类型/JSON校验错误，不生成虚假报告；图片/业务缺失与检测器异常转换为逐规则结果；报告写入失败整体BLOCKED且report_path为null。代码不依赖assert，因此-O行为相同。

## 检测器边界

`detectors.py`是结构化Protocol，**不是空检测器实现**，未注册到默认Profile。`descriptor`必须包含id/version/code_sha256；来源SHA为声明的代码来源，不等于审批或密码学认证。

实际调用：`check(rule_id, snapshot, task_context, binding)`。snapshot带精确 `image_bytes`、图片SHA、asset/slot/product/SKU/尺寸/解码结果及路径提示。检测器应使用image_bytes，不重新从可变路径读取。binding包含context_sha256与profile_sha256。

返回JSON兼容dict：status/code/reason/evidence及input_sha256/asset_id/slot_id/context_sha256/profile_sha256。回执任一关联错误、非法状态或异常，均不会成为PASS。商品/图位/SKU串绑会在调用检测器前阻断。六个产品规则还要求正式事实包一致；不能在缺事实时让AI自行补充结论。

本批未提供实际OCR、视觉平台或远端模型。测试文件中的SyntheticDetector只验证合同与失败路径，不代表已实现图像识别或真实商品检查。

## 报告SHA、新鲜度与持久化

1. 有上限读取完整字节，文件读前后fstat核对；严格解码使用同一字节快照，原图片不改写。
2. 核对实际SHA与asset.expected_sha256，不能从当前图片自动补齐缺失的预期SHA。
3. 绑定整个任务上下文、整个Profile描述（含检测器版本）及有序图片计划/解析路径/SHA。报告发布前重读每图，改变则FAIL；执行中Profile变化拒绝发布。
4. JSON报告自身带report_sha256（排除该字段后canonical JSON）；报告目录内唯一临时文件flush+fsync后replace到唯一UUID文件。失败不返回成功报告路径。
5. 消费者须在每次使用前调用is_report_current：校验报告checksum、引擎版本、完整计划/上下文/Profile及当前图片SHA；任何变化/缺失返回False。它是新鲜度检查，不是overall_status或审批检查，两者还须另外判断。
6. 消费窗口后仍可能发生文件变化；正式接入方应使用通过QA的不可变字节/快照，不能只保存可变路径。checksum不是数字签名，不能抵御攻击者同时重写报告与SHA；不声称验证审批真实性。
