"""Play bot: which claims Jehanne's first greeting offers, by faction (Fixt JV2-JV5).

Loads a save with no faction and no title (magicweapons3: Fang in the party, at the Crossroads), takes one setup from
the kit's "Factions and titles" page, jumps to the Doomed Plateau's "From Misc Crypt 4" (the spawn point nearest
her), answers the herald if one stops it (accepting: the dead then let it pass), walks to her and clicks her. Her
replies are counted against what the tree's requirements give for that setup, and each single-line reply is read
with lhfont against the node's own reply texts.

    python bot_jehanne.py CASE        # none | templar | wielder | darkwielder | horde | necromancer
"""
import re
import sys

import lhfont
import playbot as b
from bot_jump import jump_to, HERE

FIXT = HERE.parent / "LionheartFixt" / "files" / "Resources/Levels/4 Crypt/Dialog/JoanofArc.DialogTree"
P = HERE / "playbot_shots"
COMPANION = "Distressed Sailor"
SAVE = "beforesewer"            # no faction, no title, Fernand recruited (magicweapons3's Fang is still the cub)
# kit "Factions and titles" options: 1 Templar, 2 Inquisitor, 3 Saladin, 4 Wielder, 5 Necromancer, 6 Khan's Champion
CASES = {"none": (), "templar": (1,), "wielder": (4,), "darkwielder": (4, 5), "horde": (6,), "necromancer": (5,)}
STATE = {"none": set(), "templar": {"Templar"}, "wielder": {"Wielder"}, "darkwielder": {"Wielder", "Necromancer"},
         "horde": {"Goblin Champion"}, "necromancer": {"Necromancer"}}


def node_replies(node="1 Conversation Start"):
    """[(requirement, custom requirement block or '', reply text)] of a node, in order."""
    t = FIXT.read_bytes().decode("latin-1")
    blk = [x for x in t.split("-" * 60) if "Node ID=" + node + "\r\n" in x][0]
    out = []
    for m in re.finditer(r"Requirement=([^\r\n]*)\r\n((?:Custom Requirement=[\s\S]*?\r\n)?)Reply Text=([^\r\n]*)", blk):
        out.append((m.group(1), m.group(2), m.group(3)))
    return out


def shown(req, creq, state):
    """Does a reply show for a character with these ranks and titles? Only the forms her node 1 uses."""
    facs = {"Templar IS": "Templar", "Inquisitor IS": "Inquisitor", "Saladin IS": "Saladin", "Wielder IS": "Wielder"}
    if req != "!None":
        return facs.get(req) in state
    if not creq:
        return True
    horde = "Goblin Horde IS" in creq and "Goblin Champion" in creq
    if horde:
        return "Goblin Champion" in state
    if "Wielder IS" in creq:
        necro = "Necromancer" in state
        wants_necro = "CExpressionNot" not in creq
        return "Wielder" in state and necro == wants_necro
    raise ValueError("an unhandled requirement: " + creq[:80])


def map_of(stem):
    import savecheck
    raw = (b.SAVES / (stem + ".sav")).read_bytes()
    live = [x for _, x in savecheck.streams(raw) if x.lstrip().startswith("CLayerHolder")][-1]
    return re.search("Partial File Name=([^" + chr(13) + chr(10) + "]*)", live).group(1)


def answer_herald(rs):
    b.step("a herald stopped us: accepting, so the dead let us pass")
    b.shot(str(P / "jehanne_herald.png"))
    b.choose(1, settle=3)


def main(case):
    expected = [t for r, c, t in node_replies() if shown(r, c, STATE[case])]
    with b.keep_saves(), b.run("Jehanne's claims: %s" % case, minutes=14):
        if b.running():
            b.quit_game()
            b.wait(2)
        b.launch(20)
        b.load_save(SAVE, 30)
        b.save()
        want, got = map_of(SAVE), map_of(b.BOT_SAVE)
        assert want == got, "loaded the wrong save: in %s, %s was saved in %s" % (got, SAVE, want)
        b.step("loaded %s (%s)" % (SAVE, got))
        if CASES[case]:
            assert b.walk_to(COMPANION), "stopped on the way to " + COMPANION   # a companion can be anywhere on the map
            b.save()
            b.click_entity(COMPANION, lift=30)
            b.wait(5)
            b.choose(1)                           # [TEST KIT] Open the playtest menu.
            b.choose(6)                           # Character setup.
            b.choose(1)                           # Make me hard to kill.
            b.choose(2)                           # Factions and titles.
            for f in CASES[case]:
                b.choose(f)
            b.choose(7)                           # Back, to Character setup
            b.choose(7)                           # Back, to the menu
            b.choose(len(b.replies()))            # Nothing more. (Escape does not close a conversation)
        jump_to("4 Crypt/7 Doomed Plateau", "From Misc Crypt 4", companion=COMPANION)
        rs = b.replies()
        if rs:
            answer_herald(rs)
        b.walk_to("Joan of Arc", on_conversation=answer_herald, near=150,
                  spawns_at=(3634, 3278))   # "Joan of Arc Generator": she exists once the player comes near
        b.save()
        b.click_entity("Joan of Arc", lift=30)
        b.wait(6)
        rs = b.replies()
        b.shot(str(P / ("jehanne_%s.png" % case)))
        b.step("Jehanne offers %d replies; the tree gives %d for %s" % (len(rs), len(expected), case))
        img = b.grab()
        x0, y0, s = b.frame()
        verdict = len(rs) == len(expected)
        for (cx, cy), want in zip(rs, expected):
            gy = int((cy - y0) / s)
            g = lhfont.grey(img, (x0, y0, s), 445, gy - 12, 790, gy + 12)
            box = lhfont.text_box(g)
            if box and box[3] - box[1] <= 13:
                got = lhfont.Glyphs().match(g, box[1], box[0], [t for _, _, t in node_replies()], ink_right=box[2])
                got = got[0][1] if got else None
                ok = got == want
                verdict = verdict and ok
                b.step("  %s  %r%s" % ("ok  " if ok else "MISS", want, "" if ok else " (read %r)" % got))
            else:
                b.step("  wrapped, not read: expected %r" % want)
        b.step("VERDICT %s: %s" % (case, "PASS" if verdict else "FAIL"))
        b.key("ESC")
        b.quit_game()


if __name__ == "__main__":
    main(sys.argv[1])
