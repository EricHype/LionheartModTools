"""Put a PNG into a Lionheart `.gr2` as one of its textures: any power-of-two size, with or without alpha.

The game's own codec does the compression. `granny2.dll` encodes BinkTC0 (`Encoding=3`, the format of every one of
the 923 textures the game ships), so the result is what the engine already reads. That needs a 32-bit Python
(`binktc0_encode.py`); this module runs under any Python and shells out for the encode alone.

A texture is edited in place, by the same append-and-repoint method as `gr2_mesh_writer.py`:
    Width, Height                 i32 fields of the texture, rewritten
    Layout                        BytesPerPixel 3 (RGB: shifts 0,8,16) or 4 (RGBA: shifts 0,8,16,24), rewritten
    Images[0].MIPLevels[0].Pixels type 3 [count][ptr]: the new payload is appended to the sector that held the old
                                  one, and the count and pointer follow it
Every shipped texture has exactly one image with one mip level; anything else is refused.

After writing, the texture is decoded back out of the new file and compared with the source pixels. A correct encode
comes back with a mean error well under 1 (out of 255).

Usage:
    python gr2_texture_writer.py <in.gr2> <skin.png> <out.gr2> [--texture N]

N is the index in the file's Textures list (default 0). Run `--list` with only <in.gr2> to see them.
"""
from __future__ import annotations

import os
import struct
import subprocess
import sys
import tempfile
from pathlib import Path

import gr2_format as gf
from binktc0_decode import decode_binktc0
from gr2_mesh_writer import Gr2Doc
from gr2_to_gltf import field
from png_io import read_rgba, read_rgb

HERE = Path(__file__).resolve().parent
PY32 = Path(os.environ.get("LOCALAPPDATA", "")) / "Programs/Python/Python312-32/python.exe"


def encode(width: int, height: int, rgba: bytes, alpha: bool) -> bytes:
    """BinkTC0 payload through granny2.dll, in-process under 32-bit Python, else via the 32-bit interpreter."""
    if struct.calcsize("P") == 4:
        from binktc0_encode import encode_binktc0_rgba
        return encode_binktc0_rgba(width, height, rgba, alpha=alpha)
    if not PY32.is_file():
        raise RuntimeError(f"encoding needs a 32-bit Python at {PY32} (granny2.dll is 32-bit)")
    with tempfile.TemporaryDirectory() as d:
        src, dst = Path(d, "in.rgba"), Path(d, "out.bink")
        src.write_bytes(rgba)
        code = ("import sys; sys.path.insert(0, %r); from binktc0_encode import encode_binktc0_rgba as e; "
                "open(%r, 'wb').write(e(%d, %d, open(%r, 'rb').read(), alpha=%r))"
                % (str(HERE), str(dst), width, height, str(src), alpha))
        subprocess.run([str(PY32), "-c", code], check=True)
        return dst.read_bytes()


def load_png(path: Path) -> tuple[int, int, bytes, bool]:
    """-> (width, height, RGBA bytes, has_alpha). An RGBA PNG whose alpha is all 255 counts as opaque."""
    try:
        w, h, rgba = read_rgba(path)
    except Exception:
        w, h, rgb = read_rgb(path)
        rgba = bytearray()
        for i in range(w * h):
            rgba += rgb[i * 3:i * 3 + 3] + b"\xff"
    has_alpha = any(rgba[i] != 255 for i in range(3, len(rgba), 4))
    return w, h, bytes(rgba), has_alpha


def textures(doc: Gr2Doc) -> list:
    t = field(doc.root, "Textures")
    return t.value if t else []


