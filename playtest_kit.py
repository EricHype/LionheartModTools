"""Switch the Playtest Kit on or off over whatever Lionheart Fixt currently ships.

The kit hangs its menu off Merchant Lope's and Jafar's conversations. Fixt edits both trees
too and wins the load order, so a kit built from a snapshot of those files silently vanishes
the moment Fixt touches them. This script rebuilds the kit's two trees from Fixt's current
copies (or vanilla, if Fixt does not ship one), splices the `[TEST KIT]` reply into the same
greeting nodes as before, appends the menu node, reinstalls the kit last in the load order
and rebuilds data.dat.

    python playtest_kit.py on      # menu present on Lope and Jafar
    python playtest_kit.py off     # kit disabled, data.dat rebuilt without it
    python playtest_kit.py status

`off` is what "remove it before testing a release for real" means.

Both leave the kit's RESIDUE installed: a second mod, playtest-kit-residue, holding only the definitions a save can
carry by name (the probe's and hit counter's variables, the strike-counter perks, the test items and their additions).
A save made with the kit on names them, and without them it will not load: beforefloor2_2 (2026-12-19) carried the turn
probe's AIs, and after 0.99.69 was installed without the kit it died on Fixt Probe GoToCombat. They are new files, not
overrides, and nothing in the game reaches them without the kit's menu; the two additions that sit in a random-loot
group ship in the residue with their group set to Inventory/!None, so they can never roll.
"""
import json
import re
import subprocess
import sys
import zipfile
from pathlib import Path

HERE = Path(__file__).parent
GAME = Path(r"C:\Program Files (x86)\GOG Galaxy\Games\Lionheart - Legacy of the Crusader")
FIXT = Path.home() / "LionheartFixt" / "files"
KIT = HERE / "mods" / "playtest-kit"
RESIDUE = HERE / "mods" / "playtest-kit-residue"
CR = "\r\n"
DASH = "-" * 60
HOOK = "Requirement=!None" + CR + "Reply Text=[TEST KIT] Open the playtest menu." + CR + "Go to node ID=9000 playtest menu" + CR + CR
TREES = {
    "Resources/Levels/1 Barcelona/Dialog/Gate District/Merchant Lope.DialogTree": [
        "1 Conversation Start", "1 Conversation Start Tainted", "3 Welcome if female", "10 tainted return high",
        "10 tainted return normal", "10 tainted return low", "40 after shop", "5 return male", "5 return female",
        "100 after tainted purchases"],
    "Resources/Levels/1 Barcelona/Dialog/Gate District/Jafar.DialogTree": ["1 Conversation Start", "3 Return Dialogue"],
}


# The turn probe (mods/playtest-kit/build_turn_probe.py) arms from any companion's menu, so it can be armed where the
# trouble is rather than only in Barcelona.
COMPANION_TREE = "Resources/Levels/Generic Companion Dialog.DialogTree"
COMPANION_NODE = "01 Conversation Start"
# The playtest menu first, so any companion opens it from any save (the play bot reaches the kit's jumps this way),
# then the turn probe and the hit counter.
PROBE_HOOK = ("Requirement=!None" + CR + "Reply Text=[TEST KIT] Open the playtest menu." + CR + "Go to node ID=9000 playtest menu" + CR + CR +
              "Requirement=!None" + CR + "Reply Text=[TEST KIT] Watch companions for turning hostile." + CR +
              "Go to node ID=" + CR + "Custom Action=CUseCannedActionAction" + CR + "{" + CR +
              "Canned Object=Common Objects and Scripts/Playtest/Turn Probe Arm" + CR + "}" + CR + CR +
              # the hit counter (mods/playtest-kit/build_hit_counter.py): strikes by perk, hits by the enemies' damaged script
              "Requirement=!None" + CR + "Reply Text=[TEST KIT] Count Fang's and Fernand's hits." + CR +
              "Go to node ID=" + CR + "Custom Action=CUseCannedActionAction" + CR + "{" + CR +
              "Canned Object=Common Objects and Scripts/Playtest/Hit Counter Arm" + CR + "}" + CR + CR)


