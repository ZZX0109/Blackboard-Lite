# 项目运行手册

**2.0 多角色自动化** 请先看 [自动化指南](AUTOMATION.md)。本页提供手动接力和兼容的单角色唤醒方式，同一角色不要同时启动两种调度器。

以下 PowerShell 命令在已创建的 `agent_ops` 目录执行。命令中的 `worker`、`reviewer` 是默认角色，按实际角色替换。`python -X utf8` 可显式指定 UTF-8。运行 `python bin/blackboardctl.py --help` 或在任意子命令后加 `--help` 可查看参数。

## 1 · 跑通一张卡

以下示例在**新的练习实例**中按顺序执行，使用一份真实的小文件检验提交流程。多人使用时，分别在对应角色的进程里运行。正式任务应替换示例内容，版本号从 `show` 或最近一次写入的 `new_rev` 获取。

```powershell
python bin/blackboardctl.py status
python bin/blackboardctl.py add T1 --actor lead --owner worker --title "制作颜色清单" --scope "只写 evidence/colors.txt" --accept "每行一种颜色，依次为红、蓝、绿" --op t1-add
python bin/blackboardctl.py inbox --actor worker
python bin/blackboardctl.py claim T1 --actor worker --rev 1
python bin/blackboardctl.py checkpoint T1 --actor worker --rev 2 --note "已确认顺序，下一步写入三行"
"红","蓝","绿" | Out-File -Encoding utf8 -NoClobber evidence/colors.txt
python bin/blackboardctl.py submit T1 --actor worker --rev 3 --evidence evidence/colors.txt --note "已写入三行，请核对顺序"
python bin/blackboardctl.py inbox --actor lead
python bin/blackboardctl.py show T1
Get-Content -Encoding utf8 evidence/colors.txt
```

确认输出为三行并且顺序正确，再验收。若不符，改用 `rework T1 --actor lead --rev 4 --note "具体问题"`。

```powershell
python bin/blackboardctl.py accept T1 --actor lead --rev 4 --note "复读三行，数量和顺序正确"
python bin/blackboardctl.py status
```

## 2 · 接力与阻塞

同一项工作可以跨多个会话。先查 `inbox`，再用 `show` 看最新的 `note`、`progress`、`scope`、`accept`。仅在 `action=claim` 时领取，`continue` 表示已有进行中任务。先检查磁盘和上一会话有没有留下运行中的进程。

下面是第二张卡的独立示例。消息不改变任务版本，消息 ID 以 `send` 的 `message` 返回值为准。

```powershell
python bin/blackboardctl.py add T2 --actor lead --owner reviewer --title "核对颜色清单" --scope "只读清单，报告写 evidence/review.md" --accept "逐行核对并附结论" --after T1 --resource colors
python bin/blackboardctl.py claim T2 --actor reviewer --rev 1
python bin/blackboardctl.py send T2 --actor reviewer --rev 2 --to lead --note "是否需要英文对照？"
python bin/blackboardctl.py block T2 --actor reviewer --rev 2 --note "等待确认语言范围"
python bin/blackboardctl.py inbox --actor lead
```

确认原执行者已经停下，再操作。将示例里的 `M9` 换成实际消息 ID。若改派其他人，将 `--owner` 改成已注册的其他执行角色。对方从新版本开始领取。

```powershell
python bin/blackboardctl.py close M9 --actor lead --note "只核对中文"
python bin/blackboardctl.py assign T2 --actor lead --rev 3 --owner reviewer --note "只需核对中文，沿用原验收范围"
python bin/blackboardctl.py inbox --actor reviewer
```

## 3 · 单角色兼容模式

**最省事的方式**是给现有 Agent 会话发送 `templates/PROMPTS.md` 中的指令。每轮回到同一份黑板，读取上次断点。关闭会话后，文件保留，不会自动唤醒模型。

