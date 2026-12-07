"""Tell which known line of text Lionheart is showing, from the widths of its words.

A play bot always knows what a line should say -- the QA row quotes it, the dialogue tree holds every reply -- so it
never needs to read free text, only to decide which of a few known strings is on the screen. The dialogue panel draws
`Resources/Fonts/True Types/lionheart dialog.ttf` (the speaker's orange, the replies' white and the log all use it;
`Resources/Fonts/*.FONT.TXT`). The cached atlases under `Cache/Resources/Fonts` are not what is drawn -- their
lowercase is small capitals, the screen's is true lowercase -- so this reads the TrueType file's own metrics instead:
the character map, each glyph's advance width, and the kerning pairs.

On screen a line splits into words wherever the ink leaves a gap wider than a fraction of a space. Each word's width,
over the scale (screen pixels per font unit, `calibrate()` fits it from lines whose text is known), is compared with
the width the font gives that word; a candidate whose words line up best, within a tolerance, is the line shown.

    python lhfont.py widths "Some text"          # the font's width of each word, in font units
"""
import re
import struct
import sys
import zipfile
from pathlib import Path

GAME = Path(r"C:\Program Files (x86)\GOG Galaxy\Games\Lionheart - Legacy of the Crusader")
TTF = "Resources/Fonts/True Types/lionheart dialog.ttf"
_metrics = None


def metrics():
    """(advance by character, kerning by pair, units per em) of the dialogue font."""
    global _metrics
    if _metrics:
        return _metrics
    with zipfile.ZipFile(GAME / "data.dat") as z:
        d = z.read(TTF)
    tables = {}
    for i in range(struct.unpack(">H", d[4:6])[0]):
        tag, _, off, ln = struct.unpack(">4sIII", d[12 + 16 * i:28 + 16 * i])
        tables[tag.decode("latin-1")] = off
    upem = struct.unpack(">H", d[tables["head"] + 18:tables["head"] + 20])[0]
    nhm = struct.unpack(">H", d[tables["hhea"] + 34:tables["hhea"] + 36])[0]
    adv = [struct.unpack(">H", d[tables["hmtx"] + 4 * i:tables["hmtx"] + 4 * i + 2])[0] for i in range(nhm)]
    # cmap format 4 (Windows Unicode)
    co = tables["cmap"]
    sub = None
    for i in range(struct.unpack(">H", d[co + 2:co + 4])[0]):
        pid, eid, so = struct.unpack(">HHI", d[co + 4 + 8 * i:co + 12 + 8 * i])
        if pid == 3 and eid == 1:
            sub = co + so
    segs = struct.unpack(">H", d[sub + 6:sub + 8])[0] // 2
    ends = struct.unpack(">%dH" % segs, d[sub + 14:sub + 14 + 2 * segs])
    starts = struct.unpack(">%dH" % segs, d[sub + 16 + 2 * segs:sub + 16 + 4 * segs])
    deltas = struct.unpack(">%dh" % segs, d[sub + 16 + 4 * segs:sub + 16 + 6 * segs])
    ro_at = sub + 16 + 6 * segs
    ros = struct.unpack(">%dH" % segs, d[ro_at:ro_at + 2 * segs])
    gid = {}
    for c in range(32, 256):
        for k in range(segs):
            if starts[k] <= c <= ends[k]:
                if ros[k] == 0:
                    g = (c + deltas[k]) & 0xFFFF
                else:
                    p = ro_at + 2 * k + ros[k] + 2 * (c - starts[k])
                    g = struct.unpack(">H", d[p:p + 2])[0]
                    g = (g + deltas[k]) & 0xFFFF if g else 0
                gid[chr(c)] = g
                break
    advance = {ch: adv[min(g, nhm - 1)] for ch, g in gid.items()}
    kern = {}
    if "kern" in tables:
        k0 = tables["kern"]
        if struct.unpack(">HH", d[k0:k0 + 4])[1]:
            o = k0 + 4
            npairs = struct.unpack(">H", d[o + 6:o + 8])[0]
            back = {g: ch for ch, g in gid.items()}
            for i in range(npairs):
                l, r, v = struct.unpack(">HHh", d[o + 14 + 6 * i:o + 20 + 6 * i])
                if l in back and r in back:
                    kern[(back[l], back[r])] = v
    _metrics = (advance, kern, upem)
    return _metrics


