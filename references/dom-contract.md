# theme.css で上書きできる CSS 変数とクラスの一覧

この文書は、`theme.css` でページの見た目を作る人に向けたもの。

配信するページでは、`_review/review-hub.css` の後に `_review/theme.css` を読み込む。スキルの中では、それぞれ `assets/review-hub.css` と `assets/theme.css` に当たる。`review-hub.css` は、要素の配置と形を決めるベース CSS。`theme.css` では、下の CSS 変数とクラスを上書きして見た目を作る。JS とページの HTML は変えない。

要素の状態は、`data-*` 属性と `aria-*` 属性で表す。`review-hub.js` と `review-hub.css` を更新しても、この文書にあるクラス名と属性名は変えない。

呼び名は `docs/terms.md` に合わせる。この文書で使う呼び名を次に並べる。「一覧画面」と「サイドパネル」は、この文書で足した呼び名で、terms.md には無い。terms.md の「カードが並ぶページ」が、一覧画面に当たる。

- **ページ**: 質問箱か案の一覧の HTML 文書全体
- **一覧画面**: カードが並んだ画面。見る画面と比べる画面を閉じているときに表示される
- **見る画面**: カードの画面写真や動くサンプルを、1 件ずつ全画面で見る画面。`.rh-viewer`
- **比べる画面**: 見た目を選ぶカードの案を 2〜4 つ選び、左右に並べて全画面で見る画面。`.rh-compare`
- **ツールバー**: ページの上端に固定される操作欄。`.rh-bar`
- **進み具合のバー**: ツールバーと見る画面に出る、カードごとの区間を横に並べたバー。`nav.rh-progress`
- **サイドパネル**: 見る画面の、題・判断のボタン・コメント・ピンの一覧を並べた欄。`.rh-v-side`。PC では写真の右に、スマホでは画面の下に付く

## CSS 変数

`:root` で上書きする。

| 種類 | 変数 |
|---|---|
| 一覧画面の色 | `--rh-bg` `--rh-card` `--rh-ink` `--rh-sub` `--rh-line` `--rh-field` `--rh-latest` `--rh-focus` `--rh-danger` `--rh-primary-bg` `--rh-primary-ink` |
| 判断の色 | `--rh-ok` `--rh-fix` `--rh-hold` `--rh-reject` `--rh-on-choice` `--rh-empty` |
| 見た目を選ぶカード以外のカードと「聞きたい」の色 | `--rh-go` `--rh-wait` `--rh-answer` `--rh-seen` `--rh-ask` `--rh-rec-bg` `--rh-rec-ink` |
| 見る画面と比べる画面の色 | `--rh-stage-bg` `--rh-stage-ink` `--rh-stage-sub` `--rh-stage-line` `--rh-stage-field` `--rh-panel-bg` `--rh-panel-ink` |
| ピンとトーストの色 | `--rh-pin-bg` `--rh-pin-ink` `--rh-pin-ring` `--rh-toast-bg` `--rh-toast-ink` |
| フォント・文字サイズ | `--rh-font` `--rh-font-head` `--rh-font-num` `--rh-fs-xs` `--rh-fs-sm` `--rh-fs-md` `--rh-fs-lg` `--rh-fs-xl` `--rh-fs-title` `--rh-weight-bold` |
| 角丸・影 | `--rh-radius-sm` `--rh-radius-md` `--rh-radius-lg` `--rh-radius-pill` `--rh-shadow-sm` `--rh-shadow-md` `--rh-shadow-lg` |
| 間隔・寸法 | `--rh-space-1`〜`--rh-space-6` `--rh-section-gap` `--rh-page-max` `--rh-gutter` `--rh-seg-h` `--rh-seg-hit` `--rh-seg-gap` `--rh-side-w` `--rh-thumb-h` `--rh-pin-size` `--rh-dot-size` `--rh-stage-pad` `--rh-choice-h` `--rh-frame-pad` `--rh-shot-max-h` `--rh-shot-min-h` `--rh-inbox-step` |
| トランジションの長さ | `--rh-dur-fast` `--rh-dur` `--rh-dur-slow` `--rh-dur-cut` `--rh-ease` |
| 見る画面を開くときのトランジション | `--rh-open-transition` |

名前だけでは用途が分からない変数は、次のとおり。

