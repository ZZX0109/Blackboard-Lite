<div align="center">

# Blackboard Lite 2.0

## AI 负责干活，人类负责 COS 上班。

Agent 负责领活、交接、写周报。你负责端着咖啡看一眼进度，若有所思地点点头。

Blackboard Lite 是一个超低成本多 Agent 协作框架。用一张 Markdown 黑板交接工作，Python 在本地按需唤醒 Agent。

`Python 3.10+`　`仅标准库`　`本地优先`　`离线演示 0 次模型调用`

[快速体验](#一分钟开家咖啡店) · [自动化指南](AUTOMATION.md) · [测试记录](docs/TESTS.md) · [English](docs/EN.md)

</div>

---

## 一分钟开家咖啡店

你是店长。今天的排班表上，咖啡师数杯子，收银员对账，编辑写周报，主管验收。**你负责喝咖啡。**

为了给店长一点发挥空间，我们特意让收银员算完周六的账就掉线。

```bash
git clone https://github.com/ZZX0109/Blackboard-Lite.git
cd Blackboard-Lite
python demo.py --keep office-demo
```

四位同事由[本地脚本](examples/office.py)扮演。演示全程离线，无需模型密钥。

```text
第一批     咖啡师统计杯数 ──────────────→ 主管核对 ✓
           收银员对账 → 意外退出 → 读断点 → 主管核对 ✓
第二批     两项均验收 → 自动补入周报 → 编辑交稿 → 主管验收 ✓

营业周报    美式 40 杯，拿铁 30 杯。共 70 杯，营收 1,020 元。
```

> **店长个人周报**
>
> 本周妥善处理突发故障 1 起。收银员掉线，我打了个「在吗」。还没发出去，它已经自己回来把账对完了。我又把「在吗」删了。

想看它怎么接班？打开 `office-demo/logs/audit.jsonl`，你会发现收银员只领过一次任务。第二次启动时，它读了周六的断点，直接开始算周日的账。

营业数字来自模拟数据。看进度请打开 `office-demo/status.html`，看团队周报请打开 `office-demo/evidence/report.md`。再次运行请换一个新目录，或使用 `python demo.py` 自动清理临时项目。

## 以前你在群里催的那些事

| 以前你在群里说 | 现在 Blackboard Lite 怎么做 |
|---|---|
| “下一位，轮到谁了？” | Python 检查依赖和待办，只唤醒有事做的角色。空闲时不请求模型 |
| “做完的同事再领一张。” | 任务池降到低水位，自动从已批准清单补单。需要时可授权 lead 限轮规划 |
| “上次做到哪儿了？” | 把真实进度、文件和下一步写入 checkpoint，下一轮从 continue 接手 |
| “别全等他，你们先干。” | 各角色独立看护、超时和退避。连续失败暂停该角色，其他可执行工作继续 |
| “负责叫大家起床的人呢？” | 可选看护进程按原周期重启总控，核对未结束的子进程，保留调用次数与截止时间 |
| “收到。附件呢？” | 提交时登记证据文件和摘要，lead 独立复查，验收时再核对一次摘要 |

```mermaid
flowchart LR
    B[候选任务] -->|低水位补单| M[(共享黑板)]
    M -->|本地检查| S[Python 调度器]
    S -->|领任务或续做| A[执行者]
    A -->|进度和证据| M
    S -->|有待验收项| L[协调者]
    L -->|退回或解锁下游| M
    W[可选看护进程] -.异常重启.-> S
```

## 换成你的 Agent

在工具包根目录创建一个干净实例。`--local` 只适合可信的本机协作者，默认省略该参数时需配置角色令牌。不要把包含历史任务和密钥的实例作为新模板。

```bash
python new.py ../my-project/agent_ops --local --project "产品手册" --goal "让新同事独立完成安装" --workers writer qa
cd ../my-project/agent_ops
python bin/blackboardctl.py add GUIDE --actor lead --owner writer --title "写安装步骤" --scope "仅 ../docs/install.md" --accept "含安装、启动、卸载三条实测命令"
python bin/blackboardctl.py inbox --actor writer
```

**已有多个聊天窗口**　分别粘贴 [角色开场指令](templates/PROMPTS.md)，让它们指向同一份实例，手动接力即可。只想用文档时可以直接复制 [纯 Markdown 黑板](templates/blackboard.md)。

**需要自动唤醒**　按 [自动化指南](AUTOMATION.md) 设置候选清单和可信脚本。可以接入支持标准输入和本地工具的命令行 Agent，也可以用自己的 Python 程序。配置完成后执行以下命令。

```bash
python bin/supervisor.py check
python bin/watchdog.py start
```

另开终端在实例目录运行 `python bin/supervisor.py status` 或 `python bin/supervisor.py stop`。自动化在本机前台运行，无需部署服务器。默认不会安装开机项、调用某家模型或把你的工作发往外部。

## 「超低成本」省在哪

把查待办、等依赖、超时判断、重复唤醒过滤交给本地程序。给模型读它的收件箱，按需读取证据。没有为轮询而发起的模型请求。只使用本地脚本时可以完全离线。

真实 Agent 的订阅、Token、电费和运维成本仍由使用者承担。次数上限统计适配器进程启动次数，无法替代模型服务本身的金额上限。详见 [机制与成本](MECHANISM.md)。

## 适用边界

适合同一台机器上互信的小团队、独立开发者、研究和文档工作流。板锁保护协作状态。代码文件建议分工作区，共用资源要显式声明。部署、发信、付款等外部动作须另设权限和幂等检查。机器休眠时任务会暂停，恢复后继续核对原截止时间。

| 资料 | 内容 |
|---|---|
| [协作协议](AGENT_PROTOCOL.md) · [任务卡](TASK_TEMPLATE.md) | 角色、任务状态和验收标准 |
| [运行手册](RUNBOOK.md) · [自动化指南](AUTOMATION.md) | 手动操作、无人值守、异常恢复 |
| [真实测试记录](docs/TESTS.md) · [更新说明](CHANGELOG.md) | 故障注入、验证范围、旧版升级 |

**使用许可**　项目公开展示，暂未授予开源许可证。如需复制分发、改作或商用，请先联系作者。
