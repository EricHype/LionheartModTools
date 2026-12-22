"""Tests for gr2_texture_writer.py: a PNG of any power-of-two size, with or without alpha, into a shipped model.

    python -m unittest tests.test_gr2_texture_writer -v

Needs the game's `data.dat.vanilla.bak` and the 32-bit Python that `binktc0_encode.py` needs; the tests skip without
either. Writes only to a temporary folder.
"""
from __future__ import annotations

import struct
import sys
import tempfile
import unittest
import zipfile
import zlib
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))

import gr2_format as gf  # noqa: E402
import gr2_texture_writer as t  # noqa: E402
from canedit_core import default_vanilla_dat  # noqa: E402
from gr2_to_gltf import field  # noqa: E402

DAT = default_vanilla_dat()
BEAR = "Resources/Models3D/Enemies/Animals/Bear Cub/Bear.MODEL.GR2"


def png(path: Path, w: int, h: int, pixels: bytes, alpha: bool) -> None:
    def chunk(tag, data):
        return struct.pack(">I", len(data)) + tag + data + struct.pack(">I", zlib.crc32(tag + data))
    bpp = 4 if alpha else 3
    raw = b"".join(b"\0" + pixels[y * w * bpp:(y + 1) * w * bpp] for y in range(h))
    path.write_bytes(b"\x89PNG\r\n\x1a\n" + chunk(b"IHDR", struct.pack(">IIBBBBB", w, h, 8, 6 if alpha else 2, 0, 0, 0))
                     + chunk(b"IDAT", zlib.compress(raw)) + chunk(b"IEND", b""))


def gradient(w: int, h: int, alpha: bool) -> bytes:
    out = bytearray()
    for y in range(h):
        for x in range(w):
            out += bytes((x * 255 // (w - 1), y * 255 // (h - 1), 96))
            if alpha:
                out.append(255 if (x // 16 + y // 16) % 2 else 0)
    return bytes(out)


@unittest.skipUnless(DAT.is_file() and t.PY32.is_file(), "needs data.dat.vanilla.bak and a 32-bit Python")
class TextureWriterTest(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.tmp = tempfile.TemporaryDirectory()
        cls.dir = Path(cls.tmp.name)
        cls.src = cls.dir / "bear.gr2"
        with zipfile.ZipFile(DAT) as z:
            cls.src.write_bytes(z.read(BEAR))

    @classmethod
    def tearDownClass(cls):
        cls.tmp.cleanup()

    def _write(self, w, h, alpha):
        p = self.dir / f"skin{w}x{h}{alpha}.png"
        png(p, w, h, gradient(w, h, alpha), alpha)
        out = self.dir / f"out{w}x{h}{alpha}.gr2"
        return t.write(str(self.src), str(p), str(out)), out

    def test_larger_rgb(self):
        r, out = self._write(512, 512, False)
        self.assertLess(r["mean_error"], 1)
        g = gf.GrannyFile.load_from_file(str(out))
        self.assertEqual(len(field(g.root_elements, "Meshes").value), 1)  # the rest of the model is intact
        self.assertEqual(len(field(g.root_elements, "Skeletons").value), 1)

    def test_non_square_with_alpha(self):
        r, out = self._write(128, 64, True)
        self.assertTrue(r["alpha"])
        self.assertLess(r["mean_error"], 1)
        tex = field(gf.GrannyFile.load_from_file(str(out)).root_elements, "Textures").value[0]
        self.assertEqual(field(field(tex, "Layout").value, "BytesPerPixel").value, 4)

    def test_not_power_of_two_is_refused(self):
        p = self.dir / "bad.png"
        png(p, 100, 64, gradient(100, 64, False), False)
        with self.assertRaisesRegex(ValueError, "powers of two"):
            t.write(str(self.src), str(p), str(self.dir / "bad.gr2"))


if __name__ == "__main__":
    unittest.main()