- `--rh-latest`: 最新のカードの枠と「最新」のラベルの色。「比べる」を押したボタンと、「並べて比べる N 案」のボタンにも使う。`--rh-focus` のデフォルトの値でもある
- `--rh-on-choice`: 判断の色を塗ったボタンの上の文字の色
- `--rh-empty`: 進み具合のバーで、未回答のカードの区間の色
- `--rh-go` `--rh-wait` `--rh-answer` `--rh-seen` `--rh-ask`: 順に、「進めて」、「待って」、選択肢と「ほか」、「見た」、「聞きたい」の色
- `--rh-rec-bg` `--rh-rec-ink`: 「おすすめ」のラベルの背景と文字の色
- `--rh-panel-bg` `--rh-panel-ink`: サイドパネルの背景と文字の色
- `--rh-seg-h`: 進み具合のバーの太さ
- `--rh-frame-pad`: 一覧画面のカードの写真の枠の、内側の余白。写真の幅を計算するときに足す
- `--rh-shot-max-h` `--rh-shot-min-h`: 一覧画面のカードの写真の高さの上限と下限
- `--rh-inbox-step`: 見た目を選ぶカード以外のカードの中の、縦の間隔の基準
- `--rh-dur-cut`: 見る画面で案が切り替わったときに出す題の、アニメーションの長さ
- `--rh-open-transition`: `none` か `shared`。`shared` にすると、一覧画面のカードの写真が拡大して見る画面に切り替わる。View Transitions API を使い、遷移の名前は `rh-shot`。長さは `::view-transition-group(rh-shot)` で変える。`prefers-reduced-motion: reduce` の環境では、JS はこのトランジションを使わない

JS がページに書き込む変数もある。上書きはせず、読むだけにする。

- `--rh-pj`: 案件の色。JS が `html` に書く。ページがポータルの中に開かれているときは、JS が案件の名前・頭文字・色を `postMessage` でポータルに送る。ポータルは、左の列のその質問箱の表示に、この値を使う。送る色は JS が決めた値なので、`theme.css` で `--rh-pj` を上書きしても、ポータルの色は変わらない
- `--rh-ar`: 画像の縦横比。JS が `figure.rh-shot` に書く
- `--rh-wait-phase`: 「聞きたい」の答えを待つ 3 つの点のアニメーションの位相。JS が `.rh-waiting` に書く
- `--rh-pgroup-n`: 進み具合のバーの節に入っているカードの数。JS が `.rh-pgroup` に書く
- `--rh-c-n`: 比べる画面の列の数。JS が `.rh-c-cols` に書く

### 見る画面と比べる画面の中の色

見る画面と比べる画面の次の要素では、一覧画面の色の変数が上書きされる。`--rh-card` は `transparent` になり、ほかの変数は `--rh-stage-*` の値になる。

- 要素: `.rh-v-top` `.rh-v-tools` `.rh-v-strip` `.rh-v-done` `.rh-c-top` `.rh-c-col`
- 上書きされる変数: `--rh-bg` `--rh-card` `--rh-ink` `--rh-sub` `--rh-line` `--rh-field` `--rh-empty` `--rh-primary-bg` `--rh-primary-ink`

サイドパネル `.rh-v-side` の背景と文字の色は、`--rh-panel-bg` と `--rh-panel-ink` で変える。サイドパネルの中の入力欄とボタン、ピンのコメントの編集フォーム `.rh-pin-editor` は、一覧画面の色の変数を使う。サイドパネルを暗くするときは、`--rh-panel-bg` と `--rh-panel-ink` に加えて、`.rh-v-side { --rh-card: …; --rh-ink: …; --rh-line: …; }` のように、その要素で一覧画面の色の変数も上書きする。`--rh-panel-bg` は `:root` で `var(--rh-card)` として値が決まるので、`.rh-v-side` で `--rh-card` だけを上書きしても、サイドパネルの背景は変わらない。

### ダークモードと、アニメーションを減らす設定