def word_width(word):
    adv, kern, _ = metrics()
    w = sum(adv.get(c, adv.get("?", 1000)) for c in word)
    w += sum(kern.get((a, b), 0) for a, b in zip(word, word[1:]))
    return w


def widths(text):
    return [word_width(w) for w in text.split()]


# ---------------------------------------------------------------- the screen side
def ink_columns(img, x0, x1, y0, y1, threshold=120):
    w, h, rgb = img
    out = []
    for x in range(x0, x1):
        out.append(any(max(rgb[(y * w + x) * 3:(y * w + x) * 3 + 3]) > threshold for y in range(y0, y1)))
    return out


def words_on_screen(img, x0, x1, y0, y1, gap):
    """(start, end) of each word in a line's band: runs of ink columns, joined across gaps narrower than `gap`."""
    cols = ink_columns(img, x0, x1, y0, y1)
    runs, start = [], None
    for i, c in enumerate(cols + [False]):
        if c and start is None:
            start = i
        elif not c and start is not None:
            runs.append([start + x0, i + x0])
            start = None
    # a reply's box border is a run a few pixels wide that is inked the whole height of the band: not a word
    w_, h_, rgb = img
    def tall_and_thin(r):
        if r[1] - r[0] > 5:
            return False
        rows = sum(1 for y in range(y0, y1) if any(max(rgb[(y * w_ + x) * 3:(y * w_ + x) * 3 + 3]) > 120 for x in range(r[0], r[1])))
        return rows >= 0.8 * (y1 - y0)
    runs = [r for r in runs if not tall_and_thin(r)]
    words = []
    for r in runs:
        if words and r[0] - words[-1][1] < gap:
            words[-1][1] = r[1]
        else:
            words.append(r)
    return [tuple(w) for w in words]


def score(measured, text, scale):
    """Mean relative error between the measured word widths (screen pixels) and the font's, at `scale` px/unit; a
    different word count is no match."""
    want = widths(text)
    if len(want) != len(measured) or not want:
        return 9.0
    errs = [abs((m[1] - m[0]) - w * scale) / max(w * scale, 1) for m, w in zip(measured, want)]
    return sum(errs) / len(errs)


def best(img, band, candidates, scale, tolerance=0.18):
    """The candidate whose word widths best fit a line's band (x0, x1, y0, y1), or None if none fits."""
    x0, x1, y0, y1 = band
    measured = words_on_screen(img, x0, x1, y0, y1, gap=metrics()[0][" "] * scale * 0.55)
    ranked = sorted((score(measured, c, scale), c) for c in candidates)
    return ranked[0][1] if ranked and ranked[0][0] <= tolerance else None


