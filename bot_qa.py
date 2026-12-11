"""Play bot: the overnight QA of Fixt 0.99.61's crypt rows (qa.md CK), in stages that leave named saves behind.

    python bot_qa.py prep DEST SAVE        # beforefloor2, hard to kill, Go anywhere to a Plateau place, save as SAVE
    python bot_qa.py look SAVE TAG         # load SAVE, save again, log the Plateau markers and the player, screenshot
    python bot_qa.py talk SAVE WHO N,N,..  # load SAVE, walk to WHO, click it, screenshot each node, choose replies N...
    python bot_qa.py walk SAVE WHO TAG     # load SAVE, walk to WHO with conversations screenshotted, then save

Named saves (SaveGames/<SAVE>.sav) stay after the run, so the next stage starts where this one stopped. Every stage
logs to playbot_shots/qa_run.log and keeps its screenshots as playbot_shots/qa_<tag>_*.png.
"""
import re
import sys

import playbot as b
import savecheck
from bot_jump import path_to

P = b.Path(b.__file__).parent / "playbot_shots"
PLATEAU = "4 Crypt/7 Doomed Plateau"
MARKERS = ["Fixt undead truce", "Fixt the hill is calm", "Fixt dead struck", "Fixt herald met", "Fixt truce grace",
           "Fixt sworn to the Bonecaller", "Fixt door stopped you", "Fixt door warned you",
           "knights are frickin pissed at player", "Fixt Bonecaller hailed", "Fixt Bonecaller fights", "Fixt oath honoured", "Fixt oath broken"]


def note(msg):
    b.step(msg)
    P.mkdir(exist_ok=True)
    with open(P / "qa_run.log", "a", encoding="utf-8") as f:
        f.write(b.time.strftime("%m-%d %H:%M:%S ") + msg + "\n")


def snap(tag):
    P.mkdir(exist_ok=True)
    b.shot(str(P / ("qa_" + tag + ".png")))


def live(stem=b.BOT_SAVE):
    raw = (b.SAVES / (stem + ".sav")).read_bytes()
    return [t for _, t in savecheck.streams(raw) if t.lstrip().startswith("CLayerHolder")][-1]


def part(t, name):
    m = re.search(r"\n\t*Name=" + re.escape(name) + r"\r\n", t)
    if not m:
        return None
    s = t.rfind("Level Part=", 0, m.start())
    e = t.find("Level Part=", m.end())
    return t[s:e if e > 0 else len(t)]


def active(t, name):
    p = part(t, name)
    if p is None:
        return None
    m = re.search(r"\n\t*Active=(\d)", p)
    return m.group(1) == "1" if m else True      # a save writes Active= only when it is off


def report(tag, stem=b.BOT_SAVE):
    t = live(stem)
    m = re.search(r"Partial File Name=([^\r\n]*)", t)
    note("%s: map %s, player %s" % (tag, m.group(1) if m else "?", b.player(stem)))
    note("%s: %s" % (tag, ", ".join("%s=%s" % (k, active(t, k)) for k in MARKERS)))
    return t


def start(stem):
    if b.running():
        b.quit_game()
        b.wait(2)
    b.launch(20)
    b.load_save(stem, 30)


def kit_jump(dest, companion="Fang"):
    """The kit from a companion: Make me hard to kill, then Go anywhere to `dest` on the Plateau."""
    mp, dest = dest.split("|") if "|" in dest else (PLATEAU, dest)
    steps = path_to(mp, dest)
    for attempt in range(4):
        b.save()
        b.click_entity(companion, lift=10 if companion == "Fang" else 30)
        b.wait(5)
        if b.replies():
            break
        note("kit: no conversation from %s on try %d" % (companion, attempt + 1))
        b.walk_to(companion, near=100)
    b.choose(1)                                 # [TEST KIT] Open the playtest menu.
    rs = b.replies()
    assert len(rs) == 13, "kit menu: %d replies" % len(rs)
    b.choose(6)                                   # Character setup.
    assert len(b.replies()) == 7
    b.choose(1)                                   # Make me hard to kill.
    b.choose(7)                                   # Back, to the menu
    rs = b.replies()
    assert len(rs) == 13, "kit menu again: %d replies" % len(rs)
    b.choose(len(rs) - 1)                         # Go anywhere.
    for n, (nid, idx, count) in enumerate(steps):
        rs = b.replies()
        assert len(rs) == count, "node %s: %d replies on screen, %d expected" % (nid, len(rs), count)
        b.choose(idx, settle=2 if n + 1 < len(steps) else 30)


