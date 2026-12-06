"""One-time play bot calibration: the quicksave key, screen-to-world, and a companion click. Takes over the PC for up
to 8 minutes; the player's QuickSave.sav is put back afterwards.

    python bot_calibrate.py [save stem]      # default beforefloor2: a loaded game with a companion near the player
"""
import sys
import time
from pathlib import Path

import playbot as b

OUT = Path(__file__).resolve().parent / "playbot_shots"
OUT.mkdir(exist_ok=True)
stem = sys.argv[1] if len(sys.argv) > 1 else "beforefloor2"


def snap(name):
    p = OUT / (time.strftime("%H%M%S_") + name + ".png")
    b.shot(str(p))
    b.step("screenshot " + p.name)


with b.run("calibration on " + stem, minutes=8):
    b.step("launching the game")
    if not b.running():
        b.launch(20)
        b.step("loading " + stem)
        b.load_save(stem, 30)
    snap("loaded")
    b.calibrate()
    snap("calibrated")
    b.save()
    me = b.player(b.BOT_SAVE)
    ents = b.entities(b.BOT_SAVE)
    for who in ("Fang", "Distressed Sailor"):
        if who in ents:
            x, y, _ = ents[who][0]
            sx, sy = b.world_to_screen(x, y, me)
            b.step("clicking %s at world %d, %d -> screen %d, %d" % (who, x, y, sx, sy))
            b.click(sx, sy)
            b.wait(3)
            snap("clicked_" + who.replace(" ", "_"))
            b.key("ESC")
            b.wait(1)
            break
    b.quit_game()