def calibrate(samples):
    """Screen pixels per font unit, from [(img, band, known text)]: the median of total ink width over total font
    width, a line at a time (a line's last glyph's right side-bearing is the only slack, and it is small)."""
    ratios = []
    for img, (x0, x1, y0, y1), text in samples:
        cols = ink_columns(img, x0, x1, y0, y1)
        on = [i for i, c in enumerate(cols) if c]
        if on:
            ratios.append((on[-1] - on[0] + 1) / max(sum(widths(text)) + metrics()[0][" "] * (len(text.split()) - 1), 1))
    ratios.sort()
    return ratios[len(ratios) // 2]



# ---------------------------------------------------------------- glyphs learned from the game's own screen
# The TrueType advances place characters to within a few per cent (a 12 px em in the game's 800x600 frame), which is
# enough to cut each character out of a line whose text is known. Templates are grey levels at game resolution,
# averaged over every sighting; a line is then matched by building each candidate from the templates and comparing.
EM = 12.0
H = 16                 # rows of a line cell, from LIFT rows above the capitals' top
LIFT = 3


def grey(img, frame, gx0, gy0, gx1, gy1):
    """Game-resolution grey levels (0-255, the brightest channel) of a rectangle, sampled at game pixel centres."""
    w, h, rgb = img
    x0, y0, s = frame
    out = []
    for gy in range(gy0, gy1):
        sy = min(max(int(y0 + (gy + 0.5) * s), 0), h - 1)
        row = []
        for gx in range(gx0, gx1):
            sx = min(max(int(x0 + (gx + 0.5) * s), 0), w - 1)
            i = (sy * w + sx) * 3
            row.append(max(rgb[i], rgb[i + 1], rgb[i + 2]))
        out.append(row)
    return out


def text_box(g, threshold=110):
    """(left, top, right, bottom) of the ink in a grey patch, or None."""
    # a reply box's border is a column inked nearly the patch's whole height: not text
    rows = len(g)
    cols = [x for x in range(len(g[0])) if 0 < sum(1 for y in range(rows) if g[y][x] > threshold) < 0.75 * rows]
    if not cols:
        return None
    ys = [y for y in range(rows) if any(g[y][x] > threshold for x in cols)]
    return (cols[0], ys[0], cols[-1], ys[-1])


def positions(text):
    """Left edge of each character, in game pixels from the line's origin, by the font's advances and kerning."""
    adv, kern, upem = metrics()
    out, x = [], 0.0
    for i, c in enumerate(text):
        out.append(x)
        x += adv.get(c, adv["?"]) * EM / upem
        if i + 1 < len(text):
            x += kern.get((c, text[i + 1]), 0) * EM / upem
    return out, x


def cut(g, top, x, w):
    return [[g[top + dy][x + dx] if 0 <= top + dy < len(g) and 0 <= x + dx < len(g[0]) else 0 for dx in range(w)]
            for dy in range(H)]


def _diff(a, b, floor=40):
    """Mean absolute difference over the pixels where either patch has ink: matching background says nothing."""
    tot = n = 0
    for ra, rb in zip(a, b):
        for p, q in zip(ra, rb):
            if p > floor or q > floor:
                tot += abs(p - q)
                n += 1
    return tot / n if n else 0.0


class Glyphs:
    """Learned character templates: {char: (sum of patches, count)}, saved as JSON beside this file."""
    PATH = Path(__file__).resolve().parent / "lhfont_glyphs.json"

    def __init__(self):
        import json
        self.sums = {}
        self.counts = {}
        if self.PATH.exists():
            d = json.loads(self.PATH.read_text(encoding="utf-8"))
            self.sums = {k: v for k, v in d["sums"].items()}
            self.counts = d["counts"]

    def save(self):
        import json
        self.PATH.write_text(json.dumps({"sums": self.sums, "counts": self.counts}), encoding="utf-8")

    def template(self, c):
        if c not in self.sums:
            return None
        n = self.counts[c]
        return [[v / n for v in row] for row in self.sums[c]]

    def learn_line(self, g, text, top, left, right):
        """Add a known single line's characters; `top` is the capitals' top row in g, `left` and `right` its first and
        last ink columns. The font's positions are stretched to the line's measured width, since they drift by up to
        5% along a line, which is 20 pixels by the end of a long one."""
        adv = metrics()[0]
        pos, length = positions(text.rstrip())
        k = (right - left + 1) / max(length, 1)
        pos = [p * k for p in pos]
        first_lsb = 0
        for c, px in zip(text, pos):
            if c == " ":
                continue
            w = max(2, int(round(adv.get(c, adv["?"]) * EM / metrics()[2]))) + 2
            base = left + int(round(px)) - 1
            tmpl = self.template(c)
            best = base
            if tmpl:
                best = min(range(base - 1, base + 2), key=lambda x: _diff(cut(g, top - LIFT, x, len(tmpl[0])), tmpl))
            patch = cut(g, top - LIFT, best, w if not tmpl else len(tmpl[0]))
            if c not in self.sums:
                self.sums[c], self.counts[c] = patch, 0
            if len(self.sums[c][0]) != len(patch[0]):
                continue
            self.sums[c] = [[a + b for a, b in zip(ra, rb)] for ra, rb in zip(self.sums[c], patch)]
            self.counts[c] += 1

    def learn(self, lines, passes=4, search=2):
        """Learn from [(grey patch, text, top, left, right)] in passes: the first cuts at the stretched font positions,
        each later pass re-cuts every character where it best fits the previous pass's templates (within `search`
        columns), so a misplaced first sighting cannot set a smeared template for good."""
        prev = None
        for n in range(passes):
            sums, counts = {}, {}
            adv, _, upem = metrics()
            for g, text, top, left, right in lines:
                pos, length = positions(text.rstrip())
                k = (right - left + 1) / max(length, 1)
                for c, px in zip(text, pos):
                    if c == " ":
                        continue
                    w = max(2, int(round(adv.get(c, adv["?"]) * EM / upem * k))) + 2
                    base = left + int(round(px * k)) - 1
                    if prev and c in prev:
                        tm = prev[c]
                        w = len(tm[0])
                        base = min(range(base - search, base + search + 1), key=lambda x: _diff(cut(g, top - LIFT, x, w), tm))
                    if c in sums and len(sums[c][0]) != w:
                        continue
                    patch = cut(g, top - LIFT, base, w)
                    if c not in sums:
                        sums[c], counts[c] = [[0.0] * w for _ in range(H)], 0
                    sums[c] = [[x + y for x, y in zip(ra, rb)] for ra, rb in zip(sums[c], patch)]
                    counts[c] += 1
            prev = {c: [[v / counts[c] for v in row] for row in sums[c]] for c in sums}
        self.sums, self.counts = sums, counts

    def render(self, text, width, k=1.0):
        """A candidate line built from the templates, `width` columns wide, positions stretched by k."""
        out = [[0.0] * width for _ in range(H)]
        pos, _ = positions(text)
        pos = [p * k for p in pos]
        known = 0
        for c, px in zip(text, pos):
            t = self.template(c)
            if c == " " or t is None:
                continue
            known += 1
            x0 = int(round(px)) - 1
            for dy in range(H):
                for dx, v in enumerate(t[dy]):
                    if 0 <= x0 + dx < width:
                        out[dy][x0 + dx] = max(out[dy][x0 + dx], v)
        return out, known

    def match(self, g, top, left, candidates, ink_right=None):
        """[(score, candidate)] best first, for a line whose capitals start at row `top` and ink at column `left`.
        A candidate whose width by the font's advances is more than 12% off the line's ink width is out (the advances
        measured within 5% on single lines); the rest are compared over the wider of the two, so a short candidate
        cannot win by leaving the line's tail unexplained."""
        if ink_right is None:
            box = text_box(g)
            ink_right = box[2] if box else left
        ink = ink_right - left + 1
        res = []
        for c in candidates:
            _, length = positions(c.rstrip())
            if abs(ink - length) > max(0.12 * length, 4):    # 12%, or 4 game pixels on a short line
                continue
            width = int(max(length, ink)) + 4
            r, known = self.render(c, width, ink / max(length, 1))
            if not known:
                continue
            best = min(_diff(cut(g, top - LIFT, left - 1 + sh, width), r) for sh in (-1, 0, 1))
            res.append((best, c))
        res.sort()
        # near-twins ("From House2", "From House3"): the whole-line score barely separates them, so re-rank the
        # close ones by the characters where they differ alone
        if len(res) > 1:
            close = [c for sc, c in res if sc <= res[0][0] * 1.08]
            if len(close) > 1 and len({len(c) for c in close}) == 1:
                at = [i for i in range(len(close[0])) if len({c[i] for c in close}) > 1]
                if 0 < len(at) <= 2:
                    def local(c):
                        pos, length = positions(c.rstrip())
                        k = ink / max(length, 1)
                        tot = 0.0
                        for i in at:
                            tm = self.template(c[i])
                            if tm is None:
                                return 9e9
                            x = left + int(round(pos[i] * k)) - 1
                            tot += min(_diff(cut(g, top - LIFT, x + sh, len(tm[0])), tm) for sh in (-2, -1, 0, 1, 2))
                        return tot
                    ranked = sorted(close, key=local)
                    res = [(0.0, c) for c in ranked] + [r for r in res if r[1] not in close]
        return res


if __name__ == "__main__":
    if sys.argv[1] == "widths":
        print(widths(" ".join(sys.argv[2:])), "units per em", metrics()[2])
