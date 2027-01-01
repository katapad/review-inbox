# インストールと設定の詳しい手順

コマンドは、[README](../README.md) の `npx skills add` で Claude Code に入れたときのパス `~/.claude/skills/review-inbox` で書いている。Codex だけに入れたときは `~/.agents/skills/review-inbox` に、下の git clone で入れたときは clone したフォルダに読み替える。

## git clone で入れる

スキルを手元で書き換えるときは、`npx` の代わりに git clone で入れる。スキルのフォルダからリンクを張るので、`git pull` だけでスキルが更新される。

```sh
git clone https://github.com/katapad/review-inbox.git ~/review-inbox
mkdir -p ~/.claude/skills && ln -s ~/review-inbox ~/.claude/skills/review-inbox
python3 ~/review-inbox/scripts/setup.py
```

Codex では、2 行目の 2 か所の `~/.claude/skills` を `~/.agents/skills` に変える。

## 動作環境

| 機能 | 必要な環境 |
|---|---|
| 質問箱の配信と答えの保存 | Python 3。サーバー `assets/serve.py` は標準ライブラリだけで動く |
| スキルを入れる | `npx skills add` で入れるときは Node.js。git clone で入れるときは git |
| 付属のスクリプト | Python 3 と、macOS か Linux。ファイルのロックに `fcntl`、動いているサーバーを探すのに `lsof` を使う |
| エージェントへの通知 | 通知先として、Orca のターミナル・チャット・ボット、tmux、cmux のどれか。ほかの環境では、通知の文を受け取るコマンドを指定する |
| Mac の通知、ポータル、サーバーの自動再起動 | macOS。ポータルと、Mac の通知から質問箱を開くのには Google Chrome が必要。通知をクリックして開くには terminal-notifier も必要 |
| スマホから質問箱を開く | デフォルトでは、Tailscale でつないだ端末からだけ開ける。サーバーを環境変数 `REVIEW_HUB_ALLOW_LAN=1` で起動すると、同じ LAN の端末からも開ける |

作者が動作を確認している OS は macOS だけである。

## hook

hook は、セッションの開始や返事の終わりなど、決まったときにエージェントが実行するコマンドである。`python3 ~/.claude/skills/review-inbox/scripts/setup.py` は、この PC に設定フォルダがあるエージェントだけに hook を登録する。同じ hook を重ねて登録せず、ほかのツールが登録した hook も変えないので、何度実行してもよい。

設定ファイルを書き換えずに登録する hook を表示するには `python3 ~/.claude/skills/review-inbox/scripts/setup.py --dry-run`、登録を解除するには `python3 ~/.claude/skills/review-inbox/scripts/setup.py --remove` を実行する。

| hook | 動作 | 登録するエージェント |
|---|---|---|
| `answerhook.py` | セッションが始まったときと、依頼者がメッセージを送ったときに、まだ読んでいない答えをエージェントに渡す。通知先が古いままなら、現在のターミナルやチャットに登録し直す | Claude Code、Codex |
| `askhook.py` | 質問箱がある案件で、エージェントがカードを使わずにチャットで質問しようとしたら、その返事を止めて、質問箱にカードを足させる | Claude Code、Antigravity |
| `pagehook.py` | エージェントが、未回答のカードを「片付けたカード」の欄に書いたら、止めて書き直させる | Claude Code |

登録した hook は、新しいセッションから有効になる。手動で登録する例は、[inbox.md](inbox.md) の「hook の登録」にある。

### Codex

Codex では、さらに次の 2 つが必要になる。Codex のセッションに答えが渡るかは、作者の環境ではまだ確認していない。

1. `~/.codex/config.toml` の `[features]` に `hooks = true` を書く。
2. Codex を開き、登録した hook の内容を見て、実行を許可する。許可するまで、Codex は hook を実行しない。

### Antigravity

Antigravity には `askhook.py` だけを登録する。設定ファイルに、`setup.py` を実行したスキルのフォルダのパスが書かれるので、Antigravity にスキルを入れなくてもこの hook は動く。止められたあとに Antigravity が質問箱へカードを足せるかは、作者の環境では確認していない。

## 通知先が登録されていないとき

