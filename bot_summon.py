"""Play bot: summon a creature from Raymundo's [TEST] menu and photograph it fighting.

The enemy editor's **Spawn it in the game** puts a "Summon: <name>" reply in the test menu of Raymundo the Bowyer
(Barcelona Gate District; his entity is `Vendor 2`). This copies a base save in that map, moves the player next to him
on open ground, talks to him, opens the test menu, picks a summon, and grabs the screen until the time runs out.
Combat blocks saving, so the pictures, with the combat log panel in them, are the record. Frames are held in memory
and written as PNGs after the game closes.

    python bot_summon.py [base save] [reply] [x y] [flee]     # default: pybcnv2, reply 1, the player at 880, 2150

With `flee`, the player runs from one far corner of the screen to the other every few seconds after the summon, so
the creature has to follow and its walk is seen: the test menu summons it within 80 units, where it attacks without
moving (2026-12-26). Reply 0 says Goodbye instead of summoning, and with `flee` the bot then saves after each leg and
logs where the player really is: the movement test, with nothing to fight.

The first flee run did not move the player. The movement test found why: its far corners took the player west into
the Barcelona Merchant under the market stall, whose conversation opened and held every later click; the camera does
not follow the player either, so a run to a far corner leaves the chase out of shot. Two of the corners were also at
game y 420, on the HUD's top edge. The legs are now short runs over the open ground south of Raymundo and back, given
as map positions, and a conversation opening on the way is logged.

Install and enable the mod with the test menu first (the editor's **Install my mod in the game**, or modmanager.py).
The default spot is south-west of Raymundo, away from the tower beside him: from its other side a fight happened
behind the tower and could not be seen (2026-12-22). One grab takes about 5 seconds, so expect a frame every few
seconds, not an animation.

First used 2026-12-22 on a ghoul fitted by gr2_fit.py (docs/adding-a-new-character.md, Recipe G): two frames showed it
beside the player and mid-swing, and the log read "Grave Ghoul hit Antonio Gula for 10 (10 Slashing Damage)".
"""
import re
import struct
import sys
import time
import zlib

import playbot as b
import bot_qa as qa

STEM = "botsummon"          # the save copy this run plays; deleted afterwards
WHO = "Vendor 2"            # Raymundo the Bowyer: his entity name


def prepare(base, x, y):
    """Copy SaveGames/<base>.sav to STEM, with the player at (x, y), the camera on them, and the save dated now so it
    heads the load list."""
    raw = (b.SAVES / (base + ".sav")).read_bytes()
    z = raw.rfind(b"\xe9\x03\x00\x00")                # the live layer: the last blob, u32 1001, u32 clen, u32 rawlen
    ver, clen, rlen = struct.unpack_from("<3I", raw, z)
    assert ver == 1001 and z + 12 + clen == len(raw), "the live layer is not the last thing in the save"
    t = zlib.decompress(raw[z + 12:]).decode("latin-1")
    i = t.index("\n\t\t\t\tName=Player1\r")
    a = t.rindex("Level Part=CEntityWalking", 0, i)
    seg, n1 = re.subn(r"\n\t\t\t\tPosition X=[^\r\n]*", "\n\t\t\t\tPosition X=%g" % x, t[a:], count=1)
    seg, n2 = re.subn(r"\n\t\t\t\tPosition Y=[^\r\n]*", "\n\t\t\t\tPosition Y=%g" % y, seg, count=1)
    seg, n3 = re.subn(r"Targeting Position=[^\r\n]*", "Targeting Position=%f,%f" % (x, y), seg, count=1)
    t = t[:a] + seg
    vx, vy = int(x - 400), int(y - 220)
    t, n4 = re.subn(r"\tView Position=[^\r\n]*", "\tView Position=%f,%f" % (vx, vy), t, count=1)
    t, n5 = re.subn(r"\tInt View Position=[^\r\n]*", "\tInt View Position=%d,%d" % (vx, vy), t, count=1)
    assert (n1, n2, n3, n4, n5) == (1, 1, 1, 1, 1), "the save's player or camera was not where expected"
    body = t.encode("latin-1")
    comp = zlib.compress(body, 6)
    out = raw[:z] + struct.pack("<3I", 1001, len(comp), len(body)) + comp
    now = int(time.time())
    m = re.search(rb"Save Date and Time=(\d\d/\d\d/\d\d \d\d:\d\d:\d\d)\r?\n\tSaveDateAndTimeNumeric=(\d+)", out[:400])
    out = (out[:m.start(1)] + time.strftime("%m/%d/%y %H:%M:%S", time.localtime(now)).encode()
           + out[m.end(1):m.start(2)] + str(now).encode() + out[m.end(2):])
    (b.SAVES / (STEM + ".sav")).write_bytes(out)


ZOOM = (250, 20, 590, 290)    # game pixels round the player (drawn about 420, 140 in the frames) that the close-ups keep


# where the player runs to with `flee`, in turn: map positions on the open ground south of Raymundo, between the market
# stall (its merchant opens a conversation) and the round tower east of the start (a click on it does nothing), so the
# chase stays on camera. Clicks are kept inside walk_to's limits (game y 30 to 390). Measured 2026-12-26.
FLEE = [(1000, 2260), (900, 2100)]
LEG = 5.0                   # seconds between flee clicks


