<div align="center">

# Blackboard Lite 2.0

**超低成本多 Agent 协作框架 · 让 AI 干活，助力人类 COS 上班**

GPT 负责规划、派单、决策和验收。豆包、DeepSeek、GLM、HY4 分工开发。

`Python 3.10+`　`仅标准库`　`Markdown 共享黑板`　`离线演示 0 次模型调用`

[跑一次开发迭代](#跑一次开发迭代) · [接入自己的模型](AUTOMATION.md) · [测试记录](docs/TESTS.md) · [English](docs/EN.md)

</div>

---

> **你**「顺便加个 CSV 导出吧，能按状态筛选就行。」
>
> **GPT**「已拆成 4 张任务卡。你说的『顺便』，我写进了验收标准。」

Blackboard Lite 把一次开发迭代放在一张 `blackboard.md` 上。GPT 担任敏捷团队的决策大脑，确定先做什么、谁能并行、什么结果才算通过。具体实现和测试交给成本更低的执行模型。Python 在本机检查依赖、唤醒角色、记录断点，空闲时不请求模型。

## 一个需求，四张任务卡

这轮要给任务列表加一个命令行导出工具。GPT 要求输出始终是 `id,title,state` 三列，标题里的逗号和双引号要原样保留，`--state TODO` 只返回待办记录。

| 角色 | 任务 | 交付物 | 什么时候能开工 |
|---|---|---|---|
| **GPT** · `lead` | 拆解需求、发布任务、处理分歧、逐卡验收 | 任务范围、依赖、通过或退回的理由 | 规划、阻塞或待验收时 |
| **豆包** · `doubao` | `SPEC` 定义输入和边界样例 | 中文、逗号和双引号测试数据 | 派单后即可领取 |
| **DeepSeek** · `deepseek` | `CSV` 编写导出函数 | `src/task_csv.py` | `SPEC` 通过后 |
| **GLM** · `glm` | `CLI` 实现命令行和状态筛选 | `src/export_tasks.py` | `SPEC` 通过后，与 DeepSeek 并行 |
| **HY4** · `hy4` | `QA` 执行端到端回归 | `evidence/qa.md` | `CSV` 和 `CLI` 都通过后 |

模型名是这套分工的配置示例。仓库里的[开发演示](examples/dev_team.py)用本地脚本模拟五个角色，实际生成代码、执行测试并记录验收过程。接入真实模型需要配置各自的执行器。

## TODO、READY、REWORK 到底差在哪

**TODO 和 REWORK 记录任务处于哪一步。READY 回答另一个问题——现在能领吗？** 同一张卡可以同时是 `TODO` 和 `READY`，也可以是 `REWORK` 和 `READY`。

| 术语 | 在黑板上意味着什么 | 这轮开发中发生了什么 |
|---|---|---|
| **TODO**　已派单 | GPT 用 `add` 建卡，指定负责人、范围、依赖和验收条件 | GPT 依次发布 4 张卡，其中只有豆包的 `SPEC` 没有前置依赖，可以立即领取 |
| **READY**　可领取 | 黑板为 `ACTIVE`，卡片处于 `TODO` 或 `REWORK`，上游全部 `ACCEPTED`，所需互斥资源空闲 | GPT 验收 `SPEC` 后，DeepSeek 和 GLM 的收件箱都出现 `action=claim`。HY4 仍在等两项结果 |
| **REWORK**　验收退回 | GPT 对待审卡写明失败原因和修改要求。原负责人保留同一张卡，条件满足后按最新版本重新领取 | 导出结果多了一列。DeepSeek 修复后重新交证据，GLM 已通过的工作无需重做 |

`READY` 由程序实时计算。查 `status` 时仍会看到 `TODO` 或 `REWORK`，看负责人的 `inbox` 里有没有 `action=claim` 就知道能否领取。领取时会再次检查任务版本、依赖和资源。自动调度还要看角色是否可用、并发名额和剩余预算。

```mermaid
flowchart LR
    T[TODO] -->|满足 READY 条件并领取| I[IN_PROGRESS]
    I -->|提交证据| P[REVIEW_PENDING]
    P -->|GPT 验收通过| A[ACCEPTED]
    P -->|GPT 写明原因并退回| R[REWORK]
    R -->|满足 READY 条件并重新领取| I
```

### 为什么只退回一张卡

DeepSeek 第一版用逗号拼接字段。GPT 把导出结果重新读了一遍，发现标题 `登录,注册` 被拆成两列。

```text
首次提交    T1,登录,注册,TODO       → 读回 4 列，退回 CSV
修复后      T1,"登录,注册",TODO     → 读回 3 列，标题保持原样
```

GPT 的退回意见写在 `CSV` 原卡上。

> 标题『登录,注册』未转义，T1 读回 4 列，应为 3 列。请用 csv.writer 转义并复测。

DeepSeek 按反馈修复。等 `CSV` 和 `CLI` 分别通过 GPT 验收，HY4 再测全量导出、按状态筛选和空结果。

**掉线和返工走两条路。** GLM 在开发中途退出时，任务仍是 `IN_PROGRESS`。下一次唤醒收到 `continue`，从断点续做。DeepSeek 收到的是验收意见，需要重新 `claim`、修改、`submit`，再由 GPT 检查。

## 跑一次开发迭代

```bash
git clone https://github.com/ZZX0109/Blackboard-Lite.git
cd Blackboard-Lite
python demo.py --keep dev-demo
python dev-demo/src/export_tasks.py --state TODO
```

最后一行命令运行本轮交付的程序，筛选的是样例数据。查看协作本身，打开以下文件。

| 你关心的问题 | 去哪里看 |
|---|---|
| 退回前后的 CSV 有什么区别？ | `dev-demo/evidence/first.csv` 和 `dev-demo/evidence/fixed.csv` |
| 谁领过哪张卡，哪里发生了退回？ | `dev-demo/logs/audit.jsonl` |
| 哪些角色被唤醒，哪些调用重试了？ | `dev-demo/logs/supervisor.jsonl` |
| 四张卡最终是否通过？ | `dev-demo/blackboard.md` 或 `dev-demo/status.html` |
| 回归测试实际测了什么？ | `dev-demo/evidence/qa.md` |

演示无需 API 密钥。再次运行请选择新目录，或直接执行 `python demo.py` 使用临时项目。

## 怎么控制成本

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

`lead` 由工具自动创建。把它接给 GPT，其他四个角色分别连接自己的 CLI 或 Python 适配器。已有多个对话窗口时，也可用[角色开场指令](templates/PROMPTS.md)手动接力。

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