如果已有可信的 Python 适配器，可以按角色运行前台唤醒器。第一行只预览待办。第二行中的路径必须换成实际脚本。适配器可以调用已有 Agent 工具，也可以做确定性本地工作。框架没有预置付费模型接口。

```powershell
python bin/scheduler.py --actor worker
python bin/scheduler.py --actor worker --handler "D:\Adapters\worker.py" --interval 60 --minutes 30 --max-calls 5 --timeout 120
```

- 每个角色单独启动。每 60 秒检查一次。没有待办就跳过，在同一进程内，目标和待办都不变时不重复唤醒。若需要接力，适配器应写入有意义的进展。目标调整或其他任务变化后，先检查最新上下文。重新启动会重新读取现有待办。
- 例中总时长上限 30 分钟，最多启动 5 次脚本，每次不超过 120 秒。上限按前台进程计，重启后重新计数。脚本内部的模型调用数、费用及派生进程须由适配器自行限制。失败或超时即终止本轮，核实现场后再重启。
- 适配器从标准输入读取 UTF-8 JSON，包含 project、goal、actor、mode、version、actions。工作目录是黑板根目录。环境变量 `BB_ROOT`、`BB_ACTOR`、`BB_CTL` 给出根目录、角色与控制器路径。只过滤其他角色的 `BB_TOKEN_*`，其余环境仍会继承。只运行自己信任的脚本。主工具包的 `examples/local_worker.py` 展示了离线调用过程。
- `Ctrl+C` 只中断当前唤醒器。暂停、停止会在下一轮检查时让唤醒器退出，恢复后应另行启动。已执行的动作不会撤销，外部进程需单独核实。
- 对不能常驻的 Agent，可让已有定时工具在获准的时间运行一次 `inbox`。用本地程序判断是否有待办，再决定是否启动模型。避免让模型每分钟读取整板。

## 4 · 暂停、结束与恢复

```powershell
python bin/blackboardctl.py pause --actor lead --note "准备交接"
python bin/blackboardctl.py resume --actor lead --note "已核对进行中任务"
```

暂停期间允许在进行中的任务上补写 `checkpoint`。项目结束并完成收尾后才用 `stop --actor lead --note "已完成"`。STOPPED 不能直接 resume。临时中断请用 pause。

```powershell
python bin/blackboardctl.py snapshots
```

遇到黑板损坏或误操作，先停下所有 Agent 并另行备份项目目录。查看 `snapshots/` 中的内容，选定版本，把下面的占位文件名替换成实际文件名。

```powershell
python bin/blackboardctl.py recover "v0000000001-0123456789abcdef.md" --actor lead --note "恢复已核对的快照"
python bin/blackboardctl.py status
```

恢复会保留当前黑板原始字节到 `history/`，提升版本、刷新所有任务 rev 并进入 PAUSED。逐项核对代码、进程和证据，再执行 resume。快照只还原黑板，不能回滚项目文件。自动保留最近 20 版。请另存长期备份，至少包含黑板、`state/identity.json`、日志、证据和快照。

## 5 · 常见问题

| 现象 | 处理 |
|---|---|
| 待办为空 | 查看全局 status 的 mode、owner、waiting。可能是上游未验收、资源占用或没有分配工作 |
| 收到版本冲突 | 用 show 重读卡片，确认归属和工作区，决定是否继续 |
| 写入结果不确定 | 查 status、show、logs/audit.jsonl。若用了 --op，保持原参数重试 |
| 角色令牌错误 | 核对独立进程环境中的 BB_TOKEN_角色大写。不要把令牌放入任务、聊天或日志 |
| 黑板误改 | 不要重新 init。先检查快照，选择可信版本恢复 |
| 审计损坏 | 不完整的末行会在下次授权写入前备份并修复。中间记录损坏时停写，使用完整备份核对 |
| 多个工作区进度不同 | 所有进程都必须指向同一份本机实例。用 `python bin/blackboardctl.py --root "真实目录" status` 核对 |
