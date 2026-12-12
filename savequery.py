"""Read what a play test needs from a Lionheart save: flags, creatures, their state, and the combat log.

The play bot judges a run from the save it leaves, not from the screen. These readers were one-off scripts during the
Fixt crypt QA (2026-12-10), and most of that night's misreadings came from them:

  * **Removed AIs stay in a save, marked.** `CRemoveAIAction` sets `Marked For Deletion=1` and the creature drops the AI
    when it next updates; one far from the player may not, so a save still lists it. Read as live, an off-screen knight
    seemed to keep its talk specifier after the Jehanne fight. `specifiers()` and `state()` skip marked AIs.
  * **The combat log wraps.** One message is several `CGameEventLogItem`s, cut at the panel's width, so "Bonewright hit
    Claude Villain for 2 (2 Fire Damage)" and "(Resisted 1) INFLICTED 1" are one hit. `combat_log()` joins them.
  * **A save writes `Active=` only when it is off.** `active()` reads a missing line as on. Other fields left at their
    defaults are omitted the same way, so a touch oval's `players` is None (unknown) when the save does not say.

Every reader takes the live layer's text (`layer(stem)` gives it), so the tests can hand it a fixture; the `*_in(stem)`
forms read a save by name from the game's SaveGames folder.

    python savequery.py state STEM NAME       # everything about creature NAME, live AIs only
    python savequery.py specs STEM NAME       # its live interaction specifiers
    python savequery.py near STEM [N]         # the N walking creatures nearest the player
    python savequery.py log STEM [FILTER]     # the combat log, wrapped lines joined, oldest first
    python savequery.py flags STEM NAME...    # whether each named part exists and is active
"""
import math
import re
from collections import Counter
import sys
from pathlib import Path

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE))
import savecheck  # noqa: E402

SAVES = savecheck.SAVES


def _raw(stem):
    return (SAVES / (stem.lower() + ".sav")).read_bytes()


def layer(stem):
    """The live map's text (the last `CLayerHolder` stream) in save `stem`."""
    live = [t for _, t in savecheck.streams(_raw(stem)) if t.lstrip().startswith("CLayerHolder")]
    assert live, "no live layer in " + stem
    return live[-1]


# ---------------------------------------------------------------- parts and flags
def part(t, name):
    """The text of the first level part named `name`, or None."""
    m = re.search(r"\n\t*Name=" + re.escape(name) + r"\r?\n", t)
    if not m:
        return None
    s = t.rfind("Level Part=", 0, m.start())
    e = t.find("Level Part=", m.end())
    return t[s:e if e > 0 else len(t)]


def active(t, name):
    """True or False for a part's Active state, None if no part has that name. A save omits `Active=` when it is on."""
    p = part(t, name)
    if p is None:
        return None
    m = re.search(r"\n\t*Active=(\d)", p)
    return m.group(1) == "1" if m else True


def fired(t, name):
    """For a relay part, whether it has fired (its `Was Triggered=`, which a save omits at 0); None if `name` is not a
    relay. A relay's Active state says nothing about whether it ran: "Fixt Bonecaller fights" read "on" in every crypt
    report of 2026-12-11 while it had never fired."""
    p = part(t, name)
    if p is None or "CRelayAI" not in p:
        return None
    return bool(re.search(r"\n\t*Was Triggered=1", p))


def flags(t, names):
    """{name: True/False/None} by Active state; for a relay, by whether it has fired (see `fired`)."""
    out = {}
    for n in names:
        f = fired(t, n)
        out[n] = active(t, n) if f is None else f
    return out


# ---------------------------------------------------------------- creatures
def _blocks(t, kind="CEntityWalking"):
    """(name, lines) for every top-level `Level Part=<kind>` in layer text `t`."""
    lines = t.replace("\r\n", "\n").split("\n")
    for i, l in enumerate(lines):
        if l.strip() != "Level Part=" + kind:
            continue
        depth, name, j = 0, None, i
        for j in range(i + 1, len(lines)):
            s = lines[j].strip()
            if s == "{":
                depth += 1
            elif s == "}":
                depth -= 1
                if depth == 0:
                    break
            elif depth == 1 and name is None and s.startswith("Name="):
                name = s[5:]
        yield name, lines[i:j + 1]


