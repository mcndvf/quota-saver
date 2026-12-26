#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""
quota-saver: make Claude Code and Codex limits last longer, and see all your machines in one window.

  No proxy. Never reads or forwards login credentials. Uses official hooks and settings, local logs,
  and the quota queries built into Codex and Claude Code. Machines only exchange numbers, model names
  and project folder names with each other, never conversation content.
  Python 3.9+ standard library only. macOS and Linux.

  python3 quota_saver.py demo               look at the monitor with sample data, installs nothing
  python3 quota_saver.py setup              everything on this machine, no questions asked
  python3 quota_saver.py fleet me@host ...  everything on your other machines too, over SSH
  python3 quota_saver.py status [--json]    quota left, for people, scripts and agents
  python3 quota_saver.py report [--days 7]  usage and savings on this machine
  python3 quota_saver.py uninstall          restore the previous settings

  Docs: https://github.com/mcndvf/quota-saver
"""
import argparse, glob, hashlib, hmac, http.server, json, os, plistlib, re, secrets, shlex, shutil, socket, statistics
import subprocess, sys, tempfile, threading, time, urllib.error, urllib.request, webbrowser, zoneinfo
from collections import defaultdict
from datetime import datetime

HOME = os.path.expanduser("~")
BASE = os.path.join(HOME, ".quota-saver")
CLAUDE = os.environ.get("CLAUDE_CONFIG_DIR") or os.path.join(HOME, ".claude")
CODEX = os.environ.get("CODEX_HOME") or os.path.join(HOME, ".codex")
APPDATA = os.path.join(HOME, "Library", "Application Support") if sys.platform == "darwin" else os.path.join(HOME, ".config")
DESKTOP = os.path.join(APPDATA, "Claude")          # Claude 桌面 App 的数据目录
SCRIPT = os.path.join(BASE, "quota_saver.py")
EVENTS = os.path.join(BASE, "events.jsonl")
STATE = os.path.join(BASE, "state.json")
CONFIG = os.path.join(BASE, "config.json")
QUOTA = os.path.join(BASE, "quota.json")
RAW = os.path.join(BASE, "raw")
HISTORY = os.path.join(BASE, "history.json")
TAG = "quota_saver.py"

DEFAULTS = {
    "min_chars": 4000,        # 短于此的输出不处理
    "max_chars": 6000,        # 压缩后的目标上限
    "native_cap": 30000,      # Claude Code 超过约 3 万字符会自己折叠成预览，不再重复处理
    "holdout": 0.2,           # 20% 的会话故意不压缩，用来做真实对照
    "raw_keep_days": 3,       # 完整输出在本机保留几天
    "context_warn": 150000,   # 上下文超过多少 token 提醒
    "quota_warn": 80,         # 5 小时额度用到百分之几提醒
    "codex_poll": 120,        # 每隔几秒向本机 Codex 查一次额度（不消耗额度）；0 为关闭
    "claude_poll": 300,       # 每隔几秒用官方的 claude -p "/usage" 查一次额度（不消耗 token）；0 为关闭
    "baseline": {"claude": "claude-opus-5-6", "codex": "gpt-6.3-astra"},
    "compact_base": {"claude": 400000, "codex": 244800},   # 不改设置时大约到多少才自动压缩，用来估算提前压缩省了多少
    "prices": {},             # 覆盖或补充价格：{"model": [输入, 5分钟缓存写, 1小时缓存写, 缓存读, 输出]}
}

# 美元 / 百万 token：[输入, 5m 缓存写, 1h 缓存写, 缓存读, 输出]。2026-12-25 查自官方价格页。
PRICES = {
    "claude-fable-5-2": [8, 10, 16, .20, 40],
    "claude-opus-5-6": [4, 5, 8, .20, 20],
    "claude-opus-5-5": [4, 5, 8, .20, 20],
    "claude-sonnet-5-6": [2, 2.5, 4, .10, 10],
    "claude-sonnet-5-5": [2, 2.5, 4, .10, 10],
    "claude-haiku-5-5": [.10, .125, .20, .01, .50],
    "claude-haiku-4-5": [1, 1.25, 2, .10, 5],
    "gpt-6.3-astra": [8, 8, 8, .40, 40],
    "gpt-6.2-sol": [2, 2, 2, .10, 10],
    "gpt-6.1-terra": [1, 1, 1, .05, 5],
    "gpt-6-luna": [.10, .10, .10, .01, .50],
    # 以下由官方 Codex credit 费率按 $0.04/credit 折算
    "gpt-6.2-astra": [8, 8, 8, .40, 40],
    "gpt-6.1-sol": [2, 2, 2, .10, 10],
    "gpt-6-sol": [2, 2, 2, .20, 10],
    "gpt-6-astra": [10, 10, 10, 1, 50],
}

# 订阅额度的扣法和 API 标价不同。Claude 没有公布公式，这里用第三方 2026-12 实测的相对权重（atlas-ade.dev/docs/plan-usage-burn-data），
# 顺序同上，只用来算"少用百分之几"，不代表官方数字。Codex 官方按 credit 计，和标价成比例，直接用标价。
QUOTA_W = [.285, .30, .30, .008, 1.28]
QUOTA_M = {"opus": 1.0, "sonnet": .69, "haiku": .2, "fable": 3.54}
# 由真实使用记录校准：压缩后头 15 次请求会多涨这么多（主要是重读文件）；写摘要的输出量为估计值
REREAD = {"claude": 35000, "codex": 9000}
SUMMARY = {"claude": 8000, "codex": 3000}


# ---------- 小工具 ----------
# ---------- 语言 ----------
# 源码里的文字是中文；英文界面在输出前按下表替换，长的先替换。tests/ 会检查有没有漏译。
EN = {
    # hook 提醒、状态栏
    "已闲置 ": "Idle for ", " 小时，缓存多半过期，会重新处理约 ": " h: the cache has probably expired and about ",
    " token。如果是新任务，用 ": " tokens will be processed again. For a new task use ", " 更省": " instead",
    "上下文已有 ": "Context is at ", " token，每次请求都会带上。任务告一段落时可用 ": " tokens and is re-sent with every request. At a good stopping point use ",
    "/new 或 /compact": "/new or /compact", "/clear 或 /compact": "/clear or /compact",
    "5 小时额度已用 ": "5-hour limit is at ", "%，简单任务可以降推理档位或换便宜模型": "%. Simple tasks can use lower effort or a cheaper model",
    " 周 ": " week ", "上下文 ": "ctx ", " 缓存已冷": " cache cold", " 命中": " hit ", "折合 $": "~$",
    "选模型省": "model saved", "比基准多花": "over baseline", "压缩省 ~$": "trim saved ~$", "编辑器": "Editor", "终端": "Terminal",
    # 报告
    "\n== 最近 ": "\n== Last ", " 天用量（美元为按 API 标价折算，不是账单）==": " days (USD at API list prices, not a bill) ==",
    "没有找到日志。Claude Code 看 ~/.claude/projects，Codex 看 ~/.codex/sessions。": "No logs found. Claude Code: ~/.claude/projects, Codex: ~/.codex/sessions.",
    "没有价格、未计入金额的模型：": "Models without a price, not counted in USD: ", "（可在 ": " (add them under prices in ", " 的 prices 里补）": ")",
    "\n== 省下多少（估算）==": "\n== Saved (estimate) ==", "：与全用 ": ": compared with using only ", " 相比，": ", ", "省": "saved", "多花": "spent extra",
    "（假设 token 数相同）": " (assuming the same token count)", "输出压缩：": "Output trimming: ", " 次，少送入 ~": " times, kept out ~",
    " token，~$": " tokens, ~$", "Codex 输出上限：": "Codex output cap: ", "\n== 可以改进的地方 ==": "\n== What to improve ==",
    "Claude 缓存失效：": "Claude cache misses: ", " 次，重新处理 ~": " times, reprocessed ~", " token，多花 ~$": " tokens, extra ~$",
    "（常见原因：闲置太久、中途换模型）": " (usual causes: long idle time, switching models mid-session)",
    "上下文超过 ": "Requests with context over ", " 的请求：": ": ", "，占费用 ": ", share of cost ", "5 小时": "5-hour", "每周": "weekly",
    "额度：已用 ": " limit: used ", "%（": "% (", " 的记录）": ")", "\n== 压缩到底有没有用：真实对照 ==": "\n== Does trimming really help? Live control group ==",
    "压缩组 ": "Trimmed: ", " 个会话，对照组 ": " sessions, control: ", " 个会话": " sessions", "每条提问花费中位数：压缩 $": "Median cost per prompt: trimmed $",
    "，对照 $": ", control $", "%）": "%)", "对照组花费为 0": "Control group cost is 0",
    "任务难度不同会带来波动，每组 30 个以上才比较可信。": "Tasks differ, so trust this only with 30+ sessions per group.",
    "每组至少要 10 个会话才显示对比，继续正常使用即可。": "The comparison appears after 10 sessions per group. Just keep working.",
    "\nhook 出错 ": "\nHook errors: ", " 次（已自动放行），最近一次：": " (ignored safely), latest: ",
    # 监控与多机
    "Claude 额度暂时查不到，稍后再试": "Claude quota is not available right now, will retry", "查询 Claude 额度失败（": "Claude quota query failed (",
    "），稍后再试": "), will retry", "监控读取出错（会继续重试）：": "Monitor read error (will retry): ", "已连接主机 ": "Connected to hub ",
    "连不上主机 ": "Cannot reach hub ", "），先显示本机数据，会自动重连": "), showing this machine only, will reconnect",
    "监控已在后台运行：": "The monitor is already running: ", "端口被占用（": "Port in use (", "）。换一个：monitor --port 8790": "). Try: monitor --port 8790",
    "实时监控：": "Monitor: ", "（本机名：": " (this machine: ", "）\n关闭监控：在这里按 Ctrl+C": ")\nStop it with Ctrl+C", "\n已停止。": "\nStopped.",
    "已设为登录后自动在后台运行。": "The monitor runs in the background and starts at login.", "后台启动失败：": "Background start failed: ",
    "。可先手动运行：python3 ": ". Run it by hand: python3 ", "请先运行 install。": "Run setup first.", "监控还没起来，请看日志：": "The monitor did not start, see: ",
    "想在退出登录后也继续运行：loginctl enable-linger": "To keep it running after logout: loginctl enable-linger",
    "监控已在后台运行，但这台机器没有 systemd，重启后要重新运行 setup。": "The monitor is running, but this machine has no systemd: run setup again after a reboot.",
    "本机「": "This machine (", "」已设为主机。\n\n在其他每台机器上安装后运行（密钥只给自己的机器）：\n": ") is now the hub.\n\nInstall on each other machine, then run (share the key only with your own machines):\n",
    "连接主机成功，本机名「": "Connected to the hub as (", "」。": ").",
    "主机拒绝了连接：密钥不对，或两台机器的时间相差超过 5 分钟。未做任何修改。": "The hub refused: wrong key, or the clocks differ by more than 5 minutes. Nothing was changed.",
    "暂时连不上主机（": "Cannot reach the hub yet (", "）。已保存设置，会自动重试。请确认主机已开机、两台在同一网络，\n": "). Settings are saved and it will retry. Check that the hub is on and on the same network,\n",
    "并在 系统设置 → 隐私与安全性 → 本地网络 里允许 Python/终端。": "and on macOS allow Python/Terminal in System Settings > Privacy & Security > Local Network.",
    # 安装
    " 不是合法 JSON，未做任何修改。请先修好它再安装。": " is not valid JSON. Nothing was changed. Fix it, then install again.",
    "Codex：config.toml 里已有 tool_output_token_limit，保留你的设置。": "Codex: kept your own tool_output_token_limit.",
    "Codex：单条工具输出上限 ": "Codex: tool output cap ", " token。": " tokens.", "设为 ": "set to ", "已移除。": "removed.", "已移除": "removed", "已保留你原来的状态栏样式，并在背后记录额度。": " Your status line looks the same; quota is recorded behind it.",
    "你已有自定义状态栏，未改动，所以监控窗口拿不到 Claude 额度百分比；加 --wrap-statusline 重装可解决，样式不变。": " You have a custom status line, so it was left alone; add --wrap-statusline to record quota through it without changing its look.",
    "已加 Haiku 子代理：": " Haiku subagents: ", "、": ", ", "Claude Code：已安装。": "Claude Code: installed.", "重新打开 Claude Code 生效。": " Restart Claude Code to use it.",
    "Codex：已安装。打开 Codex 后输入 /hooks，审核并信任这条 hook 才会生效。": "Codex: installed. The reminder hook needs your approval once: open Codex, type /hooks and trust it.",
    "没找到 ~/.claude 或 ~/.codex，请先运行一次 Claude Code 或 Codex。": "Neither ~/.claude nor ~/.codex found. Run Claude Code or Codex once first.",
    "\n查看报告：python3 ": "\nReport: python3 ", "Codex：已有 model_auto_compact_token_limit，保留你的设置。": "Codex: kept your own model_auto_compact_token_limit.",
    "Codex：": "Codex: ", "上下文到 ": "compacts at ", " 就压缩": " tokens", "提前压缩已移除": "early compaction removed",
    "Claude Code：已有 autoCompactWindow，保留你的设置。": "Claude Code: kept your own autoCompactWindow.", "Claude Code：": "Claude Code: ",
    " 就压缩；": " tokens; ", "压缩线不变；": "compaction window unchanged; ", "闲置满 1 小时且超过 ": "after 1 h idle, compacts first above ",
    " 时先压缩。新开的会话生效。": " tokens. Applies to new sessions.",
    "悬浮小窗只支持 macOS。": "The floating window is macOS only.", "悬浮小窗已关闭，登录时也不再打开。": "Floating window closed. It will not open at login.",
    "第一次使用，正在编译小窗（约十几秒）…": "First run: building the floating window (10-20 s)...",
    "编译失败（需要 Xcode 命令行工具，可运行 xcode-select --install）：\n": "Build failed (needs the Xcode command line tools: xcode-select --install):\n",
    "悬浮小窗已打开，以后登录会自动打开。": "Floating window opened. It will also open at login.", "打开失败：": "Could not open: ", "悬浮小窗已打开。": "Floating window opened.",
    "已卸载。统计数据还在 ": "Uninstalled. Your statistics are still in ", "，不需要可以自行删除。": "; delete that folder if you do not need them.",
    # setup / fleet / status
    "没有 Xcode 命令行工具，跳过悬浮小窗。需要时运行 xcode-select --install，再运行 mini --login。": "No Xcode command line tools, so the floating window was skipped. To add it: xcode-select --install, then mini --login.",
    "\n全部完成。剩下只有一件事要你自己做：": "\nAll done. One thing is left for you: ", "在 Codex 里输入 /hooks 信任提醒 hook（可选，不影响省额度）。": "type /hooks in Codex and trust the reminder hook (optional, the savings work without it).",
    "\n全部完成。": "\nAll done.", "没有收到密钥。": "No key received.", "地址不对：": "Bad address: ", "正在安装 ": "Installing on ", " 失败：": " failed: ", "已装好 ": "Installed on ",
    "\n在线机器：": "\nOnline machines: ", "还没连上的机器会自动重试；macOS 可能要在它的屏幕上允许一次“本地网络”。": "Machines that are not online yet keep retrying. macOS may ask once, on that machine's screen, to allow Local Network access.",
    "还没有额度数据，用一次再看": "no quota data yet, use it once first", "剩 ": "", "% 剩余": "% left", "5 小时 ": "5-hour ", "，本周 ": ", week ", "，照这个速度会提前用完": ", will run out before the reset at this pace",
    "今天：折合 $": "Today: ~$", "，自动省 ~$": ", saved ~$",
    # 命令说明
    "Claude Code / Codex 本地预处理与用量统计": "Make Claude Code and Codex limits last longer, on all your machines",
    "一条命令全部装好（推荐）": "do everything on this machine (recommended)", "同时设为多机主机": "also make this machine the hub",
    "同时加入这台主机；密钥用 --key 或从标准输入传入": "also join this hub; pass the key with --key or on stdin", "主机的密钥": "the hub's key",
    "从标准输入读取密钥，避免留在命令历史里": "read the key from stdin so it stays out of shell history", "界面语言": "interface language", "不装悬浮小窗": "skip the floating window",
    "装完不打开窗口": "do not open the monitor afterwards", "通过 SSH 给其他机器全部装好，并汇总到本机": "set up other machines over SSH and collect them here",
    "经过这台机器跳转": "connect through this machine", "剩余额度": "quota left", "输出 JSON，给脚本和 agent 用": "print JSON for scripts and agents",
    "剩余不足百分之 N 时以退出码 3 结束": "exit with code 3 if less than N percent is left", "只看其中一个": "only this one", "用示例数据打开监控窗口，不安装任何东西": "open the monitor with sample data, installs nothing",
    "安装": "install the hooks only", "加两个 Haiku 子代理：跑测试/查日志、搜索代码": "add two Haiku subagents: test/log runner and code search",
    "Codex 单条工具输出 token 上限，如 4000": "Codex tool output cap in tokens, e.g. 4000", "已有自定义状态栏时：保留样式，同时记录额度": "keep an existing status line and record quota behind it",
    "实时监控窗口": "live monitor window", "只启动服务，不自动开窗口": "start the server without opening a window", "多机：把这台设为主机": "make this machine the hub",
    "窗口里显示的机器名": "machine name shown in the monitor", "多机：加入主机": "join a hub", "后台自动运行：on / off": "run in the background: on / off",
    "本机用量与节省报告": "usage and savings report", "提前压缩上下文等省 token 设置": "early compaction and related settings",
    "Claude Code 压缩线，默认 250000": "Claude Code compaction window, default 250000", "不改 Claude Code 的压缩线": "leave the Claude Code window alone",
    "闲置满 1 小时时，超过多少 token 先压缩": "after 1 h idle, compact first above this many tokens", "Codex 压缩线，默认 120000；0 为不改": "Codex compaction limit, default 120000; 0 leaves it alone",
    "悬浮小窗": "floating window (macOS)", "登录后自动打开": "open at login", "关闭并取消自动打开": "close it and stop opening at login", "额度小窗": "Quota",
    # 标点
    "，": ", ", "。": ". ", "：": ": ", "；": "; ", "（": " (", "）": ")",
}
# 网页和小窗源码里的片段：连同代码一起替换，这样语序也能改
EN_PAGE = {
    '<span class="s">token</span>': '<span class="s">tokens</span>', "} token</span>": "} tokens</span>",
    'lang="zh-CN"': 'lang="en"', "额度监控": "Quota monitor", "额度小窗": "Quota", "连接中…": "Connecting...", "连接中": "Connecting", "置顶小窗": "Keep on top", "收回小窗": "Bring back",
    "<h2>机器<span>今天</span></h2>": "<h2>Machines<span>today</span></h2>", "今天节省<span>估算": "Saved today<span>estimate",
    "每分钟处理的 token<span>最近 60 分钟，不含缓存读取": "Tokens per minute<span>last 60 min, without cache reads", "今天<span>金额按 API 标价折算，不是账单": "Today<span>at API list prices, not a bill",
    "今天按模型": "Today by model", "最近请求": "Recent requests",
    "网页版和桌面 App 里的普通聊天不在本机留 token 记录，只体现在上面的额度百分比里。": "Chats on the web or in the desktop apps leave no local token log. They only show up in the percentages above.",
    "条上的竖线是时间进度：填充超过竖线，说明用得比时间快。": "The tick on each bar is elapsed time. Fill past the tick means you are using quota faster than time passes.",
    "(d.getMonth()+1)+'月'+d.getDate()+'日 '+hm(t)": "'Jan Feb Mar Apr May Jun Jul Aug Sep Oct Nov Dec'.split(' ')[d.getMonth()]+' '+d.getDate()+' '+hm(t)",
    "d+'天'+h+'小时':h?h+'小时'+m+'分':m>=5?m+'分':m+'分'+p2(s%60)+'秒'": "d+'d '+h+'h':h?h+'h '+m+'m':m>=5?m+'m':m+'m '+p2(s%60)+'s'",
    "'刚刚'": "'just now'", "'秒前'": "'s ago'", "'分钟前'": "'m ago'", "'小时前'": "'h ago'", "'天前'": "'d ago'", '${NAME[src]} 已用"': '${NAME[src]} used"',
    "'本机没有找到 '+NAME[src]": "NAME[src]+' was not found on this machine'", "'在终端的 Claude Code 里发一条消息，或打开 Claude 桌面 App 后显示'": "'Send one message in Claude Code, or open the Claude desktop app'",
    "'在 Codex 里发一条消息就会显示'": "'Send one message in Codex'", "'本周剩余':'5小时剩余'": "'left this week':'left of 5 hours'", "'已重置，下次使用时重新计时'": "'Reset. The clock starts with your next message'",
    "(isWeek?dt(w.reset):left(w.reset-n)+'后')+'重置'+(isWeek?'':'（'+hm(w.reset)+'）')": "'Resets '+(isWeek?dt(w.reset):'in '+left(w.reset-n)+' ('+hm(w.reset)+')')",
    "'重置时间要在终端用一次后才有'": "'Reset time appears after one use in the terminal'", "'⚠ 已用完'": "'⚠ Used up'",
    "'⚠ 照这个速度 '+(isWeek?dt(w.eta):hm(w.eta))+' 用完'": "'⚠ At this pace it runs out at '+(isWeek?dt(w.eta):hm(w.eta))", "'✓ 照这个速度能撑到重置'": "'✓ Lasts until the reset at this pace'",
    "本周剩余 ${Math.round(100-(g?0:q.pct))}%": "${Math.round(100-(g?0:q.pct))}% left this week", "g?'已重置':q.reset?dt(q.reset)+' 重置':''": "g?'Reset':q.reset?'Resets '+dt(q.reset):''",
    "额度数据：": "Quota data: ", "今天还没有记录，用一下 Claude Code 或 Codex 就会出现。": "Nothing yet today. Use Claude Code or Codex and it shows up here.", "活跃会话": "Active sessions",
    "act+' 个，最近 30 分钟':'现在没有，下面是最近一个'": "act+' in the last 30 min':'none now, showing the latest'", "（无项目）": "(no project)",
    "'缓存 '+left(c)+'后过期':'⚠ 缓存已过期'": "'cache expires in '+left(c):'⚠ cache expired'",
    "<th>机器</th><th>请求</th><th>token</th><th>折合</th><th>自动省</th><th>最近活动</th>": "<th>Machine</th><th>Req.</th><th>Tokens</th><th>Value</th><th>Saved</th><th>Active</th>",
    "'离线 '": "'offline '", "最近60分钟每分钟token，峰值": "Tokens per minute, last 60 minutes, peak ", "峰值 ${k(mx===1?0:mx)}/分钟": "peak ${k(mx===1?0:mx)}/min", "<span>现在</span>": "<span>now</span>",
    "少处理 token": "Tokens avoided", "自动省下": "Saved automatically", "'模型比旗舰多花':'选模型省下'": "'Over flagship':'Saved by model choice'",
    "<th>提前压缩</th><th>省</th><th>精简输出</th><th>省</th><th>选模型省</th>": "<th>Compactions</th><th>saved</th><th>Trims</th><th>saved</th><th>Model</th>", " 次</td>": "x</td>",
    "`从 ${esc(T.since)} 起累计自动省 ${sg(T.usd)}。`": "`Saved ${sg(T.usd)} automatically since ${esc(T.since)}. `", "x?'今日额度约 '+x+'。':''": "x?'Quota today: '+x+'. ':''", "'少用 ':'多用 '": "'-':'+'",
    "提前压缩已扣掉压缩本身和之后重读文件的花费，刚压缩完可能是负数，继续用才回本。金额按 API 标价折算；额度百分比按第三方实测权重估算。": "Compaction savings already subtract the compaction itself and re-reading files, so they can start negative. USD at API list prices; quota percentages are estimates based on third-party measured weights.",
    "'金额来源：'": "'By source: '", "'折合金额'": "'Value'", "'新输入'": "'New input'", "'输出'": "'Output'", "'缓存读取'": "'Cache reads'", "'缓存命中'": "'Cache hits'", "'请求数'": "'Requests'", "暂无": "Nothing yet",
    "<th>模型</th><th>请求</th><th>token</th><th>折合</th>": "<th>Model</th><th>Requests</th><th>Tokens</th><th>Value</th>",
    "<th>模型</th><th>来源</th><th>时间</th><th>新输入</th><th>缓存</th><th>输出</th><th>折合</th>": "<th>Model</th><th>From</th><th>Time</th><th>New</th><th>Cached</th><th>Out</th><th>Value</th>",
    "'⚠ 连不上主机，只显示本机'": "'⚠ Hub unreachable, this machine only'", "'实时 · 最近活动 '": "'Live · last activity '", "'实时 · 等待活动'": "'Live · waiting'", "已断开，监控程序可能已关闭": "Disconnected, the monitor may be stopped",
    # 小窗
    "d+'天'+h+'时':h?h+'时'+m+'分':m+'分'": "d+'d '+h+'h':h?h+'h '+m+'m':m+'m'", "'⚠ 已用完，'+hm(w.reset)+' 恢复'": "'⚠ used up, back '+hm(w.reset)", "'⚠ '+hm(w.eta)+' 用完'": "'⚠ out at '+hm(w.eta)",
    "gone?'已重置'": "gone?'reset'", "left(w.reset-n)+'后重置'": "'resets in '+left(w.reset-n)", "'5时剩余':'本周剩余'": "'left / 5h':'left / week'", "' · 周 '": "' · wk '",
    "⚠ 额度是 ${left(n-w.ts)}前的数据": "⚠ quota data is ${left(n-w.ts)} old", "'⚠ 只有本机'": "'⚠ this machine only'", "' 台在线'": "' online'", "'已断开'": "'disconnected'",
    "今日用量": "Used today", "今日节省": "Saved today", "累计 ${usd(T.usd)}": "All time ${usd(T.usd)}", "今日额度约 ${sh}": "Quota today: ${sh}", "'无项目'": "'no project'", ">上下文 ": ">context ",
    "关闭小窗": "Close", "打开完整窗口": "Open full window",
}


def lang():
    """界面语言：环境变量 → 设置 → 系统语言；只有中文和英文。"""
    v = os.environ.get("QUOTA_SAVER_LANG") or load(CONFIG, {}).get("lang")
    if not v:
        v = os.environ.get("LC_ALL") or os.environ.get("LC_MESSAGES") or os.environ.get("LANG") or ""
        if sys.platform == "darwin":
            try:
                r = subprocess.run(["defaults", "read", "-g", "AppleLanguages"], capture_output=True, text=True, timeout=5)
                v = (re.findall(r"[A-Za-z]{2}[-\w]*", r.stdout) or [v])[0]
            except (OSError, subprocess.SubprocessError):
                pass
    return "zh" if str(v).lower().startswith("zh") else "en"


def swap(s, table):
    for k in sorted(table, key=len, reverse=True):
        s = s.replace(k, table[k])
    return s


def tr(s):
    return swap(s, EN) if isinstance(s, str) and not s.isascii() and lang() == "en" else s


def page(s, to):
    return swap(s, EN_PAGE) if to == "en" else s


def say(*a, **k):
    print(*(tr(x) for x in a), **k)


def die(msg):
    sys.exit(tr(msg))


class Parser(argparse.ArgumentParser):
    def format_help(self):
        return tr(super().format_help())


def load(path, default):
    try:
        with open(path, encoding="utf-8") as f:
            return json.load(f)
    except (OSError, ValueError):
        return default


def save(path, obj):
    """原子写入；若目标是软链接（如 dotfiles 仓库）则写到真实文件。"""
    path = os.path.realpath(path)
    os.makedirs(os.path.dirname(path), exist_ok=True)
    mode = os.stat(path).st_mode & 0o777 if os.path.exists(path) else 0o600
    fd, tmp = tempfile.mkstemp(dir=os.path.dirname(path))
    with os.fdopen(fd, "w", encoding="utf-8") as f:
        json.dump(obj, f, ensure_ascii=False, indent=2)
        f.write("\n")
    os.chmod(tmp, mode)
    os.replace(tmp, path)


def config():
    return {**DEFAULTS, **load(CONFIG, {})}


def log_event(e):
    e["ts"] = time.time()
    fd = os.open(EVENTS, os.O_APPEND | os.O_CREAT | os.O_WRONLY, 0o600)
    with os.fdopen(fd, "a", encoding="utf-8") as f:
        f.write(json.dumps(e, ensure_ascii=False) + "\n")


def events():
    out = []
    try:
        with open(EVENTS, encoding="utf-8") as f:
            for line in f:
                try:
                    out.append(json.loads(line))
                except ValueError:
                    pass
    except OSError:
        pass
    return out


def est_tokens(s):
    """粗估：英文约 4 字符 1 token，中文等约 1 字 1 token。"""
    wide = sum(1 for c in s if ord(c) > 0x2E7F)
    return int((len(s) - wide) / 4 + wide)


def parse_ts(s):
    try:
        return datetime.fromisoformat(s.replace("Z", "+00:00")).timestamp()
    except (ValueError, AttributeError, TypeError):
        return 0.0


def norm_model(m):
    return re.sub(r"(\[.*\]|-20\d{6})$", "", re.sub(r"\[.*\]$", "", m or ""))


def human(n):
    return f"{n/1e6:.2f}M" if n >= 1e6 else f"{n/1e3:.0f}k" if n >= 1e3 else str(int(n))


def cost_of(model, u, cfg):
    """一次请求按 API 标价折算的美元；没有价格的模型返回 None。"""
    p = cfg["prices"].get(model) or PRICES.get(model)
    if not p:
        return None
    ctx = u["in"] + u["w5"] + u["w1"] + u["cr"]
    ki = ko = 1.0
    if model == "claude-haiku-5-5" and ctx > 100000:
        ki = ko = 5.0
    elif model.startswith("gpt-6") and ctx > 272000:
        ki, ko = 2.0, 1.5
    return (ki * (u["in"] * p[0] + u["w5"] * p[1] + u["w1"] * p[2] + u["cr"] * p[3]) + ko * u["out"] * p[4]) / 1e6


# ---------- 读取日志 ----------
def log_files():
    """所有日志：(类型, 路径)。终端和桌面 App 的代码会话共用前两处；Cowork 任务另存一处，格式相同。"""
    out = [("claude", f) for f in glob.glob(os.path.join(CLAUDE, "projects", "**", "*.jsonl"), recursive=True)]
    out += [("codex", f) for f in glob.glob(os.path.join(CODEX, "sessions", "**", "*.jsonl"), recursive=True)]
    for d, _, names in os.walk(os.path.join(DESKTOP, "local-agent-mode-sessions")):
        if f"{os.sep}.claude{os.sep}projects{os.sep}" in d + os.sep:
            out += [("claude", os.path.join(d, n)) for n in names if n.endswith(".jsonl")]
    return out


def via(src, f, tag):
    """这次请求来自终端、桌面 App、编辑器还是 Cowork。"""
    t = str(tag or "").lower()
    if "local-agent-mode-sessions" in f:
        return "Cowork"
    if "desktop" in t or t in ("codex app", "codex_app"):
        return "App"
    return tr("编辑器" if "vscode" in t or "jetbrains" in t else "终端")


def desktop_quota():
    """Claude 桌面 App 自己记录的额度历史（只有百分比，没有重置时间）。"""
    d = load(os.path.join(DESKTOP, "plan-usage-history.json"), {})
    sm = [x for x in (d.get("samples") or []) if isinstance(x, dict) and isinstance(x.get("t"), (int, float))
          and isinstance(x.get("u"), dict)] if isinstance(d, dict) else []
    if not sm:
        return {}
    sm.sort(key=lambda x: x["t"])
    sm = [x for x in sm if x.get("org") == sm[-1].get("org")]
    out = {}
    for k, key in (("five", "fh"), ("week", "sd")):
        v = [[x["t"] / 1000, x["u"][key]] for x in sm if isinstance(x["u"].get(key), (int, float))]
        if v:
            out[k] = {"pct": v[-1][1], "ts": v[-1][0], "reset": None, "smp": v[-200:]}
    return out


def merge_quota(a, b, length):
    """a 来自终端状态栏（含重置时间），b 来自桌面 App；取较新的，能沿用重置时间就沿用。"""
    now = time.time()
    if b and now - b["ts"] > length:
        b = None
    if not b or (a and a["ts"] >= b["ts"]):
        return a
    if a and (a.get("reset") or 0) > b["ts"] and b["pct"] >= a["pct"] - 1:
        return {**b, "reset": a["reset"]}
    return b


TRUNC = re.compile(r"original token count: (\d+)")


def codex_cut(d, limit):
    """Codex 输出被我们设的上限截短时，算出比默认上限（约 1 万 token）少送了多少。"""
    if not limit or limit >= 10000:
        return 0
    o = (d.get("payload") or {}).get("output")
    text = o if isinstance(o, str) else "".join(x.get("text", "") for x in o if isinstance(x, dict)) if isinstance(o, list) else ""
    m, shown = TRUNC.search(text), est_tokens(text)
    if not m or not limit * .8 <= shown <= limit * 1.5:        # 不是被我们的上限截的（如模型自己限长），不算
        return 0
    return max(0, min(int(m.group(1)), 10000) - shown)


def codex_limit_value():
    try:
        with open(os.path.join(CODEX, "config.toml"), encoding="utf-8") as f:
            m = re.search(r"^tool_output_token_limit\s*=\s*(\d+).*" + re.escape(TAG), f.read(), re.M)
            return int(m.group(1)) if m else 0
    except OSError:
        return 0


def claude_usage(us):
    w = us.get("cache_creation_input_tokens") or 0
    w1 = min(w, (us.get("cache_creation") or {}).get("ephemeral_1h_input_tokens") or 0)
    return {"in": us.get("input_tokens") or 0, "w5": w - w1, "w1": w1,
            "cr": us.get("cache_read_input_tokens") or 0, "out": us.get("output_tokens") or 0}


def codex_usage(u):
    """Codex 的 input_tokens 已包含缓存部分，这里拆开。"""
    cr, cw = u.get("cached_input_tokens") or 0, u.get("cache_write_input_tokens") or 0
    return {"in": max(0, (u.get("input_tokens") or 0) - cr - cw), "w5": cw, "w1": 0, "cr": cr, "out": u.get("output_tokens") or 0}


def codex_windows(rl, ts):
    """按窗口长度识别 5 小时 / 每周额度（Pro 可能没有 5 小时窗口）。"""
    out = {}
    for k in ("primary", "secondary"):
        w = rl.get(k)
        if w and w.get("used_percent") is not None:
            reset = w.get("resets_at") or (ts + w["resets_in_seconds"] if w.get("resets_in_seconds") else None)
            out["five" if (w.get("window_minutes") or 0) <= 360 else "week"] = {"pct": w["used_percent"], "reset": reset, "ts": ts}
    return out


def read_claude(path, seen):
    """返回 (请求列表, 压缩时间点, 用户消息数)。同一条消息会分多行记录，按 id 去重取最后一次。"""
    reqs, compacts, prompts = {}, [], 0
    try:
        f = open(path, encoding="utf-8", errors="replace")
    except OSError:
        return [], [], 0
    with f:
        for line in f:
            a = '"type":"assistant"' in line
            if not a and "compact_boundary" not in line and '"type":"user"' not in line:
                continue
            try:
                d = json.loads(line)
            except ValueError:
                continue
            t = d.get("type")
            if t == "system" and d.get("subtype") == "compact_boundary":
                compacts.append(parse_ts(d.get("timestamp")))
            elif t == "user" and not d.get("isMeta") and not d.get("isSidechain"):
                c = (d.get("message") or {}).get("content")
                if isinstance(c, str) or (isinstance(c, list) and not any(
                        isinstance(x, dict) and x.get("type") == "tool_result" for x in c)):
                    prompts += 1
            elif t == "assistant":
                m = d.get("message") or {}
                us, mid = m.get("usage"), m.get("id")
                if not us or not mid or m.get("model") == "<synthetic>" or mid in seen:
                    continue
                first = reqs[mid]["ts"] if mid in reqs else parse_ts(d.get("timestamp"))
                reqs[mid] = {"ts": first, "model": norm_model(m.get("model")), **claude_usage(us)}
    seen.update(reqs)
    return sorted(reqs.values(), key=lambda r: r["ts"]), compacts, prompts


def read_codex(path, seen, limit=0):
    reqs, model, last, limits, cuts = [], "", None, None, []
    try:
        f = open(path, encoding="utf-8", errors="replace")
    except OSError:
        return [], None, []
    with f:
        for line in f:
            cut = limit and "original token count" in line
            if not cut and '"turn_context"' not in line and '"token_count"' not in line:
                continue
            try:
                d = json.loads(line)
            except ValueError:
                continue
            p = d.get("payload") or {}
            n = codex_cut(d, limit) if cut and str(p.get("type")).endswith("_output") else 0
            if n:
                cuts.append({"ts": parse_ts(d.get("timestamp")), "model": model, "before": n, "after": 0})
            if d.get("type") == "turn_context":
                model = norm_model(p.get("model")) or model
            elif p.get("type") == "token_count":
                ts = parse_ts(d.get("timestamp"))
                if (p.get("rate_limits") or {}).get("primary"):
                    limits = (ts, p["rate_limits"])
                info = p.get("info") or {}
                u, total = info.get("last_token_usage"), (info.get("total_token_usage") or {}).get("total_tokens")
                if not u or total == last or (d.get("timestamp"), total) in seen:
                    continue
                last = total
                seen.add((d.get("timestamp"), total))
                reqs.append({"ts": ts, "model": model, **codex_usage(u)})
    return reqs, limits, cuts


def claude_files(transcript):
    """主会话文件 + 该会话的子代理文件。"""
    return [transcript] + glob.glob(os.path.join(glob.escape(os.path.splitext(transcript)[0]), "**", "*.jsonl"), recursive=True)


# ---------- 预处理 ----------
ANSI = re.compile(r"\x1b\[[0-?]*[ -/]*[@-~]|\x1b\][^\x07\x1b]*(?:\x07|\x1b\\)|\x1b[@-_]")
IMPORTANT = re.compile(r"error|fail|warn|exception|traceback|assert|panic|fatal|denied|not found|cannot|undefined|"
                       r"unresolved|expected|错误|失败|警告|✗|✘|✖|^E\s|^\s*-->|exit code|vulnerab", re.I)
# 只处理"过程噪音型"命令；读文件、搜索、diff 一律原样放行，因为那些内容本身就是数据
NOISY = re.compile(r"(?:^|[;&|(]\s*|\b(?:sudo|time|npx|bunx|uv run|poetry run|python3? -m)\s+)(?:\w+=\S+\s+)*(?:"
                   r"(?:npm|pnpm|yarn|bun)\s+(?:test|t|run|install|i|ci|add|build)\b|pytest|unittest|tox|jest|vitest|"
                   r"mocha|playwright|cypress|tsc|eslint|ruff|mypy|webpack|vite\s+build|next\s+build|"
                   r"go\s+(?:test|build|vet|mod)|cargo\s+(?:test|build|check|clippy|install|run)|make|cmake|ninja|"
                   r"mvn|gradle|\./gradlew|xcodebuild|swift\s+(?:build|test)|docker\s+(?:build|pull|compose)|"
                   r"pip3?\s+install|uv\s+(?:sync|pip)|poetry\s+install|brew\s+(?:install|upgrade)|bundle\s+install|"
                   r"rspec|phpunit|composer\s+install|terraform\s+(?:plan|apply|init))")
DATA = re.compile(r"(?:^|[;&|(]\s*)(?:cat|head|tail|sed|awk|grep|rg|jq|diff|git\s+(?:diff|show|log)|less|bat|find|ls|curl)\b")


def is_noisy(cmd):
    return bool(NOISY.search(cmd or "")) and not DATA.search(cmd or "")


def compress(text, limit):
    lines = []
    for ln in ANSI.sub("", text).split("\n"):
        ln = ln.rstrip("\r").rsplit("\r", 1)[-1].rstrip()     # 进度条只留最后一帧
        if ln or (lines and lines[-1]):
            lines.append(ln)
    # 连续、仅数字或路径尾部不同的行合并；含错误关键词的行永不合并
    out, i = [], 0
    shape = lambda s: re.sub(r"[0-9a-f]{7,}|\d+(?:\.\d+)?", "#", s)[:60]
    while i < len(lines):
        j = i
        if lines[i] and not IMPORTANT.search(lines[i]):
            k = shape(lines[i])
            while j + 1 < len(lines) and shape(lines[j + 1]) == k and not IMPORTANT.search(lines[j + 1]):
                j += 1
        if j - i >= 4:
            out += [lines[i], f"  … {j - i - 1} similar lines omitted …", lines[j]]
        else:
            out += lines[i:j + 1]
        i = j + 1
    if len("\n".join(out)) <= limit:
        return "\n".join(out)
    # 仍太长：头 15 行 + 尾 40 行 + 错误行及上下文，按重要程度填满预算
    n, keep, size = len(out), set(), 0
    hits = [x for x, l in enumerate(out) if IMPORTANT.search(l)]
    order = list(range(max(0, n - 40), n))[::-1] + list(range(min(15, n)))
    order += [y for x in hits for y in (x, x + 1, x + 2, x - 1)]
    for x in order:
        if 0 <= x < n and x not in keep:
            add = min(len(out[x]), 400) + 1
            if size + add <= limit:
                keep.add(x)
                size += add
    res, prev = [], -1
    for x in sorted(keep):
        if x - prev > 1:
            res.append(f"  … {x - prev - 1} lines omitted …")
        res.append(out[x] if len(out[x]) <= 400 else out[x][:400] + "…")
        prev = x
    if prev < n - 1:
        res.append(f"  … {n - 1 - prev} lines omitted …")
    return "\n".join(res)


def in_holdout(session, cfg):
    return int(hashlib.sha256(session.encode()).hexdigest()[:8], 16) % 1000 < cfg["holdout"] * 1000


def hook_post_tool(d, cfg):
    r = d.get("tool_response")
    if d.get("tool_name") != "Bash" or not isinstance(r, dict) or not isinstance(r.get("stdout"), str):
        return None                                            # Codex 的结果是字符串，这里自然跳过
    text = r["stdout"]
    if r.get("isImage") or r.get("persistedOutputPath") or not cfg["min_chars"] <= len(text) < cfg["native_cap"]:
        return None
    if not is_noisy((d.get("tool_input") or {}).get("command", "")):
        return None
    small = compress(text, cfg["max_chars"])
    sid = d.get("session_id", "")
    path = os.path.join(RAW, f"{int(time.time())}-{hashlib.sha256((sid + text).encode()).hexdigest()[:8]}.txt")
    note = f"\n[Output condensed: {len(text)} -> {len(small)} chars. Full output, if needed: {path}]"
    if len(text) - len(small) - len(note) < 1000:
        return None
    e = {"kind": "compress", "session": sid, "transcript": d.get("transcript_path"), "model": norm_model(d.get("model")),
         "sub": bool(d.get("agent_id")), "before": est_tokens(text), "after": est_tokens(small + note)}
    if in_holdout(sid, cfg):
        log_event({**e, "kind": "holdout"})
        return None
    os.makedirs(RAW, mode=0o700, exist_ok=True)
    with os.fdopen(os.open(path, os.O_CREAT | os.O_WRONLY | os.O_TRUNC, 0o600), "w", encoding="utf-8") as f:
        f.write(text)
    log_event(e)
    return {"hookSpecificOutput": {"hookEventName": "PostToolUse", "updatedToolOutput": {**r, "stdout": small + note}}}


def tail_usage(path):
    """只读文件末尾，拿最近一次请求的上下文大小。"""
    try:
        with open(path, "rb") as f:
            f.seek(0, 2)
            f.seek(max(0, f.tell() - 1_500_000))
            lines = f.read().decode("utf-8", "replace").split("\n")
    except (OSError, TypeError):
        return None
    for line in reversed(lines):
        try:
            if '"type":"assistant"' in line:
                d = json.loads(line)
                u = d["message"]["usage"]
                ctx = sum(u.get(k) or 0 for k in ("input_tokens", "cache_read_input_tokens", "cache_creation_input_tokens"))
                if ctx:
                    return {"ts": parse_ts(d["timestamp"]), "ctx": ctx}
            elif '"token_count"' in line:
                d = json.loads(line)
                p = d["payload"]
                if p.get("info"):
                    rl = (p.get("rate_limits") or {}).get("primary") or {}
                    return {"ts": parse_ts(d["timestamp"]), "ctx": p["info"]["last_token_usage"]["input_tokens"],
                            "five": rl.get("used_percent") if rl.get("window_minutes") == 300 else None}
            elif "compact_boundary" in line:
                return None
        except (ValueError, KeyError, TypeError):
            continue
    return None


def hook_prompt(d, cfg):
    """只提醒你本人（systemMessage 不进入模型上下文），不改写、不拦截你的输入。"""
    st, now, sid = load(STATE, {}), time.time(), d.get("session_id", "")
    codex = "/rollout-" in (d.get("transcript_path") or "")
    u, tips = tail_usage(d.get("transcript_path")) or {}, []
    ctx, idle = u.get("ctx", 0), now - u.get("ts", now)
    q = load(QUOTA, {}).get("five") or {}
    five = u.get("five") if codex else (q.get("pct") if (q.get("reset") or 0) > now else None)
    if ctx > 60000 and idle > 3600:
        tips.append(("cold", f"已闲置 {idle/3600:.1f} 小时，缓存多半过期，会重新处理约 {human(ctx)} token。如果是新任务，用 {'/new' if codex else '/clear'} 更省"))
    elif ctx > cfg["context_warn"]:
        tips.append(("ctx", f"上下文已有 {human(ctx)} token，每次请求都会带上。任务告一段落时可用 {'/new 或 /compact' if codex else '/clear 或 /compact'}"))
    if five is not None and five >= cfg["quota_warn"]:
        tips.append(("five", f"5 小时额度已用 {five:.0f}%，简单任务可以降推理档位或换便宜模型"))
    shown = {k: v for k, v in st.get("shown", {}).items() if now - v < 86400}
    msg = [t for k, t in tips if now - shown.get(sid + k, 0) > 1800]
    if not msg:
        return None
    for k, _ in tips:
        shown[sid + k] = now
    st["shown"] = shown
    save(STATE, st)
    return {"systemMessage": tr("[quota-saver] " + "；".join(msg))}


COMPACT_NOTE = """Keep the summary compact but complete enough to continue without re-reading files:
- the user's goal, explicit instructions, preferences and approvals (quote exact wording where it constrains the work)
- decisions made and why; approaches that failed and must not be retried
- files changed or being worked on, with exact paths and key function names or line ranges
- exact commands, ids, URLs and error messages still needed
- what is finished and verified, what is not, and the next step
Leave out raw command output, file contents and screenshots that are no longer needed."""
START_NOTE = """Token-saving habits for this session: issue independent tool calls together in one message; search first, then read only the needed line ranges; limit long command output at the source; do not re-read files that have not changed."""


def hook_compact(d, cfg):
    return COMPACT_NOTE if d.get("trigger") == "auto" else None


def hook_start(d, cfg):
    return START_NOTE if d.get("source") in ("startup", "clear", "compact") else None


def cmd_hook():
    """任何异常都静默放行，绝不影响正常使用。"""
    try:
        d = json.load(sys.stdin)
        fn = {"PostToolUse": hook_post_tool, "UserPromptSubmit": hook_prompt, "PreCompact": hook_compact,
              "SessionStart": hook_start}.get(d.get("hook_event_name"))
        out = fn(d, config()) if fn else None
        if out:
            print(out if isinstance(out, str) else json.dumps(out, ensure_ascii=False))
        if d.get("hook_event_name") == "UserPromptSubmit" and os.path.isdir(RAW):
            old = time.time() - config()["raw_keep_days"] * 86400
            for f in os.scandir(RAW):
                if f.stat().st_mtime < old:
                    os.unlink(f.path)
    except Exception as e:                                     # noqa: BLE001
        try:
            log_event({"kind": "error", "msg": f"{type(e).__name__}: {e}"[:200]})
        except Exception:                                      # noqa: BLE001
            pass


# ---------- 节省计算 ----------
def saved_tokens(e, reqs, compacts):
    """(少送入, 避免重复读取) 的 token 数。"""
    end = min([c for c in compacts if c > e["ts"]], default=float("inf"))
    later = 1 if e.get("sub") else sum(1 for r in reqs if e["ts"] < r["ts"] < end)
    n = e["before"] - e["after"]
    return n, n * max(0, later - 1)


def weights(model, cfg, quota=False):
    """[输入, 5m 写, 1h 写, 缓存读, 输出]：quota=True 时给出按订阅额度计的相对权重。"""
    k = next((v for n, v in QUOTA_M.items() if n in (model or "")), None) if quota else None
    return [k * x for x in QUOTA_W] if k else cfg["prices"].get(model) or PRICES.get(model)


def used(r, p):
    return (r["in"] * p[0] + r["w5"] * p[1] + r["w1"] * p[2] + r["cr"] * p[3] + r["out"] * p[4]) / 1e6 if p else 0.0


def compress_saving(e, reqs, compacts, cfg, quota=False):
    """少写入一次缓存 + 之后每次请求少读一遍，直到上下文被压缩为止。子代理只算写入，偏保守。"""
    p = weights(e["model"], cfg, quota)
    if not p:
        return 0.0
    end = min([c for c in compacts if c > e["ts"]], default=float("inf"))
    later = 1 if e.get("sub") else sum(1 for r in reqs if e["ts"] < r["ts"] < end)
    return (e["before"] - e["after"]) * (p[1] + max(0, later - 1) * p[3]) / 1e6 if later else 0.0


def early_compact_saving(evs, reqs, cfg, since=0):
    """提前压缩的净节省，返回 [次数, token, 美元, 额度权重]。evs 是同一个会话的压缩记录，按时间排序。
    做法：从第一次提前压缩起逐个请求对照"没有提前压缩"的情形——那边上下文一直涨，到默认线才压缩，也要付压缩费。
    实际这边的压缩费（读一遍、写摘要、重建缓存）和压缩后重读文件都算成本，所以刚压缩完通常是负数。"""
    ctx = lambda r: r["in"] + r["w5"] + r["w1"] + r["cr"]
    out = [0, 0, 0.0, 0.0]
    if not evs:
        return out
    src, reqs = evs[0]["src"], sorted(reqs, key=lambda r: r["ts"])
    base, extra, summ = cfg["compact_base"][src], REREAD[src], SUMMARY[src]
    trig = base - 33000 if src == "claude" else base           # Claude Code 在窗口剩约 33k 时压缩；Codex 的默认值本身就是压缩点

    def early(e):
        last = max((r["ts"] for r in reqs if r["ts"] <= e["ts"]), default=e["ts"])
        return e["pre"] < trig * .95 and not (src == "claude" and e["pre"] >= 200000 and e["ts"] - last > 3000)   # 后者是自带的空闲压缩
    first = next((e for e in evs if early(e)), None)
    if not first:
        return out
    evs = [e for e in evs if e["ts"] >= first["ts"]]
    out[0] = sum(1 for e in evs if e["ts"] >= since and early(e))
    old = [r for r in reqs if r["ts"] <= first["ts"]]
    prev, act, sim, left, floor = old[-1]["ts"] if old else first["ts"], 0, first["pre"], 0, 0
    for r in (r for r in reqs if r["ts"] > first["ts"]):
        now, hit = ctx(r), [e for e in evs if prev < e["ts"] <= r["ts"]] or ([first] if not floor else [])
        if not now:
            continue
        cold, grow, pay, tok = r["ts"] - prev > 3600, 0, [], ctx(r)     # pay：实际这边日志里没有的压缩请求 [读入, 输出]
        if hit:
            pay, left = [(e["pre"], summ) for e in hit], 15
            floor, tok = floor or now, tok + sum(e["pre"] + summ for e in hit)
        else:
            grow = max(0, now - act)
            if left:                                           # 重读的部分在另一边不会发生
                grow, left = max(0, grow - extra // 15), left - 1
        redo, stok = 0, 0
        if sim + grow > trig:                                  # 另一边到了默认线，也压缩一次
            redo, stok, sim = sim, sim + summ, floor + extra
        stok += sim + grow
        if r["ts"] >= since:
            out[1] += stok - tok
            for i, q in ((2, False), (3, True)):
                p = weights(r["model"], cfg, q)
                if p:
                    wr = p[2] if src == "claude" else p[0]
                    rd = wr if cold else p[3]
                    a = used({**r, "out": 0}, p) * 1e6 + sum(x * rd + y * p[4] for x, y in pay)
                    b = redo * rd + summ * p[4] + (floor * .55 + extra) * wr + (sim - floor * .55 - extra) * p[3] if redo else sim * rd
                    out[i] += (b + grow * wr - a) / 1e6
        sim, act, prev = sim + grow, now, r["ts"]
    return out


def model_saving(reqs, base, cfg):
    """与"同样的 token 全用基准模型"相比的差额；用了更贵的模型会算成负数。"""
    s = 0.0
    for r in reqs:
        a, b = cost_of(r["model"], r, cfg), cost_of(base, r, cfg)
        if a is not None and b is not None:
            s += b - a
    return s


def record_quota(d):
    """记下官方给出的额度百分比，供监控窗口使用。闲置会话可能带来旧数据，不能覆盖新的。"""
    now, sid, tp = time.time(), d.get("session_id", ""), d.get("transcript_path") or ""
    try:
        fresh = now - os.path.getmtime(tp) < 15
    except OSError:
        fresh = False
    q = load(QUOTA, {})
    for k, src in (("five", "five_hour"), ("week", "seven_day")):
        w, old = (d.get("rate_limits") or {}).get(src) or {}, q.get(k) or {}
        pct, reset = w.get("used_percentage"), w.get("resets_at") or 0
        if pct is None:
            continue
        o = old.get("reset") or 0
        if fresh or reset > o + 60 or (abs(reset - o) <= 60 and pct > old.get("pct", -1)):
            smp = [x for x in old.get("smp", []) if abs(reset - o) <= 60 and now - x[0] < 7200]
            if not smp or smp[-1][1] != pct:
                smp.append([now, pct])
            q[k] = {"pct": pct, "reset": reset, "ts": now, "smp": smp[-200:]}
    cw, pc = d.get("context_window") or {}, d.get("prompt_cache") or {}
    ss = {k: v for k, v in (q.get("sess") or {}).items() if now - v.get("ts", 0) < 86400}
    ss[sid] = {"ts": now, "size": cw.get("context_window_size"), "effort": (d.get("effort") or {}).get("level"),
               "cache": pc.get("expires_at"), "hit": pc.get("hit_ratio")}
    q["sess"] = ss
    save(QUOTA, q)


def cmd_statusline():
    raw = sys.stdin.read()
    try:
        d, cfg = json.loads(raw), config()
        record_quota(d)
        if cfg.get("wrapped"):                                 # 保留你原来的状态栏，只在背后记录额度
            r = subprocess.run(cfg["wrapped"]["command"], shell=True, input=raw, text=True, capture_output=True, timeout=8)
            print(r.stdout, end="")
            return
        rl = d.get("rate_limits") or {}
        five, week = rl.get("five_hour") or {}, rl.get("seven_day") or {}
        st, now, sid = load(STATE, {}), time.time(), d.get("session_id", "")
        c = st.get("save_cache", {})
        if c.get("sid") != sid or now - c.get("ts", 0) > 20:   # 长会话日志很大，20 秒才重算一次
            seen, allr, cps, main = set(), [], [], []
            tp = d.get("transcript_path") or ""
            for i, f in enumerate(claude_files(tp) if tp else []):
                r, k, _ = read_claude(f, seen)
                allr += r
                if i == 0:
                    main, cps = r, k
            c = {"sid": sid, "ts": now, "model": model_saving(allr, cfg["baseline"]["claude"], cfg),
                 "comp": sum(compress_saving(e, main, cps, cfg) for e in events()
                             if e.get("kind") == "compress" and e.get("session") == sid)}
            st["save_cache"] = c
            save(STATE, st)
        parts = [(d.get("model") or {}).get("display_name", "?") + "/" + (d.get("effort") or {}).get("level", "-")]
        if five.get("used_percentage") is not None:
            t = f"5h {five['used_percentage']:.0f}%"
            if five.get("resets_at"):
                t += f"(→{datetime.fromtimestamp(five['resets_at']):%H:%M})"
            if week.get("used_percentage") is not None:
                t += f" 周 {week['used_percentage']:.0f}%"
            parts.append(t)
        cw, pc = d.get("context_window") or {}, d.get("prompt_cache") or {}
        t = "上下文 " + human(cw.get("total_input_tokens") or 0)
        if pc:
            cold = not pc.get("warm") or (pc.get("expires_at") or now + 1) < now
            t += " 缓存已冷" if cold else f" 命中{(pc.get('hit_ratio') or 0)*100:.0f}%"
        parts.append(t)
        parts.append(f"折合 ${(d.get('cost') or {}).get('total_cost_usd') or 0:.2f}")
        if abs(c["model"]) >= .005:
            parts.append(f"{'选模型省' if c['model'] > 0 else '比基准多花'} ~${abs(c['model']):.2f}")
        if c["comp"] >= .005:
            parts.append(f"压缩省 ~${c['comp']:.2f}")
        say(" | ".join(parts))
    except Exception as e:                                     # noqa: BLE001
        say(f"quota-saver: {type(e).__name__}")


# ---------- 报告 ----------
def cmd_report(days):
    cfg, since = config(), time.time() - days * 86400
    files = [(src, f) for src, f in log_files() if os.path.exists(f) and os.path.getmtime(f) >= since]
    rows, sess, limits, seen, cuts, lim = [], {}, None, set(), [], codex_limit_value()
    # 主会话文件先读，子代理后读
    for src, f in sorted(files, key=lambda p: (p[0], p[1].count(os.sep))):
        if src == "claude":
            r, k, n = read_claude(f, seen)
            parts = f.rsplit(os.sep + "projects" + os.sep, 1)[1].split(os.sep)
            sid = os.path.splitext(parts[1])[0] if len(parts) > 1 else parts[0]
            s = sess.setdefault(sid, {"reqs": [], "main": [], "cps": [], "prompts": 0})
            s["reqs"] += r
            if len(parts) == 2:
                s.update(main=r, cps=k, prompts=n)
        else:
            r, l, c = read_codex(f, seen, lim)
            cuts += [(x, r) for x in c if x["ts"] >= since]
            if l and (not limits or l[0] > limits[0]):
                limits = l
        rows += [(src, x) for x in r if x["ts"] >= since]
    say(f"\n== 最近 {days} 天用量（美元为按 API 标价折算，不是账单）==")
    if not rows:
        say("没有找到日志。Claude Code 看 ~/.claude/projects，Codex 看 ~/.codex/sessions。")
        return
    agg, unpriced = defaultdict(lambda: defaultdict(float)), set()
    for src, r in rows:
        a = agg[(src, r["model"] or "?")]
        a["n"] += 1
        a["fresh"] += r["in"] + r["w5"] + r["w1"]
        a["cr"] += r["cr"]
        a["out"] += r["out"]
        c = cost_of(r["model"], r, cfg)
        if c is None:
            unpriced.add(r["model"] or "?")
        a["usd"] += c or 0
    say(f"{'model':<30}{'requests':>9}{'new input':>11}{'cached':>10}{'output':>9}{'USD':>10}")
    for (src, m), a in sorted(agg.items(), key=lambda x: -x[1]["usd"]):
        say(f"{src + ':' + m:<30}{int(a['n']):>9}{human(a['fresh']):>11}{human(a['cr']):>10}{human(a['out']):>9}"
              f"{'n/a' if m in unpriced else format(a['usd'], '.2f'):>10}")
    say(f"{'total':<69}{sum(a['usd'] for a in agg.values()):>10.2f}")
    if unpriced:
        say("没有价格、未计入金额的模型：" + ", ".join(sorted(unpriced)) + f"（可在 {CONFIG} 的 prices 里补）")

    say("\n== 省下多少（估算）==")
    for src in ("claude", "codex"):
        rs = [r for s, r in rows if s == src]
        if rs:
            v = model_saving(rs, cfg["baseline"][src], cfg)
            say(f"{src}：与全用 {cfg['baseline'][src]} 相比，{'省' if v >= 0 else '多花'} ~${abs(v):.2f}（假设 token 数相同）")
    ev = [e for e in events() if e.get("ts", 0) >= since]
    comp = [e for e in ev if e["kind"] == "compress"]
    usd = sum(compress_saving(e, *(lambda s: (s["main"], s["cps"]))(sess.get(e["session"], {"main": [], "cps": []})), cfg) for e in comp)
    say(f"输出压缩：{len(comp)} 次，少送入 ~{human(sum(e['before'] - e['after'] for e in comp))} token，~${usd:.2f}")

    if cuts:
        say(f"Codex 输出上限：{len(cuts)} 次，少送入 ~{human(sum(x['before'] for x, _ in cuts))} token，"
              f"~${sum(compress_saving(x, r, [], cfg) for x, r in cuts):.2f}")

    say("\n== 可以改进的地方 ==")
    miss, mtok, musd = 0, 0, 0.0
    for s in sess.values():
        for a, b in zip(s["main"], s["main"][1:]):
            old = a["in"] + a["w5"] + a["w1"] + a["cr"]
            lost = min(old, b["in"] + b["w5"] + b["w1"] + b["cr"]) - b["cr"]
            p = cfg["prices"].get(b["model"]) or PRICES.get(b["model"])
            if b["ts"] >= since and old > 20000 and lost > old * .5 and p and not any(a["ts"] <= c <= b["ts"] for c in s["cps"]):
                miss, mtok = miss + 1, mtok + lost
                musd += lost * ((p[2] if b["w1"] else p[1]) - p[3]) / 1e6
    say(f"Claude 缓存失效：{miss} 次，重新处理 ~{human(mtok)} token，多花 ~${musd:.2f}（常见原因：闲置太久、中途换模型）")
    big = [(s, r) for s, r in rows if r["in"] + r["w5"] + r["w1"] + r["cr"] > cfg["context_warn"]]
    say(f"上下文超过 {human(cfg['context_warn'])} 的请求：{len(big)} / {len(rows)}，占费用 "
          f"{100 * sum(cost_of(r['model'], r, cfg) or 0 for _, r in big) / max(1e-9, sum(a['usd'] for a in agg.values())):.0f}%")
    if limits:
        for k, w in codex_windows(limits[1], limits[0]).items():
            say(f"Codex {'5 小时' if k == 'five' else '每周'}额度：已用 {w['pct']:.0f}%（{datetime.fromtimestamp(limits[0]):%m-%d %H:%M} 的记录）")

    say("\n== 压缩到底有没有用：真实对照 ==")
    arm = {}
    for e in ev:
        if e["kind"] in ("compress", "holdout"):
            arm[e["session"]] = e["kind"]
    val = defaultdict(list)
    for sid, k in arm.items():
        s = sess.get(sid)
        if s and s["prompts"]:
            val[k].append(sum(cost_of(r["model"], r, cfg) or 0 for r in s["reqs"]) / s["prompts"])
    a, b = val["compress"], val["holdout"]
    say(f"压缩组 {len(a)} 个会话，对照组 {len(b)} 个会话")
    if len(a) >= 10 and len(b) >= 10:
        x, y = statistics.median(a), statistics.median(b)
        say(f"每条提问花费中位数：压缩 ${x:.3f}，对照 ${y:.3f}（{(x / y - 1) * 100:+.0f}%）" if y else "对照组花费为 0")
        say("任务难度不同会带来波动，每组 30 个以上才比较可信。")
    else:
        say("每组至少要 10 个会话才显示对比，继续正常使用即可。")
    err = [e for e in ev if e["kind"] == "error"]
    if err:
        say(f"\nhook 出错 {len(err)} 次（已自动放行），最近一次：{err[-1]['msg']}")


# ---------- 实时监控 ----------
LAN_PORT = 8766


def machine_name():
    n = load(CONFIG, {}).get("machine")
    if n:
        return n
    if sys.platform == "darwin":
        for key in ("ComputerName", "LocalHostName"):
            try:
                n = subprocess.run(["scutil", "--get", key], capture_output=True, text=True, timeout=5).stdout.strip()
            except (OSError, subprocess.SubprocessError):
                n = ""
            if n:
                return n
    return socket.gethostname().split(".")[0]


def fid(path):
    return hashlib.sha256((path or "").encode()).hexdigest()[:12]


def sign(key, path, ts, body):
    return hmac.new(key.encode(), f"{path}\n{ts}\n".encode() + body, hashlib.sha256).hexdigest()


MONTHS = "Jan Feb Mar Apr May Jun Jul Aug Sep Oct Nov Dec".split()


def parse_usage(text, now):
    """解析 /usage 的文字：Current session: 38% used · … · resets Dec 25 at 9:20pm (America/Vancouver)"""
    out = {}
    if "last-known" in text.lower():                           # 官方接口暂时查不到、拿旧数据顶上时不采用
        return out
    for k, name in (("five", r"Current session"), ("week", r"Current week \(all models\)")):
        m = re.search(name + r":\s*(\d+(?:\.\d+)?)% used([^\n]*)", text)
        if not m:
            continue
        reset = None
        t = re.search(r"resets (?:([A-Z][a-z]{2}) (\d{1,2})(?: at|,) )?(\d{1,2})(?::(\d\d))?\s*([ap]m)(?: \(([\w/+-]+)\))?", m.group(2))
        if t:
            try:
                tz = zoneinfo.ZoneInfo(t.group(6)) if t.group(6) else None
                n = datetime.fromtimestamp(now, tz)
                d = n.replace(hour=int(t.group(3)) % 12 + (12 if t.group(5) == "pm" else 0), minute=int(t.group(4) or 0), second=0, microsecond=0)
                if t.group(1):
                    d = d.replace(month=MONTHS.index(t.group(1)) + 1, day=int(t.group(2)))
                    if d.timestamp() < now - 86400 * 30:       # 跨年
                        d = d.replace(year=d.year + 1)
                elif d.timestamp() <= now:
                    d = datetime.fromtimestamp(d.timestamp() + 86400, tz)
                reset = d.timestamp()
            except (ValueError, KeyError, zoneinfo.ZoneInfoNotFoundError):
                pass
        out[k] = {"pct": float(m.group(1)), "reset": reset, "ts": now}
    return out


class Engine:
    """增量读取本机日志；作为主机时合并其他机器送来的数字，作为成员时把数字送给主机。"""

    def __init__(self):
        c = load(CONFIG, {})
        self.name, self.key, self.hub, self.is_hub = machine_name(), c.get("key"), c.get("hub"), bool(c.get("is_hub"))
        self.mid = c.get("id") or self.name
        self.pos, self.meta, self.reqs, self.cps = {}, {}, {}, defaultdict(list)
        self.codex, self.codex_smp, self.cuts, self.limit = {}, [], [], 0
        self.last_scan, self.stamp, self.lock = 0, None, threading.RLock()
        self.cond, self.snap, self.ver = threading.Condition(), "{}", 0
        self.epoch, self.remote, self.dirty = os.urandom(6).hex(), {}, False
        self.outbox, self.hub_ok, self.claude_q = {}, None, {}
        self.comps, self.opt_since, self.hist, self.hist_ts = [], c.get("opt_since") or float("inf"), load(HISTORY, {}), 0

    # --- 本机日志 ---
    def scan(self):
        now = time.time()
        if now - self.last_scan > 2:                           # 每 2 秒找一次新会话文件
            self.last_scan, floor = now, self.floor()
            self.limit = codex_limit_value()
            for src, f in log_files():
                try:
                    if f not in self.pos and os.path.getmtime(f) >= floor:
                        self.pos[f] = 0
                        self.meta[f] = {"src": src, "model": "", "cwd": "", "total": None, "tag": ""}
                except OSError:
                    pass
            for k in [k for k, r in self.reqs.items() if r["ts"] < floor - 7200]:
                del self.reqs[k]
            self.cuts = [x for x in self.cuts if x["ts"] >= floor]
            self.comps = [x for x in self.comps if x["ts"] >= floor]
            self.codex_smp = self.codex_smp[-300:]
        changed = False
        for f in list(self.pos):
            try:
                size = os.path.getsize(f)
                if size == self.pos[f]:
                    continue
                if size < self.pos[f]:
                    self.pos[f] = 0
                with open(f, "rb") as fp:
                    fp.seek(self.pos[f])
                    data = fp.read()
            except OSError:
                self.pos.pop(f)
                continue
            end = data.rfind(b"\n") + 1                        # 半行留到下次
            self.pos[f] += end
            for line in data[:end].split(b"\n"):
                changed |= self.line(f, line)
        return changed

    @staticmethod
    def midnight():
        return datetime.now().replace(hour=0, minute=0, second=0, microsecond=0).timestamp()

    def floor(self):
        return min(self.midnight(), time.time() - 5 * 3600)

    def add(self, key, rec):
        self.reqs[key] = self.outbox[key] = rec

    def line(self, f, line):
        m = self.meta[f]
        keys = (b'"type":"assistant"', b"compact_boundary") if m["src"] == "claude" else (
            b'"turn_context"', b'"token_count"', b'"session_meta"', b"original token count", b'"compacted"')
        if not any(k in line for k in keys):
            return False
        try:
            d = json.loads(line)
        except ValueError:
            return False
        ts = parse_ts(d.get("timestamp"))
        rec = {"ts": ts, "src": m["src"], "f": fid(f), "sid": os.path.splitext(os.path.basename(f))[0],
               "sub": os.sep + "subagents" + os.sep in f}
        if m["src"] == "claude":
            if d.get("subtype") == "compact_boundary":
                self.cps[fid(f)].append(ts)
                x = d.get("compactMetadata") or {}
                if x.get("trigger") == "auto" and x.get("preTokens") and ts >= self.opt_since and not rec["sub"]:
                    self.comps.append({"src": "claude", "ts": ts, "f": fid(f), "pre": x["preTokens"]})
                return True
            msg = d.get("message") or {}
            if d.get("type") != "assistant" or not msg.get("usage") or not msg.get("id") or msg.get("model") == "<synthetic>":
                return False
            m["cwd"], m["tag"] = d.get("cwd") or m["cwd"], d.get("entrypoint") or m["tag"]
            old = self.reqs.get(msg["id"])
            if old:                                            # 同一条消息分多行写入：沿用首次时间和文件
                rec.update({k: old[k] for k in ("ts", "f", "sid", "sub")})
            self.add(msg["id"], {**rec, "proj": os.path.basename(m["cwd"]), "via": via("claude", f, m["tag"]),
                                 "model": norm_model(msg.get("model")), **claude_usage(msg["usage"])})
            return True
        p = d.get("payload") or {}
        if d.get("type") == "session_meta":
            m["tag"] = p.get("originator") or p.get("source")
            return False
        if d.get("type") == "compacted":
            if m.get("ctx") and ts >= self.opt_since:
                self.comps.append({"src": "codex", "ts": ts, "f": fid(f), "pre": m["ctx"]})
            return True
        if str(p.get("type")).endswith("_output"):
            n = codex_cut(d, self.limit)
            if n:
                self.cuts.append({"src": "codex", "ts": ts, "f": fid(f), "model": m["model"], "before": n, "after": 0})
            return bool(n)
        if d.get("type") == "turn_context":
            m.update(model=norm_model(p.get("model")) or m["model"], cwd=p.get("cwd") or m["cwd"], effort=p.get("effort"))
            return False
        if p.get("type") != "token_count":
            return False
        self.codex_quota(codex_windows(p.get("rate_limits") or {}, ts))
        info = p.get("info") or {}
        total = (info.get("total_token_usage") or {}).get("total_tokens")
        if info.get("last_token_usage") and total != m["total"]:
            m["total"], m["ctx"] = total, info["last_token_usage"].get("input_tokens") or 0
            self.add(f"{d.get('timestamp')}/{total}", {
                **rec, "proj": os.path.basename(m["cwd"]), "via": via("codex", f, m["tag"]), "model": m["model"],
                "size": info.get("model_context_window"), "effort": m.get("effort"), **codex_usage(info["last_token_usage"])})
        return True

    def codex_quota(self, win):
        for k, w in win.items():
            if w["ts"] >= (self.codex.get(k) or {}).get("ts", 0):
                self.codex[k] = w
                if k == "five":
                    self.codex_smp.append([w["ts"], w["pct"]])

    def poll_claude(self):
        """用官方命令 claude -p "/usage" 查账号额度，由 Claude Code 自己用它的登录去查；不发模型请求，不消耗 token。
        多机时只由主机查；连不上主机的成员机自己查。"""
        exe = next((x for x in (shutil.which("claude"), os.path.join(HOME, ".local/bin/claude"), "/opt/homebrew/bin/claude", "/usr/local/bin/claude")
                    if x and os.access(x, os.X_OK)), None)
        gap = config()["claude_poll"]
        env = {**os.environ, "PATH": os.pathsep.join([os.path.dirname(exe or ""), "/opt/homebrew/bin", "/usr/local/bin", os.environ.get("PATH", "/usr/bin:/bin")])}
        time.sleep(3)
        while exe and gap:
            if not (self.hub and self.hub_ok):
                try:
                    p = subprocess.run([exe, "-p", "/usage", "--output-format", "json", "--no-session-persistence", "--strict-mcp-config",
                                        "--settings", '{"disableAllHooks":true}'], stdin=subprocess.DEVNULL, capture_output=True,
                                       text=True, timeout=45, env=env, cwd=BASE, check=False)
                    new, now = parse_usage(str(json.loads(p.stdout).get("result") or ""), time.time()), time.time()
                    with self.lock:
                        for k, w in new.items():
                            old = self.claude_q.get(k) or {}
                            same = abs((w["reset"] or 0) - (old.get("reset") or 0)) <= 120
                            self.claude_q[k] = {**w, "smp": ([x for x in old.get("smp", []) if same and now - x[0] < 7200] + [[now, w["pct"]]])[-200:]}
                        self.dirty = True
                    if not new:
                        say("Claude 额度暂时查不到，稍后再试", file=sys.stderr, flush=True)
                except (OSError, ValueError, AttributeError, subprocess.SubprocessError) as e:
                    say(f"查询 Claude 额度失败（{type(e).__name__}），稍后再试", file=sys.stderr, flush=True)
            time.sleep(gap)

    def poll_codex(self):
        """问本机 Codex 要账号额度（官方 app-server 接口，由 Codex 自己用它的登录去查；本工具不接触凭证）。"""
        exe = shutil.which("codex") or next((x for x in (
            "/opt/homebrew/bin/codex", "/usr/local/bin/codex", os.path.join(HOME, ".local/bin/codex"),
            "/Applications/ChatGPT.app/Contents/Resources/codex", "/Applications/Codex.app/Contents/Resources/codex")
            if os.access(x, os.X_OK)), None)
        gap = config()["codex_poll"]
        env = {**os.environ, "PATH": os.pathsep.join([os.path.dirname(exe or ""), "/opt/homebrew/bin", "/usr/local/bin",
                                                      os.environ.get("PATH", "/usr/bin:/bin")])}
        while exe and gap:
            p = timer = None
            try:
                p = subprocess.Popen([exe, "app-server"], stdin=subprocess.PIPE, stdout=subprocess.PIPE,
                                     stderr=subprocess.DEVNULL, text=True, env=env)
                timer = threading.Timer(15, p.kill)
                timer.start()
                for m in ({"id": 1, "method": "initialize", "params": {"clientInfo": {"name": "quota-saver", "version": "1"}}},
                          {"method": "initialized"}, {"id": 2, "method": "account/rateLimits/read"}):
                    p.stdin.write(json.dumps(m) + "\n")
                p.stdin.flush()
                for line in p.stdout:
                    d = json.loads(line)
                    if d.get("id") == 2:
                        rl = (d.get("result") or {}).get("rateLimits") or {}
                        with self.lock:
                            self.codex_quota(codex_windows(
                                {k: {"used_percent": w.get("usedPercent"), "resets_at": w.get("resetsAt"),
                                     "window_minutes": w.get("windowDurationMins")}
                                 for k, w in rl.items() if k in ("primary", "secondary") and w}, time.time()))
                            self.dirty = True
                        break
            except (OSError, ValueError):
                pass
            finally:
                if timer:
                    timer.cancel()
                if p:
                    p.kill()
                    p.wait()
            time.sleep(gap)

    def state(self):
        """除请求记录外的本机状态。只有数字、模型名、项目文件夹名，没有任何对话内容。"""
        mid, q = self.floor(), load(QUOTA, {})
        for k, w in self.claude_q.items():                     # 主动查到的更新就用它
            if w["ts"] >= (q.get(k) or {}).get("ts", 0):
                q[k] = w
        ev = [{"src": "claude", "ts": e["ts"], "f": fid(e.get("transcript")), "model": e.get("model"), "sub": e.get("sub"),
               "before": e["before"], "after": e["after"]} for e in events() if e.get("kind") == "compress" and e["ts"] >= mid]
        return {"name": self.name, "quota": q, "desk": desktop_quota(), "codex": self.codex, "codex_smp": self.codex_smp[-60:],
                "saves": ev + self.cuts, "comps": self.comps, "cps": dict(self.cps), "has": [os.path.isdir(CLAUDE), os.path.isdir(CODEX)]}

    # --- 汇总 ---
    @staticmethod
    def window(w, smp, length, now):
        """补上消耗速度：优先用最近 30 分钟的斜率，否则用本窗口平均速度。"""
        if not w:
            return None
        w = {k: w.get(k) for k in ("pct", "reset", "ts")}
        reset = w["reset"] or 0
        if reset and reset <= now:
            return {**w, "pct": 0, "expired": True}
        if reset:
            start = reset - length
            w["elapsed"] = max(0, min(100, (now - start) / length * 100))
            rec = sorted(x for x in smp if x[0] >= max(start, now - 1800))
            rate = 0
            if len(rec) >= 2 and rec[-1][0] - rec[0][0] >= 300:
                rate = (rec[-1][1] - rec[0][1]) / (now - rec[0][0])
            elif now - start > 600:
                rate = w["pct"] / (now - start)
            if rate > 0:
                w["eta"] = now + (100 - w["pct"]) / rate
        return w

    @staticmethod
    def best(ws):
        """同一账号多台机器各有一份额度读数：先取最新的窗口，再取其中最新的读数。"""
        ws = [w for w in ws if w]
        return max(ws, key=lambda w: (round((w.get("reset") or 0) / 120), w["ts"])) if ws else None

    def build(self):
        now, cfg, mid = time.time(), config(), self.midnight()
        nodes = [{**self.state(), "reqs": self.reqs, "seen": now}] + list(self.remote.values())
        allr = {}                                              # 按消息编号去重：日志目录若被同步到多台也不会重复计
        for n in nodes:
            for k, r in n["reqs"].items():
                allr.setdefault(k, {**r, "pc": n["name"]})
        rs = sorted(allr.values(), key=lambda r: r["ts"])
        today = [r for r in rs if r["ts"] >= mid]
        ctx = lambda r: r["in"] + r["w5"] + r["w1"] + r["cr"]
        usd = {id(r): cost_of(r["model"], r, cfg) for r in rs}
        by, cps = defaultdict(list), {}
        for r in rs:
            by[(r["pc"], r["f"])].append(r)
        for n in nodes:
            for f, v in n["cps"].items():
                cps[(n["name"], f)] = v
        out = {"now": now, "warn": cfg["context_warn"], "quota_warn": cfg["quota_warn"], "multi": len(nodes) > 1}

        base = int(now // 60) - 59
        series = {"claude": [0] * 60, "codex": [0] * 60}
        for r in rs:
            i = int(r["ts"] // 60) - base
            if 0 <= i < 60:
                series[r["src"]][i] += ctx(r) - r["cr"] + r["out"]
        out["series"], out["t0"] = series, base * 60

        # 额度：整个账号共用，取各机器里最新的读数
        smp = lambda key, sub: [x for n in nodes for x in ((n[key].get("five") or {}).get("smp", []) if sub else n[key])]
        q = {k: self.best([n["quota"].get(k) for n in nodes]) for k in ("five", "week")}
        dq = {k: max((n["desk"][k] for n in nodes if n["desk"].get(k)), key=lambda w: w["ts"], default=None) for k in ("five", "week")}
        f5, wk = merge_quota(q["five"], dq["five"], 18000), merge_quota(q["week"], dq["week"], 604800)
        cx = {k: self.best([n["codex"].get(k) for n in nodes]) for k in ("five", "week")}
        s5 = smp("quota", True) if f5 and q["five"] and f5["ts"] == q["five"]["ts"] else (f5 or {}).get("smp", [])
        out["claude"] = {"found": any(n["has"][0] for n in nodes), "five": self.window(f5, s5, 18000, now),
                         "week": self.window(wk, [], 604800, now),
                         "save": model_saving([r for r in today if r["src"] == "claude"], cfg["baseline"]["claude"], cfg)}
        out["codex"] = {"found": any(n["has"][1] for n in nodes),
                        "five": self.window(cx["five"], smp("codex_smp", False), 18000, now), "week": self.window(cx["week"], [], 604800, now),
                        "save": model_saving([r for r in today if r["src"] == "codex"], cfg["baseline"]["codex"], cfg)}

        # 会话：最近 30 分钟内活跃的全部列出；都不活跃时列最近一个
        info, sess = {n["name"]: n["quota"].get("sess") or {} for n in nodes}, []
        for (pc, f), v in by.items():
            r = v[-1]
            if r["sub"]:
                continue
            x = info[pc].get(r["sid"], {}) if r["src"] == "claude" else {}
            o = {"pc": pc, "src": r["src"], "model": r["model"], "ctx": ctx(r), "ts": r["ts"], "via": r["via"], "proj": r["proj"],
                 "size": x.get("size") or r.get("size"), "effort": x.get("effort") or r.get("effort"), "usd": sum(usd[id(a)] or 0 for a in v)}
            if r["src"] == "claude":
                o["cache"] = max(x.get("cache") or 0, r["ts"] + (3600 if any(a["w1"] for a in v) else 300))
            sess.append(o)
        sess.sort(key=lambda o: -o["ts"])
        out["sess"] = [o for o in sess if now - o["ts"] < 1800][:10] or sess[:1]

        # 自动节省
        saved, pcs, qs = {"claude": [0, 0, 0, 0.0], "codex": [0, 0, 0, 0.0]}, {}, {"claude": 0.0, "codex": 0.0}
        for n in nodes:
            pcs[n["name"]] = p = {"name": n["name"], "seen": n["seen"], "n": 0, "tok": 0, "usd": 0.0, "last": 0, "stok": 0, "susd": 0.0}
            for e in n["saves"]:
                if e["ts"] >= mid:
                    a, g = saved[e["src"]], (n["name"], e["f"])
                    k, again = saved_tokens(e, by.get(g, []), cps.get(g, []))
                    m = compress_saving(e, by.get(g, []), cps.get(g, []), cfg)
                    a[0], a[1], a[2], a[3] = a[0] + 1, a[1] + k, a[2] + again, a[3] + m
                    qs[e["src"]] += compress_saving(e, by.get(g, []), cps.get(g, []), cfg, True)
                    p["stok"], p["susd"] = p["stok"] + k + again, p["susd"] + m
        out["saved"], early = saved, {"claude": [0, 0, 0.0], "codex": [0, 0, 0.0]}
        for n in nodes:
            files = defaultdict(list)
            for e in sorted(n.get("comps") or [], key=lambda x: x["ts"]):
                files[e["f"]].append(e)
            for f, es in files.items():
                c, t, m, w = early_compact_saving(es, by.get((n["name"], f), []), cfg, mid)
                a = early[es[0]["src"]]
                a[0], a[1], a[2] = a[0] + c, a[1] + t, a[2] + m
                qs[es[0]["src"]] += w
                pcs[n["name"]]["stok"] += t
                pcs[n["name"]]["susd"] += m
        out["early"], out["share"] = early, {}
        for k, v in qs.items():                                # 今天少用了百分之几的额度：省下 /（实际用掉 + 省下）
            u = sum(used(r, weights(r["model"], cfg, True)) for r in today if r["src"] == k)
            out["share"][k] = 100 * v / (u + v) if u + v > 0 else 0.0
        out["total"] = self.remember(sum(p["stok"] for p in pcs.values()), sum(p["susd"] for p in pcs.values()), now)
        for r in today:
            p = pcs[r["pc"]]
            p["n"], p["tok"], p["usd"] = p["n"] + 1, p["tok"] + ctx(r) - r["cr"] + r["out"], p["usd"] + (usd[id(r)] or 0)
            p["last"] = max(p["last"], r["ts"])
        out["pcs"] = sorted(pcs.values(), key=lambda p: -p["usd"])

        tot = {k: sum(r[k] for r in today) for k in ("cr", "out")}
        tot.update(new=sum(ctx(r) - r["cr"] for r in today), n=len(today), usd=sum(usd[id(r)] or 0 for r in today), via=defaultdict(float))
        agg = defaultdict(lambda: [0, 0, 0.0, True])
        for r in today:
            tot["via"][r["via"]] += usd[id(r)] or 0
            a, c = agg[(r["src"], r["model"] or "?")], usd[id(r)]
            a[0], a[1], a[2], a[3] = a[0] + 1, a[1] + ctx(r) - r["cr"] + r["out"], a[2] + (c or 0), a[3] and c is not None
        out["today"] = tot
        out["models"] = [{"src": k[0], "model": k[1], "n": v[0], "tok": v[1], "usd": v[2] if v[3] else None}
                         for k, v in sorted(agg.items(), key=lambda x: -x[1][2])][:8]
        out["recent"] = [{**{k: r[k] for k in ("ts", "src", "model", "via", "proj", "pc", "cr", "out")}, "new": ctx(r) - r["cr"],
                          "usd": usd[id(r)]} for r in rs[-8:][::-1]]
        return out

    def remember(self, tok, usd, now):
        """按天记下节省量，得出累计值。只在主机或单机上记，成员机显示主机的结果。"""
        day = datetime.now().strftime("%Y-%m-%d")
        if [tok, round(usd, 6)] != self.hist.get(day) and (tok or usd or day in self.hist):
            self.hist[day] = [tok, round(usd, 6)]
            if not self.hub and now - self.hist_ts > 30:
                self.hist_ts = now
                save(HISTORY, self.hist)
        return {"tok": sum(v[0] for v in self.hist.values()), "usd": sum(v[1] for v in self.hist.values()), "since": min(self.hist, default=day)}

    def publish(self, s):
        with self.cond:
            if s != self.snap:
                self.snap, self.ver = s, self.ver + 1
                self.cond.notify_all()

    def loop(self):
        last = 0
        while True:
            try:
                with self.lock:
                    changed = self.scan() or self.dirty
                    stamp = tuple(os.path.getmtime(p) if os.path.exists(p) else 0
                                  for p in (QUOTA, EVENTS, os.path.join(DESKTOP, "plan-usage-history.json")))
                    if changed or stamp != self.stamp or time.time() - last > 10:
                        self.stamp, last, self.dirty = stamp, time.time(), False
                        if not self.hub_ok:                    # 连着主机时显示主机的汇总，否则显示本机
                            o = self.build()
                            if self.hub:
                                o["alone"] = True
                            self.publish(json.dumps(o, ensure_ascii=False))
            except Exception as e:                             # noqa: BLE001
                say(f"监控读取出错（会继续重试）：{type(e).__name__}: {e}", file=sys.stderr)
                time.sleep(2)
            time.sleep(0.3)

    # --- 多机同步 ---
    def sync_loop(self):
        """成员机：每秒把新增数字送给主机，同时取回全部机器的汇总。"""
        epoch = last_state = None
        ver, wait = -1, 1
        while True:
            sent = {}
            try:
                with self.lock:
                    sent, self.outbox = self.outbox, {}
                    st = self.state()
                floor, sj = self.floor(), json.dumps(st, sort_keys=True)
                body = json.dumps({"id": self.mid, "name": self.name, "epoch": epoch, "ver": ver, "state": st if sj != last_state else None,
                                   "reqs": {k: r for k, r in sent.items() if r["ts"] >= floor}}, ensure_ascii=False).encode()
                ts = str(int(time.time()))
                req = urllib.request.Request(self.hub + "/sync", body, {"X-Time": ts, "X-Sign": sign(self.key, "/sync", ts, body),
                                                                       "Content-Type": "application/json"})
                with urllib.request.build_opener(urllib.request.ProxyHandler({})).open(req, timeout=6) as r:
                    a = json.loads(r.read())
                if a["epoch"] != epoch:                        # 主机重启过：全部重发一次
                    epoch, last_state, ver = a["epoch"], None, -1
                    with self.lock:
                        self.outbox = {**self.reqs, **self.outbox}
                    continue
                last_state, ver, wait = sj, a["ver"], 1
                if a.get("snap"):
                    self.publish(a["snap"])
                if not self.hub_ok:
                    self.hub_ok = True
                    say(f"已连接主机 {self.hub}", flush=True)
            except Exception as e:                             # noqa: BLE001
                with self.lock:
                    self.outbox = {**sent, **self.outbox}      # 没送到的下次再送
                    self.dirty = True
                if self.hub_ok is not False:
                    say(f"连不上主机 {self.hub}（{type(e).__name__}），先显示本机数据，会自动重连", file=sys.stderr, flush=True)
                self.hub_ok, wait = False, min(15, wait * 2)
            time.sleep(wait)

    def accept(self, d):
        """主机：收下成员机的数字，返回汇总。"""
        name, mid = str(d["name"])[:60], str(d.get("id") or d["name"])[:60]
        if d.get("epoch") == self.epoch:
            with self.lock:
                used = {self.name} | {v["name"] for k, v in self.remote.items() if k != mid}
                if name in used:                               # 两台机器同名时自动加编号
                    name = next(x for x in (f"{name} {i}" for i in range(2, 99)) if x not in used)
                n = self.remote.get(mid) or {"reqs": {}, "name": name}
                if d.get("state"):
                    n = {**d["state"], "name": name, "reqs": n["reqs"]}
                n["seen"] = time.time()
                n["reqs"].update(d["reqs"])
                floor = self.floor() - 7200
                for k in [k for k, r in n["reqs"].items() if r["ts"] < floor]:
                    del n["reqs"][k]
                if "quota" in n:
                    self.remote[mid] = n
                    self.dirty = self.dirty or bool(d["reqs"] or d.get("state"))
        with self.cond:
            return {"epoch": self.epoch, "ver": self.ver, "snap": self.snap if d.get("ver") != self.ver else None}


def lan_server(eng, port):
    """局域网入口：只有 /sync，且必须带正确签名。窗口网页始终只对本机开放。"""
    class L(http.server.BaseHTTPRequestHandler):
        timeout = 15

        def log_message(self, *x):
            pass

        def do_POST(self):
            size, ts = int(self.headers.get("Content-Length") or 0), self.headers.get("X-Time") or "0"
            if self.path != "/sync" or not 0 < size <= 30_000_000 or not ts.isdigit() or abs(time.time() - int(ts)) > 300:
                return self.send_error(403)
            body = self.rfile.read(size)
            if not hmac.compare_digest(sign(eng.key, "/sync", ts, body), self.headers.get("X-Sign") or ""):
                return self.send_error(403)
            try:
                out = json.dumps(eng.accept(json.loads(body)), ensure_ascii=False).encode()
            except (ValueError, KeyError, TypeError, AttributeError):
                return self.send_error(400)
            self.send_response(200)
            self.send_header("Content-Length", str(len(out)))
            self.end_headers()
            self.wfile.write(out)

    srv = http.server.ThreadingHTTPServer(("0.0.0.0", port), L)
    srv.daemon_threads = True
    threading.Thread(target=srv.serve_forever, daemon=True).start()


def open_window(url):
    if sys.platform == "darwin":
        for app in ("Google Chrome", "Microsoft Edge", "Brave Browser", "Chromium"):
            if any(os.path.isdir(os.path.join(d, app + ".app")) for d in ("/Applications", os.path.join(HOME, "Applications"))):
                subprocess.run(["open", "-na", app, "--args", f"--app={url}", "--window-size=460,900"], check=False)
                return
    webbrowser.open(url)


def is_running(url):
    try:
        return urllib.request.build_opener(urllib.request.ProxyHandler({})).open(url + "ping", timeout=2).read() == b"quota-saver"
    except OSError:
        return False


def cmd_monitor(a):
    url = f"http://127.0.0.1:{a.port}/"
    if is_running(url):
        say(f"监控已在后台运行：{url}")
        return None if a.no_open else open_window(url)
    eng = Demo() if getattr(a, "demo", False) else Engine()

    class H(http.server.BaseHTTPRequestHandler):
        def log_message(self, *x):
            pass

        def do_GET(self):
            # 只接受本机地址访问，防止网页借域名重绑定读取数据
            if self.headers.get("Host", "").rsplit(":", 1)[0] not in ("127.0.0.1", "localhost"):
                return self.send_error(403)
            if self.path == "/events":
                self.send_response(200)
                self.send_header("Content-Type", "text/event-stream; charset=utf-8")
                self.send_header("Cache-Control", "no-store")
                self.end_headers()
                ver = -1
                try:
                    while True:
                        with eng.cond:
                            eng.cond.wait_for(lambda: eng.ver != ver, timeout=15)
                            s, ver = eng.snap, eng.ver
                        self.wfile.write(f"data: {s}\n\n".encode())
                        self.wfile.flush()
                except OSError:
                    return
            path, _, qs = self.path.partition("?")
            to = "en" if "lang=en" in qs else "zh" if "lang=zh" in qs else lang()
            with eng.cond:
                snap = eng.snap
            body = {"/": page(PAGE, to), "/mini": page(MINI, to), "/ping": "quota-saver", "/ver": PAGE_VER, "/json": snap}.get(path)
            if body is None:
                return self.send_error(404)
            self.send_response(200)
            self.send_header("Content-Type", ("application/json" if path == "/json" else "text/html") + "; charset=utf-8")
            self.send_header("Content-Length", str(len(body.encode())))
            self.end_headers()
            self.wfile.write(body.encode())

    try:
        srv = http.server.ThreadingHTTPServer(("127.0.0.1", a.port), H)
        if eng.is_hub and eng.key:
            lan_server(eng, load(CONFIG, {}).get("lan_port", LAN_PORT))
    except OSError as e:
        die(f"端口被占用（{e}）。换一个：monitor --port 8790")
    srv.daemon_threads = True
    for fn in (eng.loop, eng.poll_codex, eng.poll_claude) + ((eng.sync_loop,) if eng.hub and eng.key else ()):
        threading.Thread(target=fn, daemon=True).start()
    say(f"实时监控：{url}（本机名：{eng.name}）\n关闭监控：在这里按 Ctrl+C", flush=True)
    if not a.no_open:
        open_window(url)
    try:
        srv.serve_forever()
    except KeyboardInterrupt:
        say("\n已停止。")


# ---------- 多机与后台运行 ----------
LABEL = "local.quota-saver"
PLIST = os.path.join(HOME, "Library", "LaunchAgents", LABEL + ".plist")


UNIT = os.path.join(HOME, ".config", "systemd", "user", "quota-saver.service")


def linux_service(on):
    """优先用 systemd 用户服务；没有 systemd（容器、部分 WSL）就直接放到后台。"""
    ctl = lambda *x: subprocess.run(["systemctl", "--user", *x], capture_output=True, text=True, check=False).returncode == 0
    systemd, pidfile = bool(shutil.which("systemctl")), os.path.join(BASE, "monitor.pid")
    if systemd and os.path.exists(UNIT):
        ctl("disable", "--now", "quota-saver")
        os.unlink(UNIT)
        ctl("daemon-reload")
    pid = load(pidfile, 0)
    if pid:                                                    # 只结束自己启动的那个监控
        try:
            with open(f"/proc/{int(pid)}/cmdline", "rb") as f:
                if SCRIPT.encode() in f.read():
                    os.kill(int(pid), 15)
                    time.sleep(1)
        except (OSError, ValueError):
            pass
        os.unlink(pidfile)
    if not on:
        return
    if systemd:
        os.makedirs(os.path.dirname(UNIT), exist_ok=True)
        env = "".join(f'Environment="{k}={os.environ[k]}"\n' for k in ("CLAUDE_CONFIG_DIR", "CODEX_HOME", "PATH") if os.environ.get(k))
        with open(UNIT, "w", encoding="utf-8") as f:
            f.write(f'[Unit]\nDescription=quota-saver monitor\n\n[Service]\nExecStart="{sys.executable}" "{SCRIPT}" monitor --no-open\n'
                    f'{env}Restart=always\nRestartSec=10\n\n[Install]\nWantedBy=default.target\n')
        if ctl("daemon-reload") and ctl("enable", "--now", "quota-saver"):
            say("已设为登录后自动在后台运行。")
            return say("想在退出登录后也继续运行：loginctl enable-linger")
        os.unlink(UNIT)
    with open(os.path.join(BASE, "monitor.log"), "ab") as log:
        p = subprocess.Popen([sys.executable, SCRIPT, "monitor", "--no-open"], stdin=subprocess.DEVNULL, stdout=log, stderr=log, start_new_session=True)
    save(pidfile, p.pid)
    say("监控已在后台运行，但这台机器没有 systemd，重启后要重新运行 setup。")


def service(on):
    """macOS 登录后自动在后台运行。"""
    if sys.platform != "darwin":
        return linux_service(on)
    dom = f"gui/{os.getuid()}"
    subprocess.run(["launchctl", "bootout", f"{dom}/{LABEL}"], capture_output=True, check=False)
    if not on:
        if os.path.exists(PLIST):
            os.unlink(PLIST)
        return
    os.makedirs(os.path.dirname(PLIST), exist_ok=True)
    env = {k: os.environ[k] for k in ("CLAUDE_CONFIG_DIR", "CODEX_HOME") if os.environ.get(k)}
    log = os.path.join(BASE, "monitor.log")
    with open(PLIST, "wb") as f:
        plistlib.dump({"Label": LABEL, "ProgramArguments": [sys.executable, SCRIPT, "monitor", "--no-open"], "RunAtLoad": True,
                       "KeepAlive": True, "ProcessType": "Background", "ThrottleInterval": 10, "EnvironmentVariables": env,
                       "StandardOutPath": log, "StandardErrorPath": log}, f)
    for _ in range(5):                                         # bootout 是异步的，偶尔要等一下
        r = subprocess.run(["launchctl", "bootstrap", dom, PLIST], capture_output=True, text=True, check=False)
        if r.returncode == 0:
            say("已设为登录后自动在后台运行。")
            return
        time.sleep(1)
    say(f"后台启动失败：{r.stderr.strip()}。可先手动运行：python3 {SCRIPT} monitor")


def start_after_setup(show=True):
    if not os.path.exists(SCRIPT):
        die("请先运行 install。")
    service(True)
    if show is not None:
        url = "http://127.0.0.1:8765/"
        for _ in range(20):
            if is_running(url):
                return open_window(url) if show and (sys.platform == "darwin" or os.environ.get("DISPLAY")) else None
            time.sleep(.5)
        say(f"监控还没起来，请看日志：{os.path.join(BASE, 'monitor.log')}")


def cmd_hub(a):
    c = load(CONFIG, {})
    c.pop("hub", None)
    c.update(is_hub=True, key=c.get("key") or secrets.token_urlsafe(24), machine=a.name or c.get("machine") or machine_name(), id=c.get("id") or secrets.token_hex(8))
    save(CONFIG, c)
    os.chmod(CONFIG, 0o600)
    host, ip = addresses()
    say(f"本机「{c['machine']}」已设为主机。\n\n在其他每台机器上安装后运行（密钥只给自己的机器）：\n"
        f"  python3 ~/.quota-saver/quota_saver.py join {','.join(x for x in (host, ip) if x)} {c['key']}\n")
    start_after_setup(not a.no_open)


def addresses():
    """本机在局域网里的名字和 IP。"""
    host = socket.gethostname()
    if sys.platform == "darwin":
        r = subprocess.run(["scutil", "--get", "LocalHostName"], capture_output=True, text=True, check=False)
        host = r.stdout.strip() + ".local" if r.stdout.strip() else host
    ip = ""
    try:
        with socket.socket(socket.AF_INET, socket.SOCK_DGRAM) as s:
            s.connect(("10.255.255.255", 1))                   # 不发送数据，只为得知本机局域网地址
            ip = s.getsockname()[0]
    except OSError:
        pass
    return host, ip


def cmd_join(a):
    c = load(CONFIG, {})
    c.pop("is_hub", None)
    c.pop("hub", None)
    c.update(key=a.key, machine=a.name or c.get("machine") or machine_name(), id=c.get("id") or secrets.token_hex(8))
    body, ts = json.dumps({"name": c["machine"], "epoch": None, "ver": -1, "reqs": {}}).encode(), str(int(time.time()))
    err = None
    for host in a.host.split(","):                             # 可以给多个地址，用第一个能连上的
        url = "http://" + (host if ":" in host else f"{host}:{LAN_PORT}")
        c.setdefault("hub", url)
        try:
            req = urllib.request.Request(url + "/sync", body, {"X-Time": ts, "X-Sign": sign(a.key, "/sync", ts, body)})
            urllib.request.build_opener(urllib.request.ProxyHandler({})).open(req, timeout=6).read()
            c["hub"], err = url, None
            say(f"连接主机成功，本机名「{c['machine']}」。")
            break
        except urllib.error.HTTPError:
            die("主机拒绝了连接：密钥不对，或两台机器的时间相差超过 5 分钟。未做任何修改。")
        except OSError as e:
            err = e
    if err:
        say(f"暂时连不上主机（{err}）。已保存设置，会自动重试。请确认主机已开机、两台在同一网络，\n"
            "并在 系统设置 → 隐私与安全性 → 本地网络 里允许 Python/终端。")
    save(CONFIG, c)
    os.chmod(CONFIG, 0o600)
    start_after_setup(not a.no_open)


PAGE = r"""<!DOCTYPE html>
<html lang="zh-CN"><head><meta charset="utf-8"><meta name="viewport" content="width=device-width,initial-scale=1">
<title>额度监控</title><link rel="icon" href="data:,">
<style>
:root{color-scheme:light;--bg:#f4f4f3;--card:#fff;--ink:#191919;--ink2:#666;--line:#e4e4e2;--claude:#f47230;--codex:#257de0;
--tc:#fde3d6;--tx:#d9e8fb;--good:#006c10;--warn:#fbb315;--crit:#dc3c3d}
@media(prefers-color-scheme:dark){:root{color-scheme:dark;--bg:#111;--card:#191919;--ink:#efefef;--ink2:#9c9c9c;--line:#2c2c2c;
--claude:#e76624;--codex:#338ced;--tc:#43261a;--tx:#1a2f47;--good:#0aac23}}
*{box-sizing:border-box;margin:0}
body{background:var(--bg);color:var(--ink);font:13px/1.45 -apple-system,"PingFang SC","Noto Sans CJK SC",system-ui,sans-serif;padding:14px;min-width:300px}
header{display:flex;align-items:center;gap:8px;margin:0 2px 12px}
h1{font-size:15px;font-weight:600}
#live{color:var(--ink2);font-size:12px;flex:1}
#dot{display:inline-block;width:7px;height:7px;border-radius:50%;background:var(--good);margin-right:5px;vertical-align:1px}
#dot.off{background:var(--crit)}
button{font:inherit;font-size:12px;color:var(--ink);background:var(--card);border:1px solid var(--line);border-radius:7px;padding:5px 10px;cursor:pointer}
button:hover{border-color:var(--ink2)}button:focus-visible{outline:2px solid var(--codex);outline-offset:2px}
.card{background:var(--card);border:1px solid var(--line);border-radius:12px;padding:14px;margin-bottom:10px}
#quota{display:grid;grid-template-columns:1fr 1fr;gap:10px}
#quota .card{padding:13px;min-width:0}
.name{display:flex;align-items:center;gap:6px;font-weight:600}
.key{width:9px;height:9px;border-radius:3px;flex:none}
.big{font-size:36px;font-weight:600;line-height:1.1;margin-top:8px;letter-spacing:-.02em}
.big small{font-size:13px;font-weight:400;color:var(--ink2);letter-spacing:0;margin-left:5px}
.meter{position:relative;height:8px;border-radius:4px;margin:8px 0 6px}
.meter i{position:absolute;inset:0 auto 0 0;border-radius:4px;transition:width .4s}
.meter b{position:absolute;top:-3px;bottom:-3px;width:2px;background:var(--ink);border-radius:1px}
.sub{color:var(--ink2);font-size:12px}
.pace{font-size:12px;margin-top:2px;min-height:18px}
.pace.bad{font-weight:600}
.week{border-top:1px solid var(--line);margin-top:10px;padding-top:9px}
.week .row,.row{display:flex;justify-content:space-between;gap:8px}
h2{font-size:13px;font-weight:600;margin-bottom:8px}
h2 span{font-weight:400;color:var(--ink2);margin-left:6px;font-size:12px}
.ss>div{padding:8px 0;border-top:1px solid var(--line)}.ss>div:first-child{border:0;padding-top:0}.ss>div:last-child{padding-bottom:0}
.ss .el{min-width:0;overflow:hidden;text-overflow:ellipsis;white-space:nowrap}.ss .row>span:last-child{white-space:nowrap}.ss b{font-weight:600}
.ss .key{display:inline-block;margin-right:7px}.ss .row.sub .el{padding-left:16px}
.st{display:inline-block;width:7px;height:7px;border-radius:50%;margin-right:7px;vertical-align:1px}
.tiles{display:grid;grid-template-columns:repeat(3,1fr);gap:10px 12px}
.tiles div div{font-size:19px;font-weight:600;white-space:nowrap}
.tiles span{color:var(--ink2);font-size:12px}
table{width:100%;border-collapse:collapse;font-size:12px}
td,th{padding:4px 0 4px 8px;text-align:right;font-variant-numeric:tabular-nums;white-space:nowrap;font-weight:400}
th{color:var(--ink2)}td:first-child,th:first-child{text-align:left;padding-left:0;overflow:hidden;text-overflow:ellipsis;max-width:150px}
tbody tr{border-top:1px solid var(--line)}
td .key{display:inline-block;margin-right:6px}
#chart{position:relative}svg{display:block;width:100%;height:92px;overflow:visible}
.ax{display:flex;justify-content:space-between;color:var(--ink2);font-size:11px;margin-top:4px}
.lg{display:flex;gap:14px;font-size:12px;color:var(--ink2);margin-bottom:6px}.lg span{display:flex;align-items:center;gap:5px}
#tip{position:absolute;pointer-events:none;background:var(--ink);color:var(--card);font-size:11px;padding:5px 8px;border-radius:6px;white-space:nowrap;display:none;z-index:2;top:-8px}
.note{color:var(--ink2);font-size:12px;margin:2px 2px 0}
@media(max-width:380px){#quota{grid-template-columns:1fr}.tiles{grid-template-columns:1fr 1fr}}
body.pip{padding:8px;min-width:0}body.pip #quota{grid-template-columns:1fr 1fr;gap:8px}body.pip .card{margin:0;padding:10px}
body.pip .big{font-size:28px;margin-top:4px}body.pip .week{margin-top:6px;padding-top:5px}
</style></head><body>
<header><h1>额度监控</h1><div id="live"><i id="dot" class="off"></i><span id="ltxt">连接中</span></div><button id="pip" hidden>置顶小窗</button></header>
<div id="home"><div id="quota"></div></div>
<main>
<section class="card" id="sess"></section>
<section class="card" id="pcs" hidden><h2>机器<span>今天</span></h2><table id="pct"></table></section>
<section class="card"><h2>今天节省<span>估算</span></h2><div id="saved"></div></section>
<section class="card"><h2>每分钟处理的 token<span>最近 60 分钟，不含缓存读取</span></h2><div class="lg" id="lg"></div><div id="chart"></div></section>
<section class="card"><h2>今天<span>金额按 API 标价折算，不是账单</span></h2><div class="tiles" id="today"></div><p class="sub" id="via" style="margin-top:9px"></p></section>
<section class="card"><h2>今天按模型</h2><table id="models"></table></section>
<section class="card"><h2>最近请求</h2><table id="recent"></table></section>
</main>
<p class="note">网页版和桌面 App 里的普通聊天不在本机留 token 记录，只体现在上面的额度百分比里。</p>
<p class="note">条上的竖线是时间进度：填充超过竖线，说明用得比时间快。</p>
<script>
const $=i=>document.getElementById(i),NAME={claude:'Claude',codex:'Codex'};let D=null,off=0,skew=0,got=0;
const Q=$('quota');                       // 小窗打开时它会移到另一个文档
const esc=s=>String(s??'').replace(/[&<>"]/g,c=>({'&':'&amp;','<':'&lt;','>':'&gt;','"':'&quot;'}[c]));
const k=n=>n>=1e6?(n/1e6).toFixed(n>=1e7?1:2)+'M':n>=1e3?(n/1e3).toFixed(n>=1e4?0:1)+'k':String(Math.round(n));
const usd=n=>n==null?'—':'$'+(n>=100?n.toFixed(0):n>=.1||n===0?n.toFixed(2):n.toFixed(3));
const now=()=>Date.now()/1000+skew,p2=n=>String(n).padStart(2,'0');
const hm=t=>{const d=new Date(t*1000);return p2(d.getHours())+':'+p2(d.getMinutes())};
const dt=t=>{const d=new Date(t*1000);return (d.getMonth()+1)+'月'+d.getDate()+'日 '+hm(t)};
const left=s=>{s=Math.max(0,Math.round(s));const d=s/86400|0,h=(s%86400)/3600|0,m=(s%3600)/60|0;
 return d?d+'天'+h+'小时':h?h+'小时'+m+'分':m>=5?m+'分':m+'分'+p2(s%60)+'秒'};
const ago=s=>s<5?'刚刚':s<60?Math.round(s)+'秒前':s<3600?(s/60|0)+'分钟前':s<86400?(s/3600|0)+'小时前':(s/86400|0)+'天前';
const tone=(src,p)=>p>=95?'var(--crit)':p>=D.quota_warn?'var(--warn)':`var(--${src})`;
function meter(src,w){return `<div class="meter" role="meter" aria-valuemin="0" aria-valuemax="100" aria-valuenow="${w.pct}" aria-label="${NAME[src]} 已用" style="background:var(--${src=='claude'?'tc':'tx'})"><i style="width:${Math.min(100,w.pct)}%;background:${tone(src,w.pct)}"></i>${w.elapsed!=null&&!w.expired?`<b style="left:calc(${w.elapsed}% - 1px)"></b>`:''}</div>`}
function quota(src){const o=D[src],n=now();let h=`<div class="name"><span class="key" style="background:var(--${src})"></span>${NAME[src]}</div>`;
 const w=o.five||o.week,isWeek=!o.five&&o.week;
 if(!w){h+=`<div class="big">—</div><p class="sub">${!o.found?'本机没有找到 '+NAME[src]:src=='claude'?'在终端的 Claude Code 里发一条消息，或打开 Claude 桌面 App 后显示':'在 Codex 里发一条消息就会显示'}</p>`;return h}
 const gone=w.expired||(w.reset&&w.reset<=n),pct=gone?0:w.pct;
 h+=`<div class="big">${Math.round(100-pct)}%<small>${isWeek?'本周剩余':'5小时剩余'}</small></div>${meter(src,gone?{pct:0}:w)}`;
 h+=`<div class="sub">${gone?'已重置，下次使用时重新计时':w.reset?(isWeek?dt(w.reset):left(w.reset-n)+'后')+'重置'+(isWeek?'':'（'+hm(w.reset)+'）'):'重置时间要在终端用一次后才有'}</div>`;
 let bad=false,t='';if(!gone){if(pct>=100){bad=true;t='⚠ 已用完'}else if(w.eta&&w.reset){if(w.eta<w.reset){bad=true;t='⚠ 照这个速度 '+(isWeek?dt(w.eta):hm(w.eta))+' 用完'}else t='✓ 照这个速度能撑到重置'}}
 h+=`<div class="pace${bad?' bad':''}">${t}</div>`;
 if(o.five&&o.week){const q=o.week,g=q.expired||(q.reset&&q.reset<=n);h+=`<div class="week"><div class="row"><span>本周剩余 ${Math.round(100-(g?0:q.pct))}%</span></div>${meter(src,g?{pct:0}:q)}<div class="sub">${g?'已重置':q.reset?dt(q.reset)+' 重置':''}</div></div>`}
 if(n-w.ts>900&&!gone)h+=`<div class="sub">额度数据：${ago(n-w.ts)}</div>`;
 return h}
function sess(){const L=D.sess,n=now();if(!L.length)return '<h2>活跃会话</h2><p class="sub">今天还没有记录，用一下 Claude Code 或 Codex 就会出现。</p>';
 const act=L.filter(x=>n-x.ts<1800).length;
 return `<h2>活跃会话<span>${act?act+' 个，最近 30 分钟':'现在没有，下面是最近一个'}</span></h2><div class="ss">${L.map(x=>{const c=x.cache?x.cache-n:null;
 return `<div><div class="row"><span class="el"><span class="key" style="background:var(--${x.src})" title="${NAME[x.src]}"></span><b>${esc(x.proj||'（无项目）')}</b> <span class="sub">${esc(x.model.replace(/^claude-/,''))}${x.effort?' · '+esc(x.effort):''}</span></span><span>${x.ctx>D.warn?'⚠ ':''}${k(x.ctx)}${x.size?'<span class="sub"> / '+k(x.size)+'</span>':''}</span></div>
 <div class="row sub"><span class="el">${D.multi?esc(x.pc)+' · ':''}${esc(x.via)} · ${ago(n-x.ts)} · ${usd(x.usd)}</span><span>${c==null?'':c>0?'缓存 '+left(c)+'后过期':'⚠ 缓存已过期'}</span></div></div>`}).join('')}</div>`}
function pcs(){$('pcs').hidden=!D.multi;if(!D.multi)return;const n=now();$('pct').innerHTML='<thead><tr><th>机器</th><th>请求</th><th>token</th><th>折合</th><th>自动省</th><th>最近活动</th></tr></thead><tbody>'+D.pcs.map(p=>{const off=n-p.seen>30;return `<tr><td><span class="st" style="background:var(--${off?'line':'good'})"></span>${esc(p.name)}</td><td>${p.n}</td><td>${k(p.tok)}</td><td>${usd(p.usd)}</td><td>${p.susd<0?'-':''}${usd(Math.abs(p.susd))}</td><td>${off?'离线 '+ago(n-p.seen):p.last?ago(n-p.last):'—'}</td></tr>`}).join('')+'</tbody>'}
function chart(){const S=D.series,W=600,H=92,bw=W/60,tot=S.claude.map((v,i)=>v+S.codex[i]),mx=Math.max(1,...tot);
 $('lg').innerHTML=['claude','codex'].map(s=>`<span><i class="key" style="background:var(--${s})"></i>${NAME[s]} ${k(S[s].reduce((a,b)=>a+b,0))}</span>`).join('');
 const R=(x,y,h,c,top)=>h<=0?'':top?`<path fill="var(--${c})" d="M${x},${y+h}V${y+Math.min(3,h)}q0,-${Math.min(3,h)} 3,-${Math.min(3,h)}h${bw-8}q3,0 3,${Math.min(3,h)}V${y+h}z"/>`:`<rect fill="var(--${c})" x="${x}" y="${y}" width="${bw-2}" height="${h}"/>`;
 let g=`<line x1="0" x2="${W}" y1="${H}" y2="${H}" stroke="var(--line)"/>`;
 tot.forEach((v,i)=>{if(!v)return;const a=S.claude[i]/mx*(H-4),b=S.codex[i]/mx*(H-4),x=i*bw+1,gap=a&&b?1.5:0;g+=R(x,H-a,a,'claude',!b)+R(x,H-a-b,Math.max(0,b-gap),'codex',true)});
 $('chart').innerHTML=`<svg viewBox="0 0 ${W} ${H}" preserveAspectRatio="none" role="img" aria-label="最近60分钟每分钟token，峰值${k(mx)}">${g}</svg><div class="ax"><span>${hm(D.t0)}</span><span>峰值 ${k(mx===1?0:mx)}/分钟</span><span>现在</span></div><div id="tip"></div>`;
 const sv=$('chart').firstChild,t=$('tip');sv.onmousemove=e=>{const r=sv.getBoundingClientRect(),i=Math.max(0,Math.min(59,(e.clientX-r.left)/r.width*60|0));t.style.display='block';t.textContent=`${hm(D.t0+i*60)}  Claude ${k(S.claude[i])} · Codex ${k(S.codex[i])}`;t.style.left=Math.max(0,Math.min(r.width-t.offsetWidth,(i+.5)/60*r.width-t.offsetWidth/2))+'px'};sv.onmouseleave=()=>t.style.display='none'}
function saved(){const S=D.saved,E=D.early||{claude:[0,0,0],codex:[0,0,0]},m={claude:D.claude.save,codex:D.codex.save},src=['claude','codex'],sg=v=>(v<-.0005?'-':'')+usd(Math.abs(v));
 const tk=src.reduce((a,s)=>a+S[s][1]+S[s][2]+E[s][1],0),mo=src.reduce((a,s)=>a+S[s][3]+E[s][2],0),mm=m.claude+m.codex,T=D.total;
 return `<div class="tiles" style="margin-bottom:8px"><div><span>少处理 token</span><div>${tk<0?'-':''}${k(Math.abs(tk))}</div></div><div><span>自动省下</span><div>${sg(mo)}</div></div><div><span>${mm<-.0005?'模型比旗舰多花':'选模型省下'}</span><div>${usd(Math.abs(mm))}</div></div></div>
 <table><thead><tr><th></th><th>提前压缩</th><th>省</th><th>精简输出</th><th>省</th><th>选模型省</th></tr></thead><tbody>${src.map(s=>`<tr><td><span class="key" style="background:var(--${s})"></span>${NAME[s]}</td><td>${E[s][0]} 次</td><td>${sg(E[s][2])}</td><td>${S[s][0]} 次</td><td>${sg(S[s][3])}</td><td>${sg(m[s])}</td></tr>`).join('')}</tbody></table><p class="sub" style="margin-top:7px">${T?`从 ${esc(T.since)} 起累计自动省 ${sg(T.usd)}。`:''}${(x=>x?'今日额度约 '+x+'。':'')(['claude','codex'].filter(s=>D.share&&Math.abs(D.share[s])>=.05).map(s=>NAME[s]+' '+(D.share[s]>0?'少用 ':'多用 ')+Math.abs(D.share[s]).toFixed(1)+'%').join(' · '))}提前压缩已扣掉压缩本身和之后重读文件的花费，刚压缩完可能是负数，继续用才回本。金额按 API 标价折算；额度百分比按第三方实测权重估算。</p>`}
function rest(){const t=D.today;$('saved').innerHTML=saved();const vs=Object.entries(t.via).sort((a,b)=>b[1]-a[1]),vt=vs.reduce((a,x)=>a+x[1],0);$('via').textContent=vt?'金额来源：'+vs.map(x=>x[0]+' '+Math.round(x[1]/vt*100)+'%').join(' · '):'';
 const tl=[['折合金额',usd(t.usd)],['新输入',k(t.new)],['输出',k(t.out)],['缓存读取',k(t.cr)],['缓存命中',(t.cr+t.new?Math.round(t.cr/(t.cr+t.new)*100):0)+'%'],['请求数',t.n]];
 $('today').innerHTML=tl.map(x=>`<div><span>${x[0]}</span><div>${x[1]}</div></div>`).join('');
 const none='<tr><td>暂无</td></tr>',ky=s=>`<span class="key" style="background:var(--${s})" title="${NAME[s]}"></span>`,md=m=>esc(m.replace(/^claude-/,''));
 $('models').innerHTML=D.models.length?'<thead><tr><th>模型</th><th>请求</th><th>token</th><th>折合</th></tr></thead><tbody>'+D.models.map(m=>`<tr><td>${ky(m.src)}${md(m.model)}</td><td>${m.n}</td><td>${k(m.tok)}</td><td>${usd(m.usd)}</td></tr>`).join('')+'</tbody>':none;
 $('recent').innerHTML=D.recent.length?'<thead><tr><th>模型</th><th>来源</th><th>时间</th><th>新输入</th><th>缓存</th><th>输出</th><th>折合</th></tr></thead><tbody>'+D.recent.map(r=>`<tr title="${esc(r.proj)}"><td>${ky(r.src)}${md(r.model)}</td><td>${D.multi?esc(r.pc)+' ':''}${esc(r.via)}</td><td>${hm(r.ts)}</td><td>${k(r.new)}</td><td>${k(r.cr)}</td><td>${k(r.out)}</td><td>${usd(r.usd)}</td></tr>`).join('')+'</tbody>':none}
function tick(){if(!D)return;Q.innerHTML=['claude','codex'].map(s=>`<section class="card">${quota(s)}</section>`).join('');$('sess').innerHTML=sess();pcs();
 const l=Math.max(0,...D.sess.map(x=>x.ts));if(!off)$('ltxt').textContent=D.alone?'⚠ 连不上主机，只显示本机':l?'实时 · 最近活动 '+ago(now()-l):'实时 · 等待活动';
 const c=D.claude.five;document.title=(c&&!c.expired?Math.round(100-c.pct)+'% · ':'')+'额度监控'}
let VER='';const chk=()=>fetch('/ver').then(r=>r.ok?r.text():'').then(v=>{if(v&&VER&&v!==VER)location.reload();VER=v||VER}).catch(()=>{});
const es=new EventSource('/events');es.onopen=chk;
es.onmessage=e=>{const d=JSON.parse(e.data);if(!d.now)return;D=d;if(Date.now()/1000+skew<d.now-1||!got)skew=d.now-Date.now()/1000;got=1;off=0;$('dot').className='';tick();chart();rest()};
es.onerror=()=>{off=1;$('dot').className='off';$('ltxt').textContent='已断开，监控程序可能已关闭'};
setInterval(tick,1000);
if('documentPictureInPicture' in window){const b=$('pip');b.hidden=false;b.onclick=async()=>{if(documentPictureInPicture.window)return documentPictureInPicture.window.close();
 const w=await documentPictureInPicture.requestWindow({width:400,height:250});w.document.head.append(document.querySelector('style').cloneNode(true));w.document.body.className='pip';w.document.body.append(Q);b.textContent='收回小窗';
 w.addEventListener('pagehide',()=>{$('home').append(Q);b.textContent='置顶小窗'})}}
</script></body></html>
"""


MINI = r"""<!DOCTYPE html><html lang="zh-CN"><head><meta charset="utf-8"><title>额度小窗</title><link rel="icon" href="data:,"><style>
:root{color-scheme:light;--bg:#fbfbfa;--ink:#191919;--ink2:#666;--line:#e4e4e2;--claude:#f47230;--codex:#257de0;--tc:#fde3d6;--tx:#d9e8fb;--good:#006c10;--warn:#fbb315;--crit:#dc3c3d}
@media(prefers-color-scheme:dark){:root{color-scheme:dark;--bg:#191919;--ink:#efefef;--ink2:#9c9c9c;--line:#2f2f2f;--claude:#e76624;--codex:#338ced;--tc:#43261a;--tx:#1a2f47;--good:#3ecf5a}}
*{box-sizing:border-box;margin:0}html{background:var(--bg)}
body{background:var(--bg);color:var(--ink);font:12px/1.35 -apple-system,"PingFang SC",system-ui,sans-serif;padding:9px 12px 10px;cursor:default;user-select:none;-webkit-user-select:none;overflow:hidden;font-variant-numeric:tabular-nums}
.r{display:flex;justify-content:space-between;align-items:baseline;gap:8px;white-space:nowrap}.s{color:var(--ink2);font-size:11px}
.top{padding-right:18px;margin-bottom:7px}.top i{display:inline-block;width:6px;height:6px;border-radius:50%;background:var(--crit);margin-right:5px;vertical-align:1px}.top i.on{background:var(--good)}
.q{margin-bottom:8px}.q b{font-size:17px;font-weight:600;letter-spacing:-.01em}.q .n{font-weight:600;margin-right:6px}
.m{position:relative;height:5px;border-radius:3px;margin-top:3px}.m u{position:absolute;inset:0 auto 0 0;border-radius:3px}.m s{position:absolute;top:-2px;bottom:-2px;width:2px;background:var(--ink)}
.sv{border-top:1px solid var(--line);padding-top:7px}.sv b{font-size:17px;font-weight:600;color:var(--good)}.sv b.neg{color:var(--ink)}
.c{border-top:1px solid var(--line);margin-top:7px;padding-top:6px}.c span:first-child{overflow:hidden;text-overflow:ellipsis}.w{font-weight:600}
</style></head><body><div id="b"><div class="r top"><span><i></i>连接中…</span></div></div><script>
const esc=s=>String(s??'').replace(/[&<>"]/g,c=>({'&':'&amp;','<':'&lt;','>':'&gt;','"':'&quot;'}[c]));
const k=n=>{const a=Math.abs(n),t=a>=1e6?(a/1e6).toFixed(a>=1e7?1:2)+'M':a>=1e3?(a/1e3).toFixed(a>=1e4?0:1)+'k':String(Math.round(a));return (n<0?'-':'')+t};
const usd=n=>(n<-.005?'-$':'$')+Math.abs(n).toFixed(Math.abs(n)>=100?0:2);
const p2=n=>String(n).padStart(2,'0'),hm=t=>{const d=new Date(t*1000);return p2(d.getHours())+':'+p2(d.getMinutes())};
const left=s=>{s=Math.max(0,s);const d=s/86400|0,h=s%86400/3600|0,m=s%3600/60|0;return d?d+'天'+h+'时':h?h+'时'+m+'分':m+'分'};
let D=null,on=0,skew=0,H=0;
function quota(s,n){const o=D[s],w=o.five||o.week;if(!w)return '';const N=s=='claude'?'Claude':'Codex',gone=w.expired||(w.reset&&w.reset<=n),p=gone?0:w.pct,wk=o.week,wp=wk&&!(wk.expired||(wk.reset&&wk.reset<=n))?wk.pct:0;
 const bad=!gone&&(p>=100||(w.eta&&w.reset&&w.eta<w.reset)),c=p>=95?'crit':p>=D.quota_warn?'warn':s;
 const t=p>=100?'⚠ 已用完，'+hm(w.reset)+' 恢复':bad?'⚠ '+hm(w.eta)+' 用完':gone?'已重置':w.reset?left(w.reset-n)+'后重置':'';
 return `<div class="q"><div class="r"><span><span class="n">${N}</span><b>${Math.round(100-p)}%</b> <span class="s">${o.five?'5时剩余':'本周剩余'}</span></span><span class="s ${bad?'w':''}">${t}${o.five&&wk?' · 周 '+Math.round(100-wp)+'%':''}</span></div>${!gone&&n-w.ts>600?`<div class="s">⚠ 额度是 ${left(n-w.ts)}前的数据</div>`:''}<div class="m" style="background:var(--${s=='claude'?'tc':'tx'})"><u style="width:${Math.min(100,p)}%;background:var(--${c})"></u>${w.elapsed!=null&&!gone?`<s style="left:calc(${w.elapsed}% - 1px)"></s>`:''}</div></div>`}
function draw(){if(!D)return;const n=Date.now()/1000+skew,S=D.saved,E=D.early,a=['claude','codex'],tk=a.reduce((x,s)=>x+S[s][1]+S[s][2]+E[s][1],0),mo=a.reduce((x,s)=>x+S[s][3]+E[s][2],0),T=D.total,sh=['claude','codex'].filter(s=>D.share&&Math.abs(D.share[s])>=.05).map(s=>(s=='claude'?'Claude':'Codex')+' '+(D.share[s]>0?'少用 ':'多用 ')+Math.abs(D.share[s]).toFixed(1)+'%').join(' · ');
 const act=D.sess.filter(x=>n-x.ts<1800).sort((x,y)=>y.ctx-x.ctx)[0];
 document.getElementById('b').innerHTML=`<div class="r top"><span class="s"><i class="${on?'on':''}"></i>${on?(D.alone?'⚠ 只有本机':D.pcs.filter(p=>n-p.seen<30).length+' 台在线'):'已断开'}</span><span class="s">今日用量 ${usd(D.today.usd)}</span></div>${quota('claude',n)}${quota('codex',n)}
 <div class="sv"><div class="r"><span>今日节省 <b class="${mo<0?'neg':''}">${usd(mo)}</b></span><span><b class="${tk<0?'neg':''}">${k(tk)}</b> <span class="s">token</span></span></div><div class="r s"><span>累计 ${usd(T.usd)}</span><span>${k(T.tok)} token</span></div>${sh?`<div class="s">今日额度约 ${sh}</div>`:''}</div>
 ${act?`<div class="c r s"><span>${act.ctx>D.warn?'⚠ ':''}${esc(act.proj||'无项目')}${D.multi?' · '+esc(act.pc):''}</span><span class="${act.ctx>D.warn?'w':''}">上下文 ${k(act.ctx)}</span></div>`:''}`;
 const h=document.getElementById('b').offsetHeight+19;if(h!=H){H=h;try{webkit.messageHandlers.h.postMessage(h)}catch(e){}}}
let VER='';const chk=()=>fetch('/ver').then(r=>r.ok?r.text():'').then(v=>{if(v&&VER&&v!==VER)location.reload();VER=v||VER}).catch(()=>{});
const es=new EventSource('/events');es.onopen=chk;es.onmessage=e=>{const d=JSON.parse(e.data);if(!d.now||!d.early)return;D=d;skew=d.now-Date.now()/1000;on=1;draw()};es.onerror=()=>{on=0;draw()};setInterval(draw,1000);
</script></body></html>
"""

PAGE_VER = hashlib.sha256((PAGE + MINI).encode()).hexdigest()[:12]

OBJC = r"""
#import <Cocoa/Cocoa.h>
#import <WebKit/WebKit.h>
static NSString *python, *script;
static NSString *const kURL = @"http://127.0.0.1:8765/mini";

// 盖在网页上的透明层：拖动移动、双击打开完整窗口、右键菜单、右上角关闭
@interface Cover : NSView
@property NSButton *close;
@end
@implementation Cover
- (instancetype)initWithFrame:(NSRect)f {
    if ((self = [super initWithFrame:f])) {
        _close = [NSButton buttonWithTitle:@"✕" target:NSApp action:@selector(terminate:)];
        _close.bordered = NO; _close.font = [NSFont systemFontOfSize:10]; _close.contentTintColor = NSColor.secondaryLabelColor;
        _close.toolTip = @"关闭小窗"; _close.accessibilityLabel = @"关闭小窗";
        [self addSubview:_close];
    }
    return self;
}
- (void)layout { [super layout]; _close.frame = NSMakeRect(NSMaxX(self.bounds) - 24, NSMaxY(self.bounds) - 25, 20, 20); }
- (BOOL)acceptsFirstMouse:(NSEvent *)e { return YES; }
- (void)mouseDown:(NSEvent *)e { if (e.clickCount == 2) [self openFull]; else [self.window performWindowDragWithEvent:e]; }
- (void)openFull {
    NSTask *t = [NSTask new]; t.executableURL = [NSURL fileURLWithPath:python]; t.arguments = @[script, @"monitor"];
    [t launchAndReturnError:nil];
}
- (NSMenu *)menuForEvent:(NSEvent *)e {
    NSMenu *m = [NSMenu new];
    [m addItemWithTitle:@"打开完整窗口" action:@selector(openFull) keyEquivalent:@""].target = self;
    [m addItemWithTitle:@"关闭小窗" action:@selector(terminate:) keyEquivalent:@""].target = NSApp;
    return m;
}
@end

@interface App : NSObject <NSApplicationDelegate, WKNavigationDelegate, WKScriptMessageHandler>
@property NSPanel *panel;
@property WKWebView *web;
@end
@implementation App
- (void)load { [_web loadRequest:[NSURLRequest requestWithURL:[NSURL URLWithString:kURL]]]; }
- (void)retry { [self performSelector:@selector(load) withObject:nil afterDelay:5]; }
- (void)applicationDidFinishLaunching:(NSNotification *)n {
    NSRect r = NSMakeRect(0, 0, 288, 190);
    _panel = [[NSPanel alloc] initWithContentRect:r styleMask:NSWindowStyleMaskBorderless | NSWindowStyleMaskNonactivatingPanel
                                          backing:NSBackingStoreBuffered defer:NO];
    _panel.level = NSFloatingWindowLevel; _panel.hidesOnDeactivate = NO; _panel.opaque = NO; _panel.hasShadow = YES;
    _panel.backgroundColor = NSColor.clearColor; _panel.title = @"额度小窗";
    _panel.collectionBehavior = NSWindowCollectionBehaviorCanJoinAllSpaces | NSWindowCollectionBehaviorFullScreenAuxiliary | NSWindowCollectionBehaviorStationary;
    WKWebViewConfiguration *c = [WKWebViewConfiguration new];
    [c.userContentController addScriptMessageHandler:self name:@"h"];
    _web = [[WKWebView alloc] initWithFrame:r configuration:c];
    _web.navigationDelegate = self; _web.autoresizingMask = NSViewWidthSizable | NSViewHeightSizable;
    NSView *box = [[NSView alloc] initWithFrame:r]; box.wantsLayer = YES; box.layer.cornerRadius = 12; box.layer.masksToBounds = YES;
    box.layer.borderWidth = 0.5; box.layer.borderColor = [NSColor.grayColor colorWithAlphaComponent:0.5].CGColor;
    Cover *cover = [[Cover alloc] initWithFrame:r]; cover.autoresizingMask = NSViewWidthSizable | NSViewHeightSizable;
    [box addSubview:_web]; [box addSubview:cover]; _panel.contentView = box;
    BOOL ok = [_panel setFrameUsingName:@"QuotaMini"], seen = NO;
    for (NSScreen *s in NSScreen.screens) seen |= NSIntersectsRect(s.visibleFrame, _panel.frame);
    if (!ok || !seen) { NSRect v = NSScreen.mainScreen.visibleFrame; [_panel setFrameOrigin:NSMakePoint(NSMaxX(v) - 304, NSMaxY(v) - 206)]; }
    [_panel setFrameAutosaveName:@"QuotaMini"]; [_panel orderFrontRegardless]; [self load];
}
- (void)userContentController:(WKUserContentController *)u didReceiveScriptMessage:(WKScriptMessage *)m {
    if (![m.body isKindOfClass:NSNumber.class]) return;
    CGFloat h = [m.body doubleValue]; if (h < 60 || h > 500) return;
    NSRect f = _panel.frame; f.origin.y += f.size.height - h; f.size = NSMakeSize(288, h); [_panel setFrame:f display:YES];
}
- (void)webView:(WKWebView *)w didFailProvisionalNavigation:(WKNavigation *)n withError:(NSError *)e { [self retry]; }
- (void)webViewWebContentProcessDidTerminate:(WKWebView *)w { [self retry]; }
@end

int main(int argc, const char **argv) {
    @autoreleasepool {
        python = argc > 2 ? @(argv[1]) : @"/usr/bin/python3";
        script = argc > 2 ? @(argv[2]) : [NSHomeDirectory() stringByAppendingPathComponent:@".quota-saver/quota_saver.py"];
        NSApplication *app = NSApplication.sharedApplication; App *d = [App new];
        app.delegate = d; [app setActivationPolicy:NSApplicationActivationPolicyAccessory]; [app run];
    }
}
"""


# ---------- 安装 ----------
AGENT = """---
name: quota-runner
description: Runs tests, builds, linters and log searches and returns only the result that matters. Use proactively for any command expected to print a lot of output, and for locating things across many files. Not for editing code or making design decisions.
model: haiku
effort: low
tools: Bash, Read, Grep, Glob
---
Run what you were asked to run, then report briefly:
- pass or fail, with counts and the exit code
- for each distinct failure: name, file:line, and the exact error text
- for searches: file:line and one line of context each
Quote error text exactly. Never edit files. If the result is unclear or the command could not run, say so instead of guessing.
"""

# 与自带的搜索代理同名即可替换它；自带的跟随主会话用 Opus
EXPLORE = """---
name: Explore
description: Fast read-only search agent for finding files, searching code and answering questions about a codebase. Use it when answering means sweeping many files and only the conclusion is needed. Specify thoroughness - quick, medium, or very thorough. It locates code; it does not review, audit or change it.
model: haiku
disallowedTools: Edit, Write, NotebookEdit, Agent
omitClaudeMd: true
---
You are a read-only search agent. Never create, change or delete files, and never run commands that change state.
- Search first (grep, find, glob), then read only the line ranges you need. Issue independent searches together.
- Match the requested thoroughness: quick means a targeted lookup; very thorough means trying several locations and naming conventions.
- Report the conclusion with absolute file paths and line numbers, quoting only the lines that matter.
- Say plainly what you could not find or are unsure about. Never guess.
"""


def write_agents():
    """写入两个子代理；用户自己写的同名文件不动。返回写入的名字。"""
    d, done = os.path.join(CLAUDE, "agents"), []
    os.makedirs(d, exist_ok=True)
    mine = [AGENT, EXPLORE, AGENT.replace("effort: low\n", "")]
    for name, text in (("quota-runner", AGENT), ("Explore", EXPLORE)):
        p = os.path.join(d, name + ".md")
        if os.path.exists(p):
            with open(p, encoding="utf-8") as fp:
                if fp.read() not in mine:
                    continue
        with open(p, "w", encoding="utf-8") as fp:
            fp.write(text)
        done.append(name)
    return done



def strip_hooks(cfg):
    hooks = cfg.get("hooks") or {}
    for ev in list(hooks):
        groups = []
        for g in hooks[ev]:
            hs = [h for h in g.get("hooks", []) if TAG not in str(h.get("command", ""))]
            if hs or not g.get("hooks"):
                groups.append({**g, "hooks": hs})
        if groups:
            hooks[ev] = groups
        else:
            del hooks[ev]
    if not hooks:
        cfg.pop("hooks", None)


def edit_json(path, fn):
    cfg = {}
    if os.path.exists(path):
        try:
            with open(path, encoding="utf-8") as f:
                cfg = json.loads(f.read() or "{}")
        except ValueError:
            die(f"{path} 不是合法 JSON，未做任何修改。请先修好它再安装。")
        shutil.copy2(path, f"{path}.bak-{time.strftime('%Y%m%d-%H%M%S')}")
    fn(cfg)
    save(path, cfg)


def codex_limit(n):
    """在 config.toml 顶部写入 tool_output_token_limit；n 为 None 时删掉本工具写的那行。"""
    path = os.path.realpath(os.path.join(CODEX, "config.toml"))
    text = open(path, encoding="utf-8").read() if os.path.exists(path) else ""
    mine = re.compile(r"^tool_output_token_limit\s*=.*# quota_saver\.py\n", re.M)
    new = mine.sub("", text)
    if n:
        if re.search(r"^\s*tool_output_token_limit\s*=", new, re.M):
            say("Codex：config.toml 里已有 tool_output_token_limit，保留你的设置。")
            return
        new = f"tool_output_token_limit = {n}  # {TAG}\n" + new
    if new != text:
        if text:
            shutil.copy2(path, f"{path}.bak-{time.strftime('%Y%m%d-%H%M%S')}")
        with open(path, "w", encoding="utf-8") as f:
            f.write(new)
        say(f"Codex：单条工具输出上限 {'设为 ' + str(n) + ' token。' if n else '已移除。'}")


def cmd_install(a):
    os.makedirs(BASE, mode=0o700, exist_ok=True)
    if os.path.realpath(__file__) != os.path.realpath(SCRIPT):
        shutil.copyfile(__file__, SCRIPT)
    run = f"{shlex.quote(sys.executable)} {shlex.quote(SCRIPT)}"
    hook = {"type": "command", "command": run + " hook", "timeout": 10}
    did = False
    if os.path.isdir(CLAUDE):
        did, note = True, []

        def f(c):
            strip_hooks(c)
            h = c.setdefault("hooks", {})
            h.setdefault("PostToolUse", []).append({"matcher": "Bash", "hooks": [hook]})
            h.setdefault("UserPromptSubmit", []).append({"hooks": [hook]})
            if load(CONFIG, {}).get("opt"):
                for ev in ("PreCompact", "SessionStart"):
                    h.setdefault(ev, []).append({"hooks": [hook]})
            sl, user = c.get("statusLine"), load(CONFIG, {})
            mine = {"type": "command", "command": run + " statusline", "refreshInterval": 60}
            if not sl or TAG in str(sl):
                c["statusLine"] = mine
            elif a.wrap_statusline and sl.get("command"):
                save(CONFIG, {**user, "wrapped": sl})
                c["statusLine"] = {**sl, "command": mine["command"]}
                note.append("已保留你原来的状态栏样式，并在背后记录额度。")
            else:
                note.append("你已有自定义状态栏，未改动，所以监控窗口拿不到 Claude 额度百分比；加 --wrap-statusline 重装可解决，样式不变。")
        edit_json(os.path.join(CLAUDE, "settings.json"), f)
        if a.agents:
            note.append("已加 Haiku 子代理：" + "、".join(write_agents()) + "。")
        say("Claude Code：已安装。" + "".join(note) + "重新打开 Claude Code 生效。")
    if os.path.isdir(CODEX):
        did = True

        def f(c):
            strip_hooks(c)
            c.setdefault("hooks", {}).setdefault("UserPromptSubmit", []).append({"hooks": [hook]})
        edit_json(os.path.join(CODEX, "hooks.json"), f)
        say("Codex：已安装。打开 Codex 后输入 /hooks，审核并信任这条 hook 才会生效。")
        if a.codex_limit:
            codex_limit(a.codex_limit)
    if not did:
        die("没找到 ~/.claude 或 ~/.codex，请先运行一次 Claude Code 或 Codex。")
    say(f"实时监控：python3 {SCRIPT} monitor\n查看报告：python3 {SCRIPT} report")


def codex_compact(n):
    """在 config.toml 顶部写入提前压缩线；n 为 None 时删掉本工具写的那行。"""
    path = os.path.realpath(os.path.join(CODEX, "config.toml"))
    text = open(path, encoding="utf-8").read() if os.path.exists(path) else ""
    new = re.compile(r"^model_auto_compact_token_limit\s*=.*# quota_saver\.py\n", re.M).sub("", text)
    if n:
        if re.search(r"^\s*model_auto_compact_token_limit\s*=", new, re.M):
            say("Codex：已有 model_auto_compact_token_limit，保留你的设置。")
            return
        new = f"model_auto_compact_token_limit = {n}  # {TAG}\n" + new
    if new != text:
        if text:
            shutil.copy2(path, f"{path}.bak-{time.strftime('%Y%m%d-%H%M%S')}")
        with open(path, "w", encoding="utf-8") as f:
            f.write(new)
        say(f"Codex：{'上下文到 ' + human(n) + ' 就压缩' if n else '提前压缩已移除'}。")


IDLE = "CLAUDE_CODE_IDLE_COMPACT_MIN_TOKENS"


def cmd_optimize(a):
    if not os.path.exists(SCRIPT):
        die("请先运行 install。")
    c = load(CONFIG, {})
    old = c.get("opt") or {}
    opt = {}
    if os.path.isdir(CLAUDE):
        run = f"{shlex.quote(sys.executable)} {shlex.quote(SCRIPT)}"
        hook = {"type": "command", "command": run + " hook", "timeout": 10}

        def f(s):
            if not a.keep_claude_window:
                if s.get("autoCompactWindow") in (None, old.get("window")):
                    s["autoCompactWindow"] = opt["window"] = a.claude_window
                else:
                    say("Claude Code：已有 autoCompactWindow，保留你的设置。")
            env = s.setdefault("env", {})
            if env.get(IDLE) in (None, old.get("idle")):
                env[IDLE] = opt["idle"] = str(a.idle)
            for ev in ("PreCompact", "SessionStart"):
                g = s.setdefault("hooks", {}).setdefault(ev, [])
                if TAG not in json.dumps(g):
                    g.append({"hooks": [hook]})
        edit_json(os.path.join(CLAUDE, "settings.json"), f)
        say("Claude Code：" + (f"上下文到 {human(opt['window'])} 就压缩；" if opt.get("window") else "压缩线不变；")
              + f"闲置满 1 小时且超过 {human(a.idle)} 时先压缩。新开的会话生效。")
    if os.path.isdir(CODEX) and a.codex_window:
        codex_compact(a.codex_window)
    c.update(opt=opt, opt_since=c.get("opt_since") or time.time())
    save(CONFIG, c)


MINI_APP = os.path.join(BASE, "QuotaMini.app")
MINI_LABEL = LABEL + "-mini"
MINI_PLIST = os.path.join(HOME, "Library", "LaunchAgents", MINI_LABEL + ".plist")


def mini_off():
    subprocess.run(["launchctl", "bootout", f"gui/{os.getuid()}/{MINI_LABEL}"], capture_output=True, check=False)
    if os.path.exists(MINI_PLIST):
        os.unlink(MINI_PLIST)
    subprocess.run(["pkill", "-f", os.path.join(MINI_APP, "Contents/MacOS/QuotaMini")], check=False)


def cmd_mini(a):
    if sys.platform != "darwin":
        die("悬浮小窗只支持 macOS。")
    exe, ver = os.path.join(MINI_APP, "Contents", "MacOS", "QuotaMini"), os.path.join(BASE, "mini.version")
    code = page(OBJC, lang())
    want = hashlib.sha256(code.encode()).hexdigest()
    mini_off()
    if a.off:
        return say("悬浮小窗已关闭，登录时也不再打开。")
    if not os.path.exists(exe) or load(ver, None) != want:
        say("第一次使用，正在编译小窗（约十几秒）…", flush=True)
        os.makedirs(os.path.dirname(exe), exist_ok=True)
        with open(os.path.join(MINI_APP, "Contents", "Info.plist"), "wb") as f:
            plistlib.dump({"CFBundleIdentifier": MINI_LABEL, "CFBundleName": tr("额度小窗"), "CFBundleExecutable": "QuotaMini", "CFBundlePackageType": "APPL",
                           "CFBundleShortVersionString": "1.0", "LSUIElement": True, "NSHighResolutionCapable": True,
                           "NSAppTransportSecurity": {"NSAllowsLocalNetworking": True}}, f)
        with tempfile.TemporaryDirectory() as t:
            src = os.path.join(t, "main.m")
            with open(src, "w", encoding="utf-8") as f:
                f.write(code)
            r = subprocess.run(["xcrun", "clang", "-O2", "-fobjc-arc", "-framework", "Cocoa", "-framework", "WebKit", src, "-o", exe], capture_output=True, text=True, check=False)
        if r.returncode:
            die("编译失败（需要 Xcode 命令行工具，可运行 xcode-select --install）：\n" + r.stderr[-1500:])
        subprocess.run(["codesign", "--force", "-s", "-", MINI_APP], capture_output=True, check=False)
        save(ver, want)
    if a.login:
        os.makedirs(os.path.dirname(MINI_PLIST), exist_ok=True)
        with open(MINI_PLIST, "wb") as f:
            plistlib.dump({"Label": MINI_LABEL, "ProgramArguments": [exe, sys.executable, SCRIPT], "RunAtLoad": True, "ProcessType": "Interactive",
                           "LimitLoadToSessionType": "Aqua"}, f)
        for _ in range(5):
            r = subprocess.run(["launchctl", "bootstrap", f"gui/{os.getuid()}", MINI_PLIST], capture_output=True, text=True, check=False)
            if r.returncode == 0:
                return say("悬浮小窗已打开，以后登录会自动打开。")
            time.sleep(1)
        die(f"打开失败：{r.stderr.strip()}")
    subprocess.run(["open", MINI_APP, "--args", sys.executable, SCRIPT], check=False)
    say("悬浮小窗已打开。")


def cmd_uninstall():
    service(False)
    if sys.platform == "darwin":
        mini_off()
    user = load(CONFIG, {})
    opt = user.pop("opt", None) or {}
    user.pop("opt_since", None)
    save(CONFIG, user)
    p = os.path.join(CLAUDE, "settings.json")
    if os.path.exists(p):
        def f(c):
            strip_hooks(c)
            if opt.get("window") and c.get("autoCompactWindow") == opt["window"]:
                del c["autoCompactWindow"]
            if opt.get("idle") and (c.get("env") or {}).get(IDLE) == opt["idle"]:
                del c["env"][IDLE]
                if not c["env"]:
                    del c["env"]
            if TAG in str(c.get("statusLine", "")):
                user = load(CONFIG, {})
                if user.get("wrapped"):
                    c["statusLine"] = user.pop("wrapped")
                    save(CONFIG, user)
                else:
                    del c["statusLine"]
        edit_json(p, f)
    p = os.path.join(CODEX, "hooks.json")
    if os.path.exists(p):
        edit_json(p, strip_hooks)
    if os.path.exists(os.path.join(CODEX, "config.toml")):
        codex_limit(None)
        codex_compact(None)
    for name, text in (("quota-runner", AGENT), ("Explore", EXPLORE)):
        p = os.path.join(CLAUDE, "agents", name + ".md")
        if os.path.exists(p):
            with open(p, encoding="utf-8") as fp:
                same = fp.read() == text
            if same:                                           # 改过的留着
                os.remove(p)
    say(f"已卸载。统计数据还在 {BASE}，不需要可以自行删除。")


# ---------- 一条命令完成 / 多机 / 给 agent 用 ----------
def cmd_setup(a):
    """全部装好，不提问。可以重复运行：升级时再跑一次即可。"""
    if a.lang:
        os.makedirs(BASE, mode=0o700, exist_ok=True)
        save(CONFIG, {**load(CONFIG, {}), "lang": a.lang})
    key = a.key or (sys.stdin.readline().strip() if a.key_stdin else "")
    if a.join and not key:
        die("没有收到密钥。")
    cmd_install(argparse.Namespace(agents=True, codex_limit=4000, wrap_statusline=True))
    cmd_optimize(argparse.Namespace(claude_window=250000, keep_claude_window=False, idle=100000, codex_window=120000))
    if a.join:
        cmd_join(argparse.Namespace(host=a.join, key=key, name=a.name, no_open=a.no_open))
    elif a.hub:
        cmd_hub(argparse.Namespace(name=a.name, no_open=a.no_open))
    else:
        if a.name:
            save(CONFIG, {**load(CONFIG, {}), "machine": a.name})
        start_after_setup(not a.no_open)
    if sys.platform == "darwin" and not a.no_mini:
        if subprocess.run(["xcode-select", "-p"], capture_output=True, check=False).returncode:
            say("没有 Xcode 命令行工具，跳过悬浮小窗。需要时运行 xcode-select --install，再运行 mini --login。")
        else:
            try:
                cmd_mini(argparse.Namespace(off=False, login=True))
            except SystemExit as e:                            # 小窗装不上不影响其他功能
                say(str(e))
    if os.path.isdir(CODEX):
        say("\n全部完成。剩下只有一件事要你自己做：在 Codex 里输入 /hooks 信任提醒 hook（可选，不影响省额度）。")
    else:
        say("\n全部完成。")


def cmd_fleet(a):
    """把这台设为主机，再用你已有的 SSH 免密登录逐台安装。密钥走标准输入，不出现在命令行里。"""
    for h in a.hosts + [a.jump or "x"]:
        if not re.fullmatch(r"[\w.%+-]+(@[\w.:%-]+)?", h) or h.startswith("-"):
            die("地址不对：" + h)
    c = load(CONFIG, {})
    if not (c.get("is_hub") and c.get("key") and os.path.exists(SCRIPT)):
        cmd_setup(argparse.Namespace(lang=None, key=None, key_stdin=False, join=None, hub=True, name=None, no_open=True, no_mini=False))
        c = load(CONFIG, {})
    ssh = ["ssh", "-o", "BatchMode=yes", "-o", "ConnectTimeout=10"] + (["-J", a.jump] if a.jump else [])
    py = 'P=/usr/bin/python3; [ -x "$P" ] || P=python3; '
    with open(os.path.realpath(__file__), encoding="utf-8") as f:
        code = f.read()
    bad = 0
    for h in a.hosts:
        say(f"正在安装 {h}", flush=True)
        r = subprocess.run(ssh + [h, "umask 077; mkdir -p ~/.quota-saver && cat > ~/.quota-saver/quota_saver.py"], input=code, capture_output=True, text=True, check=False)
        if r.returncode == 0:
            r = subprocess.run(ssh + [h, f"{py}\"$P\" ~/.quota-saver/quota_saver.py setup --join {shlex.quote(','.join(x for x in addresses() if x))} --key-stdin --no-mini --no-open --lang {lang()}"],
                               input=c["key"] + "\n", capture_output=True, text=True, check=False)
        if r.returncode:
            bad += 1
            say(f"{h} 失败：{(r.stderr or r.stdout).strip()[-400:]}")
        else:
            say(f"已装好 {h}")
    for _ in range(20):
        s = snapshot()
        on = [p["name"] for p in s["pcs"] if s["now"] - p["seen"] < 30]
        if len(on) > len(a.hosts) - bad:
            break
        time.sleep(1)
    say("\n在线机器：" + "、".join(on))
    if len(on) <= len(a.hosts) - bad:
        say("还没连上的机器会自动重试；macOS 可能要在它的屏幕上允许一次“本地网络”。")
    sys.exit(1 if bad else 0)


def snapshot():
    """后台监控在运行就问它（含所有机器），否则现场读一遍本机日志。"""
    try:
        with urllib.request.build_opener(urllib.request.ProxyHandler({})).open("http://127.0.0.1:8765/json", timeout=3) as r:
            s = json.load(r)
            if s.get("now"):
                return s
    except (OSError, ValueError):
        pass
    e = Engine()
    e.scan()
    return e.build()


def cmd_status(a):
    s, out, low = snapshot(), {}, False
    for t in ([a.tool] if a.tool else ["claude", "codex"]):
        o = out[t] = {}
        for k, name in (("five", "five_hour"), ("week", "week")):
            w = s[t].get(k)
            if w:
                pct = 0 if w.get("expired") else w["pct"]
                o[name] = {"left_percent": round(100 - pct, 1), "resets_in_minutes": round((w["reset"] - s["now"]) / 60) if w.get("reset") and not w.get("expired") else None,
                           "runs_out_before_reset": bool(w.get("eta") and w.get("reset") and w["eta"] < w["reset"]), "data_age_minutes": round((s["now"] - w["ts"]) / 60)}
                low |= a.min is not None and 100 - pct < a.min
    auto = sum(p["susd"] for p in s["pcs"])
    if a.json:
        print(json.dumps({"quota": out, "today": {"usd_at_list_price": round(s["today"]["usd"], 2), "usd_saved_estimate": round(auto, 2),
                                                  "quota_saved_percent_estimate": {k: round(v, 1) for k, v in s["share"].items()}},
                          "machines": [{"name": p["name"], "online": s["now"] - p["seen"] < 30} for p in s["pcs"]],
                          "sessions_with_large_context": [{"project": x["proj"], "machine": x["pc"], "tool": x["src"], "context_tokens": x["ctx"]} for x in s["sess"] if x["ctx"] > s["warn"]],
                          "below_min": low}, ensure_ascii=False, indent=1))
    else:
        for t, o in out.items():
            five, week = o.get("five_hour"), o.get("week")
            txt = "，本周 ".join(([f"5 小时 {five['left_percent']:.0f}% 剩余"] if five else [""]) + ([f"{week['left_percent']:.0f}% 剩余"] if week else [])).lstrip("，")
            say(f"{t.capitalize()}: " + ((txt + ("，照这个速度会提前用完" if five and five["runs_out_before_reset"] else "")) if o else "还没有额度数据，用一次再看"))
        say(f"今天：折合 ${s['today']['usd']:.2f}，自动省 ~${auto:.2f}")
    sys.exit(3 if low else 0)


class Demo(Engine):
    """示例数据：不读任何日志，不联网。截图和试用都用它。"""

    def __init__(self):
        super().__init__()
        self.name, self.key, self.hub, self.is_hub = "demo", None, None, False

    def poll_codex(self):
        pass

    poll_claude = poll_codex

    def build(self):
        now, A, S, O = time.time(), "gpt-6.3-astra", "gpt-6.2-sol", "claude-opus-5-6"
        w = lambda pct, length, el, eta=None: {"pct": pct, "ts": now - 20, "reset": now + length * (1 - el), "elapsed": el * 100, "eta": now + eta if eta else None}
        T, E = tr("终端"), tr("编辑器")
        se = lambda pc, src, model, proj, ctx, ago, usd, eff, v, size, cache=None: {"pc": pc, "src": src, "model": model, "proj": proj, "ctx": ctx, "ts": now - ago, "usd": usd,
                                                                                    "effort": eff, "via": v, "size": size, **({"cache": now + cache} if cache else {})}
        rq = lambda ago, src, model, v, pc, new, cr, out, usd: {"ts": now - ago, "src": src, "model": model, "via": v, "proj": "", "pc": pc, "new": new, "cr": cr, "out": out, "usd": usd}
        wave = lambda a, b, c: [int(a * max(0, ((i * b + c) % 11) - 3) * (1 + (i % 5) / 4)) for i in range(60)]
        return {
            "now": now, "warn": 150000, "quota_warn": 80, "multi": True, "t0": (int(now // 60) - 59) * 60, "series": {"claude": wave(900, 7, 2), "codex": wave(1500, 5, 1)},
            "claude": {"found": True, "five": w(38, 18000, .55, 11400), "week": w(29, 604800, .41, 700000), "save": 0.0},
            "codex": {"found": True, "five": w(44, 18000, .62, 9900), "week": w(35, 604800, .47, 600000), "save": 3.9},
            "sess": [se("laptop", "codex", A, "web-app", 96400, 4, 6.42, "high", T, 272000), se("desktop", "claude", O, "api-server", 128000, 38, 4.87, "medium", T, 1000000, 3400),
                     se("linux-box", "codex", S, "data-jobs", 41200, 260, .74, "medium", E, 272000)],
            "saved": {"claude": [14, 61000, 1900000, .41], "codex": [23, 148000, 2900000, 1.27]}, "early": {"claude": [3, 11400000, 2.28], "codex": [9, 19800000, 7.31]},
            "share": {"claude": 8.7, "codex": 17.6}, "total": {"tok": 164000000, "usd": 51.36, "since": datetime.fromtimestamp(now - 5 * 86400).strftime("%Y-%m-%d")},
            "pcs": [{"name": "laptop", "seen": now, "n": 512, "tok": 3100000, "usd": 36.20, "last": now - 4, "stok": 17800000, "susd": 5.94},
                    {"name": "desktop", "seen": now, "n": 398, "tok": 2300000, "usd": 27.95, "last": now - 38, "stok": 13700000, "susd": 3.61},
                    {"name": "linux-box", "seen": now, "n": 187, "tok": 700000, "usd": 5.35, "last": now - 260, "stok": 4709000, "susd": 1.72}],
            "today": {"cr": 118000000, "out": 640000, "new": 5460000, "n": 1097, "usd": 69.50, "via": {T: 58.4, E: 11.1}},
            "models": [{"src": "codex", "model": A, "n": 534, "tok": 2900000, "usd": 38.10}, {"src": "claude", "model": O, "n": 376, "tok": 2500000, "usd": 30.05},
                       {"src": "codex", "model": S, "n": 121, "tok": 480000, "usd": 1.30}, {"src": "claude", "model": "claude-haiku-5-5", "n": 66, "tok": 220000, "usd": .05}],
            "recent": [rq(4, "codex", A, T, "laptop", 1800, 94600, 420, .069), rq(38, "claude", O, T, "desktop", 2400, 125600, 610, .057), rq(61, "codex", A, T, "laptop", 3100, 91500, 280, .073),
                       rq(97, "claude", "claude-haiku-5-5", T, "desktop", 5200, 18400, 350, .001), rq(260, "codex", S, E, "linux-box", 2100, 39100, 510, .013)]}

    def loop(self):
        while True:
            self.publish(json.dumps(self.build(), ensure_ascii=False))
            time.sleep(5)


def main():
    ap = Parser(prog="quota_saver.py", description="Claude Code / Codex 本地预处理与用量统计")
    sp = ap.add_subparsers(dest="cmd", required=True)
    p = sp.add_parser("setup", help="一条命令全部装好（推荐）")
    p.add_argument("--hub", action="store_true", help="同时设为多机主机")
    p.add_argument("--join", metavar="HOST", help="同时加入这台主机；密钥用 --key 或从标准输入传入")
    p.add_argument("--key", help="主机的密钥")
    p.add_argument("--key-stdin", action="store_true", help="从标准输入读取密钥，避免留在命令历史里")
    p.add_argument("--name", help="窗口里显示的机器名")
    p.add_argument("--lang", choices=["en", "zh"], help="界面语言")
    p.add_argument("--no-mini", action="store_true", help="不装悬浮小窗")
    p.add_argument("--no-open", action="store_true", help="装完不打开窗口")
    p = sp.add_parser("fleet", help="通过 SSH 给其他机器全部装好，并汇总到本机")
    p.add_argument("hosts", nargs="+", metavar="user@host")
    p.add_argument("--jump", metavar="user@host", help="经过这台机器跳转")
    p = sp.add_parser("status", help="剩余额度")
    p.add_argument("--json", action="store_true", help="输出 JSON，给脚本和 agent 用")
    p.add_argument("--min", type=float, metavar="N", help="剩余不足百分之 N 时以退出码 3 结束")
    p.add_argument("--tool", choices=["claude", "codex"], help="只看其中一个")
    p = sp.add_parser("demo", help="用示例数据打开监控窗口，不安装任何东西")
    p.add_argument("--port", type=int, default=8799)
    p.add_argument("--no-open", action="store_true", help="只启动服务，不自动开窗口")
    p = sp.add_parser("install", help="安装")
    p.add_argument("--agents", action="store_true", help="加两个 Haiku 子代理：跑测试/查日志、搜索代码")
    p.add_argument("--codex-limit", type=int, metavar="N", help="Codex 单条工具输出 token 上限，如 4000")
    p.add_argument("--wrap-statusline", action="store_true", help="已有自定义状态栏时：保留样式，同时记录额度")
    p = sp.add_parser("monitor", help="实时监控窗口")
    p.add_argument("--port", type=int, default=8765)
    p.add_argument("--no-open", action="store_true", help="只启动服务，不自动开窗口")
    p = sp.add_parser("hub", help="多机：把这台设为主机")
    p.add_argument("--name", help="窗口里显示的机器名")
    p.add_argument("--no-open", action="store_true", help="装完不打开窗口")
    p = sp.add_parser("join", help="多机：加入主机")
    p.add_argument("host")
    p.add_argument("key")
    p.add_argument("--name", help="窗口里显示的机器名")
    p.add_argument("--no-open", action="store_true", help="装完不打开窗口")
    p = sp.add_parser("service", help="后台自动运行：on / off")
    p.add_argument("state", choices=["on", "off"])
    p = sp.add_parser("report", help="本机用量与节省报告")
    p.add_argument("--days", type=int, default=7)
    p = sp.add_parser("optimize", help="提前压缩上下文等省 token 设置")
    p.add_argument("--claude-window", type=int, default=250000, help="Claude Code 压缩线，默认 250000")
    p.add_argument("--keep-claude-window", action="store_true", help="不改 Claude Code 的压缩线")
    p.add_argument("--idle", type=int, default=100000, help="闲置满 1 小时时，超过多少 token 先压缩")
    p.add_argument("--codex-window", type=int, default=120000, help="Codex 压缩线，默认 120000；0 为不改")
    p = sp.add_parser("mini", help="悬浮小窗")
    p.add_argument("--login", action="store_true", help="登录后自动打开")
    p.add_argument("--off", action="store_true", help="关闭并取消自动打开")
    for c in ("uninstall", "hook", "statusline"):
        sp.add_parser(c)
    a = ap.parse_args()
    {"setup": lambda: cmd_setup(a), "fleet": lambda: cmd_fleet(a), "status": lambda: cmd_status(a),
     "demo": lambda: cmd_monitor(argparse.Namespace(port=a.port, no_open=a.no_open, demo=True)), "install": lambda: cmd_install(a), "monitor": lambda: cmd_monitor(a), "hub": lambda: cmd_hub(a),
     "join": lambda: cmd_join(a), "service": lambda: service(a.state == "on"), "report": lambda: cmd_report(a.days), "uninstall": cmd_uninstall, "optimize": lambda: cmd_optimize(a), "mini": lambda: cmd_mini(a),
     "hook": cmd_hook, "statusline": cmd_statusline}[a.cmd]()


if __name__ == "__main__":
    main()
