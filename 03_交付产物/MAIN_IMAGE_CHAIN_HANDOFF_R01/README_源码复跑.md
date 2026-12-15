# MAIN 图链路源码联调分支

本分支包含 C03 渲染和 PNG 校验改动，以及已验证的 MAIN 回执、结构审阅接入、QA 和本地 Delivery 交接。此处的合成验证入口可以检验源码和接口是否就绪。

## 在 Windows 上做离线自测

从 GitHub 下载本分支或 clone 后切换到本分支。在仓库根目录使用 Python 3.14.7。测试依赖 Pillow 12.3.0。可以在单独的虚拟环境中运行下面的命令。

```powershell
python -m pip install "Pillow==12.3.0"
python -B -s "03_交付产物/MAIN_IMAGE_CHAIN_HANDOFF_R01/run_offline_checks.py"
python -B -s -O "03_交付产物/MAIN_IMAGE_CHAIN_HANDOFF_R01/run_offline_checks.py"
```

自测在临时目录创建合成图、合成 Run 和测试签审，走真实 QA 和本地交付引擎，并核对 ZIP。测试不启动浏览器、不写生产状态库、不提交真实图片或上架。C03 历史对照用例依赖 Git 历史，需要 clone 才能复跑那些用例。

## 真实出图还需要的环境和输入

- 对应的 Windows 运行环境、固定 Python 与依赖、C03 已批准的 Edge 文件版本和 SHA256。
- 经核验的引擎原件、模板、字体和素材放到本机目录，再通过设备／任务配置绑定。候选依赖锁见 `03_交付产物/MCS_P01_R07/candidate_requirements.lock`。
- 新建或绑定到本机已经核验的技术 RunStateStore，并为实际 Run 取得对应的运行授权。
- 真实主图需要结构与视觉签审。Delivery 按具体计划进行本地提交授权。

真实商品图片、运行授权文件、状态库和本机路径配置留在本机。源码下载后可以先做离线检查；只有上述环境和审批对应后才能启动真实任务。