def _top(lines, key):
    """A field at the creature's own level (depth 1), or None."""
    depth = 0
    for l in lines[1:]:
        s = l.strip()
        if s == "{":
            depth += 1
        elif s == "}":
            depth -= 1
        elif depth == 1 and s.startswith(key + "="):
            return s[len(key) + 1:]
    return None


def _first(lines, key):
    for l in lines:
        s = l.strip()
        if s.startswith(key + "="):
            return s[len(key) + 1:]
    return None


def _activities(lines):
    """[(class, lines)] for each entry of the creature's top-level Activity array."""
    out, depth, cur, start = [], 0, None, None
    for k, l in enumerate(lines[1:], 1):
        s = l.strip()
        if s == "{":
            depth += 1
        elif s == "}":
            depth -= 1
            if cur is not None and depth == 2:
                out.append((cur, lines[start:k + 1]))
                cur = None
        elif depth == 2 and s.startswith("Activity=") and s != "Activity=Array":
            cur, start = s[len("Activity="):], k
    return out


def _marked(block):
    m = _first(block, "Marked For Deletion")
    return m == "1"


def specifiers(t, name):
    """{n: [interaction type, ...]} for every walking creature `name` (numbered from 1), live specifiers only."""
    out = {}
    for nm, lines in _blocks(t):
        if nm == name:
            out[len(out) + 1] = [(_first(b, "Interaction Type") or "?").split("/")[-1]
                                 for cls, b in _activities(lines) if cls == "CAIInteractionSpecifier" and not _marked(b)]
    return out


def _ovals(lines):
    out = []
    for cls, b in _activities(lines):
        if cls != "CTouchingOvalTriggerAI" or _marked(b):
            continue
        text = "\n".join(x.strip() for x in b)
        tb = _first(b, "Triggered By Players")
        out.append({"players": None if tb is None else tb == "1", "damage": "CActionDoDamage" in text,
                    "flag check": "CCheckExistenceAction" in text, "radius": _first(b, "X Radius"),
                    "damage types": sorted(set(re.findall(r"Damage Type=Damage Types/(\w+)", text)))})
    return out


def state(t, name):
    """[dict] for every walking creature `name`: what decides whether it fights, and whom. Live AIs only."""
    out = []
    for nm, lines in _blocks(t):
        if nm != name:
            continue
        acts = _activities(lines)
        out.append({
            "display name": _first(lines, "User Assigned Name"),
            "position": (_top(lines, "Position X"), _top(lines, "Position Y")),
            "active": (_top(lines, "Active") or "1") == "1",
            "category": _top(lines, "Category"),
            "current target": _top(lines, "Current Target"),
            "valid targets": _first(lines, "Valid Targets"),
            "attack ai": _first(lines, "Attack AI"),
            "specifiers": [(_first(b, "Interaction Type") or "?").split("/")[-1]
                           for cls, b in acts if cls == "CAIInteractionSpecifier" and not _marked(b)],
            "marked for deletion": [cls for cls, b in acts if _marked(b)],
            "touch ovals": _ovals(lines),
            "activities": [cls for cls, b in acts if not _marked(b)],
        })
    return out


def walkers(t, origin=None):
    """[(distance, name, display name, x, y)] for every walking creature, nearest `origin` (default the player) first."""
    rows = []
    for nm, lines in _blocks(t):
        x, y = _top(lines, "Position X"), _top(lines, "Position Y")
        if x is None or y is None:
            continue
        rows.append((nm, _first(lines, "User Assigned Name"), float(x), float(y)))
    if origin is None:
        me = [r for r in rows if r[0] == "Player1"]
        origin = (me[0][2], me[0][3]) if me else (0.0, 0.0)
    return sorted((math.dist(origin, (x, y)), nm, ua, x, y) for nm, ua, x, y in rows)


# ---------------------------------------------------------------- the combat log
_END = tuple(".!?)\"'")


def _continues(prev, line):
    """Whether log line `line` carries on `prev` (same event type, already checked by the caller)."""
    if line.startswith("(") or line[:1].islower() or line.startswith("INFLICTED"):
        return True
    if prev.count("(") > prev.count(")"):
        return True
    if re.search(r"INFLICTED \d+$", prev) or _HIT.match(line) or _STATUS.match(line):
        return False              # a finished combat line, or the start of the next one
    return len(prev) >= 45 and not prev.rstrip().endswith(_END)