def flee_click(cam, legs):
    wx, wy = FLEE[legs % len(FLEE)]
    gx, gy = min(max(wx - cam[0], 20), 780), min(max(wy - cam[1], 30), 390)
    if b.replies():
        qa.note("flee %d: a conversation is open" % (legs + 1))
    qa.note("flee %d: to %d, %d, clicking game %d, %d" % (legs + 1, wx, wy, gx, gy))
    b.click(*b.at(gx, gy))


def greyed(grab, below=90):
    """True once the world has gone grey: the game drains the colour when the player dies (the Grim Reaper screen).
    Mean saturation (0-255, as HSV) over the middle of the screen measured 121 alive, 37 to 50 dead, 79 at the main
    menu (2026-12-26). After death a flee click can land on the death screen's Exit and drop the game to the menu."""
    w, h, rgb = grab
    tot = n = 0
    for y in range(int(h * 0.05), int(h * 0.6), 16):
        for x in range(int(w * 0.1), int(w * 0.9), 16):
            r, g, b_ = rgb[(y * w + x) * 3:(y * w + x) * 3 + 3]
            hi = max(r, g, b_)
            tot += (hi - min(r, g, b_)) * 255 // hi if hi else 0
            n += 1
    return n and tot / n < below


def conversation_closed(limit=6.0):
    """wait until no replies show: a click while the conversation is closing is lost"""
    t0 = time.time()
    while time.time() - t0 < limit:
        if not b.replies():
            return True
        time.sleep(0.3)
    return False


def run(base="pybcnv2", reply=1, x=880.0, y=2150.0, seconds=25, flee=False):
    prepare(base, x, y)
    frames, fr = [], None
    try:
        with b.keep_saves(), b.run("summon test-menu reply %d and watch" % reply, minutes=25):
            qa.start(STEM)
            for attempt in range(4):
                if b.replies():
                    break
                b.save()                        # click_entity reads positions from the scratch save
                b.click_entity(WHO, lift=30)
                b.wait(6)
            qa.note("raymundo: %d replies" % len(b.replies()))
            if b.replies():
                b.choose(1, settle=4)           # [TEST] Show me the items I am testing.
                qa.note("menu: %d replies" % len(b.replies()))
                b.choose(reply or len(b.replies()), settle=0)    # 0: the last reply, Goodbye
                fr = b.frame()
                cam = b.view() if flee else None            # from the save that found Raymundo; it does not follow
                if flee:
                    qa.note("conversation closed: %s" % conversation_closed())
                if flee and not reply:                      # the movement test: where does each click take them?
                    b.save()
                    qa.note("player at %.0f, %.0f" % b.player(b.BOT_SAVE))
                    for legs in range(4):
                        flee_click(cam, legs)
                        frames.append((0.0, b.grab()))
                        b.wait(LEG)
                        frames.append((0.0, b.grab()))
                        b.save()
                        qa.note("player at %.0f, %.0f" % b.player(b.BOT_SAVE))
                else:
                    t0, legs = time.time(), 0
                    while time.time() - t0 < seconds:
                        if flee and time.time() - t0 > LEG * legs:
                            if frames and greyed(frames[-1][1]):
                                qa.note("the player is dead: no more flee clicks")
                                flee = False
                            else:
                                flee_click(cam, legs)
                                legs += 1
                        frames.append((time.time() - t0, b.grab()))
                        time.sleep(0.4)
                    qa.note("grabbed %d frames in %.1f s" % (len(frames), time.time() - t0))
            b.quit_game()
    finally:
        (b.SAVES / (STEM + ".sav")).unlink(missing_ok=True)
    qa.P.mkdir(exist_ok=True)
    for k, (t, (w, h, rgb)) in enumerate(frames):
        path = qa.P / ("qa_summon_%02d.png" % k)
        b.png(str(path), w, h, rgb, 2)
        print("%s at %.1f s" % (path.name, t))
        if fr:
            close_up(qa.P / ("qa_summon_zoom_%02d.png" % k), w, rgb, fr)


def close_up(path, w, rgb, fr):
    """The area round the player at the screen's full resolution: the game has no zoom and draws 800x600 scaled up to
    the screen, so this is as close as a camera gets; every pixel the game drew there, none resampled."""
    x0, y0, s = fr
    l, t, r, bt = (int(x0 + ZOOM[0] * s), int(y0 + ZOOM[1] * s), int(x0 + ZOOM[2] * s), int(y0 + ZOOM[3] * s))
    rows = [rgb[(y * w + l) * 3:(y * w + r) * 3] for y in range(t, bt)]
    import png_io
    png_io.write_rgb(path, r - l, bt - t, b"".join(rows))


if __name__ == "__main__":
    a = sys.argv[1:]
    flee = "flee" in a
    a = [v for v in a if v != "flee"]
    run(a[0] if a else "pybcnv2", int(a[1]) if len(a) > 1 else 1,
        *(map(float, a[2:4]) if len(a) > 3 else (880.0, 2150.0)), flee=flee)
