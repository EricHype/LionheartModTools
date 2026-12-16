"""Play bot: the overnight QA of Fixt 0.99.61's crypt rows (qa.md CK), in stages that leave named saves behind.

    python bot_qa.py prep DEST SAVE        # beforefloor2, hard to kill, Go anywhere to a Plateau place, save as SAVE
    python bot_qa.py look SAVE TAG         # load SAVE, save again, log the Plateau markers and the player, screenshot
    python bot_qa.py talk SAVE WHO N,N,..  # load SAVE, walk to WHO, click it, screenshot each node, choose replies N...
    python bot_qa.py walk SAVE WHO TAG     # load SAVE, walk to WHO with conversations screenshotted, then save
    python bot_qa.py truce NAME            # beforefloor2 to the Plateau, accept the herald's truce, save as NAME
    python bot_qa.py jump SAVE DEST NAME   # Go anywhere within the map from SAVE, save as NAME
    python bot_qa.py touch SAVE UA TAG KEEP   # walk into the nearest creature displayed as UA, stand 20 s, save
    python bot_qa.py attack SAVE NAME TAG KEEP  # K-click (force attack) the nearest creature NAME six times, save, dump its state

Reading saves is savequery.py (`python savequery.py state SAVE NAME` and friends). How a QA night is planned, judged
and reported is docs/bot-qa.md.

Named saves (SaveGames/<SAVE>.sav, lowercase) stay after the run and are never overwritten (a taken name gets v2), so the next stage starts where this one stopped. Every stage
logs to playbot_shots/qa_run.log and keeps its screenshots as playbot_shots/qa_<tag>_*.png.
"""
import re
import sys

import playbot as b
import savequery as Q
from bot_jump import path_to

P = b.Path(b.__file__).parent / "playbot_shots"
PLATEAU = "4 Crypt/7 Doomed Plateau"
MARKERS = ["Fixt undead truce", "Fixt the hill is calm", "Fixt dead struck", "Fixt herald met", "Fixt truce grace",
           "Fixt sworn to the Bonecaller", "Fixt door stopped you", "Fixt door warned you",
           "knights are frickin pissed at player", "Fixt Bonecaller hailed", "Fixt Bonecaller fights", "Fixt oath honoured", "Fixt oath broken"]
# replies in the kit's first node: its menu.fragment entries, Bot orders., Go anywhere. and Nothing more.
KIT_MENU = 14


def note(msg):
    b.step(msg)
    P.mkdir(exist_ok=True)
    with open(P / "qa_run.log", "a", encoding="utf-8") as f:
        f.write(b.time.strftime("%m-%d %H:%M:%S ") + msg + "\n")


def snap(tag):
    P.mkdir(exist_ok=True)
    b.shot(str(P / ("qa_" + tag + ".png")))


def report(tag, stem=b.BOT_SAVE):
    t = Q.layer(stem)
    m = re.search(r"Partial File Name=([^\r\n]*)", t)
    note("%s: map %s, player %s" % (tag, m.group(1) if m else "?", b.player(stem)))
    note("%s: %s" % (tag, ", ".join("%s=%s" % (k, ("fired" if v else "not fired") if Q.fired(t, k) is not None else v)
                                    for k, v in Q.flags(t, MARKERS).items())))
    return t


def suspect(stem, name, tag, nearest=None):
    """Rule 2 of docs/bot-qa.md: before moving on from something that misbehaved, log everything the save says about it.
    The Bonewright's cause (a burning oval the truce never reached) sat in the save all night unread."""
    states = Q.state_in(stem, name)
    if nearest:
        me = Q.walkers_in(stem)[0][3:]
        states = sorted(states, key=lambda s: Q.math.dist(me, tuple(float(v) for v in s["position"])))[:nearest]
    for k, s in enumerate(states, 1):
        note("%s: suspect %s #%d: %s" % (tag, name, k, "; ".join("%s=%s" % kv for kv in s.items())))
    hits = Q.hits_on(Q.combat_log(stem), Q.state_in(stem, "Player1")[0]["display name"])
    by = {}
    for who, n in hits:
        by[who] = by.get(who, 0) + (n or 0)
    note("%s: hits on the player, by attacker: %s" % (tag, by))


