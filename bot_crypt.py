"""Play bot: the crypt fixes of 2026-12-08 (Fixt qa.md CK rows), from `beforefloor2`, on the truce route.

    python bot_crypt.py

One run, in order:
  1. CK17/CK18 -- once on the Plateau, a save says where the Bonewright and the Revenant Sergeant stand and what they wear.
  2. CK13 -- walk west until the herald's offer opens; hold it a minute, screenshots at 0/20/40/60 s, then accept.
  3. CK5 -- walk back east to the door: the door knight should walk into the path and open "Stand there..." (replies
     counted, screenshots each second of the walk-up).
  4. CK2 -- "I will go.": the scene ends; a save shows `Fixt door stopped you` and `Fixt door warned you` active.
  5. CK3 -- walk out west and back east: the alarm, so a save shows the knights' hostility marker active.

The sworn rows (CK1, CK4, CK11) need the Bonecaller, whose lobe a straight-line walk cannot reach; Jehanne (CK8-CK10)
and the Ganglers (CK14-CK16) are not on this route.
"""
import math
import re

import playbot as b
import savecheck
from bot_plateau import jump

P = b.Path(b.__file__).parent / "playbot_shots"
HOSTILE = "knights are frickin pissed at player"


def snap(tag):
    P.mkdir(exist_ok=True)
    b.shot(str(P / ("crypt_" + tag + ".png")))


def keep(tag):
    P.mkdir(exist_ok=True)
    (P / ("crypt_" + tag + ".sav")).write_bytes((b.SAVES / (b.BOT_SAVE + ".sav")).read_bytes())


def live():
    raw = (b.SAVES / (b.BOT_SAVE + ".sav")).read_bytes()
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
    return m.group(1) == "1" if m else True   # a save writes Active= only when it is off


def creature(t, display):
    """(x, y, model) of the first creature whose User Assigned Name is `display`."""
    i = t.find("User Assigned Name=" + display + "\r")
    if i < 0:
        return None
    s = t.rfind("Level Part=", 0, i)
    blk = t[s:t.find("Level Part=", i)]
    xs, ys = re.findall(r"Position X=([-\d.]+)", blk), re.findall(r"Position Y=([-\d.]+)", blk)
    models = [m for m in re.findall(r"Model=([^\r\n]*)", blk) if m.startswith("Characters/")]
    return (round(float(xs[-1])), round(float(ys[-1])), models[:1])


def centre(until, tag):
    """centre_on_player, but a conversation that opens meanwhile ends the walk instead of failing the centring; each
    save it makes logs the quiet gate's markers (CK22/23)."""
    try:
        g = b.centre_on_player()
    except RuntimeError:
        got = until()
        if got:
            b.step("%s: a conversation opened while centring" % tag)
            return None, got
        raise
    t = live()
    b.step("%s: calm=%s struck=%s herald met=%s" % (tag, active(t, "Fixt the hill is calm"), active(t, "Fixt dead struck"),
                                                    active(t, "Fixt herald met")))
    return g, None


def walk(d, steps, until, wait_each=6, tag="walk"):
    """Short steps in direction d (game pixels), the camera scrolled after each, until `until()` returns something."""
    g, got = centre(until, tag)
    if got:
        return got
    gx, gy = g
    x0, y0, sc = b.frame()
    for n in range(steps):
        tx, ty = min(max(gx + d[0] * 360, 20), 780), min(max(gy + d[1] * 160, 30), 390)
        b.step("%s %d: clicking %d, %d" % (tag, n + 1, tx, ty))
        b.click(*b.at(tx, ty))
        for k in range(wait_each):
            b.wait(1)
            got = until()
            if got:
                b.step("%s: it happened %d s after step %d" % (tag, k + 1, n + 1))
                return got
        ddx = tx - 400
        if abs(ddx) > 60:
            b.move(int(x0) + 1 if ddx < 0 else int(x0 + 800 * sc) - 2, int(220 * sc))
            b.wait(abs(ddx) / b.SCROLL)
        b.move(int(x0 + 400 * sc), int(300 * sc))
        gx, gy = (400, ty) if abs(ddx) > 60 else (tx, ty)
        got = until()                        # a conversation can open while the camera scrolls
        if got:
            b.step("%s: it happened during the scroll after step %d" % (tag, n + 1))
            return got
        if n % 4 == 3:
            g, got = centre(until, tag)
            if got:
                return got
            gx, gy = g
    return None


with b.keep_saves(), b.run("crypt fixes, truce route (CK13, CK5, CK2, CK3, CK17, CK18)", minutes=35):
    jump("beforefloor2")
    if b.replies():
        b.step("answering the door knight's greeting")
        b.choose(1)
    # 1. the captains, from a save
    b.save()
    t = live()
    for who, want in (("Bonewright", (2060, 3323)), ("Revenant Sergeant", (5115, 1965))):
        c = creature(t, who)
        if not c:
            b.step("CK17/18: %s is not in the save yet" % who)
        else:
            b.step("CK17/18: %s at %s (placed for %s, %d off), model %s" % (who, c[:2], want, math.dist(c[:2], want), c[2]))
    # 2. the herald's offer, held a minute
    # CK22/23: the herald comes only when nobody on your side has hit the dead for a few seconds
    offer = walk((-1, 0), 12, b.replies, tag="west")
    if not offer:
        b.step("CK23: no offer while walking; standing still 20 s for the hill to calm")
        for _ in range(20):
            b.wait(1)
            if b.replies():
                offer = True
                break
    assert offer, "no herald offer after twelve steps west and 20 s standing"
    snap("offer_0s")
    for s in (20, 40, 60):
        b.wait(20)
        snap("offer_%ds" % s)
        b.step("CK13: offer still open at %d s: %s" % (s, bool(b.replies())))
    b.choose(1, settle=3)                    # I will hear him: the truce
    b.save()
    keep("accepted")
    t = live()
    b.step("CK24: truce right after accepting: %s | calm %s | struck %s" % (
        active(t, "Fixt undead truce"), active(t, "Fixt the hill is calm"), active(t, "Fixt dead struck")))
    b.wait(10)
    snap("truce_10s")
    b.save()
    keep("accepted_10s")
    t = live()
    b.step("CK24: truce 10 s later: %s" % active(t, "Fixt undead truce"))
    # 3. back to the door knight: the game's own pathing round the walls, a save each step; his walk-up holds the
    # controls up to ten seconds before the conversation opens
    seen = []

    class Met(Exception):
        pass

    def met(rs):
        snap("challenge_open")
        seen.append(len(rs))
        raise Met()                          # stop walking: the next step would save over an open conversation
    try:
        b.walk_to("Knight Intro Talker", on_conversation=met, steps=14, near=60, reply_wait=16)
    except Met:
        pass
    assert seen, "CK5 FAIL: walked back to the door knight under the truce and nobody stopped me"
    rs = b.replies()
    snap("challenge")
    b.step("CK5: a conversation opened with %d replies" % len(rs))
    b.choose(len(rs), settle=3)              # I will go. (the last reply)
    snap("after_go")
    b.save()
    t = live()
    b.step("CK2: stopped=%s warned=%s hostile=%s" % (active(t, "Fixt door stopped you"), active(t, "Fixt door warned you"), active(t, HOSTILE)))
    # 5. out and back: the alarm
    walk((-1, 0), 3, lambda: None, wait_each=3, tag="out")
    walk((1, 0), 4, lambda: None, wait_each=5, tag="back")
    snap("return")
    b.save()
    t = live()
    b.step("CK3: hostile=%s (the knights' marker after coming back)" % active(t, HOSTILE))
    b.quit_game()
