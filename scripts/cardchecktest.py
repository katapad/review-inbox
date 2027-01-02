"""cardcheck.py が、文脈の無いカードを NG にし、読めるカードを通すかを確かめる。

使い方: python3 cardchecktest.py
"""
import datetime
import json
import os
import subprocess
import sys
import tempfile

HERE = os.path.dirname(os.path.abspath(__file__))
CHECK = next(p for p in (os.path.join(HERE, "scripts", "cardcheck.py"), os.path.join(HERE, "cardcheck.py")) if os.path.exists(p))
HOOK = os.path.join(os.path.dirname(CHECK), "pagehook.py")
GOOD_CTX = '<p class="rh-context">お店を探す画面は、左に地図、右にお店の一覧がある。いまはマーカーを押しても一覧は自動でスクロールしない</p>'
OPTS = '<ol class="rh-options"><li data-option="A">一覧をそのお店まで自動でスクロールする</li><li data-option="B">いまのまま、一覧は自動でスクロールしない</li></ol>'
CASES = [
    ("読めるカードは通る", "decide", "<h3>地図でお店のマーカーを押したとき、右の一覧をそのお店まで自動でスクロールするか</h3>" + GOOD_CTX + OPTS, None),
    ("状況を段落に分けて書いても通る", "decide", "<h3>地図でお店のマーカーを押したとき、右の一覧をそのお店まで自動でスクロールするか</h3>"
     '<div class="rh-context"><p><strong>場所</strong> お店を探す画面。左に地図、右にお店の一覧</p><p><strong>いま</strong> マーカーを押しても一覧は自動でスクロールしない</p></div>' + OPTS, None),
    ("題が短いと NG", "decide", "<h3>境目を縦にするか</h3>" + GOOD_CTX + OPTS, "題が短く"),
    ("題が「この」で始まると NG", "decide", "<h3>この文面で、取引先の担当の方へ送ってよいかどうか</h3>" + GOOD_CTX + OPTS, "この・その"),
    ("状況の欄が無いと NG", "decide", "<h3>地図でお店のマーカーを押したとき、右の一覧をそのお店まで自動でスクロールするか</h3>" + OPTS, "状況の欄"),
    ("会話の続きは NG", "decide", "<h3>地図でお店のマーカーを押したとき、右の一覧をそのお店まで自動でスクロールするか</h3>" + GOOD_CTX + OPTS + "<p>言い直します。マーカーの話です</p>", "会話の続き"),
    ("題に「今日」があると NG", "approve", "<h3>今日の試食会で出すパンを、この 3 つに決めて準備を始めてよいか</h3>" + GOOD_CTX, "日付で書く"),
    ("題のファイル名は NG", "approve", "<h3>画面を出す仕組み deploy-web.yml を変えてよいか確かめたい</h3>" + GOOD_CTX, "ファイル名"),
    ("選択肢が 1 つだと NG", "decide", "<h3>地図でお店のマーカーを押したとき、右の一覧をそのお店まで自動でスクロールするか</h3>" + GOOD_CTX + '<ol class="rh-options"><li data-option="A">スクロールする案でいく</li></ol>', "2 つ未満"),
    ("報告は状況の欄が無くても通る", "report", "<h3>地図でお店のマーカーを押すと、右の一覧がそのお店まで自動でスクロールするようにしました</h3><p>済んだこと</p>", None),
    ("見た目のカードは確かめない", "look", "<h3>案A</h3>", None),
]
ok = []
with tempfile.TemporaryDirectory() as tmp:
    # 届け先の確認が通るよう、持ち主 t の知らせ先を登録しておく
    os.makedirs(os.path.join(tmp, "_review", "feedback"))
    open(os.path.join(tmp, "_review", "feedback", "k.notify-t.json"), "w").close()
    for name, kind, body, expect in CASES:
        page = os.path.join(tmp, "index.html")
        with open(page, "w", encoding="utf-8") as f:
            f.write(f'<html data-review-key="k" data-review-mode="inbox"><body><article class="rh-card" data-review-id="c" data-review-kind="{kind}" data-review-owner="t">{body}</article></body></html>')
        r = subprocess.run([sys.executable, CHECK, page], capture_output=True, text=True)
        good = (r.returncode == 0) if expect is None else (r.returncode == 1 and expect in r.stdout)
        ok.append(good)
        print(("OK  " if good else "NG  ") + name + ("" if good else " — " + r.stdout.strip()[:300]))
    r = subprocess.run([sys.executable, CHECK, page, "--id", "nothing"], capture_output=True, text=True)
    ok.append(r.returncode == 1)
    print(("OK  " if ok[-1] else "NG  ") + "無い id を渡すと NG")
    for heading, expect in (("【決めること】配達", 1), ("今、決めてほしいこと", 1), ("【配達】決めること", 0)):
        with open(page, "w", encoding="utf-8") as f:
            f.write(f'<html data-review-key="k" data-review-mode="inbox"><body><section class="rh-section"><h2>{heading}</h2><article class="rh-card" data-review-id="c" data-review-kind="decide" data-review-owner="t">'
                    "<h3>地図でお店のマーカーを押したとき、右の一覧をそのお店まで自動でスクロールするか</h3>" + GOOD_CTX + OPTS + "</article></section></body></html>")
        r = subprocess.run([sys.executable, CHECK, page, "--id", "c"], capture_output=True, text=True)
        ok.append(("NG 見出し" in r.stdout) == bool(expect) and r.returncode == expect)
        print(("OK  " if ok[-1] else "NG  ") + f"節の見出し「{heading}」は" + ("NG" if expect else "通る") + ("" if ok[-1] else " — " + r.stdout.strip()[:300]))

    # 片付けたカードの畳んだ箱の中に、答えていないカードを足したら NG。答えたカードは箱の中にあってよい
    card = ('<article class="rh-card" data-review-id="{0}" data-review-kind="decide" data-review-owner="t">'
            "<h3>地図でお店のマーカーを押したとき、右の一覧をそのお店まで自動でスクロールするか</h3>" + GOOD_CTX + OPTS + "</article>")
    with open(os.path.join(tmp, "_review", "feedback", "k.json"), "w", encoding="utf-8") as f:
        json.dump({"items": [{"id": "done", "判断": "A", "時刻": "2026-11-01T00:00:00Z"}]}, f)
    for name, inside, expect in (("答えたカードは片付けた箱にあってよい", "done", 0),
                                 ("答えていないカードを片付けた箱に入れると NG", "new", 1)):
        with open(page, "w", encoding="utf-8") as f:
            f.write('<html data-review-key="k" data-review-mode="inbox"><body><section class="rh-section">'
                    + card.format("open") + '</section><section class="rh-section rh-tidied"><details data-review-past data-review-tidied>'
                    '<summary>片付けたカード</summary><div class="rh-grid">' + card.format(inside) + "</div></details></section></body></html>")
        r = subprocess.run([sys.executable, CHECK, page], capture_output=True, text=True)
        good = r.returncode == expect and (("片付けたカードの箱" in r.stdout) == bool(expect))
        ok.append(good)
        print(("OK  " if good else "NG  ") + name + ("" if good else " — " + r.stdout.strip()[:300]))
        # 同じ確認を、ページを書き換えたときの hook でも行う。NG なら終わりの番号 2 で Claude に返す
        event = json.dumps({"tool_name": "Edit", "tool_input": {"file_path": page, "new_string": card.format(inside)}})
        r = subprocess.run([sys.executable, HOOK], input=event, capture_output=True, text=True)
        good = r.returncode == (2 if expect else 0) and (("片付けたカードの箱" in r.stderr) == bool(expect))
        ok.append(good)
        print(("OK  " if good else "NG  ") + "hook: " + name + ("" if good else " — " + r.stderr.strip()[:300]))
    # 属性を ' や引用符なしで書いても、hook は拾う（いまのページは箱の中に答えていない new がある）
    for form in ("data-review-id='new'", "data-review-id = new", 'DATA-REVIEW-ID="n&#101;w"'):
        event = json.dumps({"tool_name": "Write", "tool_input": {"file_path": page, "content": "<article " + form + ">"}})
        r = subprocess.run([sys.executable, HOOK], input=event, capture_output=True, text=True)
        ok.append(r.returncode == 2)
        print(("OK  " if ok[-1] else "NG  ") + "hook: " + form + " の書き方でも拾う")
    # 前から箱の中にある答えていないカード（いまのページは最後の new のまま）は、ほかのカードを書き換えても咎めない
    event = json.dumps({"tool_name": "Edit", "tool_input": {"file_path": page, "new_string": card.format("open")}})
    r = subprocess.run([sys.executable, HOOK], input=event, capture_output=True, text=True)
    ok.append(r.returncode == 0 and not r.stderr)
    print(("OK  " if ok[-1] else "NG  ") + "hook: 書き換えていない、前から箱にあるカードは見ない")
    # 保存がまだ無いページでも、部品を隣の _review/ から読むなら、答えていないカードとして咎める
    os.rename(os.path.join(tmp, "_review", "feedback", "k.json"), os.path.join(tmp, "k.json.away"))
    with open(page, encoding="utf-8") as f:
        text = f.read()
    for name, head, expect in (("保存がまだ無いページでも咎める", '<script src="_review/review-hub.js"></script>', 1),
                               ("部品を別のフォルダから読むページで保存が無ければ咎めない", '<script src="../_review/review-hub.js"></script>', 0)):
        with open(page, "w", encoding="utf-8") as f:
            f.write(text.replace("<body>", "<body>" + head, 1))
        r = subprocess.run([sys.executable, CHECK, page], capture_output=True, text=True)
        ok.append(("NG 置き場所" in r.stdout) == bool(expect))
        print(("OK  " if ok[-1] else "NG  ") + name + ("" if ok[-1] else " — " + r.stdout.strip()[:200]))
    event = json.dumps({"tool_name": "Write", "tool_input": {"file_path": os.path.join(tmp, "_review", "feedback", "k.json")}})
    r = subprocess.run([sys.executable, HOOK], input=event, capture_output=True, text=True)
    ok.append(r.returncode == 0 and not r.stderr)
    print(("OK  " if ok[-1] else "NG  ") + "hook: 質問箱のページでないファイルでは何もしない")
    # 棚上げ中の話題に足したカードと、「いま何をしているか」の文が古いことは、注意だけを出す
    topic = '<section class="rh-section"><h2>【配達】配達を始めるか</h2>' + card.format("open") + "</section>"
    with open(page, "w", encoding="utf-8") as f:
        f.write('<html data-review-key="k" data-review-mode="inbox"><body>' + topic + "</body></html>")
    feedback = os.path.join(tmp, "_review", "feedback")
    for name, shelf, now, words, silent in (
            ("文がまだ無ければ注意", {}, None, ["まだありません"], ["棚上げ中"]),
            ("文が古ければ注意", {}, {"text": "文面を作っている", "at": "2026-01-01T00:00:00.000Z"}, ["古くなっています"], []),
            ("棚上げ中の話題に足すと注意", {"配達": {"reason": "試食会を先にするため", "at": "2026-01-01T00:00:00.000Z"}},
             {"text": "文面を作っている", "at": datetime.datetime.now(datetime.timezone.utc).isoformat()}, ["棚上げ中", "試食会を先にするため"], ["いま何をしているか"])):
        for suffix, doc in (("shelf", {"topics": shelf}), ("now", now or {})):
            with open(os.path.join(feedback, f"k.{suffix}.json"), "w", encoding="utf-8") as f:
                json.dump(doc, f, ensure_ascii=False)
        r = subprocess.run([sys.executable, CHECK, page, "--id", "open"], capture_output=True, text=True)
        ok.append(r.returncode == 0 and all(w in r.stdout for w in words) and not any(w in r.stdout for w in silent))
        print(("OK  " if ok[-1] else "NG  ") + name + ("" if ok[-1] else " — " + (r.stdout + r.stderr).strip()[:300]))
print(f"{sum(ok)} / {len(ok)} 通過")
sys.exit(0 if all(ok) else 1)
