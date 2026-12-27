"""Creature spawners on a map: read, edit and create them.

A spawner is an invisible `Editor/Enemy Generator Spot` entity whose Activity holds a `CGeneratorAI`: an area (an
oval with a Radius, or a rectangle) and one or more groups. Each group is a tier: the party strength it is used up to
(`Max Party Mojo`), how many it makes (min and max), and the creature cans it chooses between, each with a weight.
A wasp spawner at Crossroads makes 1 Wasp up to strength 2, 2-3 Wasp Tough up to 10 and 3-4 Wasp Super up to 25.

Measured over the 2,405 spawners in the shipped maps (2026-12-26): 2,045 of the 2,046 `Enemy Generator Spot`s write
the generator's fields in one order and every group in one order, which `new_spawner` copies; one group is used by 400
spawners. 60 is the highest strength any group names and ends 1,245 of the tier sets (the rest stop lower, from 1.5
up), so a new spawner's single tier goes up to 60, to spawn at any strength the shipped maps plan for. Strengths can
be fractional (1.5, 19.9) and three groups carry a `Dynamic Properties` block, so an edit updates each group's own
node rather than rebuilding it; read and write leave all 2,405 unchanged, tiers in the order
written (a few are not in strength order, and 11 spawners give two tiers the same strength). 1,663 leave `New Name` blank; the rest name the creature, which is what a new spawner does, so the
creatures it makes have a Name for scripts and name lists to find.

A spawner that names a creature can that does not exist crashes the map when it loads (a missing can in the test menu
crashed the Gate District load, 2026-12-22), so `missing_creatures` reports it for the editor's issue list. A
spawner can also make NPCs: 966 of the shipped entries name a Character Template can under Levels/, so every .can
counts as known.
"""
from __future__ import annotations

import copy
from dataclasses import dataclass, field

from resource_format import ResourceNode

SPAWNER_MODEL = "Editor/Enemy Generator Spot"
TOP_STRENGTH = 60          # the last tier of every shipped tier set
DEFAULT_RADIUS = 120       # among the commonest oval radii (116, 120, 115)
CANS = "Resources/Monster Cans/"


@dataclass
class Tier:
    strength: float                                 # Max Party Mojo: used for parties up to this strength
    qmin: int = 1
    qmax: int = 1
    creatures: list[tuple[str, int]] = field(default_factory=list)   # ("Monster Cans/...", weight)
    src: ResourceNode | None = field(default=None, compare=False, repr=False)       # the group it was read from
    thing_src: list = field(default_factory=list, compare=False, repr=False)        # its creatures' nodes


@dataclass
class Spawner:
    tiers: list[Tier]
    radius: int | None = DEFAULT_RADIUS             # None: a rectangle area, or none; left as it is


def _node(type_name: str, *fields) -> ResourceNode:
    return ResourceNode(type_name=type_name, fields=list(fields))


def _array(key: str, items: list) -> ResourceNode:
    return _node("Array", ("Item Count", str(len(items))), *[(key, v) for v in items])


def _num(v) -> str:
    return str(int(v)) if float(v).is_integer() else f"{v:g}"


def _float(v, default=0.0) -> float:
    try:
        return float(v)
    except (TypeError, ValueError):
        return default


def _int(v, default=0) -> int:
    try:
        return int(float(v))
    except (TypeError, ValueError):
        return default


def generator(node: ResourceNode) -> ResourceNode | None:
    """The entity's CGeneratorAI that makes creatures from groups, or None."""
    act = node.get("Activity")
    if not isinstance(act, ResourceNode):
        return None
    for key, v in act.fields:
        if isinstance(v, ResourceNode) and v.type_name == "CGeneratorAI" and isinstance(v.get("Groups"), ResourceNode):
            return v
    return None


def is_spawner(node: ResourceNode) -> bool:
    return generator(node) is not None


def read(node: ResourceNode) -> Spawner:
    g = generator(node)
    if g is None:
        raise ValueError("not a creature spawner")
    tiers = []
    for grp in g.get("Groups").items() if hasattr(g.get("Groups"), "items") else []:
        if not isinstance(grp, ResourceNode) or grp.type_name != "CGeneratorAIGroup":
            continue
        things = grp.get("Things to Generate")
        creatures, srcs = [], []
        if isinstance(things, ResourceNode):
            for t in things.items():
                if isinstance(t, ResourceNode) and t.type_name == "CSpawnableCannedEntity":
                    creatures.append((t.get("Entity") or "", _int(t.get("Weight"), 1)))
                    srcs.append(t)
        tiers.append(Tier(_float(grp.get("Max Party Mojo")), _int(grp.get("Quantity to generate min"), 1),
                          _int(grp.get("Quantity to generate max"), 1), creatures, grp, srcs))
    area = g.get("Area")
    radius = (_int(area.get("Radius")) if isinstance(area, ResourceNode) and area.type_name == "COvalGeneratorArea"
              else None)
    return Spawner(tiers, radius)


def _groups(sp: Spawner) -> ResourceNode:
    groups = []
    for t in sp.tiers:
        things = []
        for i, (ref, w) in enumerate(t.creatures):
            src = t.thing_src[i] if i < len(t.thing_src) else None
            if src is not None:
                th = copy.deepcopy(src)
                th.set("Weight", str(w))
                th.set("Entity", ref)
            else:
                th = _node("CSpawnableCannedEntity", ("Weight", str(w)), ("Entity", ref))
            things.append(th)
        if t.src is not None:                       # keep the group's own fields, and any it has beyond these
            g = copy.deepcopy(t.src)
            g.set("Max Party Mojo", _num(t.strength))
            g.set("Quantity to generate min", str(t.qmin))
            g.set("Quantity to generate max", str(t.qmax))
            g.set("Things to Generate", _array("Thing to Generate", things))
        else:
            g = _node("CGeneratorAIGroup", ("Max Party Mojo", _num(t.strength)),
                      ("Quantity to generate min", str(t.qmin)), ("Quantity to generate max", str(t.qmax)),
                      ("Things to Generate", _array("Thing to Generate", things)))
        groups.append(g)
    return _array("Group", groups)


