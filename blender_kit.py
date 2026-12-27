"""A Blender starter file for animating a creature, and a check for what comes back.

    python blender_kit.py sheet "Characters/Monsters/Undead/Ghoul Male"
    python blender_kit.py make "Characters/Monsters/Undead/Ghoul Male" ghoul_kit.blend
    python blender_kit.py make "Characters/Monsters/Undead/Ghoul Male" serpent_kit.blend --rig serpent_rig.glb
    python blender_kit.py check serpent.glb "Characters/Monsters/Undead/Ghoul Male"

A creature with its own skeleton (gr2_rig_writer.py, the enemy editor's Import a model) brings an animation for every
clip of the creature it is built on, named the same; that creature's clip sidecars then say when each strike lands,
as a percentage of the clip. `sheet` lists those: names, lengths, and the trigger frames. `make` writes a .blend with
one action per clip, already named, sized to the clip's length at 30 frames a second, with a marker on the frame of
each trigger (STRIKE, LAUNCH, sound); a text block, READ ME, says how to export. With `--rig` the actions go on your
own rigged model (a glTF standing upright in Blender, facing -Y), each holding its rest pose to start from; without,
the creature's own skeleton, mesh and motion are loaded to work from. `check` reads the exported glTF and says what
would stop it being built.

Export from Blender: File > Export > glTF 2.0, Format glTF Separate or Binary, Transform: untick **+Y Up** (the game's
up is Z, as Blender's), Animation: mode **Actions**, and leave sampling on. The file goes to the enemy editor's
Import a model, or to `gr2_rig_writer.py build`.

Needs Blender 4.4 or later (5.2 tested) for `make`: --blender, LH_BLENDER, or the default install path.
"""
from __future__ import annotations

import argparse
import json
import os
import re
import subprocess
import sys
import tempfile
from dataclasses import dataclass, field
from pathlib import Path

HERE = Path(__file__).resolve().parent
FPS = 30
DEFAULT_BLENDER = Path(r"C:\Program Files\Blender Foundation\Blender 5.2\blender.exe")


@dataclass
class Clip:
    name: str
    seconds: float
    triggers: list[tuple[float, str]] = field(default_factory=list)     # (percent, label)
    loops: bool = False

    @property
    def frames(self) -> int:
        return max(1, round(self.seconds * FPS))

    def frame_of(self, percent: float) -> int:
        return round(self.frames * percent / 100)


LOOPING = ("idle", "walk", "run")


def trigger_label(block: str) -> str:
    import enemyedit_core as core
    return core.trigger_label(block)


def clip_sheet(template: str, dat=None, mod=None) -> list[Clip]:
    """The template creature's clips: name, length, and the triggers its sidecars fire, by percentage."""
    import gr2_format as gf
    import gr2_fit as fit
    from gr2_to_gltf import field as gfield
    lib = fit.library(dat, mod)
    _, info, _, _ = fit.template_files(template, dat, mod)
    out = []
    for a in info["animations"]:
        name = a.rsplit("/", 1)[1]
        g = gf.GrannyFile.load_from_bytes(lib.read(f"Resources/{a}.ANIMATION.GR2"))
        secs = float(gfield(gfield(g.root_elements, "Animations").value[0], "Duration").value)
        side = f"Resources/{a}.ANIMATION.TXT"
        trig = []
        if lib.exists(side):
            text = lib.read(side).decode("latin-1")
            for block in text.split("Triggers=CGrannyAnimationTrigger")[1:]:
                m = re.search(r"Trigger Time Percentage=([-\d.]+)", block)
                if m:
                    trig.append((float(m.group(1)), trigger_label(block)))
        out.append(Clip(name, secs, sorted(trig), name.lower().startswith(LOOPING)))
    return out


def launch_bones(template: str, dat=None, mod=None) -> list[str]:
    """Bones the creatures wearing the template name (a spell's or arrow's launch bone): a rig to be built on it
    needs them, or the editor will not let those creatures wear it."""
    import enemyedit_core as core
    from canedit_core import default_vanilla_dat
    from icontool import Library
    lib = Library(Path(dat) if dat else default_vanilla_dat(), mod)
    out = []
    for n in core.creature_cans(lib):
        raw = lib.read(n)
        m = re.search(rb"\n\t\tModel=([^\r\n]+)", raw)
        if not m or m.group(1).decode("latin-1").strip().lower() != template.lower():
            continue
        for b in core.Creature.from_library(lib, n).bones_used():
            if b not in out:
                out.append(b)
    return out


