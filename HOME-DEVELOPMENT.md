# 家庭电脑继续开发

当前同步为开发候选版本。已有真实 HX57 本地样图，自动接单与自动 QA 已进行模拟联调，正式联合出图待验证。

1. 安装 Git、Python 3.12 和 Codex，确保 Codex 宿主具有可用的 ImageGen 工具。
2. 克隆本开发分支，在项目根目录运行以下 PowerShell 命令。

```powershell
py -3.12 -m venv .venv
.\.venv\Scripts\python.exe -m pip install -r '02_代码骨架/requirements.txt'
$env:PYTHONPATH = (Resolve-Path '02_代码骨架/src').Path
.\.venv\Scripts\python.exe '02_代码骨架/tools/prepare_home_catalogs.py'
.\.venv\Scripts\python.exe '02_代码骨架/src/ecommerce_visual/entrypoints/cli/codex_order_intake.py' --help
```

素材查询时传入对应的 `catalog.*.home.local.json`，保留原始的素材登记和审批记录。生成的配置绑定当前电脑目录，不提交到 Git。商品本地审核目录采用相对路径。

图片生成需要 Codex 宿主的 ImageGen 能力及合法的素材使用权限。首次使用先做独立订单和联合订单验证。部分历史候选许可、资料与正式生产模板仍需确认。