def set_texture(doc: Gr2Doc, tex, width: int, height: int, rgba: bytes, alpha: bool) -> dict:
    for n in (width, height):
        if n < 16 or n & (n - 1):
            raise ValueError(f"texture sides must be powers of two, at least 16 (got {width}x{height})")
    images = field(tex, "Images")
    image = images.value
    mips = field(image, "MIPLevels")
    if doc.u32(images.data_sector_id, images.offset) != 1 or doc.u32(mips.data_sector_id, mips.offset) != 1:
        raise ValueError("texture has more than one image or mip level; every shipped one has exactly one")
    if field(tex, "Encoding").value != 3:
        raise ValueError("texture is not BinkTC0 (Encoding=3)")

    payload = encode(width, height, rgba, alpha)
    pixels = field(mips.value, "Pixels")
    s, site = pixels.data_sector_id, pixels.offset
    old = doc.ptrs[s][site + 4]
    at = doc.append(old.dst_sector, payload)
    doc.set_u32(s, site, len(payload))
    doc.point(s, site + 4, old.dst_sector, at)

    for name, value in (("Width", width), ("Height", height)):
        el = field(tex, name)
        doc.set_u32(el.data_sector_id, el.offset, value)
    layout = field(tex, "Layout")
    shifts, bits = ((0, 8, 16, 24), (8, 8, 8, 8)) if alpha else ((0, 8, 16, 0), (8, 8, 8, 0))
    struct.pack_into("<9i", doc.data[layout.data_sector_id], layout.offset, 4 if alpha else 3, *shifts, *bits)
    return {"name": field(tex, "FromFileName").value, "width": width, "height": height, "alpha": alpha,
            "bytes": len(payload)}


def read_back(path: Path, index: int) -> tuple[int, int, bytes, bool]:
    g = gf.GrannyFile.load_from_file(str(path))
    tex = field(g.root_elements, "Textures").value[index]
    w, h = field(tex, "Width").value, field(tex, "Height").value
    alpha = field(field(tex, "Layout").value, "BytesPerPixel").value == 4
    px = field(field(field(tex, "Images").value, "MIPLevels").value, "Pixels")
    return w, h, decode_binktc0(w, h, bytes(e.value for e in px.value), has_alpha=alpha), alpha


def write(src: str, png: str, out: str, index: int = 0) -> dict:
    doc = Gr2Doc(Path(src).read_bytes())
    texs = textures(doc)
    if not 0 <= index < len(texs):
        raise ValueError(f"no texture {index}; the file has {len(texs)}")
    w, h, rgba, alpha = load_png(Path(png))
    report = set_texture(doc, texs[index], w, h, rgba, alpha)
    Path(out).write_bytes(doc.to_bytes())
    rw, rh, back, ralpha = read_back(Path(out), index)
    assert (rw, rh, ralpha) == (w, h, alpha), ((rw, rh, ralpha), (w, h, alpha))
    step = 4 if alpha else 3
    err = [abs(back[i * step + c] - rgba[i * 4 + c]) for i in range(w * h) for c in range(step)]
    report["mean_error"] = sum(err) / len(err)
    report["max_error"] = max(err)
    if report["mean_error"] > 2:
        raise AssertionError(f"texture came back with mean error {report['mean_error']:.2f}; the encode is wrong")
    return report


if __name__ == "__main__":
    args = sys.argv[1:]
    if len(args) == 2 and args[1] == "--list":
        for i, t in enumerate(textures(Gr2Doc(Path(args[0]).read_bytes()))):
            lay = field(t, "Layout").value
            print(i, field(t, "FromFileName").value, f"{field(t, 'Width').value}x{field(t, 'Height').value}",
                  "RGBA" if field(lay, "BytesPerPixel").value == 4 else "RGB")
        raise SystemExit
    idx = 0
    if "--texture" in args:
        k = args.index("--texture")
        idx = int(args[k + 1])
        del args[k:k + 2]
    if len(args) != 3:
        raise SystemExit(__doc__)
    r = write(*args, index=idx)
    print(f"{r['name']}: {r['width']}x{r['height']} {'RGBA' if r['alpha'] else 'RGB'}, {r['bytes']} bytes, "
          f"round trip mean error {r['mean_error']:.2f}, max {r['max_error']}")
