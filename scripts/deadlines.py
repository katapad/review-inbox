"""Read declared deadlines from source HTML, including cards never opened in a browser."""
from datetime import datetime, timezone
from html.parser import HTMLParser
from pathlib import Path
import os
import re
import sys

sys.path.insert(0, str(Path(__file__).resolve().parent.parent / "assets"))
from serve import _Cards, _read_shelf, _resolved  # noqa: E402


def due_time(value):
    if not isinstance(value, str) or not re.fullmatch(r"\d{4}-\d{2}-\d{2}T\d{2}:\d{2}:\d{2}(?:\.\d+)?(?:Z|[+-]\d{2}:\d{2})", value):
        return None
    try:
        result = datetime.fromisoformat(value.replace("Z", "+00:00"))
        return result if result.tzinfo else None
    except (ValueError, AttributeError):
        return None


class Cards(HTMLParser):
    def __init__(self):
        super().__init__()
        self.key = None
        self.cards = []
        self.stack = []
        self.current = None

    def handle_starttag(self, tag, attrs):
        a = dict(attrs)
        if tag == "html":
            self.key = a.get("data-review-key")
        if tag in ("area", "base", "br", "col", "embed", "hr", "img", "input", "link", "meta", "param", "source", "track", "wbr"):
            return
        self.stack.append((tag, "data-review-past" in a))
        if "data-review-id" in a and not any(past for _, past in self.stack):
            self.current = {"id": a["data-review-id"], "持ち主": a.get("data-review-owner", ""),
                            "型": a.get("data-review-kind", "look"), "due": a.get("data-review-due-at", ""),
                            "default": a.get("data-review-default", ""), "options": [], "depth": len(self.stack)}
            self.cards.append(self.current)
        if self.current and tag == "li" and "data-option" in a:
            self.current["options"].append(a["data-option"])

    def handle_endtag(self, tag):
        for i in range(len(self.stack) - 1, -1, -1):
            if self.stack[i][0] == tag:
                del self.stack[i:]
                break
        if self.current and len(self.stack) < self.current["depth"]:
            self.current = None


def declared(root, key):
    found = {}
    for path in Path(root).rglob("*.html"):
        if "_review" in path.relative_to(root).parts or path.is_symlink():
            continue
        parser = Cards()
        text = path.read_text(encoding="utf-8")
        parser.feed(text)
        if parser.key == key:
            places = _Cards.of(text)
            for card in parser.cards:
                card["topic"] = places.topic(card["id"])
                if card["id"] in found:
                    raise ValueError(f"duplicate card {card['id']} for {key}")
                found[card["id"]] = card
    return found


def on_shelf(root, key):
    """Topics put on the shelf, as (name, card ids, when they came back or None while still shelved).

    A shelf file that exists but cannot be read must never release a default: _read_shelf raises ValueError."""
    topics = _resolved(_read_shelf(os.path.join(root, "_review"), key))
    return [(topic, set(entry["cards"]), due_time(entry["back"])) for topic, entry in topics.items()]


def expired(root, key, owner, items):
    now = datetime.now(timezone.utc)
    shelf = on_shelf(root, key)
    answers = {i.get("id"): i for i in items if isinstance(i, dict)}
    out = []
    for card in declared(root, key).values():
        due = due_time(card["due"])
        if card["持ち主"] != (owner or "") or card["型"] != "decide" or not due or due > now:
            continue
        # The reader put this topic aside, or the deadline passed while it was aside: they never declined to answer
        # A card keeps its place on the shelf by id, so rewording the heading does not release the deadline
        if any((card["topic"] == topic or card["id"] in ids) and (back is None or due <= back) for topic, ids, back in shelf):
            continue
        if not card["default"] or card["default"] not in card["options"]:
            continue
        # Questions and comments are responses too: never silently bypass an unresolved question.
        it = answers.get(card["id"], {})
        if it.get("判断") or it.get("コメント") or it.get("ピン"):
            continue
        out.append(card)
    return out
