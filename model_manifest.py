"""Read and write the `.mdl16` model manifests that a creature's `Model=` names.

`Model=Characters/Monsters/Wererat` in a Character Template resolves to `Cache/Models/Characters/Monsters/Wererat.mdl16`
inside data.dat. There is no source text for it anywhere in the archive: the compiled manifest is the only copy, so a
creature that should look different from every shipped one, without replacing any of them, needs a new manifest.

A manifest is the serialized entity, not a short path list (8 to 9 KB for a creature):
    header        f32 27, f32 410, u32 plugin count
    plugins       per plugin: "Plugin", class name, f32 27, f32 class version (CModel 315, CEntityBase 244: the same in
                  all 211 character manifests, so versions, not sizes)
    CModel        u32 0, u32 1, the mesh path (Models3D/..., no extension), a slot table, the animation paths, more slots
    entity        CEntityWalking: sounds (CPlaySoundAction), scale, ...
    footprint     "Snapshot", "POLY2D", u32 n, n points of 2 f32: the creature's outline on the ground, closed (the last
                  point repeats the first); about 18 units across for a wererat, bigger for its boss
    self path     Models/Characters/<...>/-<Name>
    snapshot      a pre-rendered sprite of the model ("Transparent Mask"); its row table counts from the sprite's own start
Every string is a u32 length and its bytes. No size or offset field counts across them: Wererat and Wererat boss
differ only in their strings and their footprint, though the boss's strings are longer. So a new manifest is a shipped
one with exact strings swapped, which is what this module does. The snapshot sprite still shows the template model.

    python model_manifest.py show "Characters/Monsters/Animals/Bear Cub"
    python model_manifest.py clone "Characters/Monsters/Animals/Bear Cub" "Characters/Monsters/Animals/Blue Bear" \\
        --model "Models3D/Enemies/Animals/Blue Bear/Bear" [--footprint-scale 1.5] -o "Blue Bear.mdl16"

`clone` keeps the template's animations unless `--anim-dir` moves them, and writes the manifest you put at
`files/Cache/Models/<new path>.mdl16` in a mod.

The slot table names the model FILE each slot draws from: "Character Slot Types/Body" then the file's name without its
folder ("Thug Boss"). In all 188 shipped creature manifests with a Body slot it equals the file name, without regard
to case (Demon Shapeshifter's "Shapeshifter" names "ShapeShifter"), even where the sidecar's Short Name says
"undefined". 23 manifests (Lava Troll, Ogre, Terror...) hold the file name once more, after an empty Weapon slot in a
one-entry pair whose meaning is unknown; `clone` leaves that alone. So
when `--model` gives the file a new name, `clone` renames those slot values with it. A slot left naming the old file
gave a creature that spawned in game but never drew or moved (2026-12-22, a ghoul on the Thug Boss as "Ghoul").
"""
from __future__ import annotations

import argparse
import struct
import sys
import zipfile
from pathlib import Path

E = "<"


def _s(text: str) -> bytes:
    raw = text.encode("latin-1")
    return struct.pack(E + "I", len(raw)) + raw


def strings(data: bytes, start: int = 0, end: int | None = None) -> list[tuple[int, str]]:
    """Every u32-length-prefixed printable string (length 2+), with its offset. Heuristic but exact on content."""
    end = len(data) if end is None else end
    out, i = [], start
    while i + 4 <= end:
        n = struct.unpack_from(E + "I", data, i)[0]
        if 2 <= n <= 400 and i + 4 + n <= end and all(32 <= b < 127 for b in data[i + 4:i + 4 + n]):
            out.append((i, data[i + 4:i + 4 + n].decode("latin-1")))
            i += 4 + n
        else:
            i += 1
    return out


def footprint(data: bytes) -> tuple[int, list[tuple[float, float]]] | None:
    """(offset of the point count, points) of the first POLY2D outline, or None."""
    k = data.find(_s("Snapshot") + b"POLY2D")
    if k < 0:
        return None
    at = k + len(_s("Snapshot")) + 6 + 2         # "POLY2D" and two bytes before the count
    n = struct.unpack_from(E + "I", data, at)[0]
    if not 2 <= n <= 64:
        return None
    pts = [struct.unpack_from(E + "2f", data, at + 4 + 8 * j) for j in range(n)]
    return at, pts


def describe(data: bytes) -> dict:
    s = strings(data)
    models3d = [t for _, t in s if t.startswith("Models3D/")]
    self_path = next((t for _, t in s if t.startswith("Models/") and "/-" in t), None)
    sounds = [t for _, t in s if t.lower().endswith((".ogg", ".wav")) and not t.startswith("!None")]
    fp = footprint(data)
    return {"model": models3d[0] if models3d else None, "animations": models3d[1:], "self": self_path,
            "sounds": sounds, "footprint": fp[1] if fp else None,
            "plugins": [t for _, t in s if t.startswith("CXRPG")]}


def self_path_for(character_path: str) -> str:
    """Characters/Monsters/Wererat -> Models/Characters/Monsters/-Wererat, the form every shipped manifest uses."""
    head, _, leaf = character_path.rpartition("/")
    return f"Models/{head}/-{leaf}" if head else f"Models/-{leaf}"


def replace_string(data: bytes, old: str, new: str) -> tuple[bytes, int]:
    a, b = _s(old), _s(new)
    return data.replace(a, b), data.count(a)