def problems(sp: Spawner) -> list[str]:
    """What stops this spawner from working, in words; empty if nothing."""
    out = []
    if not sp.tiers:
        out.append("It has no tiers, so it makes nothing.")
    strengths = [t.strength for t in sp.tiers]
    if len(set(strengths)) != len(strengths):
        out.append("Two tiers are for the same party strength.")
    for t in sp.tiers:
        if not t.creatures:
            out.append(f"The tier up to strength {t.strength:g} has no creatures.")
        if t.qmin > t.qmax:
            out.append(f"The tier up to strength {t.strength:g} makes at least {t.qmin} but at most {t.qmax}.")
        if any(w <= 0 for _, w in t.creatures):
            out.append(f"The tier up to strength {t.strength:g} has a creature with no weight; it is never chosen.")
    return out


def write(node: ResourceNode, sp: Spawner) -> None:
    """Replace the spawner's tiers (and radius, for an oval area) with `sp`; every other field stays as it was."""
    g = generator(node)
    if g is None:
        raise ValueError("not a creature spawner")
    g.set("Groups", _groups(sp))
    area = g.get("Area")
    if sp.radius is not None and isinstance(area, ResourceNode) and area.type_name == "COvalGeneratorArea":
        area.set("Radius", str(sp.radius))


def leaf(ref: str) -> str:
    return ref.rstrip("/").rsplit("/", 1)[-1]


def new_spawner(sp: Spawner, x: float, y: float, name: str = "") -> ResourceNode:
    """A spawner entity in the shipped field order, at (x, y)."""
    first = next((ref for t in sp.tiers for ref, _ in t.creatures), "")
    gen = _node("CGeneratorAI",
                ("Marked For Deletion", "0"), ("Publisher", ""), ("Already Generated", "0"),
                ("Area", _node("COvalGeneratorArea", ("Radius", str(sp.radius or DEFAULT_RADIUS)))),
                ("Has Started Generating", "0"), ("Groups", _groups(sp)),
                ("New Name", leaf(first)), ("Remove Default AIs", "0"),
                ("AIs to Add", _array("AI to Add", [])), ("Canned AIs to Add", _array("Canned AI to Add", [])),
                ("After Action", ""), ("New Facing Angle", "Any Direction"), ("Angle Variation", "0"))
    return _node("CEntityBase",
                 ("Name", name or (leaf(first) + " Generator" if first else "Creature Generator")),
                 ("Child List", ""), ("Visible", "0"), ("Collideable", "1"), ("Half Height", "0"),
                 ("Full Height", "1"), ("Tries To Collide", "0"), ("Has Hit Points", "0"), ("Stationary", "1"),
                 ("Active", "1"), ("Is Temporarily Excluded", "0"), ("Is Marked For Deletion", "0"),
                 ("Activity", _array("Activity", [gen])),
                 ("Category", ""), ("Team Number", "Nutral"), ("Used In", "QuestMode"), ("Current Target", ""),
                 ("Publisher", ""), ("Model", SPAWNER_MODEL), ("Position X", _num(x)), ("Position Y", _num(y)),
                 ("Rendering Height", "0"), ("Rendering Height Float", "0"), ("Cur Sequence", "Idle"))


def creature_refs(lib) -> dict[str, bool]:
    """{"Monster Cans/...": made by the mod} for every creature can, the mod's first: what the creature list offers."""
    out = {}
    mod = getattr(lib, "_mod", {}) or {}
    for n in lib.names():
        if n.startswith(CANS) and n.lower().endswith(".can"):
            out[n[len("Resources/"):-len(".can")]] = n.lower() in mod
    return dict(sorted(out.items(), key=lambda e: (not e[1], e[0].lower())))


def known_refs(lib) -> set[str]:
    """Every name a spawner can give a can by, lower case: Resources/ cans without that prefix, others (Character
    Templates under Levels/) by their full path, both without .can."""
    out = set()
    for n in lib.names():
        low = n.lower()
        if low.endswith(".can"):
            out.add(low[:-4])
            if low.startswith("resources/"):
                out.add(low[len("resources/"):-4])
    return out


def missing_creatures(nodes, known) -> list[tuple[ResourceNode, str]]:
    """(entity node, creature ref) for each spawner creature that names no can: it crashes the map on load."""
    low = {k.lower() for k in known}
    out = []      # pass known_refs(lib)
    for node in nodes:
        if not is_spawner(node):
            continue
        for t in read(node).tiers:
            for ref, _ in t.creatures:
                if ref.lower() not in low:
                    out.append((node, ref))
    return out


def summary(sp: Spawner) -> str:
    """One line per tier, for the properties panel."""
    lines = []
    for t in sp.tiers:
        n = str(t.qmin) if t.qmin == t.qmax else f"{t.qmin}-{t.qmax}"
        names = ", ".join(leaf(r) + (f" ({w})" if len(t.creatures) > 1 else "") for r, w in t.creatures) or "nothing"
        lines.append(f"Up to strength {t.strength:g}: {n} of {names}")
    return "\n".join(lines)


def clone(sp: Spawner) -> Spawner:
    return copy.deepcopy(sp)
