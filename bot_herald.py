"""Play bot: the Bonecaller's herald meets a player leaving the Doomed Plateau's arrival door (Fixt HX rows).

Loads beforefloor2, takes the kit's jump to the arrival door (bot_plateau.jump), answers the knight, and walks off the
door in DIRECTION in short steps, re-centring the camera before each (it does not follow), until the herald's offer
opens. Then it accepts and saves, or with `probe` refuses (a refused herald stays and fights rather than walking home)
and saves at once, so the save shows about where the herald was when the offer opened. Escape does not close an offer. Reports the herald's position, AIs and walk state.
The player's QuickSave and Autosave are put back afterwards.

    python bot_herald.py [west|north|southwest|south] [probe] [wait]
"""
import math
import re
import sys

import playbot as b
import savecheck
from bot_plateau import jump

P = b.Path(b.__file__).parent / "playbot_shots"
DIRS = {"west": (-1, 0), "north": (0, -1), "south": (0, 1), "southwest": (-0.75, 0.9)}   # south of the door is a cliff
name = sys.argv[1] if len(sys.argv) > 1 else "west"
d = DIRS[name]
PROBE = "probe" in sys.argv[2:]
WAIT = "wait" in sys.argv[2:]     # HX14: hold the offer a minute before answering
CR = chr(13)


def snap(tag):
    b.shot(str(P / ("herald_" + tag + ".png")))
    b.step("screenshot herald_%s.png" % tag)


def field(blk, key):
    return [m.split(CR)[0] for m in re.findall(key + "=([^" + CR + chr(10) + "]*)", blk)]


with b.keep_saves(), b.run("herald walks up: %s%s" % (name, ", probe" if PROBE else ", wait" if WAIT else ""), minutes=16):
    jump("beforefloor2")
    rs = b.replies()
    if rs:
        b.step("answering the knight (%d replies)" % len(rs))
        b.choose(1)
    offer = None
    # one save to find the player; then long steps, each followed by an edge scroll of the distance just walked, so the
    # camera keeps up without two menu saves a step (a minute standing still among the dead)
    gx, gy = b.centre_on_player()
    x0, y0, sc = b.frame()
    for n in range(12):
        tx, ty = min(max(gx + d[0] * 360, 20), 780), min(max(gy + d[1] * 160, 30), 410)
        b.step("step %d: player near game pixel %d, %d; clicking %d, %d" % (n + 1, gx, gy, tx, ty))
        b.click(*b.at(tx, ty))
        for k in range(6):
            b.wait(1)
            rs = b.replies()
            if rs:
                offer = rs
                b.step("the offer opened %d s after the click" % (k + 1))
                break
            if k == 3:
                snap("walk_%d" % (n + 1))
        if offer:
            break
        # assume the walk got there; scroll the camera to bring that point back to the middle
        ddx, ddy = tx - 400, ty - 220
        if abs(ddx) > 60:
            b.move(int(x0) + 1 if ddx < 0 else int(x0 + 800 * sc) - 2, int(220 * sc))
            b.wait(abs(ddx) / b.SCROLL)
        if abs(ddy) > 60:
            b.move(int(x0 + 400 * sc), 1 if ddy < 0 else b.screen_size()[1] - 2)
            b.wait(abs(ddy) / b.SCROLL)
        b.move(int(x0 + 400 * sc), int(300 * sc))
        gx, gy = 400 if abs(ddx) > 60 else tx, 220 if abs(ddy) > 60 else ty
        if n % 4 == 3:                 # every fourth step, check where the player really is
            gx, gy = b.centre_on_player()
    assert offer, "no conversation opened after ten steps"
    snap("offer")
    # the player is somewhere on the last step's walk, from where it started (gx, gy) to its target (tx, ty), when the
    # scene freezes them; frame that whole walk, with room round it for a herald a few hundred units off
    b.shot_region(str(P / "herald_offer_close.png"), min(gx, tx) - 280, min(gy, ty) - 200, max(gx, tx) + 280, max(gy, ty) + 180)
    b.step("screenshot herald_offer_close.png, framing the player's last step")
    b.step("offer replies: %d" % len(offer))
    if WAIT:
        for s in (20, 40, 60):
            b.wait(20)
            snap("offer_held_%ds" % s)
            b.step("offer still open after %d s: %s" % (s, bool(b.replies())))
    if PROBE:
        b.choose(2, settle=1)      # No. Get out of my way: a refused herald stays and fights, so the save shows where it was
    else:
        b.choose(1, settle=3)          # I will hear him.
        snap("after_accept")
    b.save()
    me = b.player(b.BOT_SAVE)
    raw = (b.SAVES / (b.BOT_SAVE + ".sav")).read_bytes()
    live = [t for _, t in savecheck.streams(raw) if t.lstrip().startswith("CLayerHolder")][-1]
    i = live.find("User Assigned Name=Herald of the Bonecaller")
    if i < 0:
        b.step("no herald in the save")
    else:
        s = live.rfind("Level Part=", 0, i)
        blk = live[s:live.find("Level Part=", i)]
        hx, hy = float(field(blk, "Position X")[-1]), float(field(blk, "Position Y")[-1])
        b.step("herald at %d, %d; player at %d, %d; %d apart" % (hx, hy, me[0], me[1], math.dist((hx, hy), me)))
        b.step("herald AIs: %s" % sorted(set(re.findall("(?:Activity|AI|Temporary Task AI)=(C[A-Za-z]+)", blk))))
        b.step("herald category: %s" % field(blk, "Category")[-1:])
        for k in ("Destination", "Final Dest", "Pos Moving From", "Move Finished", "Failed Path", "Num Failed Paths"):
            v = field(blk, k)
            if v:
                b.step("herald %s: %s" % (k, v[:2]))
    b.quit_game()
