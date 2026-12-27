"""The sounds a creature's MODEL plays, and changing them: the logic behind the Sounds card's "From its model" rows.

A creature's sounds come from two places. Its can holds a few (hurt, the random barks while active): the card's first
rows, enemyedit_core.Creature.sounds(). Its model plays the rest, and on most creatures that is most of what you hear
(2026-12-27: a wolf whose can sounds were all replaced still sounded like a wolf):

* **Animation sidecars** (`<clip>.ANIMATION.TXT`, text): a trigger whose action is a CPlaySoundAction, or a
  CRandomAction choosing among several, fired at a share of the clip: the wolf's bite (Attack01, one of three at 1%),
  its fidget growls, its howl.
* **The model's manifest** (`Cache/Models/<ref>.mdl16`, compiled, no field names): a CPlaySoundAction holding its
  death sound or sounds, then a bare slot holding its activate sound. Over the 211 shipped character manifests the
  sounds inside the action are deaths ("male death", "orc death", "wolf death"), and the filled slot after it is an
  activate ("male activate", "wolf_activate"); empty slots say `!None.wav` or `Error.wav`, and only filled ones are
  listed. Every string is length-prefixed and nothing counts across them (model_manifest.py), so one can be swapped.
  "Activate" is named from those file names only: when the game plays it has not been seen or heard.

Proven in game 2026-12-27: a wolf given its own animations this way clucked on every bite (Attack01's three sounds,
changed in its copied sidecar) and screamed when it died (the death sound, changed in its manifest), both imported
files; the user heard it. The Ghoul Archer (a fitted import) given its own animations drew, aimed and shot the player
from range, so the copied clips' STRIKE and LAUNCH triggers fire as before.

A shipped model's clips and manifest are shared by every creature wearing them, and a fitted import still moves with
its template's shipped clips. So these change only on a model the mod owns: own_animations() gives a model its own
copy of its manifest and every clip (the animation files are copied byte for byte; only the manifest's paths change),
under `Models3D/Own/<name>/`. A shipped model gets a new one, `Characters/Monsters/Own/<name>`, for the creature to
wear; a model already in the mod keeps its path.

    sounds = model_sounds(lib, "Characters/Monsters/Wolf Gray")
    written, ref = own_animations(lib, mod, "Characters/Monsters/Wolf Gray", "Sound Wolf")
    set_model_sound(lib, mod, model_sounds(lib, ref)[0], "Imported/my-mod/Bite.ogg")
"""
from __future__ import annotations

import re
from dataclasses import dataclass
from pathlib import Path

import enemyedit_core as core
import model_manifest as mm
from canedit_core import register_in_mod_json
from icontool import Library
from itemedit_core import ItemError

OWN_MODELS = "Characters/Monsters/Own"
OWN_CLIPS = "Models3D/Own"
_SOUND = re.compile(r"(\n[ \t]*Sound=)([^\r\n]*)")


@dataclass
class ModelSound:
    file: str                  # as Sound= names it: Enemies/Animals/Wolf Attack.ogg
    when: str                  # "Attack01", "When it dies", "Activate"
    clip: str = ""             # clip path (no extension) for a sidecar sound; "" for the manifest's
    trigger: int = -1          # the trigger's index among the clip's triggers
    nth: int = 0               # which Sound= in that trigger (a random choice holds several)
    choices: int = 1           # how many sounds that trigger chooses among
    percent: float | None = None
    offset: int = -1           # a manifest sound: its string's offset in the manifest

    def words(self) -> str:
        at = f" at {self.percent:g}%" if self.percent is not None else ""
        one_of = f", one of {self.choices}" if self.choices > 1 else ""
        unknown = " (when it plays isn't known)" if self.when == "Activate" else ""
        return f"{self.when}{at}{one_of}{unknown}"


def manifest_rel(ref: str) -> str:
    return f"Cache/Models/{ref}.mdl16"


def _manifest_sounds(data: bytes) -> list[tuple[int, str, str]]:
    """(offset, file, when) for each filled sound in a manifest, before its snapshot."""
    ss = mm.strings(data)
    end = next((i for i, (_, s) in enumerate(ss) if s == "Snapshot"), len(ss))
    out, in_action = [], False
    for i in range(end):
        off, s = ss[i]
        if s == "CPlaySoundAction":
            in_action = True
            continue
        if s == "Heard by all players":
            in_action = False
            continue
        if s.lower().endswith((".ogg", ".wav")) and not s.startswith("!None") and s.lower() != "error.wav":
            out.append((off, s, "When it dies" if in_action else "Activate"))
    return out


def model_sounds(lib: Library, ref: str) -> list[ModelSound]:
    """Every sound the model plays: its clips' sounds in clip order, then the manifest's."""
    info = core.model_info(lib, ref)
    out = []
    for clip in info.clips:
        side = "Resources/" + clip + ".ANIMATION.TXT"
        if not lib.exists(side):
            continue
        text = lib.read(side).decode("latin-1")
        for t, block in enumerate(text.split(core.TRIGGER)[1:]):
            if "CPlaySoundAction" not in block:
                continue
            files = [m.group(2).strip() for m in _SOUND.finditer(block)]
            p = core._PERCENT.search(block)
            for k, f in enumerate(files):
                out.append(ModelSound(f, clip.rsplit("/", 1)[-1], clip, t, k, len(files),
                                      float(p.group(1)) if p else None))
    rel = manifest_rel(ref)
    if lib.exists(rel):
        for off, f, when in _manifest_sounds(lib.read(rel)):
            out.append(ModelSound(f, when, offset=off))
    return out