def log_lines(text):
    """[(type, description)] from any text holding `CGameEventLogItem`s, as the save stores them (oldest first)."""
    return [(int(a), b) for a, b in re.findall(r"Type=(\d+)\r?\n\t*Event Description=([^\r\n]*)", text)]


def join_log(items):
    """Join wrapped log lines into whole messages: [(type, message)]."""
    out = []
    for typ, line in items:
        if out and out[-1][0] == typ and _continues(out[-1][1], line):
            out[-1] = (typ, out[-1][1] + " " + line)
        else:
            out.append((typ, line))
    return out


_STATUS = re.compile(r"^\S.* is (?:infected|poisoned|burning|stunned|knocked down)")
_HIT = re.compile(r"^(?P<who>.+?) (?P<verb>hit|missed|critically hit) (?P<whom>.+?)(?: for (?P<amount>\d+))?(?: \(|$)")


def event(message):
    """{'who', 'verb', 'whom', 'amount', 'inflicted'} for a combat line, or None."""
    m = _HIT.match(message)
    if not m:
        return None
    inf = re.search(r"INFLICTED (\d+)", message)
    return {"who": m.group("who"), "verb": m.group("verb"), "whom": m.group("whom"),
            "amount": int(m.group("amount")) if m.group("amount") else None, "inflicted": int(inf.group(1)) if inf else None}


def new_messages(before, after):
    """The messages in log `after` that were not in log `before` (both from `combat_log`), in order.

    Do not slice by the old length: the save keeps only the last 300 raw lines, so a full log loses lines as it gains
    them, and not only the oldest (2026-12-11: `qaforcek` had lost `qamc4`'s newest lines, CK11's among them, and kept
    older ones). A copy of a message already in `before` counts as old, so a repeated line can be undercounted. For the
    same reason a line missing from a save's log is not evidence that it never printed; take a shot instead."""
    seen = Counter(before)
    out = []
    for m in after:
        if seen[m]:
            seen[m] -= 1
        else:
            out.append(m)
    return out


def combat_log(stem):
    """The save's log as whole messages, oldest first (see `new_messages` on what it loses): [(type, message)]."""
    for _, t in savecheck.streams(_raw(stem)):
        items = log_lines(t)
        if items:
            return join_log(items)
    return []


def hits_on(messages, whom):
    """[(who, inflicted)] for every hit landed on `whom`."""
    out = []
    for _, msg in messages:
        e = event(msg)
        if e and e["whom"] == whom and e["verb"] != "missed":
            out.append((e["who"], e["inflicted"] if e["inflicted"] is not None else e["amount"]))
    return out


# ---------------------------------------------------------------- by save name
def state_in(stem, name):
    return state(layer(stem), name)


def specifiers_in(stem, name):
    return specifiers(layer(stem), name)


def walkers_in(stem, origin=None):
    return walkers(layer(stem), origin)


def flags_in(stem, names):
    return flags(layer(stem), names)


def main(argv):
    cmd, stem = argv[1], argv[2]
    if cmd == "state":
        for k, s in enumerate(state_in(stem, argv[3]), 1):
            print("#%d" % k)
            for key, v in s.items():
                print("  %-20s %s" % (key, v))
    elif cmd == "specs":
        for k, v in specifiers_in(stem, argv[3]).items():
            print(k, v)
    elif cmd == "near":
        for d, nm, ua, x, y in walkers_in(stem)[:int(argv[3]) if len(argv) > 3 else 15]:
            print("%6.0f  %-28s %-24s %.0f,%.0f" % (d, nm, ua, x, y))
    elif cmd == "log":
        for typ, msg in combat_log(stem):
            if len(argv) < 4 or argv[3].lower() in msg.lower():
                print("%3d  %s" % (typ, msg))
    elif cmd == "flags":
        t = layer(stem)
        for n, v in flags(t, argv[3:]).items():
            words = {None: "missing", True: "on", False: "off"} if fired(t, n) is None else {True: "fired", False: "not fired"}
            print("%-45s %s" % (n, words[v]))
    else:
        sys.exit(__doc__)


if __name__ == "__main__":
    main(sys.argv)