- 依頼者が「表示の設定」でライトかダークを選ぶと、JS が `html[data-theme="light"]` か `html[data-theme="dark"]` を付ける。「端末に合わせる」のときは属性を付けない。`theme.css` では、`@media (prefers-color-scheme: dark)` の中の `:root:not([data-theme=light])` と、`:root[data-theme=dark]` の両方に、ダークモードの色を書く
- `prefers-reduced-motion: reduce` の環境では、`review-hub.css` が `:root:root` で `--rh-dur-fast` `--rh-dur` `--rh-dur-slow` を `0ms` にし、見る画面・比べる画面・ツールバー・カード・トーストの animation と transition を止める。`--rh-dur-cut` は `0ms` にせず、`.rh-v-cut.rh-play` を動かさずに表示する
- `theme.css` で独自のアニメーションやトランジションを足すときも、`@media (prefers-reduced-motion: reduce)` の中で止める

## 要素と状態

### ページ全体

| セレクタ | 付くとき |
|---|---|
| `html[data-rh-save-mode=checking\|api\|local]` | 保存先の状態。接続を確認している間は `checking`、serve.py に保存できるときは `api`、ブラウザにだけ保存するときは `local` |
| `html.rh-locked` | 見る画面か比べる画面を開いている間。背面のスクロールを止める |
| `html[data-rh-comparing]` | 比べる案が 2 つ以上選ばれている間 |
| `html[data-theme=light\|dark]` | 上の「ダークモードと、アニメーションを減らす設定」を見る |
| `body.rh-two` | 「表示の設定」の並べ方で 2 列を選んでいる間 |
| `body.rh-only` | ツールバーの「未選択の案だけ表示」か「未回答のカードだけ表示」にチェックが入っている間 |
| `.rh-empty` | `body.rh-only` で表示するカードが無くなった `.rh-grid`、その直前の見出し、節に付く |
| `.rh-emptied` | 片付けでカードが無くなった節に付く |
| `html[data-rh-pj-tab]` `html[data-rh-pj-head]` `html[data-rh-pj-band]` `html[data-rh-pj-bg]` | 案件の色を塗る場所。依頼者が「表示の設定」で選んだ場所ごとに付く |
| `.rh-toast[data-show]` | トーストを出している間。トーストは、画面の端に短く出るメッセージ |
| `p.rh-all-tidied` | カードを全部片付けたときに、「片付けたカード」の手前に JS が足す文 |

### ツールバー

`[data-review-bar]` の要素があれば、JS はその中にツールバーを作る。無ければ、`.rh-bar.rh-bar-fixed` として `body` の先頭に足す。

```text
.rh-bar[data-rh-mode]
├── .rh-pj[role=img]               案件の表示。JS が先頭に足す
│   ├── .rh-pj-mark                頭文字
│   └── .rh-pj-text > .rh-pj-title + .rh-pj-kind
├── .rh-bar-progress
│   ├── nav.rh-progress            進み具合のバー。下の「進み具合のバー」を見る
│   ├── .rh-count[data-left]       残りの件数
│   ├── .rh-save[data-state]       保存の状態
│   └── .rh-push                   通知を送るまでの残りの秒数
│       ├── .rh-push-left
│       └── button.rh-push-now     「今すぐ送る」
├── p.rh-now                       いま見ている節とカード
│   └── .rh-now-no .rh-now-title .rh-now-item .rh-now-desc
├── .rh-bar-tools
│   ├── button.rh-copy[data-primary]
│   ├── button.rh-compare-open
│   ├── button.rh-compare-clear
│   ├── button.rh-tidy[data-armed] > .rh-tidy-label + .rh-key
│   ├── label.rh-only-label > input.rh-only-cb
│   ├── .rh-nav > button.rh-prev + button.rh-next
│   └── .rh-hint
├── p.rh-local-note[data-alert]
├── p.rh-warn
├── .rh-unrouted[data-alert]       通知が届かないときの案内
│   └── .rh-unrouted-block
│       ├── p.rh-unrouted-head > b + .rh-unrouted-sub
│       └── .rh-unrouted-row > .rh-unrouted-name + .rh-unrouted-why + button.rh-unrouted-copy
├── textarea.rh-manual             クリップボードへのコピーに失敗したときだけ、JS が足す
└── p.rh-stale[role=status] > button.rh-btn    カードが増えたときなどに、JS が末尾に足す。ボタンは「読み直す」
```

