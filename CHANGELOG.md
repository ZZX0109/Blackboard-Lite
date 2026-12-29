# Blackboard Lite 2.0

## 当前主分支的开发演示

- 新增任务列表 CSV 导出示例。GPT 负责规划派单和检查，豆包、DeepSeek、GLM、HY4 分别负责样例、导出函数、命令行和回归测试。五个角色由本地脚本模拟。
- 同一轮演示覆盖 `TODO` 的依赖等待、`READY` 的实时判断、`REWORK` 的原卡返工，以及进程退出后的断点续做。任务状态机和调度器保持不变。

## 2.0.0 发布内容

- 一个调度器管理多个角色，结合待办变化、依赖、资源和剩余额度做决定。保留单角色 scheduler。
- 任务池低水位自动补单。支持带依赖的静态清单，也可显式开启受限规划。
- 各角色有独立守护进程、心跳、执行期限和过期写入检查。总控可以接回仍在工作的守护。
- 新增可选前台看护进程，保存周期和预算，支持中断后的自动恢复。
- 新增通用 CLI 桥接器、本地 HTML 看板和包含故障注入的离线演示。

## 从 1.x 实例迁移

保留原项目备份，先停下原调度器与执行者。建议先在实例副本中验证。

1. 用新版本的 `bin/`、`AUTOMATION.md`、`RUNBOOK.md`、`AGENT_PROTOCOL.md` 更新程序与说明。保留原有 `blackboard.md`、`state/`、`logs/`、`snapshots/`、`history/` 和 `evidence/`，不要重新初始化。
2. 按需添加 `adapters/cli.py`、`config/automation.example.json` 和自己的配置。已有自定义文件应先对照差异。没有候选任务时可使用空数组 `[]`。
3. 用 `python bin/blackboardctl.py status` 核对原角色、任务版本和进度。用 `python bin/supervisor.py check` 校验接入。确认旧执行者已经退出，再启动新周期。

工具包与运行实例相互独立。更新工具包不会自动改写已有的其他项目。
