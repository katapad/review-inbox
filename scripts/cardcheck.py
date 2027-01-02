"""質問箱のカードが、前の会話を知らない人にも読めるかと、答えが担当のセッションに届くかを確かめる。

使い方:
    python3 cardcheck.py <質問箱の index.html> [--id <カードの id> ...]

カードを足したら、足したカードの id を渡して実行する。NG が 1 つでもあれば終わりの番号は 1。
NG は直してから出す。注意は、言い換えか状況の欄での説明が要るかを自分で確かめる。

読む人は、数日後に、ほかの案件のカードと混ざった状態で、題だけ（答えたカードはたたまれる）か
拡大画面で読む。書いた人の頭の中にある Issue の番号・ファイル名・さっきの会話は見えない。

届くかは、答えるカード（報告だけのカードを除く）に持ち主（data-review-owner）があり、その持ち主の知らせ先が
<ページのフォルダ>/_review/feedback/<キー>.notify-<持ち主>.json に登録されているかで見る。
どちらかが無いと、相手が答えても、だれのセッションにも知らせが行かない。

--id でカードを渡したときは、棚上げ中の話題にカードを足していないかと、「いま何をしているか」の文が古くないかも見る。
どちらも注意だけで、NG にはしない。
"""
import argparse
import datetime
import os
import re
import sys
from html.parser import HTMLParser

CHECKED_KINDS = ("decide", "approve", "report")
NEEDS_CONTEXT = ("decide", "approve")
MIN_TITLE = 12
MIN_CONTEXT = 20
NOW_HOURS = 12
DEMONSTRATIVE = re.compile(r"^(この|その|あの|これ|それ|あれ|上の|下の|同じ|例の|次の|前の)")
CONTINUATION = re.compile(r"言い直|先ほど|さきほど|さっき|前回の|前述|上記|下記|上のとおり|上の通り|前の話|例の件|お伝えした|お話しした")
FILENAME = re.compile(r"[\w.-]+\.(?:ya?ml|json|py|js|mjs|ts|tsx|jsx|md|html|css|sh|toml|ini|env|lock)\b", re.I)
REF = re.compile(r"(?:#|PR\s*#?|Issue\s*#?)\d+", re.I)
WORD = re.compile(r"[A-Za-z][A-Za-z0-9+.\-]*[A-Za-z0-9]")
# 依頼者に通じる言葉。ここに無い英字は、言い換えるか状況の欄で説明しているかを確かめる
KNOWN = {w.lower() for w in """
PR URL PC OK NG AI API UI iPhone iPad Android iOS Mac Windows GitHub Slack Claude Codex Chrome Safari
Web CSV PDF PNG JPG JPEG GIF MP4 FPS QR ID Wi-Fi Google Apple Zoom Figma Notion Excel
Issue push merge develop main Zip KB MB GB
""".split()}


# 中身を言っていない見出し。カードの種類はカードの型で分かる
VAGUE = re.compile(r"(いま|今|今日|残っている|まだ)?[、の]?(決めること|決めてほしいこと|答えてほしいこと|進めてよいか|確認すること|確認してほしいこと|確認と判断|お願い|質問|報告|済んだこと|その他)(・(決めること|進めてよいか))?")
RELATIVE_DAY = re.compile(r"今日|明日|昨日|きのう|今週|来週|先週")
# 答えたかの決まりと、片付けたカードの箱の読み方は serve.py と 1 つにする（片方だけ直してずれないように）
sys.path.insert(0, os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))), "assets"))
from serve import VOID_TAGS as VOID, _Cards, _answered, _held_by, _load, _page_key, _shelved  # noqa: E402


class Cards(HTMLParser):
    def __init__(self):
        super().__init__(convert_charrefs=True)
        self.cards = []
        self.card = None
        self.depth = 0
        self.grab = None  # (field, depth)
        self.key = ""

    def handle_starttag(self, tag, attrs):
        a = dict(attrs)
        if not self.key and a.get("data-review-key"):
            self.key = a["data-review-key"]
        if tag == "article" and "data-review-id" in a and self.card is None:
            self.card = {"id": a["data-review-id"], "kind": a.get("data-review-kind") or "look",
                         "owner": (a.get("data-review-owner") or "").strip(),
                         "title": "", "context": "", "reason": "", "desc": [], "options": []}
            self.depth = 0
        if self.card is None:
            return
        if tag not in VOID:
            self.depth += 1
        if self.grab:
            return
        cls = (a.get("class") or "").split()
        if tag in ("h1", "h2", "h3", "h4") and not self.card["title"]:
            self.grab = ["title", self.depth, ""]
        elif "rh-context" in cls:
            self.grab = ["context", self.depth, ""]
        elif tag == "p" and "rh-reason" in cls:
            self.grab = ["reason", self.depth, ""]
        elif tag == "li" and "data-option" in a:
            self.grab = ["option", self.depth, ""]
        elif tag == "p":
            self.grab = ["desc", self.depth, ""]

    def handle_endtag(self, tag):
        if self.card is None:
            return
        if self.grab and self.depth == self.grab[1]:
            field, _, text = self.grab
            text = re.sub(r"\s+", " ", text).strip()
            if field == "option":
                self.card["options"].append(text)
            elif field == "desc":
                self.card["desc"].append(text)
            else:
                self.card[field] = text
            self.grab = None
        if tag not in VOID:
            self.depth -= 1
        if tag == "article" and self.depth <= 0:
            self.cards.append(self.card)
            self.card = None

    def handle_data(self, data):
        if self.grab:
            self.grab[2] += data


