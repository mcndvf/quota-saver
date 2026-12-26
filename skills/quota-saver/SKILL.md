---
name: quota-saver
description: Check how much Codex or Claude Code quota is left across the user's machines, report token usage, or install quota-saver to make the 5-hour and weekly limits last longer. Use when the user asks about quota, limits, token usage or savings, or before a large job if they want quota checked first.
---

If `~/.quota-saver/quota_saver.py` exists:

- Quota left: `python3 ~/.quota-saver/quota_saver.py status --json`
- Enough for a big job: `python3 ~/.quota-saver/quota_saver.py status --tool codex --min 20` (exit code 3 means less than 20% is left; `--tool claude` for Claude Code)
- Usage and savings: `python3 ~/.quota-saver/quota_saver.py report --days 7`
- More machines: `python3 ~/.quota-saver/quota_saver.py fleet user@host`

If it does not exist, follow https://github.com/mcndvf/quota-saver/blob/main/AGENTS.md: tell the user what will change, and install it only if they want it.

Savings are estimates; say so. Never print `~/.quota-saver/config.json`, it holds a key.
