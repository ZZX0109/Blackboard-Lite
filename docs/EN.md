# Blackboard Lite 2.0

A local-first coordination toolkit for people, scripts and AI agents sharing a Markdown task board. Requires Python 3.10+ and its standard library. No server, database, pip install or model key is needed for the demo.

## Run a shift at the coffee shop

```bash
git clone https://github.com/ZZX0109/Blackboard-Lite.git
cd Blackboard-Lite
python demo.py --keep office-demo
```

Four local scripts run a small office simulation. The barista counts drinks. The cashier saves Saturday's figures and deliberately exits. A second invocation resumes from the checkpoint. A lead checks both files before the supervisor admits the report task. The editor writes the report and the lead verifies it. Expect **70 drinks, 1,020 CNY, three accepted tasks**.

Open `office-demo/status.html` for a local dashboard. Inspect `blackboard.md`, `logs/supervisor.jsonl` and `evidence/report.md` inside the instance. Omit `--keep` for a temporary demo.

## Set up your own team

```bash
python new.py ../project/agent_ops --local --project "Handbook" --goal "Verify onboarding" --workers writer qa
cd ../project/agent_ops
python bin/blackboardctl.py add GUIDE --actor lead --owner writer --title "Draft setup guide" --scope "docs/install.md" --accept "Three tested commands"
python bin/blackboardctl.py inbox --actor writer
```

Use one shared local board. `--local` trusts role names. For application-level token checks, omit that flag and provide different `BB_TOKEN_LEAD`, `BB_TOKEN_WRITER` and `BB_TOKEN_QA` values of at least 16 characters. Protect the operating system account and working directories independently.

For unattended operation, copy `config/automation.example.json` to `config/automation.json`, match the handlers to your roles and edit `config/backlog.json`. Backlog entries have `id`, `owner`, `title`, `scope`, `accept`, optional `after` IDs and an optional shared `resource`. A handler is a trusted project-local Python file under `adapters/`. It reads inbox JSON from stdin and calls `BB_CTL` with its own `BB_ACTOR` and the task revision. Preserve the inherited lease variables. See [the offline adapter](../examples/office.py).

The optional CLI bridge expects `config/cli.json` mapping each role to a list containing an absolute executable path and its arguments. The executable must accept a prompt on stdin, run local tools and exit synchronously. Never put secrets in the command list. A bridge that produces text without updating the board will stall.

```bash
python bin/supervisor.py check
python bin/watchdog.py start
```

Use `python bin/supervisor.py status` or `stop` from another terminal. The optional foreground watchdog can restart an interrupted supervisor within its original deadline and call budget. After a reboot, use `python bin/watchdog.py resume` to reconnect an interrupted cycle. No system service is installed.

## Limits

The call budget counts adapter starts, including retries. Configure monetary limits in your model provider or adapter. A local ledger cannot undo a payment, email or other external request. Require independent approval for sensitive actions and use idempotency keys. Recovery after abrupt guard loss on POSIX can require operator intervention. See [test coverage](TESTS.md) and [the Chinese manual](../AUTOMATION.md).

This public repository currently carries no open-source license.