def prep(dest, name):
    with b.keep_saves(), b.run("QA prep: %s -> %s" % (dest, name), minutes=14):
        start("beforefloor2")
        if b.replies():
            note("prep: the door knight's greeting, answered")
            b.choose(1)
        kit_jump(dest)
        if b.replies():
            note("prep: a conversation is open on arrival")
            snap(name.lower() + "_arrival_conversation")
            b.choose(len(b.replies()), settle=3)
        snap(name.lower() + "_arrival")
        b.save(name)
        report("prep " + name, name)
        b.quit_game()


def look(stem, tag, stand=0):
    with b.keep_saves(), b.run("QA look: %s" % stem, minutes=8 + stand // 60):
        start(stem)
        snap(tag)
        for k in range(stand // 15):
            b.wait(15)
            if b.replies():
                snap("%s_conversation_%d" % (tag, k))
                note("%s: a conversation opened while standing (%d replies)" % (tag, len(b.replies())))
                b.choose(len(b.replies()), settle=3)
        snap(tag + "_stood")
        b.save()
        report(tag)
        b.quit_game()


def talk(stem, who, choices, tag, lift=30, keep_as=None):
    with b.keep_saves(), b.run("QA talk: %s in %s" % (who, stem), minutes=14):
        start(stem)
        rs = b.replies()
        if rs:
            note("%s: a conversation was open on load (%d replies)" % (tag, len(rs)))
        else:
            for attempt in range(4):
                b.walk_to(who, near=150 if attempt == 0 else 80, on_conversation=lambda rs: None)
                b.save()
                b.click_entity(who, lift=lift)
                b.wait(6)
                if b.replies():
                    break
                note("%s: no conversation from %s on try %d" % (tag, who, attempt + 1))
        for n, c in enumerate(choices + [None]):
            rs = b.replies()
            snap("%s_%d" % (tag, n))
            note("%s: node %d shows %d replies" % (tag, n, len(rs)))
            if c is None or not rs:
                break
            note("%s: choosing %d" % (tag, c))
            b.choose(c, settle=4)
        b.wait(3)
        snap(tag + "_after")
        if not b.replies():
            b.save(keep_as or b.BOT_SAVE)
            report(tag, keep_as or b.BOT_SAVE)
        b.quit_game()


def walk(stem, who, tag, steps=20, pick=None):
    seen = []

    def met(rs):
        n = len(seen)
        snap("%s_met%d" % (tag, n))
        note("%s: a conversation opened on the way (%d replies)" % (tag, len(rs)))
        seen.append(len(rs))
        b.choose(pick or len(rs), settle=4)
        snap("%s_met%d_after" % (tag, n))
    with b.keep_saves(), b.run("QA walk: to %s in %s" % (who, stem), minutes=25):
        start(stem)
        if b.replies():
            met(b.replies())
        got = b.walk_to(who, on_conversation=met, steps=steps, near=150, reply_wait=16)
        note("%s: walk ended, reached=%s" % (tag, bool(got)))
        snap(tag + "_end")
        b.save()
        report(tag)
        b.quit_game()


def centre(until, tag):
    try:
        g = b.centre_on_player()
    except RuntimeError:
        got = until()
        if got:
            note("%s: a conversation opened while centring" % tag)
            return None, got
        raise
    return g, None


def walk_dir(d, steps, until, wait_each=6, tag="walk"):
    """bot_crypt's straight-line walk: short steps in direction d, the camera scrolled after each, until until()."""
    g, got = centre(until, tag)
    if got:
        return got
    gx, gy = g
    x0, y0, sc = b.frame()
    for n in range(steps):
        tx, ty = min(max(gx + d[0] * 360, 20), 780), min(max(gy + d[1] * 160, 30), 390)
        b.click(*b.at(tx, ty))
        for k in range(wait_each):
            b.wait(1)
            got = until()
            if got:
                return got
        ddx = tx - 400
        if abs(ddx) > 60:
            b.move(int(x0) + 1 if ddx < 0 else int(x0 + 800 * sc) - 2, int(220 * sc))
            b.wait(abs(ddx) / b.SCROLL)
        b.move(int(x0 + 400 * sc), int(300 * sc))
        gx, gy = (400, ty) if abs(ddx) > 60 else (tx, ty)
        got = until()
        if got:
            return got
        if n % 4 == 3:
            g, got = centre(until, tag)
            if got:
                return got
            gx, gy = g
    return None


def truce(name):
    """beforefloor2 to the Plateau (hard to kill), west until the herald's offer, "I will hear him.", 12 s, save."""
    from bot_plateau import jump
    with b.keep_saves(), b.run("QA truce -> %s" % name, minutes=30):
        jump("beforefloor2")
        if b.replies():
            b.choose(1)
        offer = walk_dir((-1, 0), 12, b.replies, tag="west")
        if not offer:
            for _ in range(25):
                b.wait(1)
                if b.replies():
                    offer = True
                    break
        assert offer, "no herald offer"
        snap(name.lower() + "_offer")
        b.choose(1, settle=3)                    # I will hear him.
        b.wait(12)
        b.save(name)
        report("truce " + name, name)
        b.quit_game()


def jump_from(stem, dest, name):
    """Load a save already on the Plateau and Go anywhere to another place on it (a teleport within the map)."""
    with b.keep_saves(), b.run("QA jump: %s -> %s -> %s" % (stem, dest, name), minutes=16):
        start(stem)
        b.walk_to("Fang", near=150)
        kit_jump(dest)
        for _ in range(3):
            if not b.replies():
                break
            snap(name.lower() + "_arrival_conversation")
            note("jump %s: a conversation is open on arrival (%d replies); choosing the last" % (name, len(b.replies())))
            b.choose(len(b.replies()), settle=4)
        snap(name.lower() + "_arrival")
        b.save(name)
        report("jump " + name, name)
        b.quit_game()


def walkers(stem):
    """[(distance from the player, name, display name, x, y)] of every walking creature in a save."""
    import math
    t = live(stem)
    px, py = b.player(stem)
    lines = t.split("\n")
    out = []
    for i, l in enumerate(lines):
        if not l.strip().startswith("Level Part=CEntityWalking"):
            continue
        name = x = y = ua = None
        depth = 0
        for j in range(i + 1, min(i + 60000, len(lines))):
            s = lines[j].strip()
            if s == "{":
                depth += 1
            elif s == "}":
                depth -= 1
                if depth == 0:
                    break
            elif depth == 1:
                if s.startswith("Name=") and name is None:
                    name = s[5:]
                elif s.startswith("Position X="):
                    x = float(s[11:])
                elif s.startswith("Position Y="):
                    y = float(s[11:])
            elif s.startswith("User Assigned Name=") and ua is None:
                ua = s[19:]
        if x is not None:
            out.append((math.dist((px, py), (x, y)), name, ua, x, y))
    return sorted(out)


def specifiers(stem, name):
    """{entity number: [interaction types]} for every walking creature `name` in a save, live ones only.

    A save keeps an AI that CRemoveAIAction removed, with Marked For Deletion=1, until the creature next updates; an
    off-screen knight kept its talk specifier that way and read as a CK8 failure (Fixt docs/engine-notes.md)."""
    lines = live(stem).split("\n")
    out = {}
    for i, l in enumerate(lines):
        if not l.strip().startswith("Level Part=CEntityWalking"):
            continue
        depth, nm, specs, cur = 0, None, [], None
        for j in range(i + 1, min(i + 60000, len(lines))):
            s = lines[j].strip()
            if s == "{":
                depth += 1
            elif s == "}":
                depth -= 1
                if depth == 0:
                    break
            elif depth == 1 and s.startswith("Name=") and nm is None:
                nm = s[5:]
            elif s == "Activity=CAIInteractionSpecifier":
                cur = {"marked": False}
                specs.append(cur)
            elif cur is not None and s == "Marked For Deletion=1" and "type" not in cur:
                cur["marked"] = True
            elif cur is not None and s.startswith("Interaction Type=") and "type" not in cur:
                cur["type"] = s[17:].split("/")[-1]
        if nm == name:
            out[len(out) + 1] = [c.get("type", "?") for c in specs if not c["marked"]]
    return out


def events(stem):
    raw = (b.SAVES / (stem + ".sav")).read_bytes()
    for _, t in savecheck.streams(raw):
        ev = re.findall(r"Event Description=([^\r\n]*)", t)
        if ev:
            return ev
    return []


def touch(stem, ua, tag, keep_as):
    """Walk into the nearest creature shown as `ua`, re-reading where it is from a save each step, then stand 20 s."""
    with b.keep_saves(), b.run("QA touch: %s in %s" % (ua, stem), minutes=14):
        start(stem)
        n0 = len(events(stem))
        for k in range(8):
            b.save()
            near = [w for w in walkers(b.BOT_SAVE) if w[2] == ua]
            if not near:
                note("%s: no %s left in the save (step %d)" % (tag, ua, k))
                break
            d, _, _, x, y = near[0]
            note("%s: step %d, nearest %s %d px away" % (tag, k, ua, d))
            if d < 40:
                break
            cam = b.view()
            gx, gy = x - cam[0], y - cam[1]
            if not (0 <= gx <= 800 and 0 <= gy <= 440):
                b.centre_on_player()
                b.save()
                cam = b.view()
                gx, gy = x - cam[0], y - cam[1]
            b.click(*b.at(min(max(gx, 20), 780), min(max(gy, 30), 430)))
            b.wait(4)
            if b.replies():
                snap("%s_conversation_%d" % (tag, k))
                b.choose(len(b.replies()), settle=3)
        b.wait(20)
        snap(tag)
        b.save(keep_as)
        report(tag, keep_as)
        ev = events(keep_as)
        note("%s: new log lines: %s" % (tag, " | ".join(ev[n0:])[:1500]))
        b.quit_game()


if __name__ == "__main__":
    cmd = sys.argv[1]
    if cmd == "specs":
        for k, v in specifiers(sys.argv[2], sys.argv[3]).items():
            print(k, v)
    if cmd == "touch":
        touch(sys.argv[2], sys.argv[3], sys.argv[4], sys.argv[5])
    if cmd == "truce":
        truce(sys.argv[2])
    elif cmd == "jump":
        jump_from(sys.argv[2], sys.argv[3], sys.argv[4])
    if cmd == "prep":
        prep(sys.argv[2], sys.argv[3])
    elif cmd == "look":
        look(sys.argv[2], sys.argv[3], int(sys.argv[4]) if len(sys.argv) > 4 else 0)
    elif cmd == "talk":
        talk(sys.argv[2], sys.argv[3], [int(x) for x in sys.argv[4].split(",") if x], sys.argv[5] if len(sys.argv) > 5 else "talk",
             keep_as=sys.argv[6] if len(sys.argv) > 6 else None)
    elif cmd == "walk":
        walk(sys.argv[2], sys.argv[3], sys.argv[4], pick=int(sys.argv[5]) if len(sys.argv) > 5 else None)
