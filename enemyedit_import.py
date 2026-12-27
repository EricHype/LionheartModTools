"""Import a model into the enemy editor: the logic behind its "Import a model..." wizard, with no Qt.

    plan = analyse(lib, Path("ghoul.glb"))          # which route, onto which shipped creature
    log = build(plan, "Grave Ghoul", mod, vanilla)   # writes the model into the mod
    compatible(lib, plan.new_ref, entries)           # creatures that can wear it

A mesh comes in one of two kinds:

* **A plain mesh** (no bones, or bones that are ignored): the route check (routecheck.py) picks the shipped creature
  to build on and the route. `fit` puts it on that creature's skeleton (gr2_fit.py); `reproportion` stretches the
  skeleton first (reproportion.py, written as "<name> Rig"); `new skeleton` adds bones for the limbs no shipped bones
  reach (gr2_extend.py, also via "<name> Rig"). The editor hides a "<name> Rig" beside its "<name>".
* **A rigged and animated glTF** (a skin and animations): it brings its own skeleton and motion, as Recipe F's
  gr2_rig_writer.py takes it. The creature it is built on supplies the file layout and its clips' names and timing,
  so it must be one whose every clip name is among the glTF's animations.

Every build writes only into the mod, and lists what it wrote in mod.json.
"""
from __future__ import annotations

import re
import tempfile
from dataclasses import dataclass, field
from pathlib import Path

import enemyedit_core as core
import gr2_fit as fit
from gltf_to_gr2 import read_gltf_or_glb
from canedit_core import default_vanilla_dat
from icontool import Library

ROOT = "Characters/Monsters/Imported"
NAME_RE = re.compile(r"^[A-Za-z0-9][A-Za-z0-9 '\-_,.()]*$")

ROUTE_WORDS = {
    "fit": "It fits the skeleton of {t}: it will move with that creature's own animations.",
    "reproportion": "It fits the skeleton of {t} once some parts are made longer or shorter ({s}); the editor makes "
                    "that stretched skeleton first, then fits the model to it.",
    "new skeleton": "Some of its limbs have no bones on any shipped creature ({n} of them). The editor adds bones for "
                    "them to {t}'s skeleton and fits the model; the new bones sway in every animation.",
    "near fit": "Its shape matches no shipped skeleton well (the nearest is {t}). It can still be fitted to that "
                "skeleton, but expect the animations to look off: check them in the preview.",
    "rigged": "It brings its own skeleton and animations. It is built on {t}, which supplies the animation names "
              "and when each strike lands.",
}


class ImportError_(ValueError):
    """A problem to show the user as it is."""


@dataclass
class Plan:
    mesh: Path
    route: str                                   # fit, reproportion, new skeleton, near fit, rigged
    template: str                                # Characters/... the model is built on
    templates: list[str] = field(default_factory=list)      # other creatures it could be built on
    scale: list[tuple[str, float]] = field(default_factory=list)
    extra: int = 0                               # limbs no shipped bones reach
    up: str = "y"
    report: str = ""                             # the route check's report, for "Details"
    animations: list[str] = field(default_factory=list)     # a rigged glTF's animation names
    same: list[str] = field(default_factory=list)           # models on the chosen skeleton: the route holds on these
    texture: str | None = None                   # the file's own base-colour image: "png", "other" (unreadable), None
    warning: str = ""                            # something to fix that does not stop the build
    shooters: dict[str, "Shooter"] = field(default_factory=dict)   # templates that shoot, by model
    new_ref: str = ""                            # set by build

    def words(self) -> str:
        t = self.template.rsplit("/", 1)[-1]
        s = ", ".join(f"{g.replace('Bip01 ', '').replace('? ', 'both ')} x{f:g}" for g, f in self.scale)
        out = ROUTE_WORDS[self.route].format(t=t, s=s, n=self.extra)
        return out + ("\n\nTo fix first: " + self.warning if self.warning else "")


# ---------------------------------------------------------------------------
# analyse
# ---------------------------------------------------------------------------

def embedded_texture(path: Path) -> tuple[str | None, bytes | None]:
    """The file's base-colour image: ("png", bytes), ("other", None) for one this can't read (a JPEG), or (None, None)."""
    gltf, bin_data = read_gltf_or_glb(Path(path))
    png = fit.embedded_png(gltf, bin_data, Path(path))
    if png:
        return "png", png
    has = any(m.get("pbrMetallicRoughness", {}).get("baseColorTexture") for m in gltf.get("materials", []))
    return ("other", None) if has else (None, None)


