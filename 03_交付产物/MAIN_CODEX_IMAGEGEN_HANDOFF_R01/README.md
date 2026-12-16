# MAIN-01 Codex 生图及 QA 接入 R01 候选

Codex 接单后，沿用 MAIN 规则编译器生成指令和参考素材列表。新入口核对商品、规格、工单、Run、图片尺寸、指令和素材批准，复制已核对的参考图供本次 ImageGen 使用。同一个 Run 只会发出一次生图调用参数。

## Codex 宿主操作

1. 从已登记的工单取出完整 TaskIdentity、MAIN 编译结果及素材路径。将它们分别放在 request JSON 的 identity、compiled 和 files 字段中。files 以编译器输出中的素材 ID 为键。
2. 宿主从可信审批来源取得本次本地待审批准及其文件指纹。批准使用范围为 MAIN01_CODEX_IMAGEGEN_LOCAL_REVIEW，decision 为 APPROVED，binding 由 main_imagegen_review_binding 生成。任务输入里的声明不能替代宿主批准。
3. 执行 prepare。Codex 读取 imagegen_args，一次调用 ImageGen，使用返回的参考图顺序和完整编译指令。工具超时或结果不明确时，保留已占用的 Run 并核对结果。
4. Codex 将本次工具返回的 PNG 放入本地宿主可读目录，取其 SHA256，与 prepare 的 receipt_identity 一起写入 tool-result JSON。字段为 identity、frozen_sha256、engine（CODEX_IMAGEGEN）、output_path、output_sha256。该记录由拿到工具结果的 Codex 宿主写入。
5. 执行 submit。它核对 Run 及 PNG 字节，保存 MAIN-01-review.png 和回执，并调用现有的 MAIN QA。将 qa_status 和 qa_report 回给用户。QA 报告保持现有文件检查和商品结构审核规则。

从工程根目录运行。下列参数由宿主提供。

~~~text
python "02_代码骨架/src/ecommerce_visual/entrypoints/cli/main_imagegen.py" prepare --request REQUEST_JSON --approval TRUSTED_APPROVAL_JSON --approval-sha256 TRUSTED_SHA256 --work-root ABSOLUTE_WORK_ROOT
python "02_代码骨架/src/ecommerce_visual/entrypoints/cli/main_imagegen.py" submit --run-directory RUN_DIRECTORY_FROM_PREPARE --tool-result HOST_TOOL_RESULT_JSON
~~~

此入口处理本地待审。ImageGen 调用仍发生在 Codex 宿主中，Python 命令负责前后的交接。回执关联当前工单和成图，模型来源由宿主记录。QA 收件和图片放行分别记录。实际 ImageGen 回包格式和尺寸仍需一单真实验证。

## 图片规格和结构审核

submit 同时返回尺寸检查和结构检查。尺寸按工单要求核对，QA 保存并检查收到的 PNG 原件。传入由宿主固定的 --structure-facts 和 --structure-facts-sha256 后，缺签审时返回待审核清单及 review_binding。

审核人使用 main-imagegen-structure-review/1 记录结构签审，binding 使用报告返回的内容，status 为 SIGNED_OFF，并提供 reviewer、review_authority_ref 和逐项 findings。每项记录 MATCH、MISMATCH 或 NOT_VISIBLE 及 observation。宿主用 --structure-review 和 --structure-review-sha256 提交该记录，再核对原图即可。旧 C03 结构签审沿用自身入口。

## 从 GitHub 复跑

需要 Python 3.10 或更新版本及 Pillow。源码分支从现有 MAIN 出口分支继承 QA 和任务身份组件。此入口接收上游已经编译的 MAIN 工单，独立测试使用合成的编译结果。实际素材、审批、成图和上架操作由宿主提供。

~~~powershell
$env:PYTHONPATH = (Resolve-Path '02_代码骨架/src').Path
python -B -m unittest discover -s '02_代码骨架/tests/unit' -p test_main_imagegen_handoff.py -v
python -B -O -m unittest discover -s '02_代码骨架/tests/unit' -p test_main_imagegen_handoff.py -v
~~~
