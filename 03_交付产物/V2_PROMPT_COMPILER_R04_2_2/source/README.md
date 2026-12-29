# R04.1 正负号归一化最终微调候选

状态：**IMPLEMENTATION_COMPLETE / READY_FOR_REVIEW**，等待一次最终独立复审。

父Commit 3bc4467bdceb062c774ede007285a43004096960。独立分支codex/v2-prompt-compiler-sign-normalization-final。本轮只修复FC-R02-001：有效视觉值中的数值+/-、小数和单位按词法保留，仍绑定原字段。运行代码只改compiler._content_value及显式版本标签；contracts.py/core.py/metadata筛选/Profile预检全部不变，没有新引擎或运行模块。

当前248项＝原213＋新增35，普通/-O全部通过；原213/173/90/48亦在原字节副本分别普通/-O全通过。原两组符号碰撞先在旧ZIP复现，再原样重放通过；原metadata和Profile三个攻击也在新版本两种模式通过。完整源码ZIP新解压复测见08及REPRODUCTION_REPORT.md，Git/SHA见GIT_VERSION.json与SIGN_CHANGE_MANIFEST.json。

运行：`python -B -m unittest discover -s tests -p "test*.py" -v`，优化模式加`-O`。统一入口、八槽和四线Profile不变；PASS仍仅指编译范围。数值方向差异按既有近似规则可WARNING，已不再因精确指纹碰撞FAIL。

本轮当前报告为01_原始问题复现、02_正负号归一化、03_CAROUSEL内容指纹回归至10_未解决问题清单。其他从父Commit继承的报告作为历史来源保留，以本README和本轮报告为准。

历史6592项（旧范围5987＋最新审核605）只读保护。Schema/Registry原字节，Registry保持SPECIFIED_NOT_ACTIVE。不接真实生产、不推送、不启动下一批。完成后停止等待负责人审核。