def is_rigged(path: Path) -> bool:
    gltf, _ = read_gltf_or_glb(Path(path))
    return bool(gltf.get("skins")) and bool(gltf.get("animations"))


def animation_names(path: Path) -> list[str]:
    gltf, _ = read_gltf_or_glb(Path(path))
    return [a.get("name", "") for a in gltf.get("animations", [])]


def mesh_count(lib: Library, info: core.ModelInfo) -> int:
    """How many meshes the model file binds. Its sidecar's Num Meshes can't be trusted: Swordsman01's says 1 and the
    model binds a sword besides the body."""
    import gr2_format as gf
    from gr2_to_gltf import field as gfield, _group_repeated_records
    doc = gf.GrannyFile.load_from_bytes(lib.read("Resources/" + info.mesh + ".MODEL.GR2"))
    model = gfield(doc.root_elements, "Models").value[0]
    return len(_group_repeated_records(gfield(model, "MeshBindings").value or [], ["Mesh"]))


def rig_templates(lib: Library, names: list[str]) -> list[str]:
    """Creature models a rigged glTF can be built on: every clip name among `names` (case folded), and one mesh,
    since the glTF replaces it and a second (a sword, a helmet) would stay bound to bones the new skeleton lacks.
    The ones whose clips are exactly `names` first, then most clips."""
    have = {n.lower() for n in names}
    out = []
    for ref in core.creature_models(lib):
        info = core.model_info(lib, ref)
        clips = {c.lower() for c in info.clip_names}
        if info.mesh and clips and clips <= have and mesh_count(lib, info) == 1:
            out.append((clips != have, -len(clips), ref.lower(), ref))
    return [e[-1] for e in sorted(out)]


FIT_BONES = ("Bip01 Pelvis", "Bip01 Spine1", "Bip01 L UpperArm", "Bip01 L Hand", "Bip01 L Thigh", "Bip01 L Calf",
             "Bip01 L Foot")                 # what gr2_fit.py needs to move arms and legs onto a skeleton


@dataclass
class Shooter:
    model: str                               # Characters/...
    bone: str                                # where its shots start: Parents Bone Launch Location
    can: str                                 # a creature wearing it that fights the player: make the enemy from it


def shooters(lib: Library, baseline=None) -> dict[str, Shooter]:
    """Models a plain mesh can be fitted to that come with a ranged attack: some creature that fights the player
    wears it and fires from one of its bones, and its skeleton is a two-legged Biped (FIT_BONES). The fit keeps the
    skeleton, so the bone the shots start from stays. Measured 2026-12-27: of 92 shipped creatures with a launcher,
    the sewer thieves target only Scripted Custom 2 and fight only when the sewer quest sets them on someone; a
    copy of one summoned in Barcelona stood still. The dragons breathe from the head of a skeleton with no Biped
    limbs, so they are not offered; the lava trolls, which throw from a foot, are. The creature named for each model
    is a plain one (no Tough or Super) of a kind that has those versions, when there is one: a generic enemy to copy,
    not a one-off like the Crossroads Hunter. Bone names come from the route check's baseline (`baseline`, a list
    of routecheck.Skeleton; loaded if not given); only a model it doesn't know, such as a mod's own, is read."""
    if baseline is None:
        import routecheck as rc
        baseline = rc.load_baseline()
    known = {r.lower(): set(sk.world) for sk in baseline for r in sk.refs}
    names = {n.lower() for n in core.creature_cans(lib)}

    def rank(n):                             # plain generic enemy first, then its Tough and Super, then one-offs
        stem = n[:-4]
        base = re.sub(r" (Tough|Super)$", "", stem, flags=re.I)
        generic = (base + " tough.can").lower() in names or (base + " super.can").lower() in names
        return (not generic, base != stem, n.lower())
    found: dict[str, Shooter] = {}
    bone_re = re.compile(rb"Parents Bone Launch Location=(Bip01[^\r\n]*)")
    for n in sorted(core.creature_cans(lib), key=rank):
        data = lib.read(n)
        m = bone_re.search(data)
        mm = re.search(rb"\n\t\tModel=([^\r\n]+)", data)
        if not m or not mm:
            continue
        model = mm.group(1).decode("latin-1").strip()
        if model.lower() in found:
            continue
        try:
            c = core.Creature.from_library(lib, n)
        except Exception:
            continue
        if not {"player", "player friend"} & {t.lower() for t in c.targets}:
            continue
        bones = known.get(model.lower())
        if bones is None:
            info = core.model_info(lib, model)
            bones = core.model_bones(lib, info) if info.exists else None
        bone = m.group(1).decode("latin-1").strip()
        if not bones or bone not in bones or any(b not in bones for b in FIT_BONES):
            continue
        found[model.lower()] = Shooter(model, bone, n)
    return {s.model: s for s in sorted(found.values(), key=lambda s: s.model.lower())}


