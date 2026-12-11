# GitHub批次与字节保护

仓库：https://github.com/asddeqs/DETAIL-GEN-V2.0.git

分支：codex/mcs-p01-r08-e3-fix。父提交：429a13ac862dcb8cae73104fb417b02290ad95d7（E2审核证据）；E1源提交：3be27dfdc057b73b15e40bd438677919409daf8e。本地E2证据提交此前未确认远端，本批正常push会随父提交上传，不移动E1或其他分支。

精确添加本批7个代码/配置/属性文件和本批交付目录；不包含SQLite/anchor、临时输出、缓存、原始字体、浏览器二进制、用户资料或私有配置。.gitattributes原有字节前缀保持不变，只追加新state/test/本批文档精确范围，沿用此前同批限定字节保护批准。

SHA清单本身以提交对象和提交后本地回执固定，避免自包含hash循环。提交前检查staged字节与工作区、CRLF感知diff --check、敏感信息和允许路径。提交后正常push，不force，并git ls-remote核对远端；具体Commit及网络结果在本地提交后GitHub回执中记录，不能预填PASS。