SLOT_PREFIX = "Character Slot Types/"


def slots(data: bytes) -> list[tuple[str, str, int]]:
    """(slot, value, offset of the value's length) for every slot-table entry: a "Character Slot Types/<slot>" string
    followed directly by the value string: the model file the slot draws from, or empty for none."""
    out, key = [], _s(SLOT_PREFIX)[4:]
    i = -1
    while (i := data.find(key, i + 1)) >= 0:
        n = struct.unpack_from(E + "I", data, i - 4)[0] if i >= 4 else -1
        if n < len(key) or i + n + 4 > len(data):
            continue
        name = data[i:i + n].decode("latin-1")
        at = i + n
        m = struct.unpack_from(E + "I", data, at)[0]
        if m > 200 or at + 4 + m > len(data):
            continue
        value = data[at + 4:at + 4 + m]
        if all(32 <= c < 127 for c in value):
            out.append((name[len(SLOT_PREFIX):], value.decode("latin-1"), at))
    return out


def clone(template: bytes, new_character_path: str, model: str | None = None, anim_dir: str | None = None,
          footprint_scale: float | None = None, extra: dict[str, str] | None = None) -> tuple[bytes, list[str]]:
    """A new manifest from a shipped one. Returns (bytes, a log of what changed)."""
    info = describe(template)
    data, log = template, []
    subs: dict[str, str] = {}
    if model:
        subs[info["model"]] = model
    if anim_dir:
        for a in info["animations"]:
            subs[a] = anim_dir.rstrip("/") + "/" + a.rsplit("/", 1)[1]
    if info["self"]:
        subs[info["self"]] = self_path_for(new_character_path)
    subs.update(extra or {})
    for old, new in subs.items():
        if old == new:
            continue
        data, n = replace_string(data, old, new)
        if not n:
            raise ValueError(f"string {old!r} not found in the template")
        log.append(f"{old} -> {new} ({n}x)")
    if model and info["model"]:
        old_leaf, new_leaf = info["model"].rsplit("/", 1)[-1], model.rstrip("/").rsplit("/", 1)[-1]
        if old_leaf != new_leaf:
            for slot, value, at in reversed(slots(data)):
                if value.lower() == old_leaf.lower():          # the engine matches without case: Shapeshifter
                    data = data[:at] + _s(new_leaf) + data[at + 4 + len(value.encode("latin-1")):]
                    log.append(f"{slot}: {old_leaf} -> {new_leaf}")
    if footprint_scale:
        fp = footprint(data)
        if fp is None:
            raise ValueError("template has no POLY2D footprint to scale")
        at, pts = fp
        buf = bytearray(data)
        for j, (x, y) in enumerate(pts):
            struct.pack_into(E + "2f", buf, at + 4 + 8 * j, x * footprint_scale, y * footprint_scale)
        data = bytes(buf)
        log.append(f"footprint x{footprint_scale}")
    out = describe(data)
    assert out["plugins"] == info["plugins"], "plugin list changed; refusing"
    assert len(out["animations"]) == len(info["animations"]), "animation count changed; refusing"
    return data, log


def read_manifest(character_path: str, dat: str | None = None) -> bytes:
    from canedit_core import default_vanilla_dat
    with zipfile.ZipFile(dat or default_vanilla_dat()) as z:
        want = f"Cache/Models/{character_path}.mdl16".lower()
        name = next((n for n in z.namelist() if n.lower() == want), None)
        if name is None:
            raise FileNotFoundError(f"no Cache/Models/{character_path}.mdl16 in {z.filename}")
        return z.read(name)


def main(argv=None):
    ap = argparse.ArgumentParser(description=__doc__.split("\n")[0])
    sub = ap.add_subparsers(dest="cmd", required=True)
    sh = sub.add_parser("show")
    sh.add_argument("path", help="Characters/... path, as Model= names it, or a .mdl16 file")
    sh.add_argument("--dat")
    cl = sub.add_parser("clone")
    cl.add_argument("template")
    cl.add_argument("new_path")
    cl.add_argument("--model", help="Models3D/... path of the new mesh, no extension")
    cl.add_argument("--anim-dir", help="Models3D/... folder to take the template's animations from instead")
    cl.add_argument("--footprint-scale", type=float)
    cl.add_argument("--dat")
    cl.add_argument("-o", "--out", required=True)
    a = ap.parse_args(argv)
    src = a.path if a.cmd == "show" else a.template
    data = Path(src).read_bytes() if src.lower().endswith(".mdl16") else read_manifest(src, a.dat)
    if a.cmd == "show":
        info = describe(data)
        print("model     ", info["model"])
        print("animations", *info["animations"], sep="\n  ")
        print("self      ", info["self"])
        print("sounds    ", ", ".join(info["sounds"]))
        print("footprint ", info["footprint"] and [(round(x, 2), round(y, 2)) for x, y in info["footprint"]])
        return
    out, log = clone(data, a.new_path, a.model, a.anim_dir, a.footprint_scale)
    Path(a.out).write_bytes(out)
    print("\n".join(log))
    print(f"wrote {a.out} ({len(out)} bytes); put it at files/Cache/Models/{a.new_path}.mdl16")


if __name__ == "__main__":
    main()