def start(stem):
    if b.running():
        b.quit_game()
        b.wait(2)
    b.launch(20)
    b.load_save(stem, 30)


COMPANION_ROOT = 7       # replies on a companion's first node with the kit on: [TEST KIT] first


def _companion_talk(companion):
    """Click the companion until their own conversation opens. A click can land on whoever stands by them: a garrison
    knight's talk (c66master, 2026-12-15), or one of the dead, which is a blow and breaks a truce (c66instr), so a
    conversation with the wrong reply count is closed and the camera recentred before the next try."""
    for attempt in range(5):
        b.save()
        try:
            b.click_entity(companion, lift=10 if companion == "Fang" else 30)
        except AssertionError as e:
            # off screen (c66truce, 2026-12-15: Fang at game x 838); centre on the player, who he follows
            note("kit: %s; centring on the player" % e)
            b.centre_on_player()
            continue
        b.wait(5)
        r = len(b.replies())
        if r == COMPANION_ROOT:
            return
        if r:
            note("kit: the click opened a %d-reply conversation, not %s's; closing it" % (r, companion))
            for _ in range(4):
                if not b.replies():
                    break
                b.choose(len(b.replies()), settle=3)
            b.centre_on_player()
            continue
        note("kit: no conversation from %s on try %d" % (companion, attempt + 1))
        b.walk_to(companion, near=100)
    raise AssertionError("no conversation with %s in 5 tries" % companion)


def kit_jump(dest, companion="Fang"):
    """The kit from a companion: Make me hard to kill, then Go anywhere to `dest` on the Plateau."""
    mp, dest = dest.split("|") if "|" in dest else (PLATEAU, dest)
    steps = path_to(mp, dest)
    _companion_talk(companion)
    b.choose(1)                                 # [TEST KIT] Open the playtest menu.
    rs = b.replies()
    assert len(rs) == KIT_MENU, "kit menu: %d replies" % len(rs)
    b.choose(6)                                   # Character setup.
    assert len(b.replies()) == 7
    b.choose(1)                                   # Make me hard to kill.
    b.choose(7)                                   # Back, to the menu
    rs = b.replies()
    assert len(rs) == KIT_MENU, "kit menu again: %d replies" % len(rs)
    b.choose(len(rs) - 1)                         # Go anywhere.
    for n, (nid, idx, count) in enumerate(steps):
        rs = b.replies()
        assert len(rs) == count, "node %s: %d replies on screen, %d expected" % (nid, len(rs), count)
        b.choose(idx, settle=2 if n + 1 < len(steps) else 30)


def open_kit(companion="Fang"):
    """A companion's conversation, then [TEST KIT] Open the playtest menu."""
    _companion_talk(companion)
    b.choose(1)
    rs = b.replies()
    assert len(rs) == KIT_MENU, "kit menu: %d replies" % len(rs)