def about_of(text):
    """カードの id → 節の見出しと、状況の説明。ポータルの「全案件」の表が使う。"""
    parser = Cards()
    parser.feed(text)
    places = _Cards.of(text).places
    return {c["id"]: {"section": ((places.get(c["id"]) or (None,))[0] or {}).get("title") or "", "context": c["context"]} for c in parser.cards}


def heading_errors(text, only):
    """節の見出しが、カードの種類を言っているだけのもの。何の話かが分からず、棚上げでも、関係の無いカードが一緒になる。"""
    cards, out = _Cards.of(text), {}
    for rid in only:
        topic = cards.topic(rid) if rid in cards.cards else ""
        if topic and VAGUE.fullmatch(topic):
            out.setdefault(topic, []).append(rid)
    return [f"{'、'.join(ids)} の節の見出しが「{topic}」です。何の話かを【】に入れる。例: 「【決めること】」→「【配達】いつから始めるか」" for topic, ids in out.items()]


def check(card):
    errors, notes = [], []
    title, context, kind = card["title"], card["context"], card["kind"]
    bare = re.sub(r"\s", "", REF.sub("", title))
    if len(bare) < MIN_TITLE:
        errors.append(f"題が短く、何の話か分かりません（{title!r}）。どの画面・どの作業の、何を決めるかまで題に入れる。"
                      "例: 「境目を縦にするか」→「ログイン画面の左の絵：境目を縦にするか、斜めにするか」")
    if DEMONSTRATIVE.search(title):
        errors.append(f"題が「この・その・上の」などで始まっています（{title!r}）。答えたカードは題だけで読まれるので、指しているものの名前を書く")
    day = RELATIVE_DAY.search(title)
    if day:
        errors.append(f"題に「{day.group(0)}」があります。読む日によって意味が変わるので、日付で書く。例: 「今日の確認」→「1/2 の試食会の前に確認すること」")
    if kind in NEEDS_CONTEXT and len(re.sub(r"\s", "", context)) < MIN_CONTEXT:
        errors.append("状況の欄（<p class=\"rh-context\">）が無いか短すぎます。何の・どこの話か、いまどうなっているか、"
                      "なぜいま決めるかを 1〜2 文で書く")
    texts = [("題", title), ("状況", context), ("理由", card["reason"])] + [("説明", d) for d in card["desc"]] + \
            [(f"選択肢 {i + 1}", o) for i, o in enumerate(card["options"])]
    for where, text in texts:
        m = CONTINUATION.search(text)
        if m:
            errors.append(f"{where}が会話の続きになっています（「{m.group(0)}」）。読む人は前の会話を知らないので、言い直しではなく初めから書く")
        f = FILENAME.search(text)
        if f and where in ("題", "状況") or (f and where.startswith("選択肢")):
            errors.append(f"{where}にファイル名があります（{f.group(0)}）。ファイル名ではなく、それが何をするものかを書く。例: 「deploy-web.yml」→「画面を公開する仕組み」")
    if kind == "decide":
        if len(card["options"]) < 2:
            errors.append("選択肢が 2 つ未満です。決めることには選べる案を 2 つ以上並べる")
        for i, o in enumerate(card["options"]):
            if len(re.sub(r"\s", "", o)) < 4:
                errors.append(f"選択肢 {i + 1} が短すぎます（{o!r}）。選ぶと何が起きるかまで書く")
    if REF.search(title) and len(bare) < MIN_TITLE + 4:
        notes.append("題が Issue や PR の番号に頼っています。番号は札（data-review-tags）に回し、題は中身で書く")
    unknown = []
    for where, text in [("題", title), ("状況", context)] + [(f"選択肢 {i + 1}", o) for i, o in enumerate(card["options"])]:
        for w in WORD.findall(REF.sub("", FILENAME.sub("", text))):
            if w.lower() not in KNOWN and w not in unknown:
                unknown.append(w)
    if unknown:
        notes.append("説明なしでは通じないかもしれない英字: " + "、".join(unknown[:10]) +
                     "。依頼者が知らない言葉なら言い換えるか、状況の欄で何のことかを書く")
    return errors, notes


