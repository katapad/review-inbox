"""質問箱に「いま何をしているか」を 1 文で残す。ポータルの「全案件」の表に出る。

    python3 now.py <質問箱のフォルダ> <キー> --text "試食会の案内の文面を 2 案作っている"
    python3 now.py <質問箱のフォルダ> <キー> --stuck "印刷所の見積もりが届かず、注文できない"
    python3 now.py <質問箱のフォルダ> <キー> --unstuck
    python3 now.py <質問箱のフォルダ> <キー> --done "案内のページを公開した"
    python3 now.py <質問箱のフォルダ> <キー>            # いまの記録を表示する

--text は、前の文と置き換わる。作業の区切りごとに書き直す。
--stuck は、依頼者の答え以外の理由で進めないことを書く。2 つ以上あれば、--stuck を続けて書く。前の記録と置き換わる。
--unstuck は、止まっている記録を消す。--done は、終わったことを 1 件足す。「全案件」の表には、今日の分だけが出る。

文は、質問箱のカードと同じく、前の会話を知らない依頼者が読んで分かるように書く。
記録は <質問箱のフォルダ>/_review/feedback/<キー>.now.json に残る。
"""
import argparse
import json
import os
import sys

from inboxwatch import KEY_RE, atomic, base_of, load, locked, now_iso

KEEP_DONE = 50
MAX_TEXT = 300


def sentence(value):
    value = " ".join(value.split())
    if not value:
        raise argparse.ArgumentTypeError("文が空です")
    if len(value) > MAX_TEXT:
        raise argparse.ArgumentTypeError(f"文が長すぎます。{MAX_TEXT} 字までで書いてください")
    return value


def write(root, key, text=None, stuck=None, done=None):
    """渡した項目だけを書き換える。stuck は空のリストなら、止まっている記録を消す。"""
    path = base_of(root, key) + ".now.json"
    with locked(root):
        doc = load(path)
        if text is not None:
            doc.update({"text": text, "at": now_iso()})
        if stuck is not None:
            # 前から止まっているものは、止まり始めた時刻を引き継ぐ
            since = doc.get("stuckAt") or {}
            doc.update({"stuck": stuck, "stuckAt": {t: since.get(t) or now_iso() for t in stuck}})
        if done:
            doc["done"] = ((doc.get("done") or []) + [{"text": t, "at": now_iso()} for t in done])[-KEEP_DONE:]
        atomic(path, doc)
    return doc


def main():
    ap = argparse.ArgumentParser(description="質問箱に「いま何をしているか」を残す")
    ap.add_argument("root")
    ap.add_argument("key")
    ap.add_argument("--text", type=sentence)
    group = ap.add_mutually_exclusive_group()
    group.add_argument("--stuck", type=sentence, action="append")
    group.add_argument("--unstuck", action="store_true")
    ap.add_argument("--done", type=sentence, action="append")
    a = ap.parse_args()
    if not KEY_RE.fullmatch(a.key):
        ap.error("キーには英数字・-・_ だけを使えます")
    if not os.path.isdir(os.path.join(a.root, "_review")):
        ap.error(f"{a.root} に _review フォルダがありません。質問箱のフォルダを指定してください")
    if a.text or a.stuck or a.unstuck or a.done:
        doc = write(a.root, a.key, a.text, [] if a.unstuck else a.stuck, a.done)
    else:
        doc = load(base_of(a.root, a.key) + ".now.json")
    print(json.dumps(doc, ensure_ascii=False, indent=2))
    return 0


if __name__ == "__main__":
    sys.exit(main())
