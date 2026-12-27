"""Import a sound into a mod for a creature to play: the logic behind the enemy editor's "Import a sound...", with no Qt.

    info = read_ogg(Path("hiss.ogg").read_bytes())      # channels, rate, seconds; ValueError if the game can't take it
    ref = import_sound(lib, mod, Path("hiss.ogg"))       # "Imported/<mod id>/hiss.ogg", as Sound= names it

What the game takes, measured over the 1,436 files under Sounds/ in the shipped data.dat (2026-12-27): every real
sound is Ogg Vorbis, 1,018 mono at 44,100 Hz, 266 stereo at 44,100 Hz and 138 mono at 22,050 Hz; the 14 WAVs are
`!None.wav` placeholders. So an import must be Ogg Vorbis. The toolchain is stdlib-only and has no Vorbis encoder,
so a WAV or MP3 is refused with how to export one (Audacity: File > Export Audio, Ogg Vorbis). Ogg Opus and Ogg FLAC
are refused too: same container, a codec no shipped sound uses.

Nothing indexes sounds: a `Sound=` in a can names the path under Sounds/ directly (the only files naming "Wolf Pain"
are 20 cans), so the file in the mod is all it takes. Creature sounds are short: of the 225 that the shipped monster
cans play, half run 1.0 s or less and 90% under 1.9 s; the longest is 15.2 s. A long sound is warned about, not
refused.
"""
from __future__ import annotations

import re
import struct
from dataclasses import dataclass
from pathlib import Path

from canedit_core import register_in_mod_json
from icontool import Library

ROOT = "Imported"                       # under Sounds/: Imported/<mod id>/<name>.ogg
SHIPPED_RATES = (44100, 22050)
LONG = 4.0                              # seconds: longer than all but a few creature sounds
NAME_RE = re.compile(r"^[A-Za-z0-9][A-Za-z0-9 '\-_,.()]*$")
HOW = ("Export it as Ogg Vorbis: in Audacity (free), File > Export Audio, Format: Ogg Vorbis Files, and choose that "
       ".ogg here.")


class SoundError(ValueError):
    """A problem to show the user as it is."""


@dataclass
class OggInfo:
    channels: int
    rate: int
    seconds: float

    def words(self) -> str:
        return f"{'mono' if self.channels == 1 else 'stereo'}, {self.rate:,} Hz, {self.seconds:.1f} s"


def _pages(data: bytes):
    """(header type, granule position, serial, packet bytes of the page) for each Ogg page."""
    i = 0
    while i < len(data):
        if data[i:i + 4] != b"OggS":
            raise SoundError("The file is damaged: an Ogg page is broken.")
        if len(data) < i + 27:
            raise SoundError("The file is cut short.")
        htype, gran, serial, _seq, _crc, nseg = struct.unpack("<BqIIIB", data[i + 5:i + 27])
        segs = data[i + 27:i + 27 + nseg]
        body = i + 27 + nseg
        size = sum(segs)
        if len(data) < body + size:
            raise SoundError("The file is cut short.")
        yield htype, gran, serial, data[body:body + size]
        i = body + size


def read_ogg(data: bytes) -> OggInfo:
    """The channels, rate and length of an Ogg Vorbis file; SoundError for anything the game won't play."""
    if data[:4] == b"RIFF":
        raise SoundError("This is a WAV file. Every sound in the game is Ogg Vorbis. " + HOW)
    if data[:3] == b"ID3" or data[:2] in (b"\xff\xfb", b"\xff\xf3", b"\xff\xf2"):
        raise SoundError("This is an MP3 file. Every sound in the game is Ogg Vorbis. " + HOW)
    if data[:4] == b"fLaC":
        raise SoundError("This is a FLAC file. Every sound in the game is Ogg Vorbis. " + HOW)
    if data[:4] != b"OggS":
        raise SoundError("This isn't a sound file the game can play. " + HOW)
    pages = list(_pages(data))
    first = pages[0][3]
    if first.startswith(b"OpusHead"):
        raise SoundError("This is Ogg Opus, which the game doesn't use. " + HOW)
    if not first.startswith(b"\x01vorbis") or len(first) < 30:
        raise SoundError("This Ogg file isn't Vorbis, which every sound in the game is. " + HOW)
    if sum(1 for p in pages if p[0] & 2) != 1:
        raise SoundError("This file holds more than one stream. Export it again as a single Ogg Vorbis sound.")
    channels, rate = first[11], struct.unpack("<I", first[12:16])[0]
    if channels not in (1, 2) or not rate:
        raise SoundError(f"It has {channels} channels. Export it as mono or stereo.")
    last = max((p[1] for p in pages if p[1] >= 0), default=0)
    if last <= 0:
        raise SoundError("It holds no sound.")
    return OggInfo(channels, rate, last / rate)


def warnings(info: OggInfo) -> list[str]:
    """What doesn't stop the import but differs from the shipped sounds."""
    out = []
    if info.rate not in SHIPPED_RATES:
        out.append(f"It is {info.rate:,} Hz; every shipped sound is 44,100 or 22,050 Hz. Export it at 44,100 Hz to "
                   "be safe.")
    if info.seconds > LONG:
        out.append(f"It runs {info.seconds:.1f} s; most creature sounds last about a second, so it will run on "
                   "after what it goes with.")
    return out


def sound_ref(mod: Path, name: str) -> str:
    """What a `Sound=` names for an imported sound: Imported/<mod id>/<name>.ogg."""
    import json
    mod_id = json.loads((Path(mod) / "mod.json").read_text(encoding="utf-8")).get("id") or Path(mod).name
    return f"{ROOT}/{mod_id}/{name}.ogg"


def import_sound(lib: Library, mod: Path, src: Path, name: str | None = None, replace: bool = False) -> str:
    """Copy an Ogg Vorbis file into the mod under Sounds/Imported/<mod id>/ and list it in mod.json. Returns the
    `Sound=` value. Refuses a name already taken, unless `replace` and it is this mod's own import."""
    mod, src = Path(mod), Path(src)
    if not (mod / "mod.json").is_file():
        raise SoundError(f"{mod} has no mod.json, so it is not a mod folder.")
    data = src.read_bytes()
    read_ogg(data)
    name = (name or src.stem).strip()
    if not NAME_RE.match(name):
        raise SoundError("Use letters, numbers, spaces and simple punctuation for the sound's name.")
    ref = sound_ref(mod, name)
    rel = "Sounds/" + ref
    target = mod / "files" / Path(rel)
    if lib.exists(rel) and not (replace and target.is_file()):
        raise SoundError(f"There is already a sound called {name} in your mod; pick another name.")
    target.parent.mkdir(parents=True, exist_ok=True)
    target.write_bytes(data)
    register_in_mod_json(mod, rel)
    return ref
