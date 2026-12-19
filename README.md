# CHKRestorer

CHKRestorer 扫描恢复出的 `.CHK` 文件片段，识别已知文件类型，并将可识别的文件复制到单独的输出目录。程序只读取源文件，不会重命名或删除源文件。若输出目录位于源目录内，扫描时会排除该目录。

## 安装与运行

项目使用 [uv](https://docs.astral.sh/uv/) 管理环境和锁文件：

```text
uv sync
uv run chkrestorer --help
uv run chkrestorer --language zh_CN --help
uv run test
```

运行依赖包括 PySide6、filetype 和 rich。桌面 GUI 需要 PySide6；CLI 和服务也可在无图形环境中使用。

程序支持英语和简体中文。CLI 可通过 `--language en` 或 `--language zh_CN` 指定语言，也可用 `CHKRESTORER_LANG` 设置默认语言。GUI 的语言选择会保存，并在下次启动时继续使用。JSON 字段名、枚举值和路径在不同语言下保持一致。

## 命令行

递归扫描目录（`.CHK` 和 `.chk` 均可识别）：

```text
uv run chkrestorer scan FOUND.000
uv run chkrestorer scan FOUND.000 --json
```

将已识别的文件恢复到单独目录：

```text
uv run chkrestorer restore FOUND.000 --output recovered
uv run chkrestorer restore FOUND.000 --output recovered --conflict rename
uv run chkrestorer restore FOUND.000 --output recovered --conflict overwrite --yes
```

默认冲突策略为 `skip`。只有在确实需要替换现有目标文件时才使用 `overwrite`；`--conflict overwrite` 必须同时提供明确确认参数 `--yes`。使用 `rename` 可自动选择新的目标文件名。未识别的文件会保留在源目录中，并列入报告。添加 `--json` 可输出机器可读的扫描或恢复结果。文本恢复结果包含逐文件报告，错误信息输出到 stderr。

## 图形界面

```text
uv run chkrestorer-gui
```

GUI 与 CLI 共用扫描、识别和恢复服务。恢复前可检查识别结果、选择独立的输出目录，并通过 HEX 预览手动查看文件。检查面板提供文件名、状态和识别类型筛选，并显示带文字标签的类型统计。覆盖恢复需要在确认对话框中明确确认。

每次恢复完成后，GUI 会在平台的应用数据目录中保存不会覆盖已有文件的 JSON 和文本报告，并显示报告位置。可使用界面控件打开输出目录、报告或日志，也可以导出文本报告。

## Windows 发布构建

初始发布版本采用 Nuitka standalone GUI 构建模式。安装构建依赖组，并先用 dry run 检查命令，避免立即启动耗时的编译：

```text
uv sync --group build
uv run build-windows --dry-run
uv run build-windows
```

构建输出目录为 `build/windows`，其中包含 Nuitka standalone 目录 `app.dist`（内含 `CHKRestorer.exe`）、`release-metadata.json` 和介绍用法及变更的 `README.txt`。实际构建成功后，还会在该目录旁生成 `CHKRestorer-<version>-windows.zip`，其中包含 standalone 目录、元数据和使用说明。

构建过程会先同步 `uv sync --group build`，再调用 Nuitka。`--dry-run` 只会打印命令并写入元数据，不会同步依赖、编译或打包。运行 `app.dist/CHKRestorer.exe` 启动应用，并保留整个 standalone 目录。
