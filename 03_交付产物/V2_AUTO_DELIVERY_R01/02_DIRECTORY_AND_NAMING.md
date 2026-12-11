# 目录与命名候选规范

单个交付计划只处理一个product_id、task_id、production_line。SKU线可包含显式批准的多个sku_id。不同商品、任务或生产线混入资产列表均阻断。正式版本目录以product/task/version唯一，不允许其他线拼接写入该版本；跨线整包聚合未实现。

```text
DELIVERY_ROOT/                     # 来自设备配置，无业务代码绝对路径
  product_id/
    task_id/
      delivery_version/            # 完整校验后一次目录rename出现
        MAIN/001/<统一名称>.png     # 该计划所选生产线目录
        # 或CAROUSEL/001/...、CAROUSEL/002/...
        # 或SKU/<sku_id>/001/...
        # 或DETAIL/001/...
        QA/<qa_report_sha256>.json
        MANIFEST/manifest.json
        MANIFEST/sha256.json
        REPORT/package.json
        REPORT/delivery.json       # ZIP外最终回执，含ZIP SHA
        package.zip
  .attempts/<delivery_id>/          # 私有尝试/失败诊断，不进正式ZIP
    000-start.json
    010-ready-to-promote.json
    error-<unique_id>.json
    candidate/...                  # 未发布尝试，失败原样保留
  .claims/<scope_sha256>/owner.json # 商品/任务/版本排他占位，casefold键
```

line_directories可为每线配置目录名；sequence_directories可关闭序号子目录。四线目录名互不冲突且不占QA/MANIFEST/REPORT。根目录由设备配置提供，input_roots明确批准可读来源；不自动扩展到整个磁盘，不递归收集来源根中的其他文件。输入列表超出expected_assets即阻断；目录中未登记的其他原资料完全不采集。

默认每条线独立可覆盖的命名模板：

```text
{product_id}_{production_line}_{task_id}_{slot_id}_{sku_id}_{sequence:03d}_{version}{extension}
```

八字段全部来自明确输入。非SKU以NO-SKU作为**组织占位符**，不是SKU事实。extension带点，例如.png。相关文档用同一明确身份、DOCUMENT角色及批准扩展名，不可伪装为已QA图片。

模板必须使用八个声明字段，拒绝属性访问、转换、路径分隔符、路径穿越、Windows设备名、控制字符及不便携尾点/尾空格。目标文件名最多220字符，设备路径长度限制仍以文件系统实际错误为准。扩展名要与批准角色和原文件后缀一致。输出路径casefold去重；相同源路径/相同原字节SHA/重复asset_id/同SKU角色下重复slot或sequence均拒绝。SKU名单也拒绝大小写碰撞。

原图保持原名称与字节；只给新副本命名。商品/SKU/任务等真实关联以任务上下文、显式expected_assets、QA及Manifest.assets为准，不解析文件名反推事实或权限。

## ZIP完整性闭环

1. 先复制白名单图片及批准相关资料，生成原QA JSON副本与REPORT/package.json。
2. manifest.json记录商品、任务、线、版本、SKU、明确assets身份/目标路径/字节SHA及有序asset_order，并记录截至该文件之前的载荷文件清单。
3. sha256.json登记截至其生成前的所有文件（包含manifest.json），排除自身；ZIP预期成员内存清单另外包含sha256.json的准确SHA。
4. package.zip包含上述确切成员、顺序、CRC与逐成员SHA，拒绝额外/缺少/重复/链接成员。
5. REPORT/delivery.json在ZIP外保存最终完整ZIP成员清单/SHA及ZIP SHA，避免ZIP自引用。它自身带report_sha256；最终目录只允许登记ZIP成员、package.zip和该回执。
6. 私有candidate中的已封存回执只有在正式版本目录出现且inspect核验成功时才代表COMMITTED；尝试日志仍标PREPARED/COMMITTING或READY_TO_PROMOTE，不以私有暂存文件冒充发布。
