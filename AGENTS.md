# quota-saver for agents

Instructions for coding agents (Codex, Claude Code, Cursor and others) that install or use this tool **because the user asked for it**.
Everything is one file, `quota_saver.py`, Python 3.9+ standard library, macOS and Linux. No command asks questions.

## Before you install

Tell the user what will change, then run it:

- Claude Code `settings.json`: hooks, status line (an existing one keeps its look), `autoCompactWindow` 250000, idle compaction above 100000 tokens
- Codex `config.toml`: `model_auto_compact_token_limit` 120000, `tool_output_token_limit` 4000; `hooks.json`: one reminder hook
- two Haiku subagents, a background monitor that starts at login, and a floating window on macOS

Values the user already set are kept. Edited settings files are backed up next to the original. `uninstall` reverts the changes.

## Commands

| Goal | Command |
|---|---|
| Set up this machine | `curl -fsSL https://raw.githubusercontent.com/mcndvf/quota-saver/main/install.sh \| bash -s -- --no-open` |
| From a clone | `python3 quota_saver.py setup --no-open` |
| Set up more machines | `python3 ~/.quota-saver/quota_saver.py fleet user@host1 user@host2` (add `--jump user@gateway` if needed) |
| Quota left | `python3 ~/.quota-saver/quota_saver.py status --json` |
| Stop if quota is low | `python3 ~/.quota-saver/quota_saver.py status --tool codex --min 20` exits with 3 below 20% |
| Usage report | `python3 ~/.quota-saver/quota_saver.py report --days 7` |
| Update | run the install command again |
| Undo everything | `python3 ~/.quota-saver/quota_saver.py uninstall` |

`fleet` needs key-based SSH to each host. It never asks for a password: if login fails, report it and let the user fix it.

## Using `status --json`

`quota.<tool>.five_hour` has `left_percent`, `resets_in_minutes` and `runs_out_before_reset`. A missing window means there is no reading yet.
`sessions_with_large_context` lists sessions that should be compacted or restarted. Before a long job, check once; do not poll.

## Rules

- Do not print or share `~/.quota-saver/config.json`: it holds the key that connects the user's machines.
- The Codex hook needs the user's own approval in `/hooks`. Do not try to bypass it. The savings settings work without it.
- Savings are estimates. Report them as estimates.

## Working on this repository

- Run `python3 -m unittest discover tests`. Tests use a temporary HOME.
- Messages in the source are Chinese and are translated through `EN` / `EN_PAGE`; a test fails if a translation is missing.
- Use `demo` for screenshots. Never commit real usage data, host names or project names.
