# 定向盘点、复用与缺口

## 盘点范围

只读扫描桌面08_迁移包_R01.zip（11050成员、325个脚本）和08_DETAIL_TMT优先准备集_R01.zip（241成员、32个脚本），以及公司当前固定基线中的交付/文件/路径相关目录。不执行迁移脚本，不重复全项目审计。按交付/命名/Manifest/SHA/ZIP/重试名称及脚本内容定向登记候选，分别2738与52项；每项原字节SHA、路径、大小与命中依据见MIGRATION_INVENTORY.json。候选包含重复历史副本/审阅材料，不等于已确认的可复用运行模块。

## 用户12类能力映射

| 盘点项 | 已核实证据 | 本批处理 |
|---|---|---|
| 历史自动交付代码 | VISUAL_RULES/finalize_delivery.py为portable_review脱敏审阅衍生件，含白名单ZIP x模式；DETAIL verify_delivery.py为具体模板/样品交接验收 | 只读参考，不导入其硬编码任务、专用审批或业务流程 |
| 文件命名规则 | 各具体任务的文件名/交付清单；未核实已批准的四线统一可调用命名模块 | 新增八字段模板适配；文件名只组织，不当事实/权限 |
| 商品/SKU目录 | 历史按商品任务组织、V1任务目录及报告 | 沿用隔离原则，设备配置根目录，按商品/任务/版本/线/SKU/序号组织 |
| MAIN交付 | MAIN-GEN README及现有模块/测试重在输出和冻结约束；定向盘点未发现独立统一文件交付合同 | 保留原模块不改；本批MAIN模板为新候选，非宣称历史正式规范 |
| CAROUSEL交付 | V1_DATA任务evidence/carousel-generation与carousel-sku历史记录；已有G0.2四图独立任务边界 | 不冒用历史Task；本候选单任务内检查显式顺序，跨Task聚合待另批授权 |
| SKU交付 | V1_DATA中carousel-sku任务准备/更新记录 | 显式SKU白名单、每SKU图序，不从文件名推断SKU |
| DETAIL交付 | assets/DETAIL_V1/.../M05-M10_内容策划与SVG模板_R01/验证/verify_delivery.py（SHA 7ae521b56c8c857aee2c4a9a05fe82f5ed8ce8dab1e295407b89a8b512a6231c）及历史交付清单 | 只参考来源保护、模板/输出SHA，不搬入DETAIL专用内容审批 |
| Manifest | 原baseline_verification.py检查确切file_count/paths与archive集合 | 复用完整白名单算法；新增明确交付schema_version=1及身份映射，避免自引用 |
| SHA清单 | V1通用digest，原16–17行 | 原文提取，继续用于目录核验、ZIP与回执；外部统一小写展示，保留原函数大写返回 |
| ZIP与校验 | 同源load_baseline原42–55行：casefold去重、拒绝链接、成员SHA/大小；审阅衍生脚本含ZipFile x模式 | 参数化适配算法；补CRC、顺序核对及受限成员大小；ZipFile/标准库复用，不造ZIP格式实现 |
| 历史交付报告 | DETAIL交接报告、V1_DATA商品交付清单及最终验收 | 作为历史结构依据，不继承历史PASS/授权；新回执绑定计划和成品SHA |
| 失败与重试 | DETAIL M01生命周期有专用Run/锁/检查点；不属于通用交付工具 | 不复制专用机制。补最小本地attempt诊断/版本排他占位/只读对账，新版本重试 |

## 原文复用来源及用途

源：assets/V1_DATA/05-Prompt引擎/阶段A候选/scripts/baseline_verification.py。

SHA256：`97b859f3f99b284dff4116eec74f2d61a6b78a3c32365aa639696c8889190cd3`。

原始包清单登记EXACT_COPY、YES_COPY_ONLY、NO_HISTORICAL_OR_CANDIDATE（不得升级成已批准生产版）。只提取通用纯函数及其BaselineError依赖：digest（16–17）、relative_name（20–26）、verify_tree（62–79）。逐函数文本SHA及原清单行在REUSE_PROVENANCE.json；SOURCE_INTEGRITY.json再次比较源函数文本和当前提取文本相等。

ZIP参数适配保留既有集合/大小/SHA算法，去除baseline-lock和固定工程目录耦合。没有导入Registry、Path Resolver或DETAIL任务执行器。缺失部分仅为统一计划、QA合同校验、授权范围、命名投影和失败留痕。

## 真实缺口

- 无已批准统一交付Profile；本批命名/目录/状态与报告均为候选合同，等待负责人审阅。
- 无组织审批认证服务；上游须认证approval_ref/approved_by及任务绑定，当前不提供身份签名或权限审批。
- 无四独立CAROUSEL Task聚合合同；不得改写已有Task/QA身份凑成一个包。
- 无分布式交付、自动占位回收、远端上传或平台发布能力；本批不实现。
- QA中未实施的产品/OCR/视觉规则仍保持未检查。默认必要产品结构规则不能通过，除非任务明确批准合适的必要QA范围并接上真实检查。
