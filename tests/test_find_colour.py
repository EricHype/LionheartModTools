"""playbot.find_colour on a synthetic frame: the 800x600 game drawn at scale 2 on a dark screen.

    python -m unittest tests.test_find_colour -v
"""
import pathlib
import sys
import unittest

sys.path.insert(0, str(pathlib.Path(__file__).resolve().parent.parent))
import playbot as b  # noqa: E402

S, X0 = 2, 100                       # scale and left edge of the game on a 1800x1200 screen
W, H = 1800, 1200


def screen(blobs):
    """A dark screen with filled rectangles of colour, given in game pixels: [(x0, y0, x1, y1, (r, g, b))]."""
    px = bytearray(bytes((20, 18, 16)) * (W * H))
    for x0, y0, x1, y1, c in blobs:
        for y in range(y0 * S, y1 * S):
            for x in range(X0 + x0 * S, X0 + x1 * S):
                i = (y * W + x) * 3
                px[i:i + 3] = bytes(c)
    return W, H, bytes(px)


REVENANT = (85, 10, 5)               # the dark red of a crypt Revenant's armour
BRICK = (110, 60, 30)                # torchlit brick: red, but too much green


class FindColour(unittest.TestCase):
    def find(self, blobs, gx, gy):
        return b.find_colour(b.red, gx, gy, img=screen(blobs), fr=(X0, 0, S))

    def test_finds_a_creature_that_walked_on(self):
        x, y = self.find([(500, 200, 520, 240, REVENANT)], 440, 260)
        self.assertAlmostEqual(x, 510, delta=3)
        self.assertAlmostEqual(y, 220, delta=3)

    def test_brick_is_not_a_revenant(self):
        self.assertIsNone(self.find([(500, 200, 540, 260, BRICK)], 510, 230))

    def test_the_nearer_of_two(self):
        x, _ = self.find([(300, 200, 320, 240, REVENANT), (420, 200, 440, 240, REVENANT)], 400, 220)
        self.assertAlmostEqual(x, 430, delta=3)

    def test_nothing_within_reach(self):
        self.assertIsNone(self.find([(100, 100, 120, 140, REVENANT)], 600, 300))


if __name__ == "__main__":
    unittest.main()
