# 2.0 自动接力与故障恢复

一个项目运行一个总调度器。每个活跃角色各有一个短期守护进程。可选的 `watchdog.py` 只看护总调度器。没有长期驻留的模型会话。调度器在本机轮询，任务内容或目标变化才触发相应脚本。

## 1 · 从演示到你的项目

从工具包根目录执行 `python demo.py --keep dev-demo`。本地脚本模拟 GPT 在一次规划中发布 4 张卡，豆包、DeepSeek、GLM 和 HY4 依次或并行领取。演示的 `config/backlog.json` 为空，`plan_rounds=1`，实际规划逻辑见 `adapters/dev_team.py`。用 `status.html` 查看结果，用 `logs/audit.jsonl` 核对派单、返工和验收。

下面介绍如何把同一套分工用于自己的项目。先建独立实例，选择手工预批清单或授权 GPT 规划。

```powershell
python new.py ../my-project/agent_ops --local --project "任务管理工具" --goal "实现可筛选的 CSV 导出" --workers doubao deepseek glm hy4
Set-Location ../my-project/agent_ops
```

以上示例使用可信本机模式。默认不带 `--local` 时，先配置 `BB_TOKEN_LEAD`、`BB_TOKEN_DOUBAO`、`BB_TOKEN_DEEPSEEK`、`BB_TOKEN_GLM`、`BB_TOKEN_HY4`，各值独立且不少于 16 个字符。总调度器需要 lead 以及它代为启动的各角色令牌。子进程会过滤其他角色的 `BB_TOKEN_*`，其余环境仍然继承。角色令牌是工具层校验，同一系统账户下无法防止绕过工具。只在可信代码、可信适配器与独立工作目录中使用。

### 写好候选任务

编辑项目里的 `config/backlog.json`。为每张卡指定稳定 ID、负责人、允许修改的范围和可复查的验收条件。可以先派发普通任务，候选卡也能依赖已经存在的任务。

```json
[
  {"id":"SPEC","owner":"doubao","title":"定义 CSV 边界样例","scope":"仅 evidence/spec.json","accept":"覆盖中文、逗号和双引号"},
  {"id":"CSV","owner":"deepseek","title":"实现 CSV 序列化","scope":"仅 ../src/task_csv.py 和独立证据文件","accept":"读回三列，内容逐字一致","after":["SPEC"]},
  {"id":"CLI","owner":"glm","title":"实现状态筛选","scope":"仅 ../src/export_tasks.py 和独立证据文件","accept":"支持 --state 参数","after":["SPEC"]},
  {"id":"QA","owner":"hy4","title":"端到端回归","scope":"只读源码，写 evidence/qa.md","accept":"全量、单项筛选、空结果均符合预期","after":["CSV","CLI"]}
]
```

**预批清单和直接派单的区别**　使用这份候选清单时，调度器先将 `SPEC` 入板为 `TODO`。其余三张先留在清单里，等依赖验收通过、角色和资源可用、任务池降到设定水位，再由调度器按需入板。若你已经按首页示例手动添加了同一张 `SPEC`，调度器会按 ID 和规格核对并跳过。不要给同一 ID 填两种不同规格。

让 GPT 主动规划时，先把 `backlog.json` 设为 `[]`，将下方 `plan_rounds` 改为 `1`，并告知 GPT 可用的角色 ID、项目范围和验收目标。GPT 可按依赖顺序一次发出全部四张 `TODO`，下游卡先等在黑板上。两种方式都要满足相同的 `READY` 条件才能领取。

`scope` 约定了协作范围。请在执行器本身设置写入边界和工作区权限。工具不会根据这段文本建立操作系统沙箱。

### 配置执行者

把下面的示例保存到 `config/automation.json`。示例使用通用 CLI 桥接器。自定义脚本时给每个角色提供相对路径，所有脚本必须位于本实例的 `adapters/` 内。新实例附带一份 `config/automation.example.json`，其中的默认角色为 worker 与 reviewer。