def kit_menu():
    """menu.fragment, with "Go anywhere." before its last reply and the generated jump.fragment after it
    (mods/playtest-kit/build_jump_menu.py)."""
    menu = (KIT / "menu.fragment").read_bytes().decode("latin-1")
    last = "Requirement=!None" + CR + "Reply Text=Nothing more."
    assert menu.index(last) < menu.index(DASH)    # the first one is node 9000's
    # Bot orders before Go anywhere, so Go anywhere stays second to last, where the play bot picks it
    orders = "Requirement=!None" + CR + "Reply Text=Bot orders. (set-up steps for the play bot)" + CR + "Go to node ID=9300 bot orders p1" + CR + CR
    go = "Requirement=!None" + CR + "Reply Text=Go anywhere. (any spawn point of any map)" + CR + "Go to node ID=9100 go anywhere" + CR + CR
    menu = menu.replace(last, orders + go + last, 1)
    jump = (KIT / "jump.fragment").read_bytes().decode("latin-1")
    order_nodes = (KIT / "orders.fragment").read_bytes().decode("latin-1")
    k = menu.rstrip(CR)
    return k + CR + CR + DASH + CR + jump.rstrip(CR) + CR + CR + DASH + CR + order_nodes


def probe_hooked(t):
    assert "TEST KIT" not in t and "Node ID=9000" not in t
    i = t.index("Node ID=" + COMPANION_NODE + CR)
    k = re.compile("Should Have Voiceover=[01]" + CR).search(t, i).end()
    assert t.startswith(CR, k)
    k += len(CR)
    t = t[:k] + PROBE_HOOK + t[k:]
    menu = kit_menu()
    k = t.rindex("}" + CR)
    assert t[k - len(CR):k] == CR
    return t[:k] + DASH + CR + menu + t[k:]


def base_tree(rel):
    p = FIXT / rel
    if p.exists():
        return p.read_bytes().decode("latin-1"), "fixt"
    with zipfile.ZipFile(GAME / "data.dat.vanilla.bak") as zf:
        return zf.read(rel).decode("latin-1"), "vanilla"


def hooked(t, nodes):
    assert "TEST KIT" not in t and "Node ID=9000" not in t
    for nid in nodes:
        i = t.index("Node ID=" + nid + CR)
        k = re.compile("Should Have Voiceover=[01]" + CR).search(t, i).end()
        assert k <= t.find(DASH, i) % (len(t) + 1), nid  # the last node has no dashes after it
        # a node with replies has a blank line here; a closer with none goes straight to the dashes
        if t.startswith(CR, k):
            k += len(CR)
            t = t[:k] + HOOK + t[k:]
        else:
            t = t[:k] + CR + HOOK + t[k:]
    menu = kit_menu()
    k = t.rindex("}" + CR)
    assert t[k - len(CR):k] == CR
    return t[:k] + DASH + CR + menu + t[k:]


def mm(*args):
    subprocess.run([sys.executable, str(HERE / "modmanager.py"), *args, str(GAME)] if args[0] in ("enable", "disable", "build", "list") else
                   [sys.executable, str(HERE / "modmanager.py"), *args], check=True)


def enabled():
    return json.loads((GAME / "mods" / "enabled.json").read_text(encoding="utf-8"))


RESIDUE_DIRS = ("Resources/Derived Character Attributes/", "Resources/Perks/", "Resources/Inventory/")
LOOT_GROUP = re.compile(r"(?m)^(\s*Inventory Addition Group=)(Inventory/Inventory Addition Groups/[^\r\n]*)")


def build_residue():
    """The kit's save-referenceable definitions, as a mod that stays installed when the kit is off (see the docstring)."""
    files = RESIDUE / "files"
    if files.exists():
        for f in sorted(files.rglob("*"), reverse=True):
            f.unlink() if f.is_file() else f.rmdir()
    rels = []
    for src in sorted((KIT / "files").rglob("*")):
        rel = str(src.relative_to(KIT / "files")).replace("\\", "/")
        if not src.is_file() or not rel.startswith(RESIDUE_DIRS):
            continue
        data = src.read_bytes()
        if rel.endswith(".InventoryAddition"):
            data = LOOT_GROUP.sub(lambda m: m.group(1) + "Inventory/!None", data.decode("latin-1")).encode("latin-1")
            assert b"Inventory Addition Groups/" not in data, rel
        out = files / rel
        out.parent.mkdir(parents=True, exist_ok=True)
        out.write_bytes(data)
        rels.append(rel)
    manifest = {"mod_format_version": 1, "id": "playtest-kit-residue", "name": "Playtest Kit residue", "version": "0.1.0",
                "author": "vkays",
                "description": "Not content. The Playtest Kit's variable, perk and test-item definitions, kept so a save made "
                               "with the kit on still loads after the kit is turned off. Nothing reaches them without the kit.",
                "files": rels}
    (RESIDUE / "mod.json").write_text(json.dumps(manifest, indent=2) + "\n", encoding="utf-8")
    subprocess.run([sys.executable, str(HERE / "modmanager.py"), "install", "--no-build", str(RESIDUE), str(GAME)], check=True)
    if "playtest-kit-residue" not in enabled():
        mm("enable", "playtest-kit-residue")
    print(f"residue: {len(rels)} definition(s) kept for saves made with the kit")
    return rels


