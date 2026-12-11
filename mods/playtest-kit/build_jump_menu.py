"""Go anywhere: the playtest menu jumps to any spawn point of any map, for testers and for the play bot.

The kit's menu had a handful of hand-made jumps. This generates `jump.fragment` from data.dat: every map under
Levels/ (test maps, multiplayer, Global and the loose test maps at the root left out), grouped by its act folder, and
every named spawn point in it (`CSpawnPointAI`), each reply a `CTeleportAction` in the shape of the kit's own
`Travel The Deathwatch` (Ignore Party Ready Rules=1, so the party comes along). Spawn points named for a cutscene
("NIS") are left out: arriving on one can start the scene. Long lists are paged ten to a node.

playtest_kit.py appends the fragment after menu.fragment and adds "Go anywhere." to the menu's first node.

    python mods/playtest-kit/build_jump_menu.py
"""
import re
import zipfile
from pathlib import Path

HERE = Path(__file__).resolve().parent
GAME = Path(r"C:\Program Files (x86)\GOG Galaxy\Games\Lionheart - Legacy of the Crusader")
CR = "\r\n"
DASH = "-" * 60
SKIP_FOLDERS = ("Test Maps", "Multiplayer", "Global")
PAGE = 10
ROOT = "9100 go anywhere"

# Named places that are not spawn points, for the play bot: a teleport names any level part (the Fixt crypt QA).
EXTRA = {"Levels/4 Crypt/7 Doomed Plateau.zax": ["Fixt Bonecaller ground", "Fixt claim Bonewright", "Fixt claim Sergeant",
                                                "Joan large skeleton2 bottom goto", "Fixt herald ring 9 meets you"]}


def spawn_points(t):
    out = []
    for m in re.finditer(r"Activity=CSpawnPointAI", t):
        s = t.rfind("\r\n\t\tLevel Part=", 0, m.start())
        nm = re.search(r"\n\t\t\tName=([^\r\n]*)", t[s:m.start()])
        if nm and nm.group(1).strip() and "NIS" not in nm.group(1):
            out.append(nm.group(1))
    return sorted(set(out))


def node(nid, text, replies):
    out = "Node ID=" + nid + CR + "Text=" + text + CR + "Should Have Voiceover=0" + CR
    for r in replies:
        out += CR + "Requirement=!None" + CR + "Reply Text=" + r["text"] + CR + "Go to node ID=" + r.get("go", "") + CR
        if "action" in r:
            out += "Custom Action=" + r["action"]
    return out


def teleport(map_name, spawn):
    return ("CTeleportAction" + CR + "{" + CR + "Return to map=definitely soon" + CR + "New Map Name=" + map_name + CR +
            "New Location=" + spawn + CR + "Who To Switch=$Instigator" + CR + "Relative Position=0" + CR +
            "Ignore Party Ready Rules=1" + CR + "Warp Behavior=" + CR + "}" + CR)


def paged(prefix, title, items, back):
    """Nodes listing `items` (reply dicts) ten at a time, with More and Back; returns (first node id, nodes)."""
    pages = [items[i:i + PAGE] for i in range(0, len(items), PAGE)] or [[]]
    ids = ["%s p%d" % (prefix, n + 1) for n in range(len(pages))]
    nodes = []
    for n, page in enumerate(pages):
        reps = list(page)
        if n + 1 < len(pages):
            reps.append({"text": "More...", "go": ids[n + 1]})
        reps.append({"text": "Back.", "go": back})
        nodes.append(node(ids[n], title + ("" if len(pages) == 1 else " (%d of %d)" % (n + 1, len(pages))), reps))
    return ids[0], nodes


def main():
    with zipfile.ZipFile(GAME / "data.dat") as z:
        maps = sorted(n for n in z.namelist() if n.startswith("Levels/") and n.endswith(".zax") and n.count("/") == 2)
        acts = {}
        for n in maps:
            folder = n.split("/")[1]
            if folder in SKIP_FOLDERS:
                continue
            t = z.read(n).decode("latin-1")
            sp = spawn_points(t)
            for extra in EXTRA.get(n, []):
                assert "\t\t\tName=" + extra + CR in t, extra
                sp.append(extra)
            if sp:
                acts.setdefault(folder, []).append((n[len("Levels/"):-len(".zax")], sp))
    nodes, act_replies, count = [], [], 0
    for k, (folder, ms) in enumerate(sorted(acts.items())):
        act_id = "91%02d %s" % (k + 1, folder)
        map_replies = []
        for j, (map_name, sps) in enumerate(ms):
            map_prefix = "92%02d%02d %s" % (k + 1, j + 1, map_name.split("/")[-1])
            items = [{"text": sp, "action": teleport(map_name, sp)} for sp in sps]
            count += len(items)
            first, ns = paged(map_prefix, "Where in %s?" % map_name.split("/")[-1], items, act_id + " p1")
            nodes += ns
            map_replies.append({"text": map_name.split("/")[-1], "go": first})
        first, ns = paged(act_id, "Which map in %s?" % folder, map_replies, ROOT)
        nodes += ns
        act_replies.append({"text": folder, "go": first})
    act_replies.append({"text": "Back.", "go": "9000 playtest menu"})
    nodes.insert(0, node(ROOT, "Where shall I send you? (any spawn point of any map; a jump into a map out of story order can "
                               "leave its quests strange, so use a spare save)", act_replies))
    text = (CR + DASH + CR).join(n.rstrip(CR) + CR for n in nodes)
    assert "\n" not in text.replace(CR, "")
    (HERE / "jump.fragment").write_bytes(text.encode("latin-1"))
    print("jump.fragment: %d acts, %d maps, %d spawn points, %d nodes" % (len(acts), sum(len(v) for v in acts.values()), count, len(nodes)))


if __name__ == "__main__":
    main()
