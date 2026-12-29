# Blackboard Lite 2.0

**GPT plans the work and checks the results. Doubao, DeepSeek, GLM and HY4 handle the subtasks.**

Blackboard Lite is a local-first multi-agent framework. Keep planning, trade-offs and acceptance with a single lead. Assign implementation and testing to lower-cost workers. A local Python process checks dependencies and wakes each role only when there is work, so polling does not spend model tokens.

## Run a development sprint

```bash
git clone https://github.com/ZZX0109/Blackboard-Lite.git
cd Blackboard-Lite
python demo.py --keep dev-demo
python dev-demo/src/export_tasks.py --state TODO
```

The demo uses Python 3.10+ and its standard library. [Deterministic local scripts](../examples/dev_team.py) simulate all five roles, generate a working CSV exporter and run the checks. No model API, key, server or external package is required. Omit `--keep` to use a temporary directory.

| Role | Deliverable | Prerequisites |
|---|---|---|
| GPT · `lead` | Four task definitions, acceptance decisions and feedback | Planning or review request |
| Doubao · `doubao` | `SPEC`, sample data including commas and quotes | None |
| DeepSeek · `deepseek` | `CSV`, a function to serialize rows | SPEC accepted |
| GLM · `glm` | `CLI`, a command-line filter | SPEC accepted |
| HY4 · `hy4` | `QA`, end-to-end checks | Both CSV and CLI accepted |

## TODO, READY and REWORK

- **TODO** records an assigned task. A task can be on the board while it waits for upstream work.
- **READY** is a live eligibility check. On an active board, a TODO or REWORK card is claimable when all prerequisites are accepted and its shared resource is free. The owner's inbox shows `action=claim`. The controller rechecks conditions and revision before it grants the claim. Automatic dispatch also considers handler availability, concurrency limits, backoff and the remaining budget.
- **REWORK** records a failed review. The first CSV implementation splits a title containing a comma into two fields, producing four columns instead of three. The lead returns the card with a concrete failing example. DeepSeek reclaims the same card at its new revision, fixes the serializer and submits fresh evidence.
- **Recovery** follows a different path. GLM exits deliberately after a checkpoint. The task remains IN_PROGRESS and resumes with `action=continue`. HY4 waits for both implementations to pass review, then tests all rows, a filtered subset and an empty result.

Look in `dev-demo/evidence/` for `first.csv`, `fixed.csv` and `qa.md`. Use `dev-demo/logs/audit.jsonl` to reconstruct the handoffs and `dev-demo/status.html` to view the final board. The exported TODO row is sample data, separate from the four development cards.

## Connect real agents

```bash
python new.py ../project/agent_ops --local --project "Task list" --goal "Export CSV" --workers doubao deepseek glm hy4
cd ../project/agent_ops
python bin/blackboardctl.py add SPEC --actor lead --owner doubao --title "Define export samples" --scope "evidence/spec.json" --accept "Round-trip embedded commas and quotes"
python bin/blackboardctl.py inbox --actor doubao
```

Role names do not connect model providers. Configure trusted Python handlers in `config/automation.json` and bind `lead` to GPT and the four other roles to your preferred execution tools. Each adapter receives its inbox on stdin and calls `BB_CTL` with its own `BB_ACTOR`. Preserve its lease variables and check the task revision on every update.

The optional `adapters/cli.py` bridge reads `config/cli.json`. Map each role to a list containing an absolute executable path and its arguments. The executable must accept a prompt on stdin, run local tools and exit synchronously. Keep secrets out of configuration files.

For pool replenishment, put approved tasks in `config/backlog.json`. Entries have `id`, `owner`, `title`, `scope`, `accept`, optional `after` IDs and an optional shared `resource`. To authorize a bounded planning round like the demo, use an empty backlog and `plan_rounds=1` in the automation configuration.

```bash
python bin/supervisor.py check
python bin/watchdog.py start
```

Use `python bin/supervisor.py status` or `stop` from another terminal. The foreground watchdog can restart an interrupted supervisor within its original deadline and call budget. After a reboot use `python bin/watchdog.py resume` to reconnect an interrupted cycle.

## Limits

`--local` trusts role names. For token checks, omit that flag and provide a different `BB_TOKEN_<UPPERCASE_ROLE>` value of at least 16 characters for every role, including `lead`. Protect the operating system account and working directories independently.

The call budget counts adapter starts, including retries. Set monetary limits in your model provider or adapter. External actions require separate authorization and idempotency checks. Recovery after abrupt guard loss on POSIX can require operator intervention. See [test coverage](TESTS.md) and [the Chinese manual](../AUTOMATION.md).

This public repository currently carries no open-source license.
