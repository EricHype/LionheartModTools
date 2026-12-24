"""rebake.py's grade and targets on made-up images, and --like on the shipped Ghoul Male.

The Ghoul Male test needs the game's `data.dat.vanilla.bak` and skips without it. The Blender side
(rebake_blender.py) is not tested here; it was checked on the Grave Ghoul (docs/art-check.md).
"""
from __future__ import annotations

import random
import sys
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))

import rebake  # noqa: E402
from canedit_core import default_vanilla_dat  # noqa: E402
from icontool import Library  # noqa: E402

DAT = default_vanilla_dat()


def murky(w=64, h=64, seed=1):
    """A dark, dull, warm image like a raw text-to-3D bake."""
    rnd = random.Random(seed)
    out = bytearray()
    for _ in range(w * h):
        v = rnd.randint(10, 80)
        out += bytes((v + rnd.randint(0, 12), v + rnd.randint(0, 6), v))
    return w, h, bytes(out)


class Grade(unittest.TestCase):
    def test_hits_the_targets(self):
        w, h, rgb = murky()
        want = (0.05, 0.26, 0.42, 0.106)
        got = rebake.targets(w, h, rebake.grade(w, h, rgb, want))
        for g, t in zip(got, want):
            self.assertAlmostEqual(g, t, delta=0.02)

    def test_keeps_each_pixels_hue(self):
        w, h, rgb = murky()
        out = rebake.grade(w, h, rgb, (0.05, 0.26, 0.42, 0.106))
        for i in range(0, len(rgb), 3):
            a, b = rgb[i:i + 3], out[i:i + 3]
            order = sorted(range(3), key=lambda c: (a[c], c))
            if a[order[0]] < a[order[1]] < a[order[2]]:          # strictly ordered channels keep their order
                self.assertLessEqual(b[order[0]], b[order[1]])
                self.assertLessEqual(b[order[1]], b[order[2]])

    def test_grey_stays_grey(self):
        w, h, rgb = murky()
        rgb = bytes(rgb[:-3]) + bytes((40, 40, 40))
        out = rebake.grade(w, h, rgb, (0.05, 0.26, 0.42, 0.106))
        self.assertEqual(len(set(out[-3:])), 1)

    def test_targets_of_a_flat_image(self):
        t = rebake.targets(2, 2, bytes((255, 0, 0)) * 4)
        self.assertEqual(t, (0.5, 0.5, 0.5, 1.0))

    def test_targets_skip_transparent_pixels(self):
        px = bytes((255, 255, 255, 255)) + bytes((0, 0, 0, 0)) * 3
        self.assertEqual(rebake.targets(2, 2, px)[1], 1.0)


@unittest.skipUnless(DAT.exists(), "needs the game's data.dat.vanilla.bak")
class Like(unittest.TestCase):
    def test_ghoul_male(self):
        t = rebake.like(Library(DAT), "Characters/Monsters/Undead/Ghoul Male")
        for g, want in zip(t, (0.05, 0.26, 0.42, 0.106)):
            self.assertAlmostEqual(g, want, delta=0.015)


if __name__ == "__main__":
    unittest.main()