エージェントは、カードを足すときに、作業中のターミナルやチャットを通知先として登録する。登録が無いと、ページの上端のツールバーに「通知先が登録されていません。」と出て、答えてもエージェントには通知が届かない。そのときは、エージェントのチャットで「質問箱を見て」と伝える。登録の手順は [references/agents.md](../references/agents.md) にある。

## macOS 向けの機能

### ポータル

ポータルは、この PC の質問箱と案の一覧を、1 つのウィンドウにまとめて見るページである。左の列に各ページと未回答の件数が並ぶ。`⌘1`〜`⌘9` で上から 9 件までを切り替え、`⌘\` で左の列を開閉する。左の列の一番上の「全案件」か `⌘0` で、全部の案件の作業を 1 つの表で見られる。表には、未回答のカードのほかに、GitHub の Issue と PR、PR を出していない作業ツリーが並ぶ。GitHub を読むには `gh` コマンドのログインが必要で、作業中のエージェントは Orca を使っている PC でだけ出る。表の見方と設定は [inbox.md](inbox.md) の「「全案件」の表」にある。

```sh
python3 ~/.claude/skills/review-inbox/scripts/portal.py open
```

下の「サーバーの自動再起動」の対象に入っている質問箱は、止まっていても並び、「停止中」と出る。デモとテストの一時フォルダの質問箱は並ばない。Chrome のメニューの「キャスト、保存、共有」から、ポータルをアプリとしてインストールできる。そのアプリが Dock や `⌘Tab` に出るか、Mac の通知から開くかは、作者の環境ではまだ確認していない。詳しくは [inbox.md](inbox.md) の「全部の質問箱を 1 つのウィンドウで見る」にある。

### Mac の通知

質問箱に「報告だけ」以外のカードが増え終わると、10 秒ほどで Mac の通知が出る。エージェントに通知してから 5 分たっても答えが読まれていないときと、棚上げの戻す日が来て、未回答のカードがある話題が戻ったときにも出る。通知をクリックして開くには、terminal-notifier を入れて、システム設定の「通知」で許可する。terminal-notifier が無ければ osascript で通知を出すが、クリックしても開かない。

```sh
brew install terminal-notifier
```

通知をクリックすると、ポータルが動いていて左の列にその質問箱があれば、ポータルがその質問箱に切り替わる。それ以外のときは、Chrome でその質問箱のタブを前面に出し、無ければ新しいタブで開く。

### サーバーの自動再起動

```sh
python3 ~/.claude/skills/review-inbox/scripts/keepalive.py install
```

launchd がログイン時と 1 分ごとに質問箱のサーバーを確認し、止まっていれば同じポートで起動し直す。`portal.py start` か `portal.py open` で起動したポータルも、止まったら起動し直す。

動いている質問箱は、1 分以内に自動で再起動の対象に入る。デモとテストの一時フォルダの質問箱は入らない。案件が終わったら、次のコマンドで対象から外す。外すとサーバーも止まる。

```sh
python3 ~/.claude/skills/review-inbox/scripts/keepalive.py remove <質問箱のフォルダ>
```

自動再起動をやめるときは、`python3 ~/.claude/skills/review-inbox/scripts/keepalive.py uninstall` を実行する。

## アップデート

質問箱は、配信用のファイル `review-hub.js`・`review-hub.css`・`theme.css`・`serve.py` を、それぞれの `_review/` にコピーして持つ。そのため、すでに作ってある質問箱は、`npx skills update` や `git pull` でスキルを更新しただけでは古いままになる。

`python3 ~/.claude/skills/review-inbox/scripts/upgrade.py` は、この PC で動いている質問箱を探し、内容が違うファイルだけを上書きする。対象を先に確認するには `--dry-run` を付ける。変更前のファイルは `<ファイル>.bak-<日時>` に残し、`serve.py` を更新したときはサーバーを起動し直す。更新後は、開いている質問箱をリロードする。

- `theme.css` は、スキルに入っている見た目「キーとランプ」「余白」を基にしていれば、最新の内容で上書きする。色だけを書き換えた場合も上書きされるので、必要なら `.bak-<日時>` から戻す。独自に作った `theme.css` は上書きしない。判定には、`--b-` か `--c-` で始まる CSS 変数を含むかを使う
- 止まっている質問箱は、`python3 ~/.claude/skills/review-inbox/scripts/upgrade.py <質問箱のフォルダ>` のようにフォルダを指定して更新する。このときはファイルを上書きするだけで、サーバーは起動しない