- `.rh-save[data-state]` の値は `checking|idle|pending|saving|saved|error|local`
- `.rh-copy[data-primary]` は、保存の API が無いときに付く。「コメントを JSON でコピー」のボタンを目立たせる
- `.rh-tidy[data-armed]` は、「答えた N 件を片付ける」を 1 回押してから 3 秒の間に付く
- `.rh-local-note` は、答えをブラウザにだけ保存しているときに出る。`[data-alert]` は、サーバーが止まっているときに付く
- `.rh-unrouted[data-alert]` は、届いていない答えか、読まれていない答えがあるときに付く
- 見る画面を開いている間にコピーに失敗したときは、`textarea.rh-manual` をサイドパネルに足す
- `.rh-pj-kind` には「質問箱」か「案の一覧」が入る。`.rh-pj` は、「表示の設定」で案件の表示を外すと隠れる
- どこでも使う共通のボタンは `.rh-btn`、アイコンは `.rh-icon > svg`

### 表示の設定とキー操作の一覧

JS は、この要素をツールバーの外の `body` の直下に置く。`review-hub.css` が、画面の右上に固定する。

```text
.rh-settings
├── button.rh-keys-btn             キー操作の一覧を開く
├── button.rh-settings-btn[aria-expanded]
└── .rh-settings-panel
    ├── p.rh-settings-label        各設定の見出し。設定ごとに 1 つ
    ├── .rh-cols > button[data-cols][aria-pressed]               1 列・2 列
    ├── .rh-theme > button[data-theme-set][aria-pressed]         ライト・ダーク・端末に合わせる
    ├── .rh-theme.rh-party > button[data-party][aria-pressed]    答えたときの紙吹雪
    ├── .rh-pj-form > label.rh-pj-field                          案件の名前・頭文字・色
    ├── .rh-theme.rh-pj-paint > button[data-paint][aria-pressed] 案件の色を塗る場所
    └── button.rh-pj-reset
```

キー操作の一覧は、`body` の直下に JS が作るダイアログ。`button.rh-keys-btn` か ? キーで開く。

```text
.rh-keysheet[role=dialog][aria-modal=true]
└── .rh-keysheet-box
    ├── .rh-keysheet-head > h1 + button.rh-keysheet-close
    └── .rh-keysheet-cols
        └── section.rh-keysheet-col > h2 + dl.rh-keysheet-list
```

### 進み具合のバー

ツールバーと見る画面で同じ形。見る画面では `nav.rh-progress.rh-v-progress` になる。

```text
nav.rh-progress[data-dense][data-crowded]
└── .rh-pgroup[data-current][data-done]
    ├── button.rh-pgroup-label
    │   └── .rh-pgroup-no + .rh-pgroup-name + .rh-pgroup-count
    └── .rh-pgroup-segs
        └── button.rh-seg[data-id][data-kind][data-choice][aria-current][data-commented][data-section-start]
            ├── .rh-seg-fill
            └── .rh-seg-label
```

- `.rh-pgroup` は節ごとのまとまり。`[data-current]` は、いま見ているカードが入っている節に付く。`[data-done]` は、節の中の答えるカードに全部答えたときに付く
- `nav.rh-progress[data-dense]` はカードが 9 枚以上のとき、`[data-crowded]` は節が 13 個以上のときに付く。`[data-dense]` のときは `.rh-seg-label` を出さない。`[data-crowded]` のときは、節の名前と数を出さず、番号だけを出す
- `.rh-seg[data-kind]` には、カードの型が `look|decide|approve|report` で入る。`review-hub.css` は、未回答の `report` の区間を薄く表示する
- `.rh-seg[data-choice]` には、カードの答えが入る。値は下の「一覧画面のカード」の `data-review-choice` と同じ。未回答のカードには、属性が付かない
- `.rh-seg[aria-current=true]` は、いま見ているカード。`[data-commented]` は、コメントかピンがあるカード。`[data-section-start]` は、節の最初のカード
- `.rh-seg-label` はカードの題。`review-hub.css` は、ふだんは `display: none` で隠し、`:hover` と `:focus-visible` のときに出す

### 一覧画面のカード

ページの HTML の `[data-review-id]` の要素に、JS がクラスと属性を足す。

