"""質問箱の「聞きたい」に エージェントの答えを書く。ページは数秒で答えを表示し、カードを選び直せる状態に戻す。

使い方:
    python3 reply.py <質問箱のフォルダ> <key> <カードの id> "答えの文" [--option A="新しい選択肢の文" ...]

--option を付けると、決めることカードの選択肢の文も書き換える（何度でも付けられる）。ページは書き換わった
選択肢に「変更」の札を付け、初めて見たときに光らせる。前の文は、選択肢にマウスを重ねると出る。

<質問箱のフォルダ>/_review/feedback/<key>.replies.json に { id: { text, time } } を書く（一時ファイルから置き換える）。
同じカードにもう一度書くと、前の答えを置き換える。いくつかのセッションが同じ質問箱に同時に書いても消し合わないよう、
読んで書く間は feedback フォルダの錠で順番を待つ。答えの文は、括弧の補足を使わず、何を決めればよいかが分かるように書く。
"""
import datetime
import re
import fcntl
import json
import os
import sys
import tempfile


def main():
    args = sys.argv[1:]
    options = {}
    while "--option" in args:
        i = args.index("--option")
        if i + 1 >= len(args) or "=" not in args[i + 1]:
            sys.exit('--option は A="新しい文" の形で渡してください')
        letter, _, new = args[i + 1].partition("=")
        if not re.fullmatch(r"[A-Za-z0-9]{1,10}", letter) or not new.strip():
            sys.exit(f"選択肢の指定が正しくありません: {args[i + 1]}")
        options[letter] = new.strip()
        del args[i:i + 2]
    if len(args) < 4:
        print(__doc__)
        sys.exit(2)
    root, key, rid, text = args[:4]
    if not re.fullmatch(r"[A-Za-z0-9_-]{1,100}", key):
        sys.exit("invalid page key")
    folder = os.path.join(root, "_review", "feedback")
    os.makedirs(folder, exist_ok=True)
    path = os.path.join(folder, key + ".replies.json")
    lock = os.open(folder, os.O_RDONLY)
    try:
        fcntl.flock(lock, fcntl.LOCK_EX)
        try:
            with open(path, encoding="utf-8") as f:
                doc = json.load(f)
            if not isinstance(doc, dict):
                doc = {}
        except (OSError, ValueError):
            doc = {}
        # ページの時刻（toISOString）と文字で比べられる形にそろえる
        t = datetime.datetime.now(datetime.timezone.utc)
        now = t.strftime("%Y-%m-%dT%H:%M:%S.") + f"{t.microsecond // 1000:03d}Z"
        prev = doc.get(rid) if isinstance(doc.get(rid), dict) else {}
        # 前に書き換えた選択肢は残し、今回の分を重ねる
        merged = dict(prev.get("options") or {}) if isinstance(prev.get("options"), dict) else {}
        merged.update(options)
        doc[rid] = {"text": text, "time": now}
        if merged:
            doc[rid]["options"] = merged
        fd, tmp = tempfile.mkstemp(prefix="." + key + ".", suffix=".tmp", dir=folder)
        with os.fdopen(fd, "w", encoding="utf-8") as f:
            json.dump(doc, f, ensure_ascii=False, indent=2)
            f.write("\n")
        os.replace(tmp, path)
    finally:
        os.close(lock)
    print(f"答えを書きました: {rid} {now}" + (f" 選択肢を変えました: {', '.join(sorted(options))}" if options else ""))


if __name__ == "__main__":
    main()
