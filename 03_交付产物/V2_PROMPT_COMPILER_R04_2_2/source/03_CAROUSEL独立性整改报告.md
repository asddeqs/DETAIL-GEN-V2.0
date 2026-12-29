# R04-IR-002 CAROUSEL内容独立性

原行为：仅task_id/image_slot_id变化会令整段Prompt SHA变化，从而把重复构图/卖点当独立。当前不以身份或整段原始文本SHA单独判定。

在单图正常编译后，以实际used_in_prompt绑定变量形成normalized_content：视觉/内容类槽位的非身份非引用字段，以及由真实渲染绑定证明的composition/selling_point/visual_focus/action/scene等结构化内容。PROCESS_INPUT/OUTPUT类元数据不作内容证明，selling_point在R04中映射到input_snapshot_ref时，仅按明确且实际被渲染的context_binding取真实值。

任务/图位/记录/时间/来源SHA、未知随机上下文变量、变量名本身、模板ID和版本不能制造独立性。格式规范化包含Unicode NFKC、大小写/空白/标点、UUID/长hex/显式nonce等；不调用AI语义服务。返回content_fingerprint、core_content_fingerprint、effective_prompt_content_sha256、实际Prompt SHA及归一化数据，计算对象透明。

composition_id/selling_point_id有明确值时保留并检查空值与同ID映射冲突。兼容原90项中已有的composition/selling_point标签：缺显式_id时把原输入标签作为legacy别名记录，source明确标注，不生成UUID或假造计划ID。同一卖点可共享但构图不同；同一构图可共享但visual_focus不同，只要真实变量进入Prompt并形成有效差异。只修改任意ID而内容不变仍失败。

精确/规范化重复内容：后续重复成员FAIL、Prompt为空；单图失败不占用成功成员的内容集合。仅模板文字变化或核心焦点相同且内容相似度>=0.90时不自动PASS：保留已编译候选，compile_status=WARNING，content_independence_status=NEEDS_REVISION、明确复核提示。用户要求的四个轻量编译状态保持，NEEDS_REVISION只是批量内容结论字段。

| 身份字段不同、内容相同 | 编译状态 | 内容指纹 |
| --- | --- | --- |
| REPAIR-TASK-0 | PASS | f983ab1f2ce602ef0c4c6fe0bb254466890effd79f9bf160092eebb4c92dce05 |
| REPAIR-TASK-1 | FAIL | f983ab1f2ce602ef0c4c6fe0bb254466890effd79f9bf160092eebb4c92dce05 |
| REPAIR-TASK-2 | FAIL | f983ab1f2ce602ef0c4c6fe0bb254466890effd79f9bf160092eebb4c92dce05 |
| REPAIR-TASK-3 | FAIL | f983ab1f2ce602ef0c4c6fe0bb254466890effd79f9bf160092eebb4c92dce05 |

| 真实卖点/构图不同且商品事实共享 | 状态 | 内容指纹 |
| --- | --- | --- |
| REPAIR-TASK-0 | PASS | e0889b388abdfd9fadf8f344e0c099b482765f715db940623b9e70a2b1b0bb93 |
| REPAIR-TASK-1 | PASS | c77520789cb978b2bcddeaa20b178087ddf968fd13b1f75f89318404aaac5f73 |
| REPAIR-TASK-2 | PASS | 51e9f62f248f3fa5806989c03aedc1f2e36c6e82edd027d9dc4acc75f6abfd45 |
| REPAIR-TASK-3 | PASS | 196ac3e9ed5f1634e515afcc216f96081f7d1f119f886611789de668c82a4858 |

完整输入/结果见evidence/carousel_proofs.json；test_carousel_01～28覆盖精确/近似/随机/仅record/仅来源SHA、四卖点/四构图、共享事实/风格、英文、失败隔离及显式引用。判断是合成的结构化渲染内容比较，不是实际像素差异或任意自然语言语义证明；未知差异必须上游解释/复核，不宣称图像生成质量已通过。
