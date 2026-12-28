"""Add a new animation to a model: the logic behind the Model card's "Add an animation...", with no Qt.

    names = clip_names(lib, ref)                                  # Attack01, Death, Fidget01, ...
    written = add_animation(lib, mod, ref, "Attack02", Path("wolf.glb"), animation="Attack02")

How a model lists its animations, measured over the 211 shipped character manifests (2026-12-27): in all 190 that
have any, the clip paths are one run of length-prefixed strings behind a u32 count, and nothing else in the file
counts across strings (model_manifest.py). So a new clip is one path inserted after the last and the count plus one.

What fills it: `gr2_anim_writer.write_clip` builds the clip from a glTF animation, on an existing clip of the same
model as the file template (its track list is the skeleton's); the Blender kit makes the file to animate in. The new
clip's sidecar is a copy of a similar clip's, so it keeps that clip's triggers: an attack copied from Attack01 strikes
where Attack01 does, and plays its sounds. Strike timing and the model's sound rows change them afterwards.

How a creature comes to play it: a can calls a sequence by its name, or by its name plus a number (of the 1,933
sequence names shipped cans call, 1,492 match a clip exactly and 325 by name and number; docs/adding-a-new-character.md).
So an `Attack02` beside an `Attack01` joins every `Attack` the creature already calls, with no change to the can,
while a name nothing calls is only played if the can is changed to call it.

The model must be the mod's own (enemyedit_modelsound.own_animations): a shipped model's clips and manifest are shared
by every creature that wears it.
"""
from __future__ import annotations

import re
import struct
from pathlib import Path

import enemyedit_core as core
import enemyedit_modelsound as ms
import model_manifest as mm
from canedit_core import register_in_mod_json
from icontool import Library
from itemedit_core import ItemError

NAME_RE = re.compile(r"^[A-Za-z][A-Za-z0-9_]*$")


def clip_names(lib: Library, ref: str) -> list[str]:
    return [c.rsplit("/", 1)[-1] for c in core.model_info(lib, ref).clips]


def _clip_run(data: bytes, clips: list[str]) -> tuple[int, int]:
    """(offset of the count, offset just past the last clip string) of the manifest's clip list."""
    ss = mm.strings(data)
    starts = [i for i, (_, s) in enumerate(ss) if s == clips[0]]
    for i in starts:
        if [s for _, s in ss[i:i + len(clips)]] == clips:
            count_at = ss[i][0] - 4
            if struct.unpack_from("<I", data, count_at)[0] != len(clips):
                break
            last_off, last = ss[i + len(clips) - 1]
            return count_at, last_off + 4 + len(last.encode("latin-1"))
    raise ItemError("This model's animation list isn't laid out as every shipped one is, so nothing can be added.")


def similar_clip(names: list[str], name: str) -> str:
    """The clip a new one is most like, for its sidecar and file template: the same name without its number (Attack02
    is like Attack01), else Idle, else the first."""
    stem = re.sub(r"\d+$", "", name).lower()
    for n in names:
        if re.sub(r"\d+$", "", n).lower() == stem:
            return n
    return next((n for n in names if n.lower() == "idle"), names[0])


def joins(names: list[str], name: str) -> list[str]:
    """The names a creature calls that this new clip answers too, besides its own: Attack02 answers "Attack" when an
    Attack01 is there."""
    stem = re.sub(r"\d+$", "", name)
    return [stem] if stem != name and any(re.sub(r"\d+$", "", n).lower() == stem.lower() for n in names) else []


def add_animation(lib: Library, mod: Path, ref: str, name: str, gltf_path: Path, animation: str | None = None,
                  like: str | None = None) -> list[Path]:
    """Write clip `name` from the glTF's animation (by name; None for its only one) into the model's own animation
    folder, with a sidecar copied from `like` (default similar_clip), and list it in the model's manifest."""
    from gltf_to_gr2 import read_gltf_or_glb
    from gr2_anim_writer import write_clip
    mod = Path(mod)
    if not NAME_RE.match(name or ""):
        raise ItemError("Name the animation with letters and numbers, starting with a letter (Attack02, Cast).")
    if not ms.owns_model(lib, ref):
        raise ItemError("This model's animations are shared by every creature that wears it. Give it its own "
                        "animations first.")
    info = core.model_info(lib, ref)
    names = [c.rsplit("/", 1)[-1] for c in info.clips]
    same = [n for n in names if n.lower() == name.lower()]
    if same:
        raise ItemError(f"It already has an animation called {same[0]}.")
    like = like or similar_clip(names, name)
    if like not in names:
        raise ItemError(f"It has no animation called {like}.")
    src = info.clips[names.index(like)]
    folder = src.rsplit("/", 1)[0]
    gltf, bin_data = read_gltf_or_glb(Path(gltf_path))
    anims = [a.get("name", "") for a in gltf.get("animations", [])]
    if not anims:
        raise ItemError("The file has no animations. Export it from Blender with the action included.")
    if animation is None:
        if len(anims) > 1:
            raise ItemError("The file has several animations (" + ", ".join(anims) + "); pick one.")
        animation = anims[0]
    if animation not in anims:
        raise ItemError(f"The file has no animation called {animation}; it has " + ", ".join(anims) + ".")
    try:
        clip, report = write_clip(lib.read(f"Resources/{src}.ANIMATION.GR2"), gltf, bin_data, animation)
    except ValueError as e:
        raise ItemError(f"The animation can't be written: {e}.") from None
    side = lib.read(f"Resources/{src}.ANIMATION.TXT").decode("latin-1")
    side, n = re.subn(r"(\n\tShort Name=)[^\r\n]*", lambda m: m.group(1) + name, side, count=1)
    if not n:
        raise ItemError(f"{like}'s sidecar has no Short Name to copy.")
    rel = ms.manifest_rel(ref)
    data = lib.read(rel)
    count_at, end = _clip_run(data, info.clips)
    new_path = f"{folder}/{name}"
    data = (data[:count_at] + struct.pack("<I", len(names) + 1) + data[count_at + 4:end] + mm._s(new_path)
            + data[end:])
    written = []
    for relp, blob in ((f"Resources/{new_path}.ANIMATION.GR2", clip),
                       (f"Resources/{new_path}.ANIMATION.TXT", side.encode("latin-1")), (rel, data)):
        p = mod / "files" / Path(lib.canonical(relp) if lib.exists(relp) else relp)
        p.parent.mkdir(parents=True, exist_ok=True)
        p.write_bytes(blob)
        register_in_mod_json(mod, p.relative_to(mod / "files").as_posix())
        lib.add_mod_file(p.relative_to(mod / "files").as_posix())
        written.append(p)
    return written
