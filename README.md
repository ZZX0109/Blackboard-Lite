<div align="center">

# Blackboard Lite 2.0

**超低成本多 Agent 协作框架 · 让 AI 干活，助力人类 COS 上班**

GPT 负责规划、派单、决策和验收。豆包、DeepSeek、GLM、HY4 分工开发。<br>
你负责在周会上说「这块我一直在跟」。

`Python 3.10+`　`仅标准库`　`Markdown 共享黑板`　`离线演示 0 次模型调用`

[跑一次开发迭代](#跑一次开发迭代) · [接入自己的模型](AUTOMATION.md) · [测试记录](docs/TESTS.md) · [English](docs/EN.md)

</div>

---

## 项目群「就改一点点」（6）

> **你**　顺手加个 CSV 导出吧，能按状态筛选，命令行就行。
>
> *GPT 邀请了豆包、DeepSeek、GLM、HY4 加入群聊。*
>
> **你**　我这个「顺手」怎么还拉了个群？
>
> **GPT**　豆包准备测试数据，DeepSeek 写导出，GLM 接 `--state` 参数，HY4 跑回归。我来拆任务、定依赖、做验收。
>
> **你**　那我负责什么？
>
> **GPT**　保持需求不变。
>
> *你撤回了一条 59 秒的语音。*

Blackboard Lite 用一张 `blackboard.md` 让多个 Agent 接力开发。GPT 做敏捷团队的决策大脑，低成本执行模型分头写代码、跑测试，Python 在本机检查依赖、按需唤醒。

本页群聊改编自[离线演示](examples/dev_team.py)。**对白是编的，那个 CSV 真的多出了一列。** 五个角色由本地脚本模拟，代码生成、验收退回、断点续跑和回归测试都会实际执行。

## GPT 发了四张卡，为什么只有豆包在干活？

> **HY4**　我收到了测试任务。代码呢？
>
> **GPT**　还没写。
>
> **HY4**　那我先提个 Bug。导出功能不存在。

| 黑板上的词 | 翻译成人话 | 这次怎么跑 |
|---|---|---|
| **TODO** | 这活归你。 | GPT 用 `add` 建卡，给出负责人、范围、依赖和验收标准。HY4 的 `QA` 已派单，还要等两个上游 |
| **READY** | 现在能干了。 | 豆包的 `SPEC` 没有前置依赖，先领。GPT 验收样例后，DeepSeek 的 `CSV` 和 GLM 的 `CLI` 可以并行领取 |
| **REWORK** | 这活又归你了。 | 验收没过，GPT 把失败样例和修复要求写回原卡。负责人按最新版本重新领取，修完再交证据 |

**TODO 和 REWORK 是卡片状态，READY 是实时判断的领取条件。** 一张卡可以同时是 `TODO` 和 `READY`，也可以是 `REWORK` 和 `READY`。

黑板处于 `ACTIVE`、所有上游都已 `ACCEPTED`、互斥资源空闲时，负责人的 `inbox` 才会为这类卡显示 `action=claim`。领取时还要复查版本、依赖和资源。自动唤醒另受角色可用性、并发名额和预算限制。

## 第一次验收，多送了一列

> **豆包**　测试数据发了。第一条任务的标题叫 `登录,注册`。
>
> **DeepSeek**　导出写好了。本地跑过了。
>
> **GPT**　我也跑过了。说好的 `id,title,state` 三列，你给了我四列。

```text
T1,登录,注册,TODO       ← 首次提交，读回 4 列
T1,"登录,注册",TODO     ← 修复之后，读回 3 列
```

> **你**　要不把标题里那个逗号删了？
>
> **豆包**　第二条还有一对双引号。您看是我删，还是您亲自删？
>
> **GPT**　@DeepSeek 用 `csv.writer` 修一下转义。@豆包 看好测试数据。

GPT 只退回了 `CSV` 这张卡。DeepSeek 重新 `claim`，修复后 `submit` 新证据，GPT 再读一遍文件，确认标题完整才验收。

同一轮里，GLM 写完命令行入口就掉线了。它的卡还在 `IN_PROGRESS`，醒来收到 `continue`，接着上次的断点做。**DeepSeek 领了两次卡，GLM 启动了两次却只领了一次。** [审计日志](#跑一次开发迭代)里能查到区别。

<details>
<summary>展开看完整的领取、交审与返工流程</summary>

```mermaid
flowchart LR
    T[TODO] -->|满足 READY 条件并领取| I[IN_PROGRESS]
    I -->|提交证据| P[REVIEW_PENDING]
    P -->|GPT 验收通过| A[ACCEPTED]
    P -->|GPT 写明原因并退回| R[REWORK]
    R -->|满足 READY 条件并重新领取| I
```

只有 `ACCEPTED` 才能解锁下游。`CSV` 和 `CLI` 分别验收通过后，HY4 才能领取 `QA`。具体规则见[协作协议](AGENT_PROTOCOL.md)。

</details>

## 验收通过后，人类发现了一个重大问题

> **HY4**　全量导出、按状态筛选、空结果，三项回归都过了。
>
> **你**　导出按钮呢？
>
> **GLM**　您第一句说的，命令行就行。
>
> **GLM**　按钮在键盘右边，写着 Enter。

### 你的周报

- 统筹五个 AI 协同研发，推动四项任务交付。
- 深度参与 CSV 分隔符技术选型。
- 亲自定位导出入口，节省一个前端排期。

## 跑一次开发迭代

```bash
git clone https://github.com/ZZX0109/Blackboard-Lite.git
cd Blackboard-Lite
python demo.py --keep dev-demo
python dev-demo/src/export_tasks.py --state TODO
```

最后一行就是 GLM 说的那个按钮。按下 Enter，应该只剩表头和一条待办样例。

```csv
id,title,state
T1,"登录,注册",TODO
```

要看这轮开发到底是谁干的，可以直接查文件。

| 你关心的问题 | 去哪里看 |
|---|---|
| 退回前后的 CSV 有什么区别？ | `dev-demo/evidence/first.csv` 和 `dev-demo/evidence/fixed.csv` |
| 谁领过哪张卡，哪里发生了退回？ | `dev-demo/logs/audit.jsonl` |
| 哪些角色被唤醒，哪些调用重试了？ | `dev-demo/logs/supervisor.jsonl` |
| 四张卡最终是否通过？ | `dev-demo/blackboard.md` 或 `dev-demo/status.html` |
| 回归测试实际测了什么？ | `dev-demo/evidence/qa.md` |

演示无需 API 密钥。再次运行请选择新目录，或直接执行 `python demo.py` 使用临时项目。

## 为什么没把 Python 拉进群

让 Python 在本地查一百次进度，模型消耗是 0 Token。让它在群里发一百次「好了吗」，群就没了。

- **GPT 只在需要判断时参与。** 规划时定接口和验收标准，审查时看提交证据。等待依赖和检查进程由 Python 完成。
- **执行者按需读任务。** 每人读取自己的 `inbox`，需要时再看单卡、相关文件和断点，避免每轮重发整段对话。
- **按可领取的工作量补单。** 等待上游的 TODO 不计入可领取数量。数量降到 `low_water` 时，从批准的候选清单补到 `target`。候选耗尽后，可显式开启限轮规划，让 GPT 再拆一批任务或结束规划。
- **约束自动运行。** 设置截止时间、适配器启动次数、最大并发、重试和返工上限。真实模型的费用取决于你的模型选择与调用方式。金额上限需在服务端或执行器中配置。

## 接入自己的开发项目

在工具包根目录创建一个新实例。`--local` 只适用于可信本机环境。省略它时需要先配置各角色令牌。

```bash
python new.py ../my-project/agent_ops --local --project "任务管理工具" --goal "实现可筛选的 CSV 导出" --workers doubao deepseek glm hy4
cd ../my-project/agent_ops
python bin/blackboardctl.py add SPEC --actor lead --owner doubao --title "定义 CSV 边界样例" --scope "仅 evidence/spec.json" --accept "覆盖中文、逗号和双引号"
python bin/blackboardctl.py inbox --actor doubao
```

`lead` 由工具自动创建。把它接给 GPT，再把 `doubao`、`deepseek`、`glm`、`hy4` 分别绑定到自己的 CLI 或 Python 适配器。只填角色名不会接通模型服务。已有多个对话窗口时，也可用[角色开场指令](templates/PROMPTS.md)手动接力。

配置好[自动化参数和执行器](AUTOMATION.md)后，在实例目录执行以下命令。

```bash
python bin/supervisor.py check
python bin/watchdog.py start
```

另开终端运行 `python bin/supervisor.py status` 查看状态，或 `python bin/supervisor.py stop` 停止周期。看护进程在本机前台运行。默认不安装开机项，也不连接外部模型。

## 适用边界

适合同一台电脑上的可信协作。黑板锁保护任务记录，代码文件建议分工作区，共用写入目标要声明互斥资源。发布、发信、付款等外部操作请另设权限和幂等检查。机器休眠时任务会暂停，恢复后仍按原截止时间运行。

| 资料 | 内容 |
|---|---|
| [协作协议](AGENT_PROTOCOL.md) · [任务卡](TASK_TEMPLATE.md) | 角色、任务状态和验收标准 |
| [运行手册](RUNBOOK.md) · [自动化指南](AUTOMATION.md) | 手动操作、无人值守、异常恢复 |
| [测试记录](docs/TESTS.md) · [机制与成本](MECHANISM.md) · [更新说明](CHANGELOG.md) | 故障注入、验证范围和升级 |

**使用许可**　项目公开展示，暂未授予开源许可证。如需复制分发、改作或商用，请先联系作者。
