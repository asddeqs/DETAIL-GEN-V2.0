# Profile保护回归

contracts.py与3bc4467逐字节相同，compiler中Profile预检/任务顺序/映射/展开调用链AST完全相同。没有改变必填槽、默认顺序或错误合同。

原持久化非法Profile＋合法任务compile_slots攻击直接使用审核输入重放，普通/-O均阻断且空Prompt。原metadata增删两个攻击亦同脚本原断言通过，三项合计各3/3。脚本/输入原字节和完整输出保存在evidence/previous_attack_replay，与之前独立审核对齐。

原213（90＋83＋40）所有Profile/任务顺序专项继续在新核心真实执行，逆序/自定义有效顺序及失败空Prompt守卫未回归。历史213/173/90/48源码副本普通/-O也分别完整执行。