def analyse(lib: Library, mesh: Path, up: str = "y", log=lambda s: None) -> Plan:
    mesh = Path(mesh)
    if mesh.suffix.lower() not in (".glb", ".gltf"):
        raise ImportError_("Import a .glb or .gltf file. Blender exports both (File > Export > glTF 2.0).")
    try:
        m = fit.read_mesh(mesh, up)
    except ValueError as e:
        if not is_rigged(mesh):
            raise ImportError_(str(e)) from None
        m = None
    face = fit.facing(m) if m else 1.0
    if face < fit.INSIDE_OUT:
        raise ImportError_(f"It is inside out: {1 - face:.0%} of its faces point inward, so the game would draw it "
                           "dark and hollow. " + fit.INSIDE_OUT_FIX)
    warn = (f"{1 - face:.0%} of its faces point inward (every shipped model has under 2%); they will look like holes. "
            + fit.INSIDE_OUT_FIX) if face < fit.MIXED else ""
    if is_rigged(mesh):
        names = animation_names(mesh)
        ts = rig_templates(lib, names)
        if not ts:
            raise ImportError_("This file has its own skeleton and animations, but no creature's animation names are "
                               "all among them (" + ", ".join(names) + "). Name the animations after a creature's, "
                               "for example Idle, Walk, Attack01, Death and the rest of the Ghoul Male's.")
        return Plan(mesh, "rigged", ts[0], ts, animations=names, up="z", texture=embedded_texture(mesh)[0],
                    warning=warn)
    import routecheck as rc
    worn = enemy_models(lib)
    baseline = rc.load_baseline()
    res = rc.check(m["pos"], m["idx"], baseline, log=log,
                   prefer=lambda sk: any(r.lower() in worn for r in sk.refs))
    best = res["best"]
    route = {"shipped fit": "fit"}.get(res["route"], res["route"])
    extra = len(best["limbs"]["extra"])
    if route == "new skeleton" and not extra:
        route = "near fit"                       # no limb to add bones for: the plan differs, the limbs do not
    scale = []
    for a in res["scale"]:
        g, f = re.fullmatch(r'--scale "(.+)=([-\d.]+)"', a).groups()
        scale.append((g, float(f)))
    # what it could be built on instead: the other close skeletons' models, those an enemy wears first
    others = [r for c in res["candidates"] if c is not best for r in c["skeleton"].refs]
    others.sort(key=lambda r: r.lower() not in worn)
    same = [r for r in best["skeleton"].refs if r.lower() in worn] or [best["skeleton"].name]
    templates = same + [r for r in others if r not in same]
    shoot = shooters(lib, baseline)          # an archer or a spitter, whatever its shape: offered after the close ones
    templates += [r for r in shoot if r not in templates]
    return Plan(mesh, route, same[0], templates, scale, extra, up,
                rc.report(res, mesh.name), same=same, texture=embedded_texture(mesh)[0], warning=warn, shooters=shoot)


def enemy_models(lib: Library) -> set[str]:
    """Models (lower case) some creature in Monster Cans wears."""
    out = set()
    for n in core.creature_cans(lib):
        m = re.search(rb"\n\t\tModel=([^\r\n]+)", lib.read(n))
        if m:
            out.add(m.group(1).decode("latin-1").strip().lower())
    return out


# ---------------------------------------------------------------------------
# build
# ---------------------------------------------------------------------------

def template_height(template: str, dat, mod) -> float:
    """The height a fitted model is scaled to by default: the template's body mesh, top to toe."""
    _, _, model, _ = fit.template_files(template, dat, mod)
    t = fit.Template(model)
    return t.hi[2] - t.lo[2]


def new_ref_for(name: str) -> str:
    name = name.strip()
    if not NAME_RE.match(name):
        raise ImportError_("Use letters, numbers, spaces and simple punctuation for the model's name.")
    return f"{ROOT}/{name}"