def on():
    # the menus first: every hooked tree below carries them
    subprocess.run([sys.executable, str(KIT / "build_jump_menu.py")], check=True)
    subprocess.run([sys.executable, str(KIT / "build_orders.py")], check=True)
    for rel, nodes in TREES.items():
        t, src = base_tree(rel)
        out = KIT / "files" / rel; out.parent.mkdir(parents=True, exist_ok=True)
        out.write_bytes(hooked(t, nodes).encode("latin-1"))
        print(f"{rel.split('/')[-1]}: hooked {len(nodes)} node(s) over the {src} tree")
    subprocess.run([sys.executable, str(KIT / "build_turn_probe.py")], check=True)
    subprocess.run([sys.executable, str(KIT / "build_hit_counter.py")], check=True)
    t, src = base_tree(COMPANION_TREE)
    out = KIT / "files" / COMPANION_TREE; out.parent.mkdir(parents=True, exist_ok=True)
    out.write_bytes(probe_hooked(t).encode("latin-1"))
    print(f"{COMPANION_TREE.split('/')[-1]}: turn probe reply over the {src} tree")
    manifest = json.loads((KIT / "mod.json").read_text(encoding="utf-8"))
    manifest["files"] = sorted(str(x.relative_to(KIT / "files")).replace("\\", "/") for x in (KIT / "files").rglob("*") if x.is_file())
    (KIT / "mod.json").write_text(json.dumps(manifest, indent=2) + "\n", encoding="utf-8")
    subprocess.run([sys.executable, str(HERE / "modmanager.py"), "install", "--no-build", str(KIT), str(GAME)], check=True)
    if "playtest-kit" not in enabled():
        mm("enable", "playtest-kit")
    build_residue()
    order = [m for m in enabled() if m != "playtest-kit"] + ["playtest-kit"]
    subprocess.run([sys.executable, str(HERE / "modmanager.py"), "reorder", ",".join(order), str(GAME)], check=True)
    mm("build")
    verify(True)


def off():
    rels = build_residue()
    if "playtest-kit" in enabled():
        mm("disable", "playtest-kit")
    mm("build")
    verify(False)
    with zipfile.ZipFile(GAME / "data.dat") as zf:
        names = {n.lower() for n in zf.namelist()}
    missing = [r for r in rels if r.lower() not in names]
    assert not missing, missing
    print(f"data.dat: residue present ({len(rels)} definitions), so saves made with the kit still load")


def verify(expect):
    with zipfile.ZipFile(GAME / "data.dat") as zf:
        for rel in list(TREES) + [COMPANION_TREE]:
            present = b"TEST KIT" in zf.read(rel)
            assert present == expect, rel
        names = set(zf.namelist())
        probe = "Resources/Common Objects and Scripts/Playtest/Turn Probe Arm.can"
        assert (probe in names) == expect, probe
    print("data.dat:", "menu present on Lope, Jafar and every companion, turn probe on the companion menu" if expect else "no trace of the kit")


def status():
    with zipfile.ZipFile(GAME / "data.dat") as zf:
        present = b"TEST KIT" in zf.read(next(iter(TREES)))
    print("kit", "enabled" if "playtest-kit" in enabled() else "disabled", "|", "load order:", " -> ".join(enabled()), "|", "menu in data.dat:", present)


if __name__ == "__main__":
    {"on": on, "off": off, "status": status}[sys.argv[1]]()
