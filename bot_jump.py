"""Play bot: jump anywhere through the kit's generated "Go anywhere." menu.

`jump_to(map, spawn)` opens a companion's conversation, the playtest menu, "Go anywhere.", and works out from
mods/playtest-kit/jump.fragment which reply leads to the act, the map (pressing More on long pages) and the spawn
point. The menu's own text is known exactly, so the run also saves full-resolution captures of each page as samples
for the font reader (lhfont.py).

    python bot_jump.py [save stem] [map] [spawn]     # default: beforefloor2, 4 Crypt/7 Doomed Plateau, From Retreat of Souls
"""
import re
import sys

import playbot as b

HERE = b.Path(b.__file__).resolve().parent
P = HERE / "playbot_shots"
FRAG = HERE / "mods" / "playtest-kit" / "jump.fragment"
TEXTS = HERE / "playbot_text"


def nodes():
    t = FRAG.read_bytes().decode("latin-1")
    out = {}
    for blk in t.split("-" * 60):
        m = re.search(r"Node ID=([^\r\n]*)\r\nText=([^\r\n]*)", blk)
        if m:
            out[m.group(1)] = (m.group(2), re.findall(r"Reply Text=([^\r\n]*)\r\nGo to node ID=([^\r\n]*)", blk))
    return out


def path_to(map_name, spawn):
    """[(node id, 1-based reply index), ...] from "9100 go anywhere" to the spawn point's teleport."""
    N = nodes()
    act, short = map_name.split("/")[0], map_name.split("/")[-1]
    steps = []

    def walk(nid, want):
        while True:
            text, reps = N[nid]
            labels = [r[0] for r in reps]
            if want in labels:
                steps.append((nid, labels.index(want) + 1, len(reps)))
                return reps[labels.index(want)][1]
            more = labels.index("More...")
            steps.append((nid, more + 1, len(reps)))
            nid = reps[more][1]
    nid = walk("9100 go anywhere", act)
    nid = walk(nid, short)
    walk(nid, spawn)
    return steps


def capture_text(tag):
    """Full-resolution capture of the dialogue panel, for font samples."""
    TEXTS.mkdir(exist_ok=True)
    b.shot_region(str(TEXTS / (tag + ".png")), 395, 90, 800, 600)


def jump_to(map_name, spawn, companion="Fang"):
    steps = path_to(map_name, spawn)
    b.walk_to(companion)                      # a companion can be anywhere on the map
    b.save()
    b.click_entity(companion, lift=10 if companion == "Fang" else 30)   # Fang is a bear
    b.wait(5)
    capture_text("companion_menu")
    b.choose(1)                                   # [TEST KIT] Open the playtest menu.
    rs = b.replies()
    capture_text("kit_menu")
    b.choose(len(rs) - 1)                         # Go anywhere. (just before Nothing more.)
    for n, (nid, idx, count) in enumerate(steps):
        rs = b.replies()
        capture_text("jump_%d" % n)
        assert len(rs) == count, "node %s: %d replies on screen, %d expected" % (nid, len(rs), count)
        b.step("%s: reply %d of %d" % (nid, idx, count))
        b.choose(idx, settle=2 if n + 1 < len(steps) else 20)


if __name__ == "__main__":
    stem = sys.argv[1] if len(sys.argv) > 1 else "beforefloor2"
    map_name = sys.argv[2] if len(sys.argv) > 2 else "4 Crypt/7 Doomed Plateau"
    spawn = sys.argv[3] if len(sys.argv) > 3 else "From Retreat of Souls"
    print(path_to(map_name, spawn))
    with b.keep_saves(), b.run("jump to %s, %s" % (map_name, spawn), minutes=6):
        if b.running():
            b.quit_game()
            b.wait(2)
        b.launch(20)
        b.load_save(stem, 30)
        jump_to(map_name, spawn)
        b.save()
        import savecheck
        raw = (b.SAVES / (b.BOT_SAVE + ".sav")).read_bytes()
        live = [t for _, t in savecheck.streams(raw) if t.lstrip().startswith("CLayerHolder")][-1]
        m = re.search(r"Partial File Name=([^\r\n]*)", live)
        b.step("arrived in: %s; player at %s" % (m.group(1) if m else "?", b.player(b.BOT_SAVE)))
        b.shot(str(P / "jump_arrival.png"))
        b.quit_game()
