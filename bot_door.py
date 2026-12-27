"""Play bot: go through a door into a map the base save has never visited, and photograph what is there.

New entities do not appear on a save that has already visited their map, so a spawner placed with the map editor is
tested by entering a map for the first time. The bot's base save (pybcnv2) has visited only the Gate District. This
copies the save with the player at (x, y), then clicks a door by its entity name, or, for a target written `@x,y`
(several as `@x,y;x,y`, tried in turn), clicks that map point to walk into a map exit there, and grabs the screen until the time runs out. Then it saves and
logs the walking creatures nearest the player, read from the save, so a creature off screen is still found (a save
fails in combat, and is then left out).

    python bot_door.py [base save] [door or @x,y] [x y] [seconds]
    python bot_door.py pybcnv2 "@1300,3360;1550,3300" 1420 3200     # the default: south into the exit to the Crossroads

The Gate District's exit to the Crossroads is a walk-in area round (1400, 3300) leading to its spawn point From
Barcelona. Its Guard on Bridge patrols across it, and a click on him is not a step into the exit: one run in two
stayed put with him at the click point, so the default tries points either side of his beat. Its Blacksmith door did not work for this: clicked from beside it, the player walked into the doorway and
stopped, under a red no-entry cursor (2026-12-26); why was not found.

First used 2026-12-26 for a Sand Serpent spawner placed in the Crossroads with the map editor's Add Creature Spawner.
"""
import sys
import time

import playbot as b
import bot_qa as qa
import bot_summon as bs


def changed(a, b_, step=24):
    """mean difference (0-255) between two grabs over the game view, sampled: a new map changes nearly every pixel"""
    w, h, ra = a
    rb = b_[2]
    tot = n = 0
    for y in range(int(h * 0.05), int(h * 0.6), step):
        for x in range(int(w * 0.1), int(w * 0.9), step):
            i = (y * w + x) * 3
            tot += abs(ra[i] - rb[i]) + abs(ra[i + 1] - rb[i + 1]) + abs(ra[i + 2] - rb[i + 2])
            n += 3
    return tot / max(n, 1)


def run(base="pybcnv2", door="@1300,3360;1550,3300", x=1420.0, y=3200.0, seconds=30):
    bs.prepare(base, x, y)
    frames = []
    try:
        with b.keep_saves(), b.run("go through %s and watch" % door, minutes=25):
            qa.start(bs.STEM)
            b.save()                                # click_entity and view read the scratch save
            before = b.grab()
            for attempt in range(3):                # a click can be lost (one run in two, 2026-12-26): try again
                if door.startswith("@"):
                    pts = door[1:].split(";")
                    wx, wy = map(float, pts[attempt % len(pts)].split(","))
                    cam = b.view()
                    gx, gy = wx - cam[0], wy - cam[1]
                    assert 20 <= gx <= 780 and 30 <= gy <= 390, "%s is off screen at game %d, %d" % (door, gx, gy)
                    b.click(*b.at(gx, gy))
                else:
                    b.click_entity(door, lift=40)
                b.wait(8)
                d = changed(before, b.grab())
                qa.note("clicked %s (try %d): the view changed by %.0f" % (door, attempt + 1, d))
                if d > 25:
                    break
            t0 = time.time()
            while time.time() - t0 < seconds:
                frames.append((time.time() - t0, b.grab()))
                time.sleep(0.4)
            qa.note("grabbed %d frames in %.1f s" % (len(frames), time.time() - t0))
            try:
                import savequery
                b.save()
                me = b.player(b.BOT_SAVE)
                qa.note("player at %.0f, %.0f in %s" % (me[0], me[1], b.view()))
                for d, nm, ua, wx, wy in savequery.walkers_in(b.BOT_SAVE)[:14]:
                    qa.note("  %6.0f  %-30s %-22s %.0f, %.0f" % (d, nm, ua or "", wx, wy))
            except Exception as exc:                  # in combat, or the save failed: the frames are the record
                qa.note("no save read: %s" % exc)
            b.quit_game()
    finally:
        (b.SAVES / (bs.STEM + ".sav")).unlink(missing_ok=True)
    qa.P.mkdir(exist_ok=True)
    for k, (t, (w, h, rgb)) in enumerate(frames):
        path = qa.P / ("qa_door_%02d.png" % k)
        b.png(str(path), w, h, rgb, 2)
        print("%s at %.1f s" % (path.name, t))


if __name__ == "__main__":
    a = sys.argv[1:]
    run(a[0] if a else "pybcnv2", a[1] if len(a) > 1 else "@1300,3360;1550,3300",
        *(map(float, a[2:4]) if len(a) > 3 else (1420.0, 3200.0)), *([float(a[4])] if len(a) > 4 else []))
