"""質問箱の「聞きたい」を見張る。答えていない質問が来たら中身を出して終わる。

使い方（Claude はバックグラウンドで動かし、終わった知らせで質問に気づく）:
    python3 askwatch.py <質問箱のフォルダ> <key> [--owner <セッション ID>] [--interval 3] [--timeout 7200]

<質問箱のフォルダ>/_review/feedback/<key>.json の中で、判断が「聞きたい」で、
<key>.replies.json の答えより新しい項目を探す。見つけたら 1 件 1〜3 行で出して終わる（終わりの番号 0）。
--owner を渡すと、持ち主がその ID のカードだけを見る。省くと持ち主に関わらず全部を見る（前からの動き）。
質問と答えの両方を見張るなら inboxwatch.py を使う。
timeout までに来なければ何も出さずに終わる（終わりの番号 3）。答えたら、もう一度動かして見張りを続ける。
"""
import argparse
import sys
import time

from inboxwatch import KEY_RE, OWNER_RE, asks, base_of, load, mine, show_ask


def pending(root, key, owner=None):
    base = base_of(root, key)
    items = [it for it in load(base + ".json").get("items") or [] if isinstance(it, dict)]
    if owner is not None:
        items = mine(items, owner)
    return asks(items, load(base + ".replies.json"))


def main():
    ap = argparse.ArgumentParser(description="質問箱の「聞きたい」を見張る")
    ap.add_argument("root")
    ap.add_argument("key")
    ap.add_argument("--owner", help="カードの data-review-owner（安定した持ち主 ID）。省くと全部")
    ap.add_argument("--interval", type=float, default=3.0)
    ap.add_argument("--timeout", type=float, default=7200.0)
    ap.add_argument("--once", action="store_true")
    a = ap.parse_args()
    if not KEY_RE.fullmatch(a.key):
        ap.error("invalid page key")
    if a.owner is not None and not OWNER_RE.fullmatch(a.owner):
        ap.error("--owner は英数字・- ・_ だけ（1〜64 文字）")
    end = time.time() + a.timeout
    while True:
        found = pending(a.root, a.key, a.owner)
        if found:
            for it in found:
                show_ask(it)
            sys.exit(0)
        if a.once or time.time() >= end:
            break
        time.sleep(max(0.05, a.interval))
    sys.exit(3)


if __name__ == "__main__":
    main()