```json
{
  "handlers": {
    "lead":"adapters/cli.py", "doubao":"adapters/cli.py", "deepseek":"adapters/cli.py",
    "glm":"adapters/cli.py", "hy4":"adapters/cli.py"
  },
  "hours": 8, "max_calls": 36, "max_parallel": 2,
  "low_water": 1, "target": 4, "plan_rounds": 0,
  "poll_seconds": 10, "idle_seconds": 0,
  "timeout_seconds": 600, "retry_seconds": 30, "max_retries": 2, "max_rework": 3
}
```

**接入已有 CLI** 时另建 `config/cli.json`。下面是参数形式，路径和参数是占位符。需要使用真实存在、能从标准输入读取一轮提示、调用本地工具并同步退出的可执行程序。

```json
{
  "lead": ["D:/Tools/agent.exe", "--profile", "gpt", "--stdin"],
  "doubao": ["D:/Tools/agent.exe", "--profile", "doubao", "--stdin"],
  "deepseek": ["D:/Tools/agent.exe", "--profile", "deepseek", "--stdin"],
  "glm": ["D:/Tools/agent.exe", "--profile", "glm", "--stdin"],
  "hy4": ["D:/Tools/agent.exe", "--profile", "hy4", "--stdin"]
}
```

示例假设你已有一个按配置切换模型的本地执行工具。角色名不会自动连接对应服务，`--profile` 等参数也需要按你的实际工具替换。首项使用可信可执行文件的绝对路径，每个参数独立一项。桥接器通过标准输入传递 UTF-8 文本和待办，不解析自然语言回复。执行工具需要保留 `BB_*` 环境并实际调用控制器写进度。如果工具只能输出文本、会弹窗等待操作、剥离环境或异步派发，请用专门的适配器。先用短时、单次预算验证。禁止在配置中嵌入真实密钥。

**编写自己的适配器** 时从标准输入读 JSON，目录为实例根。数据包含 `actor`、`goal`、`mode`、`version`、`actions`。可用 `BB_CTL`、`BB_ROOT`、`BB_ACTOR` 定位控制器、项目和角色。自动进程有 `BB_LEASE_KEY`，子进程要完整继承，不要持久化或复用。下列例子展示读取及领取方式，完整流程见工具包 `examples/dev_team.py`。

```python
import json, os, subprocess, sys

box = json.load(sys.stdin)
for task in box["actions"]:
    if task["action"] == "claim":
        cmd = [sys.executable, "-X", "utf8", os.environ["BB_CTL"],
               "claim", task["id"], "--actor", box["actor"], "--rev", str(task["rev"])]
        claimed = json.loads(subprocess.check_output(cmd))
        # 从 claimed["new_rev"] 继续。先核对范围，再执行和保存断点。
        break
```

## 2 · 启动、监控与结束

以下命令在**项目实例**中运行。`check` 核验角色、候选和脚本路径，不启动适配器，不证明外部模型可用。选择下面一种启动方式。

```powershell
python bin/supervisor.py check
python bin/watchdog.py start
```

看护模式适合首次启动。它在前台等待总控，若总控异常退出且原周期仍有效，默认最多重启 3 次，依次退避 3、6、12 秒。也可单独使用 `python bin/supervisor.py start --hours 1` 缩短本次授权，不启动看护。两种方式不要同时运行。

| 在另一个终端执行 | 作用 |
|---|---|
| `python bin/supervisor.py status` | 查看周期、任务、预算和角色状态。也可打开本地 status.html 看最近的快照 |
| `python bin/blackboardctl.py pause --actor lead --note "交接"` | 停止新派发。已启动脚本仍可能运行到本轮结束，黑板仅允许补写断点 |
| `python bin/blackboardctl.py resume --actor lead --note "现场已核对"` | 恢复黑板，之后再恢复调度 |
| `python bin/supervisor.py resume` | 继续上一轮，沿用原截止时间和已用调用数 |
| `python bin/supervisor.py resume --retry-failed` | 核对现场后放开熔断和无进展角色，保留全局调用数 |
| `python bin/supervisor.py stop` | 设置停止标志并通知守护中止本周期，不改变项目黑板模式 |
| `python bin/supervisor.py start --new-cycle` | 上一周期已收尾后，明确重新授权时长和调用数 |