| セレクタ | 付くとき |
|---|---|
| `.rh-item` | JS が読んだカード全部 |
| `.rh-current` | いま数字キーを押すと答えが入るカード |
| `.rh-flash` | 進み具合のバーなどから、そのカードへ移った直後の 0.9 秒 |
| `.rh-hid` | ツールバーの「未選択の案だけ表示」か「未回答のカードだけ表示」で隠れている間 |
| `[data-review-kind=look\|decide\|approve\|report]` | カードの型。HTML で省いたカードにも、JS が `look` を付ける |
| `[data-review-choice]` | 答えたとき。値は下に書く |
| `[data-rh-compare]` | 比べる案に入れたとき |
| `[data-rh-pins=N]` | ピンが N 個あるとき |
| `[data-rh-lifted]` | 「片付けたカード」の中から、手前の節に出した未回答のカード |
| `.rh-shelved` | 話題が棚上げ中で、隠れている間。節の中のカードが全部隠れると、節にも付く |
| `[data-composing]` | 「ほか」「待って」の入力欄を開いている間 |

`data-review-topic` は、エージェントが節かカードに書く話題の名前で、棚上げの単位になる。書かなければ、節の見出しの【】の中の言葉を使う。【】が無ければ、見出しの全部が話題の名前になる。

棚上げの表示には、次の要素を使う。

| セレクタ | 表示するもの |
|---|---|
| `.rh-shelf-btn` | 節の見出しの右の「棚上げ」のボタン |
| `.rh-shelf` | ページの下の「棚上げ中」の欄。中に、話題ごとの `.rh-shelf-item` が並ぶ |
| `dialog.rh-shelf-dialog` | 理由と戻す時期を入れる窓 |

`data-review-choice` の値は、カードの型で決まる。

- 見た目を選ぶカード: `ok` `fix` `hold` `reject`
- 決めることのカード: 選択肢の記号が A なら `opt-A`、B なら `opt-B`。「ほか」は `other`
- 進めてよいかのカード: 「進めて」は `go`、「待って」は `wait`
- 報告だけのカード: 「見た」は `seen`
- 「聞きたい」を送ったカード: `ask`

写真と答えの欄は次の形。

```text
.rh-shots[data-rh-fit]
└── figure.rh-shot[data-rh-index]
    └── .rh-frame                  画像かリンクを包む
        └── .rh-dots > .rh-dot     ピンの位置の点。left と top は、JS が % で書く

.rh-review[data-kind]
├── p.rh-default[data-kind]        返事が無いときにどうなるか
├── .rh-choices[role=radiogroup][data-kind]
│   └── button.rh-choice[data-choice][aria-checked][data-updated][data-flash]
│       └── .rh-key + .rh-choice-label + .rh-choice-rec + .rh-choice-text
├── .rh-compose[data-empty]        「ほか」「待って」の入力欄
│   ├── .rh-compose-label
│   ├── textarea.rh-compose-input
│   └── .rh-compose-foot > .rh-compose-hint + button.rh-compose-send
├── p.rh-reason
├── button.rh-note-open            「コメントを書く」。見た目を選ぶカード以外
├── textarea.rh-note
└── button.rh-compare-toggle[aria-pressed] > .rh-compare-mark    見た目を選ぶカードだけ
```

- `.rh-shots[data-rh-fit]` は、1 枚目の写真が縦長のときに付く
- `img.rh-zoom[role=button]` は、`.rh-shots` の外に直接置いた写真に付く。押すと見る画面で開く。`.rh-frame` では包まず、ピンの点も付かない
- `.rh-choice-rec` は「おすすめ」のラベル、`.rh-choice-text` は選択肢の文。どちらも、決めることのカードにだけ出る
- `.rh-choice[data-updated]` は、担当のエージェントが `reply.py --option` で書き換えた選択肢に付く。`[data-flash]` は、依頼者がそのカードを初めて表示したときに、2.6 秒だけ付く
- `.rh-compose[data-empty]` は、空のまま送ろうとしたときに付く
- 過去の案の件数は `.rh-past-n`

### カードの題・「聞きたい」・答えの表示

カードには、上の「一覧画面のカード」の要素に加えて、次の要素が入る。`.rh-card-head`・`button.rh-ask-btn`・`.rh-ask-box` は「報告だけ」以外のカードに付き、見た目を選ぶカードにも付く。`p.rh-answer` はすべてのカードに付く。`.rh-reply` は、担当のエージェントが「聞きたい」に答えたときに付く。

