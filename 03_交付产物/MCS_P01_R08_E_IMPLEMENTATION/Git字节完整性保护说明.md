# Git字节完整性保护（已获补充批准）

暂存检查发现core.autocrlf=true使Profile和新增适配器的工作区字节与Git暂存blob不同，且下一次检出可能把LF原件变CRLF，导致来源/Manifest/Profile pins失效。首次暂存未提交，失败记录保留。

用户已明确“批准增加本批限定的 .gitattributes”。根文件原有DETAIL规则按原Git blob完整保留，只追加本批候选引擎目录、3候选模块、2测试、交付目录的-text规则，及元数据自身字节保护规则；不改任何其他业务文件的规则，也不改全局Git配置。

实现文件仍为批准的15项；另有这一项获补充批准的Git元数据修改，非新模块。原差异报告的空白上下文触发diff --check，已用零上下文diff保留同样三处变化；原件与候选代码字节均未更改。

验收采用逐文件工作区SHA=暂存blobSHA，再以core.autocrlf=true模拟仅本批路径检出并核对SHA；这只是本批Git传输验证，不是重新采集全工程基线，也没有运行原始引擎。具体命令和结果见本地Git传输核验回执。

保留已测试CRLF字节后，Git默认空白检查把CR当作行末空白。核验命令仅增加本次`core.whitespace=blank-at-eol,blank-at-eof,space-before-tab,cr-at-eol`，正确识别CRLF并保留其他空白检查；未改变全局配置、代码或SHA。
