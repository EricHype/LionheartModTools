"""artcheck.py's measures: the pixel ones on made-up images, the model ones on the shipped Thug Boss.

The model test needs the game's `data.dat.vanilla.bak` and skips without it. Rendering needs Blender and is not
tested here; it was checked by eye on six models (docs/art-check.md).
"""
from __future__ import annotations

import sys
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))

import artcheck as ac  # noqa: E402
from canedit_core import default_vanilla_dat  # noqa: E402
from icontool import Library  # noqa: E402

DAT = default_vanilla_dat()


def figure(w, h, colour_at):
    """An RGBA image: colour_at(x, y) gives (r, g, b) or None for transparent."""
    out = bytearray()
    for y in range(h):
        for x in range(w):
            c = colour_at(x, y)
            out += bytes(c) + b"\xff" if c else b"\0\0\0\0"
    return bytes(out)


class PixelTest(unittest.TestCase):
    def test_big_masses_keep_more_than_noise(self):
        def blocks(x, y):
            return (220, 200, 180) if y < 30 else (40, 30, 30)

        def checker(x, y):
            return (220, 200, 180) if (x + y) % 2 else (40, 30, 30)
        a = ac.figure_stats(20, 60, figure(20, 60, blocks))
        b = ac.figure_stats(20, 60, figure(20, 60, checker))
        self.assertEqual(a["height_px"], 60)
        self.assertGreater(a["big_shapes"], 0.6)
        self.assertLess(b["big_shapes"], 0.1)
        self.assertAlmostEqual(a["fig_spread"], b["fig_spread"], places=2)   # same pixels, different layout

    def test_height_ignores_transparent_rows(self):
        st = ac.figure_stats(10, 40, figure(10, 40, lambda x, y: (90, 90, 90) if 5 <= y < 25 else None))
        self.assertEqual(st["height_px"], 20)
        self.assertEqual(st["fig_colour"], 0)

    def test_shrink_does_not_darken_edges(self):
        img = figure(4, 4, lambda x, y: (200, 100, 50) if x < 2 else None)
        w, h, px = ac.shrink(4, 4, img, 2)
        self.assertEqual((w, h), (2, 2))
        self.assertEqual(tuple(px[0:4]), (200, 100, 50, 255))
        self.assertEqual(px[7], 0)

    def test_texture_stats(self):
        grey = bytes([128, 128, 128]) * 256
        st = ac.texture_stats(16, 16, grey)
        self.assertEqual(st["tex_size"], 16)
        self.assertEqual(st["tex_hued"], 0)
        self.assertLess(st["tex_spread"], 0.01)


@unittest.skipUnless(DAT and Path(DAT).is_file(), "needs data.dat.vanilla.bak")
class ModelTest(unittest.TestCase):
    def test_thug_boss(self):
        m = ac.model_measures(Library(Path(DAT)), "Characters/Monsters/Thugs/Thug Boss")
        self.assertEqual(m["tex_size"], 256)
        self.assertEqual(m["scaling"], 0.8)
        self.assertEqual(m["islands"], 30)              # hand-made: a few dozen islands
        self.assertGreater(m["big_share"], 0.8)         # most of the texture in big pieces
        self.assertGreater(m["tris"], 500)


if __name__ == "__main__":
    unittest.main()