```text
article.rh-card
├── p.rh-tags > span.rh-tag        タグ。急ぎのカードには span.rh-tag.rh-tag-urgent も入る
├── .rh-card-head
│   ├── h3
│   └── button.rh-ask-btn          「聞きたい」
│       └── .rh-ask-mark + .rh-key
├── .rh-ask-box                    質問の入力欄
│   └── input.rh-ask-input + button.rh-ask-send
├── p.rh-answer[data-ask]          答えの表示
│   ├── .rh-waiting[data-active] > i × 3    「聞きたい」の答えを待っている間の 3 つの点
│   ├── .rh-answer-text
│   ├── .rh-sent[data-state]       保存の状態。値は sending|done|local
│   └── .rh-answer-q               送った質問の文
├── .rh-reply[data-agent-label]    担当のエージェントの答え。data-agent-label は「Claude の答え」のような見出し
│   └── .rh-reply-q + .rh-reply-a  依頼者の質問と、エージェントの答え
├── .rh-context                    状況の欄。ページの HTML に書く
├── ol.rh-options                  選択肢。ページの HTML に書く
└── .rh-review                     上の「一覧画面のカード」を見る
```

| セレクタ | 付くとき |
|---|---|
| `.rh-answered` | 答えた「決めること」「進めてよいか」「報告だけ」のカード。1 行にたたまれる |
| `[data-open]` | たたまれたカードを開いている間 |
| `[data-armed]` | 進めてよいかのカードで、「進めて」を 1 回押してから 3 秒の間。もう 1 回押すと決まる |
| `[data-note-open]` | コメントの欄を開いている間 |
| `[data-just-sent]` | 「ほか」「待って」の入力を送った直後の 1.6 秒 |

`.rh-screen` は、画面の種類のラベル。どの型のカードでも使う。この節には主なクラスだけを挙げた。ほかのクラスは `assets/review-hub.css` にある。

### 見る画面

`.rh-viewer[role=dialog][aria-modal=true]` に、次の状態の属性が付く。

| 属性 | 付くとき |
|---|---|
| `[data-kind=image\|live\|text\|none]` | いま出しているものの種類。画像、動くサンプルの iframe、`.md` や `.txt` などのテキストファイル、写真が無いとき |
| `[data-choice]` | いまの案の答え |
| `[data-zoom]` | 拡大している間 |
| `[data-panning]` | 拡大した画像をドラッグしている間 |
| `[data-cut=next\|prev]` | 案が切り替わった直後の 1.2 秒 |
| `[data-confirm]` | OK・却下・選択肢・「見た」を選んで、次の案へ進む前の 0.5 秒。値は `ok` `reject` `opt-*` `seen` |
| `[data-done]` | 全部の案に答えたとき |
| `[data-editing-pin]` | ピンのコメントを編集している間 |
| `[data-idle]` | 2.6 秒間、操作が無いとき。操作欄を薄くしたり隠したりするテーマのための属性。`review-hub.css` と、スキルに入っている 2 つのテーマは使っていない |

```text
.rh-viewer
├── .rh-v-top
│   ├── nav.rh-progress.rh-v-progress
│   ├── .rh-v-status > .rh-v-count + .rh-v-save[data-state]
│   └── button.rh-v-close > .rh-v-close-label
└── .rh-v-body
    ├── .rh-v-main
    │   ├── .rh-v-tools
    │   │   ├── .rh-v-where > .rh-v-cap + .rh-v-pos
    │   │   ├── .rh-v-hint-pin
    │   │   ├── button.rh-v-zoom[aria-pressed]
    │   │   └── a.rh-v-external
    │   ├── .rh-v-stage            下に書く
    │   └── .rh-v-strip            下に書く
    ├── .rh-v-split[data-dragging]     サイドパネルの幅を変えるドラッグハンドル。ドラッグ中は [data-dragging] が付く
    └── aside.rh-v-side[data-expanded]    サイドパネル。下に書く
```

`.rh-v-main` と `.rh-v-side` の間には `.rh-v-split` が入るので、隣接セレクタ `.rh-v-main + .rh-v-side` は一致しない。

