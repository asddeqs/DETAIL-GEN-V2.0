# MSI与原始备份复用核验

实际时间见packages.local.json和FINAL_PREFLIGHT.json。

|包|字节|实际SHA256|签名|R07保留的官方来源|
|---|---:|---|---|---|
|Edge45|294813696|8bfccaf626627e37b72e3e57108530b1479fac5710f939e528866cc1095ca172|Valid，Microsoft Corporation|https://msedge.sf.dl.delivery.mp.microsoft.com/filestreamingservice/files/c2bf670e-30a9-46a9-b0e2-9ec403428385/MicrosoftEdgeEnterpriseX64.msi|
|Edge61Rollback|295178240|e6f4cba7a03701b795195fc4b8b95fc9658f71cf421e1b01580dd6abe609c09e|Valid，Microsoft Corporation|https://msedge.sf.dl.delivery.mp.microsoft.com/filestreamingservice/files/c59768fe-8477-4787-8fcb-db3a04d957d3/MicrosoftEdgeEnterpriseX64.msi|

两包重新计算SHA、Authenticode、主体及尺寸均通过，来源与R07同一记录/内容SHA一致，没有声称获得额外外部公证。回退日志目录已创建并用独立探针验证写入/回读，探针保留，未产生安装日志或运行安装器。回退预留时间未确定，C07整体BLOCKED。

原4项索引/ACL/结论文件SHA比对Git中A固定索引通过；目录成员48项一致，文件计数932一致；3个关键文件msedge.exe、版本目录msedge.dll、Installer/setup.exe可读且SHA一致。未生成新的原始备份清单，未复制或覆盖备份，未重算全部932文件SHA；不扩大为新的全量内容验收。原备份不含个人User Data。C08 PASS仅限本轮规定的复用检查。

回退执行职责用户已确认，但复核人/异常责任人/窗口/最晚回退时间/预留时间未确定。沿用R08-B失败回退清单：失败停止MAIN-GEN、不循环重装；3010待管理员安排，1641暂停记录；恢复后需重新核验.61实际EXE SHA/签名和运行证据，不直接复制备份覆盖系统。C09 BLOCKED。
