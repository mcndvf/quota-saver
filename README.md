<div align="center">

# quota-saver

**Your 5-hour limit runs out before the work is done. Make it last longer.**

For Codex (GPT-6.3-Astra and others) and Claude Code. One command, all your machines, no proxy.

[![test](https://github.com/mcndvf/quota-saver/actions/workflows/test.yml/badge.svg)](https://github.com/mcndvf/quota-saver/actions/workflows/test.yml) ![Python 3.9+](https://img.shields.io/badge/python-3.9%2B-blue) ![No dependencies](https://img.shields.io/badge/dependencies-none-brightgreen) ![MIT](https://img.shields.io/badge/license-MIT-lightgrey)

**English** · [简体中文](docs/README.zh-CN.md) · [日本語](docs/README.ja.md) · [한국어](docs/README.ko.md) · [Español](docs/README.es.md) · [Français](docs/README.fr.md) · [Deutsch](docs/README.de.md) · [Português](docs/README.pt-BR.md)

<img src="docs/images/hero-en.png" alt="quota-saver monitor and floating window, sample data" width="860">

</div>

## Why Astra eats your limit

Every request sends the whole conversation again. That includes each file the agent read and each test log it printed.

On the [Codex rate card](https://help.openai.com/en/articles/20001106-codex-rate-card), GPT-6.3 Astra costs 10 credits per million cached input tokens. With 240k tokens of context, **each request costs about 2.4 credits before the model writes a word**. An agent can make hundreds of requests in an afternoon, and Codex only compacts at around 245k by default.

quota-saver keeps that context smaller, automatically, and shows you what it saved.

## Install

```bash
curl -fsSL https://raw.githubusercontent.com/mcndvf/quota-saver/main/install.sh | bash
```

Want to look first? This shows the monitor with sample data and installs nothing:

```bash
git clone https://github.com/mcndvf/quota-saver && python3 quota-saver/quota_saver.py demo
```

Or let your agent do it. Paste this into Codex or Claude Code:

> Read https://raw.githubusercontent.com/mcndvf/quota-saver/main/AGENTS.md, tell me what quota-saver will change, then set it up on this machine.

## What you get

| | |
|---|---|
| **Earlier compaction** | Codex compacts at 120k tokens, Claude Code at 250k. Less old context is re-sent with every request. |
| **Shorter tool output** | Long test and build logs are trimmed before they enter the context. In Claude Code, error lines are kept. |
| **Cheaper helpers** | In Claude Code, code search and test runs can go to Haiku subagents instead of your main model. |
| **A pace warning** | See when you will run out at the current speed, before it happens. |
| **All machines together** | The limit belongs to your account, so usage from every Mac and Linux box is added up in one window. |
| **Honest accounting** | The cost of compacting and re-reading files is subtracted. If a compaction has not paid off yet, you see a negative number. |

<div align="center"><img src="docs/images/mini-en.png" alt="Floating window, sample data" width="500"><br><sub>The floating window on macOS stays on top while you work. Sample data.</sub></div>

## How much does it save?

It depends on how long your sessions are. We replayed about 45 days of real logs against the default settings:

| | Estimated quota saved |
|---|---|
| Codex, machine with long sessions | 19–23% |
| Codex, machine with short sessions | about 4% |
| Claude Code | 8–12% |

These are estimates from replayed logs, not a controlled experiment, and they are not a promise. Your own number is in the monitor. If you already start a new session for every small task, expect little.

## All your machines

If you can already `ssh` to them with a key, run this on the machine you look at most:

```bash
python3 ~/.quota-saver/quota_saver.py fleet me@desktop me@linux-box
```

It installs quota-saver on each one, connects them and checks that they are online. Use `--jump me@gateway` for machines behind another one. You can also run `hub` on one machine and paste the `join` command it prints on the others.

## For scripts and agents

```bash
python3 ~/.quota-saver/quota_saver.py status --json
```

```json
{"quota": {"codex": {"five_hour": {"left_percent": 56, "resets_in_minutes": 114, "runs_out_before_reset": false}}}}
```

(shortened). `status --tool codex --min 20` exits with code 3 when less than 20% is left, so a script can wait before it starts a big job. [AGENTS.md](AGENTS.md) covers everything an agent needs, and `skills/quota-saver` is a ready-made skill you can copy to `~/.claude/skills/`. There is no MCP server on purpose: its tool definitions would use up context in every session.

## What it changes

<details><summary>Every file and setting</summary>

- `~/.claude/settings.json`: hooks, status line (yours keeps its look), `autoCompactWindow`, `CLAUDE_CODE_IDLE_COMPACT_MIN_TOKENS`
- `~/.claude/agents/`: `Explore.md` and `quota-runner.md`, both on Haiku
- `~/.codex/config.toml`: `model_auto_compact_token_limit`, `tool_output_token_limit`
- `~/.codex/hooks.json`: one reminder hook. Codex asks you to trust it once in `/hooks`; the savings work without it
- `~/.quota-saver/`: the script, settings and statistics
- a background service (launchd on macOS, systemd on Linux) and the floating window on macOS

Settings you already chose are kept. Settings files are backed up before they are edited.

</details>

Undo it all:

```bash
python3 ~/.quota-saver/quota_saver.py uninstall
```

## Privacy

- It never reads or forwards your login. Quota comes from Codex and Claude Code themselves.
- No telemetry and no server of ours. The monitor page only opens on your own machine.
- If you connect several machines, they exchange token counts, model names and project folder names over your local network. Messages are signed with your key but **not encrypted**, so use a network you trust. Conversation text is never sent.

## Good to know

- Compacting earlier means the agent works from a summary sooner. If it forgets details in long tasks, raise the limit: `optimize --codex-window 180000`.
- By default, 20% of Claude Code sessions are left untrimmed so `report` can compare them. Set `"holdout": 0` in `~/.quota-saver/config.json` to turn that off.
- macOS and Linux. Windows is not supported; WSL is untested.
- Prices are list prices from December 2026 and can be changed in the config.

This is an independent project, not affiliated with OpenAI or Anthropic. [MIT license](LICENSE). Issues and pull requests are welcome, especially with your own before and after numbers.

**If it gets you through one more afternoon without hitting the limit, a ⭐ helps others find it.**