```text
.rh-v-stage
├── .rh-v-canvas
│   └── .rh-v-frame[data-phone][data-loading]
│       ├── img.rh-v-img
│       └── .rh-v-pins > button.rh-pin[data-n][data-draft][data-editing][data-active] > .rh-pin-n
├── .rh-v-live
│   ├── iframe.rh-v-iframe
│   └── p.rh-v-live-note > a.rh-v-live-open
├── .rh-v-text[data-loading]       テキストファイル
│   └── .rh-v-text-doc
│       └── p.rh-v-text-h[data-level] / p.rh-v-text-line / p.rh-v-text-gap    見出しの行、ふつうの行、空行
├── p.rh-v-empty                   写真が無いとき
├── button.rh-v-prev
├── button.rh-v-next
├── form.rh-pin-editor             ピンのコメントの編集フォーム
│   ├── p.rh-pin-editor-head > .rh-pin-editor-n + .rh-pin-editor-keys
│   ├── textarea.rh-pin-editor-text
│   └── .rh-pin-editor-actions > .rh-pin-editor-del + .rh-pin-editor-cancel + .rh-pin-editor-ok
├── .rh-v-cut                      案が切り替わったときに出す題。動かすときは .rh-play が付く
│   └── .rh-v-cut-label + .rh-v-cut-name
└── .rh-v-done                     全部の案に答えたときの表示
    └── .rh-v-done-title + .rh-v-done-text + .rh-v-done-actions

.rh-v-strip
└── button.rh-v-thumb[data-kind][data-phone][aria-current]
    ├── .rh-v-thumb-img            動くサンプルのときは .rh-v-thumb-img.rh-v-thumb-live
    ├── .rh-v-thumb-cap
    └── .rh-v-thumb-pins

aside.rh-v-side[data-expanded]
├── .rh-v-head
│   ├── p.rh-v-context
│   │   ├── .rh-v-section-row > .rh-sec-no + .rh-v-section
│   │   └── .rh-v-section-desc
│   ├── p.rh-v-meta > .rh-v-screen + .rh-v-badges + .rh-v-order
│   ├── .rh-v-titlerow > .rh-no + h2.rh-v-title
│   └── button.rh-v-more[aria-expanded]
├── .rh-v-detail > .rh-v-desc
├── p.rh-default
├── .rh-v-ask                      「聞きたい」
│   ├── button.rh-ask-btn
│   ├── .rh-ask-box
│   └── .rh-v-answer
├── .rh-choices
├── textarea.rh-note.rh-v-note
├── p.rh-v-note-hint
├── button.rh-compare-toggle.rh-v-compare
├── section.rh-v-pinsec
│   ├── h3.rh-v-pinsec-title
│   ├── p.rh-v-pin-empty
│   └── ol.rh-v-pinlist > li > button.rh-v-pinitem
│       ├── .rh-pin-n
│       └── .rh-v-pinitem-body > .rh-v-pinitem-cap + .rh-v-pinitem-text
└── dl.rh-v-keys
```

`.rh-v-side[data-expanded]` は、スマホで「説明とピン」のボタンを押して、サイドパネルを開いたときに付く。

### 比べる画面

`.rh-compare[role=dialog][aria-modal=true]` の中は次の形。

```text
.rh-compare
├── .rh-c-top
│   ├── h2.rh-c-title
│   ├── .rh-c-switch
│   │   ├── button.rh-c-prev
│   │   ├── p.rh-c-where > .rh-c-kind + .rh-c-pos
│   │   └── button.rh-c-next
│   └── button.rh-c-close
└── .rh-c-cols[data-count=N]
    └── section.rh-c-col[data-id][data-choice][data-current]
        ├── .rh-c-head
        │   ├── p.rh-c-context         カードが入っている節の見出し
        │   ├── .rh-c-screen
        │   └── h3.rh-c-name > .rh-no
        ├── button.rh-c-shot > .rh-c-frame[data-phone] > img + .rh-dots
        ├── p.rh-c-cap
        └── .rh-c-actions > .rh-choices + button.rh-c-remove
```

- `section.rh-c-col[data-current]` は、いま数字キーを押すと答えが入る列に付く
- いま並べている `figcaption` の写真が無い案では、`button.rh-c-shot` の代わりに `div.rh-c-shot.rh-c-missing` が入る

### スマホ

幅 760px 以下では、`review-hub.css` は同じクラスのまま、`@media (max-width: 760px)` で配置を変える。

- 見る画面: `.rh-v-side` が画面の下に付く。`.rh-v-detail` `.rh-v-pinsec` `.rh-v-compare` は、`.rh-v-side[data-expanded]` のときだけ出る
- 比べる画面: 列を上下に重ねる