def route_errors(page, key, cards):
    """答えが担当のセッションに届かないカードを、持ち主ごとにまとめて返す"""
    folder = os.path.join(os.path.dirname(os.path.abspath(page)), "_review", "feedback")
    errors = []
    ownerless = [c["id"] for c in cards if c["kind"] != "report" and not c["owner"]]
    if ownerless:
        errors.append("持ち主（data-review-owner）が無いカード: " + "、".join(ownerless) +
                      "。持ち主が無いと、答えても知らせがだれにも行かない。whoami.py --owner-only の ID を付ける")
    for owner in sorted({c["owner"] for c in cards if c["kind"] != "report" and c["owner"]}):
        if not os.path.exists(os.path.join(folder, f"{key}.notify-{owner}.json")):
            errors.append(f"持ち主 {owner} の知らせ先が登録されていません。答えてもセッションに届かない。"
                          f"notify.py register <ページのフォルダ> {key or '<キー>'} --owner {owner} を実行する")
    return errors


def tidied_errors(page, text, only=None):
    """答えていないのに、片付けたカードの畳んだ箱の中にあるカード。相手からは見えず、答えが来ない。only があればその id だけ見る"""
    cards = _Cards(text)
    cards.feed(text)
    cards.close()
    ids = [i for i in cards.tidied if not only or i in only]
    if not ids or not cards.key:
        return []
    path = os.path.join(os.path.dirname(os.path.abspath(page)), "_review", "feedback", _page_key(cards.key) + ".json")
    # 保存先を data-review-api で替えたページと、部品をページの隣の _review/ 以外から読むページは、保存の場所が分からないので咎めない。
    # 隣から読むページで保存がまだ無ければ、どのカードもまだ答えていない
    if re.search(r"data-review-api\s*=", text, re.I) or (
            not os.path.isfile(path) and not re.search(r"""src\s*=\s*["']?(?:\./)?_review/review-hub\.js""", text, re.I)):
        return []
    done = _answered(_load(path).get("items") or [])
    hidden = [i for i in ids if i not in done]
    if not hidden:
        return []
    return ["答えていないカードが、片付けたカードの箱（data-review-tidied）の中にあります: " + "、".join(hidden) +
            "。箱は畳まれていて相手から見えない。新しいカードは、箱の外の節の末尾に足す。"
            "答えるカードの節が無ければ、箱の前に新しい <section class=\"rh-section\"> を作る"]


def shelf_notes(page, text, only):
    """棚上げ中の話題に足したカード。依頼者には見えず、件数にも入らない。"""
    cards = _Cards.of(text)
    shelved = _shelved(os.path.join(os.path.dirname(os.path.abspath(page)), "_review"), _page_key(cards.key)) if cards.key else {}
    held = {rid: _held_by(shelved, rid, cards.topic(rid)) for rid in only}
    return [f"{rid} の話題「{topic}」は棚上げ中です。理由: {shelved[topic].get('reason')}。"
            "カードは依頼者に見えないので、いま決めてもらう必要があるかを確認する" for rid, topic in held.items() if topic]


def now_notes(page, key):
    """ポータルに出る「いま何をしているか」の文が無いか、古い。"""
    root = os.path.dirname(os.path.abspath(page))
    doc = _load(os.path.join(root, "_review", "feedback", _page_key(key) + ".now.json")) if key else {}
    try:
        at = datetime.datetime.fromisoformat(str(doc.get("at")).replace("Z", "+00:00"))
        fresh = datetime.datetime.now(datetime.timezone.utc) - at < datetime.timedelta(hours=NOW_HOURS)
    except (TypeError, ValueError):
        fresh = False
    if fresh:
        return []
    return [f"いま何をしているかの文が、{'古くなっています' if doc.get('text') else 'まだありません'}。"
            f"now.py <ページのフォルダ> {key or '<キー>'} --text \"…\" で、いまの作業を 1 文で書く"]


def main():
    ap = argparse.ArgumentParser(description="質問箱のカードが文脈なしで読めるかを確かめる")
    ap.add_argument("page")
    ap.add_argument("--id", action="append", default=[], help="確かめるカードの id。省くと全部")
    args = ap.parse_args()
    parser = Cards()
    with open(args.page, encoding="utf-8") as f:
        text = f.read()
    parser.feed(text)
    cards = [c for c in parser.cards if c["kind"] in CHECKED_KINDS and (not args.id or c["id"] in args.id)]
    missing = [i for i in args.id if i not in {c["id"] for c in parser.cards}]
    for i in missing:
        print(f"NG {i}: そのカードが見つかりません")
    bad = len(missing)
    for c in cards:
        errors, notes = check(c)
        if not errors and not notes:
            continue
        print(f"■ {c['id']}  {c['title']}")
        for e in errors:
            print("  NG " + e)
        for n in notes:
            print("  注意 " + n)
        bad += bool(errors)
    routed = [c for c in parser.cards if not args.id or c["id"] in args.id]
    for e in route_errors(args.page, parser.key, routed):
        print("NG 届け先: " + e)
        bad += 1
    for e in tidied_errors(args.page, text, args.id):
        print("NG 置き場所: " + e)
        bad += 1
    for e in heading_errors(text, args.id):
        print("NG 見出し: " + e)
        bad += 1
    if args.id:
        for n in shelf_notes(args.page, text, args.id) + now_notes(args.page, parser.key):
            print("注意 " + n)
    print(f"{len(cards)} 枚を確認し、NG は {bad} 件")
    sys.exit(1 if bad else 0)


if __name__ == "__main__":
    main()
