<div align="center">

# quota-saver

**作業が終わる前に 5 時間の上限に達していませんか。もっと長く使えるようにします。**

Codex（GPT-6.3-Astra など）と Claude Code に対応。コマンド 1 つで全マシンに導入でき、プロキシは使いません。

[English](../README.md) · [简体中文](README.zh-CN.md) · **日本語** · [한국어](README.ko.md) · [Español](README.es.md) · [Français](README.fr.md) · [Deutsch](README.de.md) · [Português](README.pt-BR.md)

<img src="images/hero-en.png" alt="quota-saver (サンプルデータ)" width="860">

</div>

## Astra の上限がすぐに尽きる理由

リクエストのたびに、会話全体がもう一度送られます。エージェントが読んだファイルも、出力したテストログもすべて含まれます。

[Codex の公式レート](https://help.openai.com/en/articles/20001106-codex-rate-card)では、GPT-6.3 Astra のキャッシュ済み入力は 100 万トークンあたり 10 クレジットです。コンテキストが 24 万トークンなら、**モデルが 1 文字も書かないうちに、1 リクエストで約 2.4 クレジット**かかります。エージェントは半日で数百回リクエストすることもありますが、Codex の既定では約 24.5 万トークンまで圧縮されません。

quota-saver はコンテキストを自動で小さく保ち、節約できた量を表示します。

## インストール

```bash
curl -fsSL https://raw.githubusercontent.com/mcndvf/quota-saver/main/install.sh | bash
```

先に画面だけ見たい場合は、サンプルデータで監視画面を開けます。何もインストールされません。

```bash
git clone https://github.com/mcndvf/quota-saver && python3 quota-saver/quota_saver.py demo
```

エージェントに任せることもできます。Codex か Claude Code に次の文を貼り付けてください。

> https://raw.githubusercontent.com/mcndvf/quota-saver/main/AGENTS.md を読み、quota-saver が何を変更するか説明してから、このマシンに設定してください。

## できること

| | |
|---|---|
| **早めの圧縮** | Codex は 12 万、Claude Code は 25 万トークンで圧縮し、毎回送る古い内容を減らします。 |
| **ツール出力の短縮** | 長いテストログやビルドログを短くしてからコンテキストに入れます。Claude Code ではエラー行を残します。 |
| **安価なサブエージェント** | Claude Code では、コード検索やテスト実行を Haiku に任せられます。 |
| **ペース警告** | 今の速さだと何時に使い切るかを事前に知らせます。 |
| **全マシンを集計** | 上限はアカウント単位なので、すべての Mac と Linux の使用量を 1 つの画面にまとめます。 |
| **正直な計算** | 圧縮やファイルの再読み込みにかかった分も差し引きます。元が取れていない間はマイナスで表示します。 |

<div align="center"><img src="images/mini-en.png" alt="サンプルデータ" width="500"><br><sub>macOS のフローティングウィンドウ。作業中も常に手前に表示されます。サンプルデータ。</sub></div>

## どれくらい節約できるか

セッションの長さによります。約 45 日分の実際のログで、既定の設定と比べて試算しました。

|  | 節約できる上限の推定 |
|---|---|
| Codex、長いセッションが多いマシン | 19–23% |
| Codex、短いセッションが多いマシン | 約 4% |
| Claude Code | 8–12% |

過去のログからの推定値で、対照実験でも保証でもありません。自分の数字は監視画面で確認できます。小さなタスクごとに新しいセッションを始めている場合、効果は小さめです。

## すべてのマシンに導入

鍵認証で `ssh` できるマシンなら、いちばんよく見るマシンで次を実行します。

```bash
python3 ~/.quota-saver/quota_saver.py fleet me@desktop me@linux-box
```

各マシンにインストールして接続し、オンラインかどうかを確認します。踏み台が必要なら `--jump me@gateway` を付けてください。

## スクリプトとエージェント向け

```bash
python3 ~/.quota-saver/quota_saver.py status --json
```

```bash
python3 ~/.quota-saver/quota_saver.py status --tool codex --min 20
```

残りが 20% を下回ると終了コード 3 で終わるので、大きなジョブを後回しにできます。詳しくは [AGENTS.md](../AGENTS.md) をご覧ください。

## 変更内容とアンインストール

Claude Code と Codex の設定を変更し（事前にバックアップし、自分で設定した値は残します）、サブエージェント 2 つとバックグラウンドサービスを追加します。[全項目](../README.md#what-it-changes)。元に戻すには：

```bash
python3 ~/.quota-saver/quota_saver.py uninstall
```

## プライバシー

- ログイン情報を読み取ったり転送したりしません。残量は Codex と Claude Code 自身が取得します。
- テレメトリも独自サーバーもありません。監視画面は自分のマシンでしか開けません。
- マシン間では、トークン数、モデル名、プロジェクトのフォルダー名だけを LAN 内でやり取りします。会話は送りません。署名はしますが**暗号化はしない**ため、信頼できるネットワークで使ってください。

## 知っておくこと

- 早く圧縮すると、エージェントは早い段階から要約をもとに作業します。長いタスクで細部を忘れるなら `optimize --codex-window 180000` で上げてください。
- Codex のリマインダー用フックは `/hooks` で一度だけ承認が必要です。承認しなくても節約は機能します。
- macOS と Linux に対応。Windows は非対応、WSL は未検証です。

独立したプロジェクトで、OpenAI や Anthropic とは関係ありません。[MIT ライセンス](../LICENSE)。issue と PR を歓迎します。

**上限に当たらずに半日乗り切れたら、⭐ を付けてもらえると他の人にも届きます。**