def order(label, companion="Fang", hard=True, settle=30):
    """Run one of the staged bot orders (bot_orders.py) from a companion's kit menu. The orders are paged ten to a node
    in staging order, with More... and Back. after each page; `hard` first takes "Make me hard to kill"."""
    import bot_orders
    labels = bot_orders.staged()
    assert label in labels, "not staged: %s (staged: %s)" % (label, labels)
    open_kit(companion)
    if hard:
        b.choose(6)                               # Character setup.
        assert len(b.replies()) == 7
        b.choose(1)                               # Make me hard to kill.
        b.choose(7)                               # Back, to the menu
        assert len(b.replies()) == KIT_MENU
    b.choose(KIT_MENU - 2)                        # Bot orders.
    i = labels.index(label)
    pages = [labels[k:k + 10] for k in range(0, len(labels), 10)]
    for n in range(i // 10):
        assert len(b.replies()) == len(pages[n]) + 2, "orders page %d" % (n + 1)
        b.choose(len(pages[n]) + 1)               # More...
    page = pages[i // 10]
    expect = len(page) + (2 if i // 10 + 1 < len(pages) else 1)
    assert len(b.replies()) == expect, "orders page: %d replies, %d expected" % (len(b.replies()), expect)
    note("order: %s" % label)
    b.choose(i % 10 + 1, settle=settle)


def batch(name, jobs, wait_minutes=60, retry_failed=False):
    """Run jobs [(tag, fn)] in order, keeping progress in playbot_shots/batch_NAME.json so a rerun after a stop starts
    at the first job not yet finished (2026-12-14: a batch was stopped for low memory six rows from its end, and all of
    it would have run again). A job short of memory waits for it, up to `wait_minutes`, rather than failing: Windows
    Update can hold 2 GB for an hour. A failed job is recorded and skipped on a rerun unless `retry_failed`."""
    import json
    import time
    path = P / ("batch_%s.json" % name)
    try:
        done = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        done = {}
    for tag, fn in jobs:
        if done.get(tag) == "done" or (done.get(tag, "").startswith("failed") and not retry_failed):
            note("batch %s: %s already %s" % (name, tag, done[tag][:80]))
            continue
        until = time.time() + wait_minutes * 60
        while True:
            free = b.free_memory_mb()
            if free >= b.MIN_FREE_MB or time.time() > until:
                break
            note("batch %s: %s waits, %d MB free" % (name, tag, free))
            time.sleep(60)
        try:
            fn()
            done[tag] = "done"
        except b.LowMemory as e:
            note("batch %s: stopped at %s, %s" % (name, tag, e))
            break
        except Exception as e:
            done[tag] = "failed %r" % e
            note("batch %s: %s FAILED %r" % (name, tag, e))
            if b.running():
                b.quit_game()
        finally:
            path.write_text(json.dumps(done, indent=1) + "\n", encoding="utf-8")
    return done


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
        kept = b.save(name)
        report("prep " + kept, kept)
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
            report(tag, b.save(keep_as or b.BOT_SAVE))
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
        kept = b.save(name)
        report("truce " + kept, kept)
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
        kept = b.save(name)
        report("jump " + kept, kept)
        b.quit_game()


# creatures `attack` re-aims at from a screenshot, by display name: a test on (r, g, b) that picks out only them
COLOURS = {"Revenant": b.red}


def _on_screen(x, y, strict=False):
    """Game pixel of world point (x, y), centring the camera first if it is off screen. Still off screen, it is clamped to
    the edge, which suits a walking click; with `strict` it is None instead. A blow clamped to the edge lands on empty
    ground (ck12, 2026-12-11: the Revenant was past the right edge and the K-click hit the floor beside it)."""
    cam = b.view()
    gx, gy = x - cam[0], y - cam[1]
    if not (20 <= gx <= 780 and 30 <= gy <= 430):
        b.centre_on_player()
        b.save()
        cam = b.view()
        gx, gy = x - cam[0], y - cam[1]
    if strict and not (20 <= gx <= 780 and 30 <= gy <= 430):
        return None
    return min(max(gx, 20), 780), min(max(gy, 30), 430)


def target(stem, name, clear=50):
    """(distance, x, y, display name) of the nearest living creature `name` with no party member within `clear` of it,
    or None. The first force-attack runs aimed at a corpse (a dead creature keeps its name, category Corpse) and at
    Fernand standing beside it, and proved nothing either way. Only companions count: the walk-up leaves the player
    40 px from the target, and counting the player stopped ck12c before its first blow."""
    t = Q.layer(stem)
    w = Q.walkers(t)
    me = (w[0][3], w[0][4])
    party = [(x, y) for _, nm, _, x, y in w if nm in PARTY and nm != "Player1"]
    best = None
    for s in Q.state(t, name):
        if "Corpse" in (s["category"] or "") or not s["active"]:
            continue
        x, y = (float(v) for v in s["position"])
        if any(Q.math.dist((x, y), p) < clear for p in party):
            continue
        d = Q.math.dist(me, (x, y))
        if best is None or d < best[0]:
            best = (d, x, y, s["display name"])
    return best


PARTY = {"Player1", "Fang", "Distressed Sailor"}


def _target_now(name, tag, clear, waits=5):
    """target() on a fresh save, waiting out a companion standing in the way: in a fight they step off within seconds,
    and LT12 and TH8 gave up on the troll chief the first time Fang stood beside it."""
    for k in range(waits + 1):
        near = target(b.BOT_SAVE, name, clear)
        if near or not target(b.BOT_SAVE, name, 0):
            return near
        if k < waits:
            note("%s: a companion is beside the %s; waiting 2 s (%d)" % (tag, name, k + 1))
            b.wait(2)
            b.save()
    return None


def attack(stem, name, tag, keep_as, blows=6, lift=30, held="K", reach=70, settle=0, clear=50):
    """Force an attack on the nearest creature `name` (its level-part name): click it with K held `blows` times, a save
    read between blows to follow it, then save.

    Holding K forces an attack on a creature that is not hostile (2026-12-11, `qaforcek`: four swings at a peaceful
    Revenant broke the oath and turned it hostile). Shift only attacks without moving (ReadMe, "Preventing Motion";
    `qaforce3`: no swing). Earlier runs aimed at a corpse and at a companion beside it; `target()` now skips both.

    `settle` waits that many seconds after loading (and closing any conversation the save opened in) before the
    first blow, e.g. past a truce's grace period.

    A creature in COLOURS is aimed at from a screenshot taken just before the click, not from the save: ck12 missed a
    wandering Revenant twice by aiming where the save had it. Each blow leaves a shot (TAG_blow_N), and the first blow that lands leaves a save, KEEPhit, made before the fight
    fills the log: in `qaforcek` the oath broke but its line had already gone from the saved log."""
    with b.keep_saves(), b.run("QA attack: %s in %s" % (name, stem), minutes=12):
        start(stem)
        if b.replies():
            # a save made mid-conversation (qatruce, on the truce's last line) reopens there
            note("%s: the save opened in a conversation; closing it" % tag)
            b.choose(len(b.replies()), settle=3)
        if settle:
            note("%s: waiting %d s before the first blow" % (tag, settle))
            b.wait(settle)
        log0 = Q.combat_log(stem)
        me = Q.state_in(stem, "Player1")[0]["display name"]
        first, fresh = None, False
        for k in range(blows):
            if not fresh:
                b.save()
            fresh = False
            near = _target_now(name, tag, clear)
            if not near:
                note("%s: no living %s clear of the party in the save (blow %d)" % (tag, name, k))
                break
            d, x, y, ua = near
            note("%s: the target is a %s, %d px away" % (tag, ua, d))
            if held and d > reach:
                # a held-key click may attack where you stand (Shift does), so walk to beside it first: a ground click
                # 40 px short of it, on the player's side
                px, py = Q.walkers_in(b.BOT_SAVE)[0][3:]
                f = 40 / d
                b.click(*b.at(*_on_screen(x + (px - x) * f, y + (py - y) * f)))
                b.wait(5)
                if b.replies():
                    note("%s: walking up opened a conversation; closing it" % tag)
                    b.choose(len(b.replies()), settle=3)
                b.save()
                near = _target_now(name, tag, clear)
                if not near:
                    note("%s: after the walk up, no living %s clear of the party (blow %d)" % (tag, name, k))
                    break
                d, x, y, ua = near
                note("%s: walked up, now %d px away" % (tag, d))
            aim = _on_screen(x, y - lift, strict=True)
            if not aim:
                note("%s: blow %d skipped, the %s is off screen even with the camera on the player" % (tag, k, ua))
                continue
            gx, gy = aim
            if ua in COLOURS:
                # aim from the screen: the save is a second old and the creature may have walked on
                seen = b.find_colour(COLOURS[ua], gx, gy)
                if not seen:
                    note("%s: blow %d skipped, no %s colours near where the save put it" % (tag, k, ua))
                    continue
                note("%s: the screen puts the %s %d px from where the save did" % (tag, ua, Q.math.dist(seen, (gx, gy))))
                gx, gy = seen
            note("%s: blow %d, %s-click %s %d px away" % (tag, k, held or "plain", name, d))
            if held:
                b.click_holding(*b.at(gx, gy), held)
            else:
                b.click(*b.at(gx, gy))
            b.wait(2)
            snap("%s_blow_%d" % (tag, k))       # a message the first hit prints is on screen now; the log may lose it
            b.wait(2)
            if b.replies():
                snap("%s_conversation_%d" % (tag, k))
                note("%s: the click opened a conversation (%d replies), not a blow" % (tag, len(b.replies())))
                b.choose(len(b.replies()), settle=3)
            elif not first:
                # save at once after the first blow that lands, before the fight pushes its messages out of the log
                b.save()
                fresh = True
                if any(e and e["who"] == me and e["verb"] != "missed"
                       for e in (Q.event(m) for _, m in Q.new_messages(log0, Q.combat_log(b.BOT_SAVE)))):
                    first = b.save(keep_as + "hit")
                    note("%s: the first blow landed; kept %s, shot %s_blow_%d" % (tag, first, tag, k))
        b.wait(5)
        snap(tag)
        kept = b.save(keep_as)
        report(tag, kept)
        log = Q.new_messages(log0, Q.combat_log(kept))
        landed = [(t, m) for t, m in log if (Q.event(m) or {}).get("who") == me]
        note("%s: blows the player landed or missed: %d -- %s" % (tag, len(landed), " | ".join(m for _, m in landed)[:800]))
        suspect(kept, name, tag, nearest=1)
        b.quit_game()


def touch(stem, ua, tag, keep_as):
    """Walk into the nearest creature shown as `ua`, following that one creature from save to save, then stand 20 s.

    Each step leaves a shot (TAG_step_N). When the creature is gone from where it was, a save is kept at once as
    KEEPgone, before the fight fills the log, and the note says whether it left a corpse (killed) or nothing (it went
    some other way, e.g. a Gangler bursting). ck15 (2026-12-11) saw two Ganglers vanish but had no shot of it and a log
    too full to show the burst."""
    with b.keep_saves(), b.run("QA touch: %s in %s" % (ua, stem), minutes=14):
        start(stem)
        log0 = Q.combat_log(stem)
        last = None                                   # (level-part name, x, y) of the creature being followed
        for k in range(8):
            b.save()
            near = [w for w in Q.walkers_in(b.BOT_SAVE) if w[2] == ua]
            if last:
                same = [w for w in near if w[1] == last[0] and Q.math.dist((w[3], w[4]), last[1:]) < 200]
                if not same:
                    corpse = [s for s in Q.state_in(b.BOT_SAVE, last[0]) if "Corpse" in (s["category"] or "")
                              and Q.math.dist(tuple(float(v) for v in s["position"]), last[1:]) < 200]
                    gone = b.save(keep_as + "gone")
                    new = Q.new_messages(log0, Q.combat_log(gone))
                    note("%s: the %s is gone from %d,%d (step %d), %s; kept %s; its lines: %s" % (
                        tag, ua, last[1], last[2], k, "a corpse left there" if corpse else "no corpse",
                        gone, " | ".join(m for _, m in new if ua in m)[:600] or "none"))
                    break
                near = same
            if not near:
                note("%s: no %s left in the save (step %d)" % (tag, ua, k))
                break
            d, nm, _, x, y = near[0]
            last = (nm, x, y)
            note("%s: step %d, the %s %d px away" % (tag, k, ua, d))
            if d < 40:
                break
            b.click(*b.at(*_on_screen(x, y)))
            b.wait(4)
            snap("%s_step_%d" % (tag, k))
            if b.replies():
                snap("%s_conversation_%d" % (tag, k))
                b.choose(len(b.replies()), settle=3)
        b.wait(20)
        snap(tag)
        kept = b.save(keep_as)
        report(tag, kept)
        note("%s: new log lines: %s" % (tag, " | ".join(m for _, m in Q.new_messages(log0, Q.combat_log(kept)))[:1500]))
        b.quit_game()


if __name__ == "__main__":
    cmd = sys.argv[1]
    if cmd == "attack":
        attack(sys.argv[2], sys.argv[3], sys.argv[4], sys.argv[5], held=sys.argv[6] if len(sys.argv) > 6 else "K")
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
