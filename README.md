# WJ 13.0.0-alpha.2 便携试用指南

只下载交付页明确标记为试用包的 ZIP。名称带 probe、logs 或 diagnostic 的附件不含可用软件。如果下载的是 GitHub Actions 外层附件，先取出里面的试用 ZIP。使用 Windows PowerShell 对**内层原始 ZIP** 执行下列命令，把路径换成实际文件路径。

```powershell
Get-FileHash -Algorithm SHA256 -LiteralPath 'D:\下载\WJ-portable.zip'
```

逐字符对照交付页的 64 位摘要。不一致时停止，不运行其中任何程序。需要 Windows x64 和可用的 Microsoft Edge WebView2 Runtime。首次断网使用前先确认运行库已就绪。没有 WebView2 时由管理员通过 Microsoft 官方渠道安装，不从 DLL 下载网站补文件，不关闭系统防护。

## 第一次打开

1. 将整个 ZIP 解压到例如 D:\应用\WJ 13，切勿直接在压缩包内运行。保持 Wang.exe、_internal 及随包说明的相对位置。不要把程序放进资料目录。
2. 双击 Wang.exe。首次建议先试一条虚构笔记并备份，确认关闭后再开能找到它，再接入私人资料。便携版自带 Python 运行库，不需另装 Python。若提示缺少运行库，请先核对完整解压与系统要求，不要自行下载 DLL。
3. 选择下列四个入口之一。先核对操作目标，检查完成后再确认关联。以后打开会记住该位置。需要换目录时先关闭所有 WJ 窗口，在程序目录运行“选择工作目录.bat”。

| 入口 | 选择的内容 | 注意事项 |
| --- | --- | --- |
| 创建全新工作区 | 选择上级文件夹，如 D:\我的研究，输入新名称，如 WJ资料 | 新目录必须尚不存在。不要放进程序目录或共享同步文件夹。 |
| 关联已有工作区 | 选择含 database 和 settings 的 WJ 工作区根目录 | 先做独立备份，不选单个数据库或其上级总目录。 |
| 迁移旧版 Library | 选择同时含 files、files.json、notes.json 的历史目录，然后指定新目录 | 只支持映射清楚、能完整核验的版本 1 平面数据。先完整复制保管原目录，核对条数、容量和原件。 |
| 从备份恢复 | 选择 WJ 原生备份 ZIP，然后指定新目录 | 普通压缩包、图文学习包和程序 ZIP 不能用于这个入口。 |

## 私人知识长期保存

- 原始 PDF、Word、图片或脚本保留在私人目录，按需要使用软件的文件导入功能。单个文件不能自动重建旧笔记关系。图文学习包走应用内资料包预检和确认。需要历史版本时优先关联原生工作区或恢复原生备份。
- 迁移后按类别核对笔记、原件数量、附件对应关系，抽查原件摘要与历史版本。设置中按批继续本地索引，失败项可明确重试。无提取文字不代表原件丢失，索引数量也不证明完整性。
- 做一份新备份并在另一新目录恢复，核对后再考虑切换。升级只更换程序目录。回退旧程序时使用对应的升级前备份副本，不用旧程序强开升级后的数据库。
- 选择失败、提示工作区占用、路径不匹配或迁移未完成时，关闭所有实例，保留源和中间副本。不要手工删除锁、数据库日志或未完成标志，不覆盖原目录。确认剩余空间和源文件完整后用另一个新目录重试。
- 使用私有、限权、加密存储保存工作区与备份。不要把它们放进公开仓库、程序目录、公开故障单或 CI。卸载前先核实工作区在程序之外，保留工作区及独立备份。

## 运行库和授权

使用前请阅读随包 THIRD_PARTY_NOTICES.txt 和分发方的使用条款。Microsoft 可分发代码的限制仅适用于相应微软组件。第三方说明中列明系统提供的运行库及软件随附的组件。

---

# Wang Research Workspace (WJ)

WJ is a local-first workspace for organizing notes, documents, research records, methods, projects and tasks. This source tree contains software and synthetic test inputs, not a populated personal knowledge library.

## Status

Version: 13.0.0-alpha.2. Development source; not a validated Windows distribution. Native Windows packaging and compatibility checks are required before distribution.

## Development and testing

Use an isolated development environment and an empty, disposable workspace. The Windows build targets CPython 3.11.9 x64; see the pinned build requirements. Run source tests using:

    python -m unittest discover -s tests -v
    python app.py --self-test

Run JavaScript and real-browser tests in a synthetic test environment with the appropriate dependencies. Historical compatibility fixtures are only for isolated tests, never for daily use.

## Local workspace and updates

Keep the program and the user-selected workspace in separate directories. Do not commit private documents, knowledge, settings, keys, models, databases or backups. Core functionality is designed for offline use. External services require explicit configuration and permission; optional AI is not necessary for routine records.

Before updating, exit the old program and make a verified backup. Extract a validated new program into a different directory, retain the existing workspace, and check its identity. Recover a compatible backup only into a separate new directory; do not overwrite the current workspace. Do not use historical test fixtures as applications.

Public visibility and third-party redistribution permission are separate. This development README does not grant a software license or authorize redistribution of third-party components.

## Component notices for this source snapshot

This tree references external tools and libraries. It contains no dependency wheels, runtime binaries, fonts, model weights or browser distributions. Product and service names identify compatible interfaces. Their use does not convey ownership or endorsement.

* Python, Node.js, Playwright, Chromium, Tesseract and system fonts are supplied separately. PDF and image processing rely on pypdf (BSD-3-Clause), pypdfium2 (BSD/Apache and PDFium notices) and Pillow (MIT-CMU).
* Windows integration uses pywebview (BSD-3-Clause), pythonnet and clr_loader (MIT), and separately provided WebView2. Build tools include PyInstaller and community hooks with specific licensing exceptions.
* Before any binary redistribution, verify all bundled components, preserve applicable upstream copyright, license and NOTICE texts, and comply with any source-offer obligations. This list is not a binary distribution notice.