def owns_model(lib: Library, ref: str) -> bool:
    """True when the manifest and every clip sidecar are the mod's own, not shipped files: its sounds are its own."""
    rel = manifest_rel(ref)
    return (lib.where(rel) == "mod" and not lib.in_vanilla(rel)
            and core.owns_clips(lib, core.model_info(lib, ref)))


def own_animations(lib: Library, mod: Path, ref: str, name: str) -> tuple[list[Path], str]:
    """Give a model its own copy of its manifest and every clip, in the mod. Returns (files written, the model ref the
    creature should wear): `ref` itself for a model already in the mod, else Characters/Monsters/Own/<name>."""
    mod = Path(mod)
    if not (mod / "mod.json").is_file():
        raise ItemError(f"{mod} has no mod.json, so it is not a mod folder.")
    name = name.strip()
    if not re.match(r"^[A-Za-z0-9][A-Za-z0-9 '\-_,.()]*$", name):
        raise ItemError("Use letters, numbers, spaces and simple punctuation for the name.")
    rel = manifest_rel(ref)
    if not lib.exists(rel):
        raise ItemError(f"There is no model called {ref}.")
    if owns_model(lib, ref):
        raise ItemError(f"{ref.rsplit('/', 1)[-1]} already has its own animations and sounds.")
    mine = lib.where(rel) == "mod" and not lib.in_vanilla(rel)
    new_ref = ref if mine else f"{OWN_MODELS}/{name}"
    if not mine and lib.exists(manifest_rel(new_ref)):
        raise ItemError(f"There is already a model called {name}; pick another name.")
    info = core.model_info(lib, ref)
    leaves = [c.rsplit("/", 1)[-1] for c in info.clips]
    dupes = {x for x in leaves if leaves.count(x) > 1}
    if dupes:
        raise ItemError(f"Two of its animations share the name {sorted(dupes)[0]}; they can't share one folder.")
    folder = f"{OWN_CLIPS}/{name}"
    if any(lib.exists(f"Resources/{folder}/{x}.ANIMATION.GR2") for x in leaves):
        raise ItemError(f"There are already animations in {folder}; pick another name.")
    data, _log = mm.clone(lib.read(rel), new_ref, anim_dir=folder)
    written = []
    for clip, leaf in zip(info.clips, leaves):
        for ext in (".ANIMATION.GR2", ".ANIMATION.TXT"):
            src = "Resources/" + clip + ext
            if not lib.exists(src):
                continue
            dst = f"Resources/{folder}/{leaf}{ext}"
            p = mod / "files" / Path(dst)
            p.parent.mkdir(parents=True, exist_ok=True)
            p.write_bytes(lib.read(src))
            register_in_mod_json(mod, dst)
            lib.add_mod_file(dst)
            written.append(p)
    p = mod / "files" / Path(manifest_rel(new_ref))
    p.parent.mkdir(parents=True, exist_ok=True)
    p.write_bytes(data)
    register_in_mod_json(mod, manifest_rel(new_ref))
    lib.add_mod_file(manifest_rel(new_ref))
    written.append(p)
    return written, new_ref


def set_model_sound(lib: Library, mod: Path, sound: ModelSound, file: str, ref: str = "") -> Path:
    """Make one of a model's sounds play `file` (as Sound= names it). The model must be the mod's own: `ref` for a
    manifest sound, the clip's sidecar for a clip sound. Writes into the mod, bytes and line endings kept."""
    mod, file = Path(mod), file.strip()
    if not file:
        raise ItemError("Pick a sound file.")
    if not lib.exists("Sounds/" + file):
        raise ItemError(f"There is no sound file {file}.")
    if sound.clip:
        side = "Resources/" + sound.clip + ".ANIMATION.TXT"
        if lib.where(side) != "mod" or lib.in_vanilla(side):
            raise ItemError(f"{sound.when} is a shipped animation, shared by every creature that uses it. Give the "
                            "model its own animations first.")
        text = lib.read(side).decode("latin-1")
        parts = text.split(core.TRIGGER)
        block = parts[sound.trigger + 1]
        ms = list(_SOUND.finditer(block))
        if sound.nth >= len(ms) or ms[sound.nth].group(2).strip() != sound.file:
            raise ItemError(f"{sound.when} has changed since it was read; open the creature again.")
        m = ms[sound.nth]
        parts[sound.trigger + 1] = block[:m.start(2)] + file + block[m.end(2):]
        out = mod / "files" / lib.canonical(side)
        out.write_bytes(core.TRIGGER.join(parts).encode("latin-1"))
        register_in_mod_json(mod, lib.canonical(side))
        return out
    rel = manifest_rel(ref)
    if not ref or lib.where(rel) != "mod" or lib.in_vanilla(rel):
        raise ItemError("This is a shipped model, shared by every creature that wears it. Give it its own animations "
                        "first.")
    data = lib.read(rel)
    old = mm._s(sound.file)
    if data[sound.offset:sound.offset + len(old)] != old:
        raise ItemError(f"{sound.when} has changed since it was read; open the creature again.")
    data = data[:sound.offset] + mm._s(file) + data[sound.offset + len(old):]
    out = mod / "files" / lib.canonical(rel)
    out.write_bytes(data)
    register_in_mod_json(mod, lib.canonical(rel))
    return out
