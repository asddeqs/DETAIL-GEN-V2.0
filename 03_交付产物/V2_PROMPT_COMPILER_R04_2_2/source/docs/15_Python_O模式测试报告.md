# 测试报告

## R04_optimized

Python: `3.12.10 (tags/v3.12.10:0cc8128, Apr  8 2025, 12:21:36) [MSC v.1943 64 bit (AMD64)]`

```text
C:\Users\admin\AppData\Local\Programs\Python\Python312\python.exe -B -O -m unittest discover -s C:\Users\admin\Desktop\DETAIL-GEN-V2.0\03_交付产物\V2_PROMPT_COMPILER_R04\tests -p test*.py -v
```

执行90，通过90，失败0，跳过0，退出0。

| 日志 | SHA256 |
| --- | --- |
| test_logs/R04_optimized.stdout.log | e3b0c44298fc1c149afbf4c8996fb92427ae41e4649b934ca495991b7852b855 |
| test_logs/R04_optimized.stderr.log | 24775716e2de39e818f1e07f3471c37e91b5ef62b7f8e8cebd91afaa65505411 |
| test_logs/R04_optimized.combined.log | 24775716e2de39e818f1e07f3471c37e91b5ef62b7f8e8cebd91afaa65505411 |

## R01_optimized

Python: `3.12.10 (tags/v3.12.10:0cc8128, Apr  8 2025, 12:21:36) [MSC v.1943 64 bit (AMD64)]`

```text
C:\Users\admin\AppData\Local\Programs\Python\Python312\python.exe -B -O -m unittest discover -s C:\Users\admin\Desktop\DETAIL-GEN-V2.0\03_交付产物\V2_PROMPT_COMPILER_R04\test_artifacts\R01_baseline -p test_compiler.py -v
```

执行48，通过48，失败0，跳过0，退出0。

| 日志 | SHA256 |
| --- | --- |
| test_logs/R01_optimized.stdout.log | e3b0c44298fc1c149afbf4c8996fb92427ae41e4649b934ca495991b7852b855 |
| test_logs/R01_optimized.stderr.log | a2632bee2150a6ea18d913e94481bb6db186d667d05b2636d09e041dc0a87805 |
| test_logs/R01_optimized.combined.log | a2632bee2150a6ea18d913e94481bb6db186d667d05b2636d09e041dc0a87805 |

全部函数名称/状态和日志SHA在evidence/test_runs.json。初始开发测试的错误码断言误把版本对应错误当类型错误，实际始终拒绝；按原Schema实际约束纠正诊断类别后重跑。上下文变量测试初次使用了重复端点，改为独立扩展字段验证传递；重复端点拒绝测试保留。两次初始失败日志均保留在evidence，未修改历史测试、删除失败项或放宽业务要求。