def sheet_text(template: str, clips: list[Clip], bones: list[str]) -> str:
    lines = [f"Clips of {template} at {FPS} frames a second:", ""]
    for c in clips:
        marks = ", ".join(f"{lab} at frame {c.frame_of(p)} ({p:g}%)" for p, lab in c.triggers) or "-"
        lines.append(f"  {c.name:14s} {c.frames:4d} frames ({c.seconds:.2f} s){'  loops' if c.loops else '':7s}  {marks}")
    lines += ["", "Bones it must have: Bip01 as the root" + (", and " + ", ".join(bones) +
                                                            " (creatures wearing it launch from them)" if bones else "")]
    return "\n".join(lines)


def readme(template: str, clips: list[Clip], bones: list[str]) -> str:
    return "\n".join([
        f"Animation kit for {template}",
        "",
        "Each action below is one clip the game plays. Keep the names: the game finds a clip by its name.",
        "Each is already the clip's length; a marker shows the frame where something fires: STRIKE is when the",
        "hit lands, LAUNCH when a spell or arrow leaves, sound when a sound plays. Make the blow land on STRIKE.",
        "Clips marked 'loops' play over and over: end on the pose you started from.",
        "A clip may be longer or shorter, but its triggers fire at the same share of it, so move the markers",
        "with it: a STRIKE at frame 4 of 15 belongs at frame 8 of 30.",
        "The markers show in the Action Editor (Dope Sheet > Action Editor) with View > Show Pose Markers on.",
        "",
        sheet_text(template, clips, bones),
        "",
        "To export: File > Export > glTF 2.0. Under Transform, untick +Y Up. Under Animation, set mode to",
        "Actions. Then import the file in the enemy editor (Import a model...), or check it first:",
        f'    python blender_kit.py check your_file.glb "{template}"',
    ])


def find_blender(arg=None) -> Path:
    p = Path(arg or os.environ.get("LH_BLENDER") or DEFAULT_BLENDER)
    if not p.is_file():
        raise FileNotFoundError(f"Blender not found at {p}; pass --blender or set LH_BLENDER")
    return p


def make(template: str, out: Path, rig: Path | None = None, dat=None, mod=None, blender=None, log=print) -> Path:
    import gr2_fit as fit
    import gr2_to_gltf as g2g
    clips = clip_sheet(template, dat, mod)
    bones = launch_bones(template, dat, mod)
    out = Path(out).resolve()
    with tempfile.TemporaryDirectory() as d:
        d = Path(d)
        spec = {"out": str(out), "fps": FPS, "readme": readme(template, clips, bones),
                "clips": [{"name": c.name, "frames": c.frames,
                           "markers": [[c.frame_of(p), lab] for p, lab in c.triggers]} for c in clips]}
        if rig:
            spec["rig"] = str(Path(rig).resolve())
        else:
            lib = fit.library(dat, mod)
            _, info, model, _ = fit.template_files(template, dat, mod)
            (d / "t.MODEL.GR2").write_bytes(model)
            anims = []
            for a in info["animations"]:
                p = d / (a.rsplit("/", 1)[1] + ".ANIMATION.GR2")
                p.write_bytes(lib.read(f"Resources/{a}.ANIMATION.GR2"))
                anims.append(str(p))
            g2g.export_model(str(d / "t.MODEL.GR2"), str(d / "template.gltf"), anims)
            spec["template"] = str(d / "template.gltf")
        (d / "spec.json").write_text(json.dumps(spec))
        r = subprocess.run([str(find_blender(blender)), "-b", "--factory-startup", "-P",
                            str(HERE / "blender_kit_blender.py"), "--", str(d / "spec.json")],
                           capture_output=True, text=True)
        ok = [line for line in r.stdout.splitlines() if line.startswith("KIT-OK")]
        if not ok or not out.is_file():
            tail = "\n".join((r.stdout + r.stderr).splitlines()[-25:])
            raise RuntimeError(f"Blender did not write the kit:\n{tail}")
        log(ok[-1][len("KIT-OK "):])
    return out


