# review-inbox

Claude Code や Codex が、判断してほしいことをカードにして 1 つの Web ページに並べるスキル。このページを質問箱と呼ぶ。ブラウザでカードのボタンを押して答えると、答えが自動で保存され、エージェントに通知される。

<picture>
  <source media="(prefers-color-scheme: dark)" srcset="docs/images/inbox-dark.png">
  <img alt="質問箱の画面。選択肢 A・B・「ほか」から 1 つを選ぶカードが表示されている" src="docs/images/inbox-light.png">
</picture>

## 特徴

- **4 つの型のカード**: デザイン案を選ぶ、選択肢から決める、マージや push の許可を出す、作業の報告を見る
- **答えがエージェントに届く**: Orca・tmux・cmux などのターミナルやチャットに自動で通知する
- **カードから聞き返せる**: 分からないことがあれば、「聞きたい」からエージェントに確認できる
- **デザイン案を見比べる**: 1 案ずつ全画面で見るほか、2〜4 案を横に並べて比べられる。画面写真にピンを立ててコメントを書ける
- **キーボードで操作できる**: J と K でカードを選び、数字キーで答える
- **ポータルで案件を切り替える**: macOS では、全部の質問箱を 1 つのウィンドウにまとめ、未回答のカード・GitHub の Issue と PR・止まっている作業を、全部の案件から 1 つの表に集めて見られる
- **話題を棚上げする**: いまは決めない話題を、理由と戻す日を付けて未回答から外せる

| 1 案ずつ見る画面 | 並べて比べる画面 |
|---|---|
| <picture><source media="(prefers-color-scheme: dark)" srcset="docs/images/view-dark.png"><img alt="1 案ずつ見る画面。画面写真に番号つきのピンが 2 つ立っている" src="docs/images/view-light.png"></picture> | <picture><source media="(prefers-color-scheme: dark)" srcset="docs/images/compare-dark.png"><img alt="3 つの案を横に並べて比べる画面" src="docs/images/compare-light.png"></picture> |

## インストール

macOS か Linux で、Node.js と Python 3 を使う。まず `npx` でスキルを入れる。実行すると、入れるエージェントを選ぶ画面が出る。`-g` を付けないと、いま開いているフォルダの中に入る。

```sh
npx skills add katapad/review-inbox -g
```

続けて hook を登録する。この README のコマンドは、Claude Code に入れたときのパスで書いている。Codex だけに入れたときは、`~/.claude/skills/review-inbox` を `~/.agents/skills/review-inbox` に読み替える。

```sh
python3 ~/.claude/skills/review-inbox/scripts/setup.py
```

hook を登録すると、未読の答えがエージェントに渡るようになる。Claude Code では、エージェントがチャットで質問しようとしたときに、hook が返事を止め、質問箱にカードを足させる。登録した hook は新しいセッションから有効になる。Codex で必要な 2 つの設定と、git clone で入れる手順は、[docs/setup.md](docs/setup.md) にある。

## デモ

スキルを入れたあと、エージェントを使わずに試せる。

```sh
python3 ~/.claude/skills/review-inbox/scripts/demo.py start
```

ブラウザで http://127.0.0.1:52050/inbox.html を開き、カードのボタンで答える。デザイン案を並べた「案の一覧」は http://127.0.0.1:52050/index.html にある。止めるときは `python3 ~/.claude/skills/review-inbox/scripts/demo.py stop` を実行する。

## 使い方

エージェントに次のように頼む。

- 「デザイン案を 3 つ作って、質問箱で選ばせて」
- 「この設計の選択肢を、質問箱で聞いて」
- 「マージする前に、質問箱で許可を取って」

エージェントが質問箱を作り、URL を返す。その URL を開いて答えるとエージェントに通知が届き、作業が続く。自動の通知に対応しない環境では、答えたあとにチャットで「質問箱を見て」と伝える。対応する環境は [docs/setup.md](docs/setup.md) にある。

## macOS 向けの機能

いずれも任意で使える。詳しい手順は [docs/setup.md](docs/setup.md) にある。

- 全部の質問箱を 1 つのウィンドウで見る: `python3 ~/.claude/skills/review-inbox/scripts/portal.py open`
- Mac の通知をクリックして質問箱を開く: `brew install terminal-notifier` を実行し、システム設定で通知を許可する
- 止まった質問箱のサーバーを自動で起動し直す: `python3 ~/.claude/skills/review-inbox/scripts/keepalive.py install`

![Chrome のアプリとして開いたポータル。左の列に 3 ページと未回答の件数が並び、右に選んだ質問箱が表示されている](docs/images/portal-app.png)

## アップデート

```sh
npx skills update review-inbox
python3 ~/.claude/skills/review-inbox/scripts/upgrade.py
```

1 行目でスキルを更新し、2 行目の `upgrade.py` で、動いている質問箱の配信用のファイルを更新する。止まっている質問箱を更新する手順は [docs/setup.md](docs/setup.md) にある。

## ドキュメント

- [docs/setup.md](docs/setup.md): 動作環境、hook、macOS 向けの機能、アップデートの詳しい手順
- [SKILL.md](SKILL.md): エージェントが質問箱を作って使う手順
- [docs/inbox.md](docs/inbox.md): 質問箱の仕様
- [docs/spec.md](docs/spec.md): デザイン案を見る画面と比べる画面の仕様
- [docs/decisions.md](docs/decisions.md): 設計で決めたことと、その理由
- [CLAUDE.md](CLAUDE.md): このリポジトリの開発とテストの方法

## ライセンス

[MIT License](LICENSE)
