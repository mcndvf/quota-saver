<div align="center">

# quota-saver

**5 小时额度总是不够用？让它撑得更久。**

支持 Codex（GPT-6.3-Astra 等）和 Claude Code。一条命令装好，覆盖你所有的电脑，不走代理。

[English](../README.md) · **简体中文** · [日本語](README.ja.md) · [한국어](README.ko.md) · [Español](README.es.md) · [Français](README.fr.md) · [Deutsch](README.de.md) · [Português](README.pt-BR.md)

<img src="images/hero-zh.png" alt="quota-saver (图中为示例数据)" width="860">

</div>

## 为什么 Astra 的额度掉得这么快

每次请求都会把整个对话重新发一遍，包括 agent 读过的每个文件、打印过的每段测试日志。

按 [Codex 官方费率](https://help.openai.com/en/articles/20001106-codex-rate-card)，GPT-6.3 Astra 每百万缓存输入 token 收 10 credits。上下文有 24 万 token 时，**模型一个字还没写，每次请求就已经花掉约 2.4 credits**。agent 一个下午可能发出几百次请求，而 Codex 默认要到约 24.5 万 token 才压缩。

quota-saver 会自动把上下文控制得更小，并告诉你省了多少。

## 安装

```bash
curl -fsSL https://raw.githubusercontent.com/mcndvf/quota-saver/main/install.sh | bash
```

想先看看效果？下面的命令用示例数据打开监控窗口，不安装任何东西：

```bash
git clone https://github.com/mcndvf/quota-saver && python3 quota-saver/quota_saver.py demo
```

也可以交给你的 agent，把这段话粘贴到 Codex 或 Claude Code：

> 阅读 https://raw.githubusercontent.com/mcndvf/quota-saver/main/AGENTS.md，告诉我 quota-saver 会改动什么，然后在这台机器上装好。

## 你会得到什么

| | |
|---|---|
| **更早压缩** | Codex 到 12 万 token、Claude Code 到 25 万 token 就压缩，每次请求少带旧内容。 |
| **精简工具输出** | 冗长的测试和构建日志先精简再进入上下文；在 Claude Code 里会保留报错行。 |
| **便宜的帮手** | 在 Claude Code 里，搜索代码和跑测试可以交给 Haiku 子代理。 |
| **用量预警** | 按现在的速度会在几点用完，提前告诉你。 |
| **所有机器汇总** | 额度是整个账号共用的，所以每台 Mac 和 Linux 的用量都加在同一个窗口里。 |
| **如实算账** | 压缩本身和重新读文件的花费都会扣掉；还没回本时，你会看到负数。 |

<div align="center"><img src="images/mini-zh.png" alt="图中为示例数据" width="500"><br><sub>macOS 悬浮小窗，工作时始终在最前面。图中为示例数据。</sub></div>

## 能省多少

取决于你的会话有多长。我们用约 45 天的真实日志，和默认设置做了对比推算：

|  | 预计少用的额度 |
|---|---|
| Codex，长会话较多的机器 | 19–23% |
| Codex，短会话较多的机器 | 约 4% |
| Claude Code | 8–12% |

这是用历史日志推算的估计值，不是对照实验，也不是承诺。你自己的数字可以在监控窗口里看到。如果你本来就习惯每个小任务都新开会话，能省的不多。

## 所有电脑一起装

只要你已经能用密钥 `ssh` 登录它们，在你最常看的那台上运行：

```bash
python3 ~/.quota-saver/quota_saver.py fleet me@desktop me@linux-box
```

它会逐台安装、连接，并检查是否在线。需要经过另一台机器跳转时，加上 `--jump me@gateway`。

## 给脚本和 agent 用

```bash
python3 ~/.quota-saver/quota_saver.py status --json
```

```bash
python3 ~/.quota-saver/quota_saver.py status --tool codex --min 20
```

剩余额度不足 20% 时，下面的命令以退出码 3 结束，脚本可以据此推迟大任务。其余用法见 [AGENTS.md](../AGENTS.md)。

## 改动与卸载

会修改 Claude Code 和 Codex 的设置（修改前自动备份，你自己设过的值会保留），并添加两个子代理和一个后台服务。[完整清单](../README.md#what-it-changes)。全部还原：

```bash
python3 ~/.quota-saver/quota_saver.py uninstall
```

## 隐私

- 不读取、不转发你的登录信息；额度由 Codex 和 Claude Code 自己查询。
- 没有遥测，也没有我们的服务器。监控页面只能在本机打开。
- 多台机器之间只在局域网内交换 token 数、模型名和项目文件夹名，不传对话内容。消息用密钥签名，但**没有加密**，请在可信的网络里使用。

## 使用须知

- 更早压缩意味着 agent 会更早依靠摘要工作。如果长任务里它忘了细节，可以调高：`optimize --codex-window 180000`。
- Codex 的提醒 hook 需要你在 `/hooks` 里信任一次；不信任也不影响省额度。
- 支持 macOS 和 Linux，不支持 Windows，WSL 未测试。

独立项目，与 OpenAI、Anthropic 无关。[MIT 许可证](../LICENSE)。欢迎提交 issue 和 PR，尤其欢迎分享你自己使用前后的数据。

**如果它帮你多撑了一个下午，点个 ⭐ 能让更多人看到它。**
