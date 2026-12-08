# Antigravity CLI Status Line

English · [中文](#中文)

A Python 3.10+ status line for Antigravity CLI 1.5.x. The renderer reads session JSON from stdin, prints each complete object immediately, and exits at EOF. Rendering uses the standard library and starts no subprocesses or network requests.

```text
Confirm tool │ Gemini (high) │ Thinking │ plan │ VISUAL LINE
~/src/project │  main* │ Context 92% left │ ⬡ 5h: 97% (3h) · Wk: 85% (5d)
Agents 1 · Tasks 2 │ 35k tok
```

A pending tool confirmation appears first. The model, effort, agent state, execution mode and Vim mode come next. The directory, VCS branch (or type), dirty marker, sandbox, context and quota appear when available. Activity counts include running subagents and background tasks. Narrow terminals wrap segments by display width and compact the token totals. Wide terminals can also show artifact count and estimated total USD, including subagents.

## Install and remove

Clone this repository and use the commands from the checkout. On macOS/Linux, run:

```sh
./install.sh
# To remove
./uninstall.sh
```

On Windows, run in PowerShell with Python on PATH:

```powershell
py -3 .\setup-windows.py install
# To remove
py -3 .\setup-windows.py uninstall
```

If only `python` is available, use `python .\setup-windows.py install --launcher python` and `python .\setup-windows.py uninstall`. Windows installation and pipe handling have portable tests. Native Windows TUI integration still needs verification.

Restart `agy` after installation. Setup enables the command and preserves options such as `padding` and `stack_with_default`. Set `"stack_with_default": true` inside `statusLine` to display the custom output below the built-in line. Use `/statusline enable` or `/statusline disable` to toggle the command. The CLI also offers `/statusline delete` to remove its configuration. Use the repository uninstaller while the matching command is still configured to remove its installed scripts too. Existing settings are backed up under the installation directory in `backups/`. You can recover a previous custom command from the backup path printed during installation. [Status line settings and payload](https://antigravity.google/docs/cli/statusline/) · [Slash command reference](https://antigravity.google/docs/cli/commands/statusline/) · [CLI settings](https://antigravity.google/docs/settings/?tab=cli)

## Quota and manual import

The renderer first uses recognized quota windows for the active model in the CLI payload. A dedicated model bucket takes priority over shared family buckets. Disabled buckets, percentages, absolute balances and reset times are supported. If no applicable bucket exists, the renderer can use a recent manual snapshot for the same email and model. When both sources identify a plan, their plans must also match. Otherwise the quota segment is omitted.

Copy the model quota rows from `/usage` into a UTF-8 file and import them:

```sh
python3 ~/.antigravity/agy-quota-cache.py usage.txt --email me@example.com --plan Pro
# macOS clipboard
pbpaste | python3 ~/.antigravity/agy-quota-cache.py --email me@example.com
```

```powershell
py -3 -X utf8 "$HOME\.antigravity\statusline-windows\agy-quota-cache.py" .\usage.txt --email me@example.com --plan Pro
```

Each successful import replaces the whole snapshot. A failed parse preserves the previous file. By default the importer takes the account and plan from the last rendered session summary. Supply `--email` and optionally `--plan` when several accounts share the directory. An email is required to associate a snapshot with an account. After upgrading, import fresh `/usage` output to create a version 2 snapshot. The renderer ignores unversioned legacy caches because their model rows may come from different accounts.

## Local files and environment

| Variable | Default | Purpose |
| --- | --- | --- |
| `AGY_STATUSLINE_DIR` | `~/.antigravity` | Installation and backups. Windows scripts live in its `statusline-windows` subdirectory. |
| `AGY_SETTINGS_FILE` | `~/.gemini/antigravity-cli/settings.json` | CLI settings updated by setup. |
| `AGY_QUOTA_CACHE` | `~/.antigravity/quota-cache.json` | Manual quota snapshot. |
| `AGY_QUOTA_MAX_AGE_SECONDS` | `900` | Maximum snapshot age in seconds. |
| `AGY_STATUS_REFRESH_SECONDS` | `10` | Idle redraw interval in seconds after a complete payload while stdin stays open. EOF exits immediately. |
| `AGY_STATUS_STATE` | `~/.antigravity/status-state.json` | Last email and plan, written when they change. |
| `AGY_STATUS_DEBUG` | off | Set to exactly `1` to save each complete payload over the previous one. |
| `AGY_STATUS_DEBUG_FILE` | `~/.antigravity/latest-payload.json` | Destination for opt-in debugging. |

Settings, backups, state, quota and debug files are created privately (`0600` on Unix). Windows uses the destination directory's access controls. A debug snapshot can contain account, path and conversation details. Earlier versions may have left a full payload at the debug path. Review or remove that file manually, including after disabling debugging.

## 中文

适用于 Antigravity CLI 1.5.x，依赖 Python 3.10 或更新版本。渲染器从标准输入读取 JSON，每收到一个完整对象就输出，EOF 时退出。读取状态栏数据无需启动子进程或发起网络请求。

待确认工具操作置首，随后显示模型与推理档位、Agent 状态、执行模式和 Vim 模式。路径、分支（缺分支时显示 VCS 类型）、修改标记、沙箱、已知上下文和额度按实际数据展示。活动段只统计运行中的子代理与后台任务。窄屏按终端列宽折行并精简 token 统计，宽屏有空间时追加产物数与包含子代理的预估总费用。

### 安装与卸载

在仓库目录执行以下命令，安装后重启 `agy`。

| 平台 | 安装 | 卸载 |
| --- | --- | --- |
| macOS / Linux | `./install.sh` | `./uninstall.sh` |
| Windows PowerShell | `py -3 .\setup-windows.py install` | `py -3 .\setup-windows.py uninstall` |

Windows 若只有 `python` 命令，使用 `python .\setup-windows.py install --launcher python` 安装，使用 `python .\setup-windows.py uninstall` 卸载。Windows 安装逻辑和管道读取已有可移植测试，仍待原生 Windows TUI 验证。

安装器会启用自定义命令，保留 `padding`、`stack_with_default` 等设置。希望同时显示内置栏时，在 `statusLine` 对象中设 `"stack_with_default": true`。会话内可用 `/statusline enable`、`/statusline disable` 切换，用 `/statusline delete` 移除配置。若还要清理安装脚本，请在配置仍匹配时运行仓库卸载器。旧设置保存在安装目录的 `backups/` 中，安装时会打印备份路径，方便恢复先前的自定义命令。[状态栏配置与字段](https://antigravity.google/docs/cli/statusline/) · [命令参考](https://antigravity.google/docs/cli/commands/statusline/) · [设置文档](https://antigravity.google/docs/settings/?tab=cli)

### 额度与手动导入

优先使用 CLI payload 中与当前模型匹配的额度，专属桶优先于同族共享桶，支持 5 小时与每周窗口、禁用状态、百分比、绝对余额和重置时间。没有适用桶时才读取手动快照，要求账号和模型匹配、快照在有效期内。双方均有套餐时也会校验套餐。没有可信数据时省略额度段。

将 `/usage` 的模型额度行保存为 UTF-8 文件，再执行：

```sh
python3 ~/.antigravity/agy-quota-cache.py usage.txt --email me@example.com --plan Pro
```

```powershell
py -3 -X utf8 "$HOME\.antigravity\statusline-windows\agy-quota-cache.py" .\usage.txt --email me@example.com --plan Pro
```

省略文件名可从标准输入导入。每次成功导入整份替换快照，解析失败会保留上一份。未显式指定时，导入器使用最近渲染会话的邮箱与套餐。多个账号共用目录时请用 `--email` 指定来源账号，并按需提供 `--plan`。导入需要已知邮箱。升级后请重新导入当前账号的 `/usage` 输出，生成版本 2 快照。旧版无版本标记的缓存可能混有其他账号的数据，渲染器会忽略它。

### 环境变量与隐私

| 变量 | 默认值 | 用途 |
| --- | --- | --- |
| `AGY_STATUSLINE_DIR` | `~/.antigravity` | 安装与备份目录，Windows 脚本位于其 `statusline-windows` 子目录。 |
| `AGY_SETTINGS_FILE` | `~/.gemini/antigravity-cli/settings.json` | 安装器修改的 CLI 配置。 |
| `AGY_QUOTA_CACHE` | `~/.antigravity/quota-cache.json` | 手动额度快照。 |
| `AGY_QUOTA_MAX_AGE_SECONDS` | `900` | 手动快照有效秒数。 |
| `AGY_STATUS_REFRESH_SECONDS` | `10` | 收到完整对象后，管道持续打开且空闲时的重绘间隔（秒）。EOF 时立即退出。 |
| `AGY_STATUS_STATE` | `~/.antigravity/status-state.json` | 最近一次会话的邮箱与套餐，仅在变化时更新。 |
| `AGY_STATUS_DEBUG` | 关闭 | 显式设为 `1` 时，保存最近一次完整 payload。 |
| `AGY_STATUS_DEBUG_FILE` | `~/.antigravity/latest-payload.json` | 调试快照路径。 |

Unix 上的配置、备份、摘要、额度缓存及调试文件均以 `0600` 权限创建。Windows 使用目标目录的访问控制。完整调试快照可能包含邮箱、路径及会话信息。旧版可能已在调试路径留下完整快照，可自行检查并删除；关闭调试后，已有文件也需手动清理。
