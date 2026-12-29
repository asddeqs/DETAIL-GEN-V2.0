# SKU适配

精确保留product_id、sku_id、颜色、规格、包装数量和展示场景。SKU身份字段须与上下文绑定，值来源为上游已整理的sku_specific_constraints，非R04推断；包装数量/规格按Profile输入类型检查，不替代真实事实审核。

当前仅合成任务编译验证，尚未接入原生生产线；原生接口/模块SHA由保护基线证明未改。