def check(path: Path, template: str, dat=None, mod=None) -> list[str]:
    """What would stop this glTF being built on the template, or stop creatures wearing it; empty when fine."""
    from gltf_to_gr2 import read_gltf_or_glb
    gltf, _ = read_gltf_or_glb(Path(path))
    probs = []
    skins = gltf.get("skins", [])
    if len(skins) != 1:
        probs.append(f"It has {len(skins)} skins; it needs one armature with the mesh skinned to it.")
        return probs
    names = [gltf["nodes"][j].get("name", "") for j in skins[0]["joints"]]
    parents = {c: i for i, n in enumerate(gltf["nodes"]) for c in n.get("children", [])}
    roots = [n for j, n in zip(skins[0]["joints"], names) if parents.get(j) not in skins[0]["joints"]]
    if roots != ["Bip01"]:
        probs.append(f"The root bone must be called Bip01, and be the only root; it has {', '.join(roots) or 'none'}.")
    for b in launch_bones(template, dat, mod):
        if b not in names:
            probs.append(f"It has no bone called {b}, which creatures wearing {template.rsplit('/', 1)[-1]} launch "
                         "from: they could not wear it.")
    low = {a.get("name", "").lower() for a in gltf.get("animations", [])}
    for c in clip_sheet(template, dat, mod):        # a clip's length is free: its triggers fire by percentage
        if c.name.lower() not in low:
            probs.append(f"No animation called {c.name}. Every clip of {template.rsplit('/', 1)[-1]} needs one.")
    if _lying_down(gltf):
        probs.append("It is lying down: export with +Y Up unticked (the game's up is Z).")
    try:
        import gr2_fit as fit
        face = fit.facing(fit.read_mesh(Path(path), "z"))
    except ValueError:
        face = 1.0
    if face < fit.MIXED:
        what = "It is inside out" if face < fit.INSIDE_OUT else "Part of it is turned inside out"
        probs.append(f"{what}: {1 - face:.0%} of its faces point inward (every shipped model has under 2%), so the "
                     "game would draw it dark and hollow. " + fit.INSIDE_OUT_FIX)
    return probs


def _lying_down(gltf) -> bool:
    """Standing in the game's axes, a creature's lowest point is on the ground, z = 0. Exported with +Y Up, the game's
    z goes to glTF's y: its feet are on y = 0 (taller than deep), or its height reaches far below z = 0 (longer than
    tall, as a serpent is)."""
    lo, hi = [1e9] * 3, [-1e9] * 3
    for m in gltf.get("meshes", []):
        for p in m.get("primitives", []):
            a = gltf["accessors"][p["attributes"]["POSITION"]]
            if "min" in a and "max" in a:
                lo = [min(x, y) for x, y in zip(lo, a["min"])]
                hi = [max(x, y) for x, y in zip(hi, a["max"])]
    if lo[0] > hi[0]:
        return False
    span = [h - l for l, h in zip(lo, hi)]
    return lo[2] < -0.25 * span[2] or (abs(lo[1]) < 0.05 * span[1] and span[1] > span[2])


def main(argv=None) -> int:
    ap = argparse.ArgumentParser(description=__doc__.split("\n\n")[0])
    sub = ap.add_subparsers(dest="cmd", required=True)
    s = sub.add_parser("sheet", help="list a creature's clips, lengths and trigger frames")
    s.add_argument("template")
    m = sub.add_parser("make", help="write a Blender starter file")
    m.add_argument("template")
    m.add_argument("out", type=Path)
    m.add_argument("--rig", type=Path, help="your own rigged model as .glb or .gltf, standing up in Blender, facing -Y")
    m.add_argument("--blender")
    c = sub.add_parser("check", help="check an exported glTF before building it")
    c.add_argument("gltf", type=Path)
    c.add_argument("template")
    for p in (s, m, c):
        p.add_argument("--dat")
        p.add_argument("--mod", type=Path)
    a = ap.parse_args(argv)
    if a.cmd == "sheet":
        print(sheet_text(a.template, clip_sheet(a.template, a.dat, a.mod), launch_bones(a.template, a.dat, a.mod)))
    elif a.cmd == "make":
        make(a.template, a.out, a.rig, a.dat, a.mod, a.blender)
    else:
        probs = check(a.gltf, a.template, a.dat, a.mod)
        print("\n".join("- " + p for p in probs) if probs else "OK: it can be built on " + a.template)
        return 1 if probs else 0
    return 0


if __name__ == "__main__":
    sys.exit(main())
