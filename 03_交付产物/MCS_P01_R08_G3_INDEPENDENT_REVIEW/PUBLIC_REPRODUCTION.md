# G3公开证据与复现边界

公开审核报告及Decision绑定固定Commit `9bebc107e53e3354e4c0e82ee18eaf54f92e051a`。

`probe_native_pipe_eof.py`为实际执行脚本的原字节，未做路径替换或脱敏。脚本通过命令行接收仓库和结果路径，没有私人路径字面量。`pipe_normal.json`、`pipe_optimized.json`是该脚本实际写出的结果原件，未脱敏、未重写。完整帧对照仅stub快照元数据，不提供真实Job或CIM证据。

下面仅为使用占位符的复现模板，不是声称原样执行的命令记录：

```text
MAIN_PYTHON -I -B probe_native_pipe_eof.py REPOSITORY_ROOT RESULT_NORMAL_JSON
MAIN_PYTHON -I -B -O probe_native_pipe_eof.py REPOSITORY_ROOT RESULT_OPTIMIZED_JSON
```

`verify_fixed_evidence.py`也是实际只读核验脚本原件；它接受仓库、原始G2证据目录、原始引擎目录和输出路径，重新计算固定版本/保护源码/性能/证据SHA。`FIXED_COMMIT_AND_EVIDENCE_CHECKS.json`为最终脚本实际写出结果。早期证据没有Manifest顶层字段时明确保留null，不伪装为嵌入了最终pin。

仅 `PUBLIC_MANIFEST.json` 明列的文件可以公开。`probe_truncated_frame.py`及所有LOCAL_ONLY附录只留本地；完整Job尝试在READY受阻，未到截断帧用例，其工具traceback不能变成新的性能或通过证据。禁止上传原始G2私人路径/命令行日志。
