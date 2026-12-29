# 前后SHA与严格范围

| 运行文件 | 3bc4467 SHA256 | 本次SHA256 | 修改 |
| --- | --- | --- | --- |
| compiler.py | 9e6292716d45291dbba63036b227cc725a5a58a95ae38ea5bea28334e45f1324 | 59883b9bb931cadfdf08ec3e6a7f222cd4d5857cdd406482c3158c95df1fb140 | 仅规范化/版本标签 |
| contracts.py | 254aa41b715ac810b7031afee129ccd0476c8e03cd7f050eb8efca7ef7136ea9 | 254aa41b715ac810b7031afee129ccd0476c8e03cd7f050eb8efca7ef7136ea9 | 原字节不变 |
| core.py | 6e22b3000f95b55803c429d5a9f12029c9b70d368dbe702e6356c86459c41ada | 6e22b3000f95b55803c429d5a9f12029c9b70d368dbe702e6356c86459c41ada | 原字节不变 |

scope_proof.json以AST去除_content_value并恢复规范化版本标签后，对其余compiler整体逐节点比对相同。因此投影/metadata选择、批量独立性/Profile校验/调用顺序均未改。contracts/core原字节，全部原tests/profiles/resources/examples原字节；业务assert0，三个运行模块保持。

完整Git文件变更（开发证据、版本README/报告及新增35项Fixture）列于SIGN_CHANGE_MANIFEST.json，包括修改前后SHA、原因、缺陷和回归。新Fixture为审核原合成输入原字节，不是新的生产素材。父Commit3bc4467及历史Tag保留，未重写历史。08与REPRODUCTION_REPORT为源包解压实际执行之后生成的外部复现证据，由完整交付SHA清单绑定，不写回已封存的Git源码ZIP。
