# Blackboard Lite 2.0

**超低成本多 Agent 协作框架 · 让 AI 干活，助力人类 COS 上班**

五个 AI 在并行开发，我在五个窗口之间串行复制粘贴。

想了想，先把我这部分自动化了。

Blackboard Lite 用一份 `blackboard.md` 记录任务、进度和验收结果。GPT 负责规划、派单、技术决策和验收，豆包、DeepSeek、GLM、HY4 分工开发和测试。Python 在本地检查依赖，轮到谁就唤醒谁。

[运行离线演示](#运行离线演示) · [接入自己的模型](AUTOMATION.md) · [测试记录](docs/TESTS.md) · [English](docs/EN.md)

## 运行离线演示

用 Python 3.10+ 跑一轮开发，给任务列表加上 CSV 导出和状态筛选。五个角色由[本地脚本](examples/dev_team.py)模拟，实际生成代码、检查结果并跑回归。只用标准库，无需 API 密钥。

```bash
git clone https://github.com/ZZX0109/Blackboard-Lite.git
cd Blackboard-Lite
python demo.py --keep dev-demo
python dev-demo/src/export_tasks.py --state TODO
```

最后一条命令运行刚生成的导出工具。筛选后的样例数据只有一条。

```csv
id,title,state
T1,"登录,注册",TODO
```

标题里那个逗号，让这次开发多了一轮返工。

## 一个需求，四张任务卡

GPT 把需求拆成四张卡，规定导出的每条记录都要能读回三列，标题里的逗号和双引号要原样保留。每张卡交上来，GPT 都要核对证据，决定通过还是退回。

| 谁来做 | 交付什么 | 什么时候能领 |
|---|---|---|
| 豆包 | `SPEC` · 定义字段，准备含逗号和双引号的样例 | 派单后即可领取 |
| DeepSeek | `CSV` · 编写导出函数 | `SPEC` 验收通过后 |
| GLM | `CLI` · 实现命令行和 `--state` 筛选 | `SPEC` 验收通过后，和 DeepSeek 并行 |
| HY4 | `QA` · 验证全量导出、单项筛选和空结果 | `CSV` 和 `CLI` 都通过后 |

### TODO、READY 和 REWORK

**TODO 表示已经派单，READY 表示现在能领，REWORK 表示上次提交没通过。**

- **TODO**　GPT 可以一开始就把回归测试派给 HY4。这张卡已经在黑板上，但两项开发都没完成，HY4 还得等。
- **READY**　豆包的样例通过验收后，DeepSeek 和 GLM 就可以分别领取任务。`READY` 是实时计算的条件，所以这两张卡在领取前仍显示 `TODO`。
- **REWORK**　第一版导出函数直接用逗号拼接字段。GPT 用样例一测，`登录,注册` 被拆开了，三列变成四列。它把失败样例和修改要求写回 `CSV` 原卡。DeepSeek 重新领取，改用 `csv.writer`，再提交新证据。GLM 的工作不受影响。

同一轮里，GLM 还会中断一次。它的卡仍是 `IN_PROGRESS`，重启后从断点继续。**两边的脚本都启动了两次，但 DeepSeek 领了两次卡，GLM 只领了一次。**

<details>
<summary>查看领取条件、状态流转和审计文件</summary>

```mermaid
flowchart LR
    T[TODO] -->|满足 READY 条件并领取| I[IN_PROGRESS]
    I -->|提交证据| P[REVIEW_PENDING]
    P -->|GPT 验收通过| A[ACCEPTED]
    P -->|GPT 写明原因并退回| R[REWORK]
    R -->|满足 READY 条件并重新领取| I
```

黑板处于 `ACTIVE` 时，一张 `TODO` 或 `REWORK` 卡只要满足全部上游已 `ACCEPTED`、互斥资源空闲这两个条件，就会在负责人的 `inbox` 里显示 `action=claim`。真正领取时还要复查版本、依赖和资源。自动唤醒还受角色可用性、并发名额和预算限制。

| 想核对什么 | 打开哪个文件 |
|---|---|
| 哪一列出了问题 | `dev-demo/evidence/first.csv` 和 `dev-demo/evidence/fixed.csv` |
| 谁领取了任务，为什么被退回 | `dev-demo/logs/audit.jsonl` |
| 哪些角色被唤醒或重试 | `dev-demo/logs/supervisor.jsonl` |
| 四张开发卡是否都已验收 | `dev-demo/blackboard.md` 或 `dev-demo/status.html` |
| 回归测试查了哪些结果 | `dev-demo/evidence/qa.md` |

再次运行请选择新目录，或直接执行 `python demo.py` 使用临时项目。

</details>

## 成本省在哪

把 GPT 的调用留给拆需求、定接口、处理分歧和验收。执行模型只读自己的任务和相关文件。至于每隔几秒查一次「写完了吗」，交给本地 Python，轮询不花模型 Token。

可领取的任务降到 `low_water` 时，调度器从预先批准的清单补到 `target`。清单用完后，可授权 GPT 在限定轮数内继续规划。每个周期都能限制时长、并发数、适配器启动次数、重试和返工次数。实际模型费用取决于服务与调用方式，金额上限需在服务端或执行器中设置。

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