`Ctrl+C` 只中断前台。需要停止已派出的适配器时，请用 stop 并检查状态。看板中 RUNNING 表示最后写入的状态，需结合更新时间、系统进程和心跳判断存活。查看 `logs/jobs/` 里的单次输出时注意敏感信息。

**机器重启后**，从原项目执行 `python bin/watchdog.py resume`。它只尝试接回仍标为 RUNNING 的周期。可在用户自己的 Windows 任务计划程序中设为登录后执行，程序填写 Python 的绝对路径，参数填写 `"完整路径\bin\watchdog.py" resume`，起始目录填写项目实例目录。不要在定时任务里使用 `--new-cycle`。工具不会安装系统服务、保持电脑唤醒或代为登录。

## 3 · 调度规则

- **READY 与补单**　手动领取时，负责人在 `ACTIVE` 黑板上可以领取所有已满足依赖、资源空闲的 `TODO` 或 `REWORK`。自动补单的 `ready` 数量还会排除没有配置适配器的角色，以及处于 `HELD` 或 `NO_PROGRESS` 的角色。`ready ≤ low_water` 时，按依赖顺序从候选补到 `target`，最高 100。候选任务不会提前占用资源，领取时再次检查。取消过的 ID 不复活，缺失依赖的候选留在 waiting。
- **可选规划**。默认 `plan_rounds=0`，只按批准的清单补单。显式设为正数后，候选耗尽、库存低且 lead 无其他待办时，lead 会收到 `action=plan`。它可在授权目标内用 `add` 补足最多 target − ready 项，或用 `plan-done --actor lead --note "目标已满足"` 提前关闭本周期规划。规划失败或空返回会有限重试。新任务的内容与范围仍需由可信规划器约束。
- **去重**。按角色对比目标和 actions。无变化的成功返回进入 NO_PROGRESS，避免重复烧额度。单角色串行，多角色上限为 max_parallel。收件箱可能有多张卡，适配器应优先处理原有工作。消息数据不能作为 shell 命令。
- **预算**。每次启动前预扣一格 max_calls，失败和重试也算。总计时使用墙上时钟的绝对截止时间，关机期间仍计时。单个脚本受 timeout_seconds 限制。一个脚本可能发出多次模型请求，模型 token、实际金额与外部服务的重试由执行器另行设置上限。
- **异常**。退出非零或超时后，角色按 retry_seconds 乘 2 的幂次退避，最多放大 64 倍。超过 max_retries 次重试后进入 HELD。已完成的其他角色不回滚。自动退回修改次数按卡限制为 max_rework，必要时转人工。
- **看护**。每次派发使用新的执行标识与绝对截止时间。守护进程约每秒登记一次存活，不代表任务有进展。脚本应在自然断点主动写 checkpoint。总控丢失后可接回尚在执行的守护，迟到的协作式写入会被拒绝。Windows 用 Job Object 管理进程树。POSIX 守护意外死亡后，先人工确认遗留进程；普通超时会清理当前进程组。
- **无任务时**。idle_seconds 为 0 时尽快收尾，正数允许停留一段时间等待新卡。DONE 说明已没有待办或候选，已取消的任务仍是取消。WAITING 表示需要检查阻塞、无进展、缺少适配器或规划失败。LIMIT / EXPIRED 表示预算耗尽。CHANGED 表示配置或脚本有变。退出码 0 表示正常收尾、暂停或停止，2 表示需关注，1 表示出错。
- **变更与恢复**。受控周期会对比任务清单、配置和入口脚本摘要。改配置前先安全停止，再启动新周期。恢复黑板前也要先停止总控。停机标志、预算和日志保存在本机，勿手改，勿放进同步网盘。

## 4 · 使用边界

同机、可信协作、可重验的工作最合适。外部 API 请求、远端写入、发信和付费动作可能在崩溃前已经完成。框架无法撤销它们或保证只发生一次。设计适配器时先核实上次结果、按任务使用业务幂等 ID，对高风险操作保留人工确认。不要把运行实例、日志、证据、任务内容或环境配置打包公开。