def build(plan: Plan, name: str, mod: Path, dat, size: float = 1.0, template: str | None = None,
          log=lambda s: None, texture="model") -> list[str]:
    """Write the model into `mod` as Characters/Monsters/Imported/<name>. size: its height as a share of the
    template's (1 = as tall). texture: "model" (the file's own image, else the template's), "template", or a PNG
    path. Sets plan.new_ref. Returns the builders' log."""
    mod, dat = Path(mod), str(dat) if dat else None
    if not (mod / "mod.json").is_file():
        raise ImportError_(f"{mod} has no mod.json, so it is not a mod folder.")
    ref = new_ref_for(name)
    (mod / "files").mkdir(exist_ok=True)
    lib = Library(Path(dat) if dat else default_vanilla_dat(), mod)
    for r in (ref, ref + " Rig"):
        if lib.exists(f"Cache/Models/{r}.mdl16"):
            raise ImportError_(f"There is already a model called {r.rsplit('/', 1)[-1]}; pick another name.")
    template = template or plan.template
    if texture not in ("model", "template"):
        texture = Path(texture)
        if not texture.is_file() or texture.read_bytes()[:8] != b"\x89PNG\r\n\x1a\n":
            raise ImportError_(f"{texture.name} is not a PNG image. Save the texture as PNG and choose it again.")
    out = []
    if plan.route == "rigged":
        import gr2_rig_writer as rw
        if size != 1.0:
            out.append("A rigged model keeps the size it was made at.")
        with tempfile.TemporaryDirectory() as d:
            png = None
            if isinstance(texture, Path):
                png = texture
            elif texture == "model":
                kind, data = embedded_texture(plan.mesh)
                if data:
                    png = Path(d) / "skin.png"
                    png.write_bytes(data)
            out += rw.build(template, ref, plan.mesh, mod, dat=dat, texture=png)
    else:
        height = size * template_height(template, dat, mod) if size != 1.0 else None
        args = dict(up=plan.up, height=height)
        if isinstance(texture, Path):
            args["texture"] = texture
        elif texture == "template":
            args["keep_texture"] = True
        if plan.route == "reproportion" and template in plan.same:
            import reproportion as rp
            out += rp.build(template, ref + " Rig", plan.scale, mod, dat=dat)
            out += fit.build(ref + " Rig", ref, plan.mesh, mod, dat=dat, template_mod=mod, **args)
        elif plan.route == "new skeleton" and template in plan.same:
            import gr2_extend as ext
            out += ext.build(template, ref, plan.mesh, mod, dat=dat, **args)
        else:                                    # fit, near fit, or another creature picked by hand
            out += fit.build(template, ref, plan.mesh, mod, dat=dat, **args)
    for line in out:
        log(line)
    plan.new_ref = ref
    return out


# ---------------------------------------------------------------------------
# who can wear it
# ---------------------------------------------------------------------------

def fights_player(lib: Library, rel: str) -> bool:
    try:
        return bool({"player", "player friend"} & {t.lower() for t in core.Creature.from_library(lib, rel).targets})
    except Exception:
        return False


def compatible(lib: Library, new_ref: str, entries: list[dict], template: str, limit: int = 40,
               prefer: str = "") -> list[str]:
    """Creatures (can paths) that can wear `new_ref`: every animation they call is on it and every bone they name.
    Those already wearing the template come first, as the model was built from it; then the rest wearing a model
    with the same animation names. In each group those that fight the player lead, and `prefer` (a can path, such
    as the creature shooters() names) comes before them all."""
    seen: dict[str, set] = {}

    def clips_of(ref):
        if ref.lower() not in seen:
            seen[ref.lower()] = {c.lower() for c in core.model_info(lib, ref).clip_names}
        return seen[ref.lower()]
    clips = clips_of(new_ref)
    first = [e for e in entries if e["model"].lower() == template.lower()]
    first.sort(key=lambda e: (e["rel"].lower() != prefer.lower(),   # a sewer thief copied stands still: last
                              not fights_player(lib, e["rel"])))
    rest = [e for e in entries if e not in first and e["model"] and clips_of(e["model"]) == clips] if clips else []
    rest.sort(key=lambda e: not fights_player(lib, e["rel"]))
    out = []
    for e in first + rest:
        try:
            c = core.Creature.from_library(lib, e["rel"])
        except Exception:
            continue
        if not c.missing_sequences(new_ref) and not c.missing_bones(new_ref):
            out.append(e["rel"])
        if len(out) >= limit:
            break
    return out
