"""Play bot: from a save in the crypt, reach the Doomed Plateau's arrival door through the kit's jump.

    python bot_plateau.py [save stem]      # default beforefloor2

As a module, `jump(stem)` does the same inside a caller's run (bot_herald.py uses it, so one process holds the saves'
backup across the jump's autosave).
"""
import sys
import playbot as b

P = b.Path(b.__file__).parent / "playbot_shots"


def jump(stem="beforefloor2", tough=True, factions=()):
    """tough: take the kit's "Make me hard to kill" first, so the walk is not ended by whatever is there. factions:
    options of the kit's "Factions and titles" page to take before the jump (see the loop below)."""
    if b.running():
        b.quit_game()
        b.wait(2)
    b.launch(20)
    b.load_save(stem, 30)
    b.save()
    b.click_entity("Fang", lift=10)
    b.wait(5)
    rs = b.replies()
    b.step("companion replies: %d" % len(rs))
    b.choose(1)                                   # [TEST KIT] Open the playtest menu.
    rs = b.replies()
    b.step("menu replies: %d" % len(rs))
    from bot_qa import KIT_MENU
    assert len(rs) == KIT_MENU, rs   # the menu's replies, Bot orders and Go anywhere included
    if tough or factions:
        b.choose(6)                               # Character setup.
        rs = b.replies()
        assert len(rs) == 7, rs                   # Character setup, Factions and titles included
        if tough:
            b.choose(1)                           # Make me hard to kill.
        if factions:
            b.choose(2)                           # Factions and titles.
            assert len(b.replies()) == 7
            for f in factions:                    # 1 Templar, 2 Inquisitor, 3 Saladin, 4 Wielder, 5 Necromancer, 6 Khan's Champion
                b.choose(f)
            b.choose(7)                           # Back, to Character setup
        b.choose(7)                               # Back, to the menu
        rs = b.replies()
        assert len(rs) == KIT_MENU, rs            # the menu's replies, Bot orders and Go anywhere included
    b.choose(2, settle=20)                        # The Doomed Plateau
    b.shot(str(P / "plateau_arrival.png"))


if __name__ == "__main__":
    stem = sys.argv[1] if len(sys.argv) > 1 else "beforefloor2"
    with b.keep_saves(), b.run("jump from %s to the Doomed Plateau" % stem, minutes=5):
        jump(stem)
