"""Bot orders: the playtest menu runs set-up actions the play bot asks for, so a test starts in its situation instead of
walking and fighting its way there.

`orders.json` (written by bot_orders.py) is a list of {"label", "action"}, where `action` is a script action in resource
text. This writes `orders.fragment`: nodes `9300 bot orders p1` on, every order a reply that runs its action and closes the
conversation, paged ten to a node like the jump menu. playtest_kit.py adds "Bot orders." to the menu's first node.

An empty or missing orders.json gives a menu with only Back, so the kit builds the same either way.

    python mods/playtest-kit/build_orders.py
"""
import json
from pathlib import Path

from build_jump_menu import CR, DASH, paged

HERE = Path(__file__).resolve().parent
ROOT = "9300 bot orders"
FIRST = ROOT + " p1"       # what the menu's "Bot orders." reply goes to


def main():
    p = HERE / "orders.json"
    orders = json.loads(p.read_text(encoding="utf-8")) if p.exists() else []
    labels = [o["label"] for o in orders]
    assert len(labels) == len(set(labels)), "order labels must be unique"
    for o in orders:
        assert o["label"] not in ("More...", "Back.") and "\n" not in o["label"]
        assert o["action"].endswith(CR) and "\n" not in o["action"].replace(CR, ""), o["label"]
    items = [{"text": o["label"], "action": o["action"]} for o in orders]
    first, nodes = paged(ROOT, "Bot orders. (set-up steps the play bot asked for; each one runs and closes the menu)",
                         items, "9000 playtest menu")
    assert first == FIRST
    text = (CR + DASH + CR).join(n.rstrip(CR) + CR for n in nodes)
    (HERE / "orders.fragment").write_bytes(text.encode("latin-1"))
    print("orders.fragment: %d order(s), %d node(s)" % (len(orders), len(nodes)))


if __name__ == "__main__":
    main()
