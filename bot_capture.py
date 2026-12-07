"""Play bot: page through the kit's "Go anywhere." menu without jumping, capturing every page, as font samples.

Every page's text is known exactly from mods/playtest-kit/jump.fragment, so each capture is a set of labelled lines
for lhfont's learner. Captures go to playbot_text/pages/<node id>.png with a manifest of node id -> reply texts.
Every act page is captured, and the spawn-point pages of every EVERYth map, to keep the run near ten minutes.

    python bot_capture.py [every] [first act]      # defaults 4, 1
"""
import json
import sys

import playbot as b
from bot_jump import nodes, HERE

OUT = HERE / "playbot_text" / "pages"
EVERY = int(sys.argv[1]) if len(sys.argv) > 1 else 4
FIRST_ACT = int(sys.argv[2]) if len(sys.argv) > 2 else 1     # 1-based: skip acts already captured


def safe(nid):
    return "".join(c if c.isalnum() or c in " -" else "_" for c in nid)


def snap(nid, manifest, N):
    OUT.mkdir(parents=True, exist_ok=True)
    b.move(*b.at(200, 40))      # the white pointer joins two replies in a capture
    b.wait(0.2)
    b.shot_region(str(OUT / (safe(nid) + ".png")), 395, 90, 800, 600)
    manifest[safe(nid)] = {"node": nid, "text": N[nid][0], "replies": [r[0] for r in N[nid][1]]}
    (OUT / "manifest.json").write_text(json.dumps(manifest, indent=1), encoding="utf-8")   # a timeout keeps every label


def take(N, nid, label, settle=1.5):
    """Choose the reply labelled `label` on node nid (the page now on screen); checks the reply count first."""
    labels = [r[0] for r in N[nid][1]]
    rs = b.replies()
    assert len(rs) == len(labels), "%s: %d replies on screen, %d expected" % (nid, len(rs), len(labels))
    b.choose(labels.index(label) + 1, settle=settle)
    return N[nid][1][labels.index(label)][1]


def pages_from(N, first):
    out, nid = [first], first
    while "More..." in [r[0] for r in N[nid][1]]:
        nid = [r[1] for r in N[nid][1] if r[0] == "More..."][0]
        out.append(nid)
    return out


def main():
  with b.keep_saves(), b.run("capture the Go anywhere pages", minutes=16):
    N = nodes()
    manifest = {}
    if b.running():
        b.quit_game()
        b.wait(2)
    b.launch(20)
    b.load_save("beforefloor2", 30)
    b.save()
    b.click_entity("Fang", lift=10)
    b.wait(5)
    b.choose(1)                                   # [TEST KIT] Open the playtest menu.
    b.choose(len(b.replies()) - 1)                # Go anywhere.
    root = "9100 go anywhere"
    snap(root, manifest, N)
    count = 0
    for act_label, act_first in [(r[0], r[1]) for r in N[root][1] if r[0] != "Back."][FIRST_ACT - 1:]:
        take(N, root, act_label)
        pages = pages_from(N, act_first)
        for k, page in enumerate(pages):
            snap(page, manifest, N)
            maps = [r for r in N[page][1] if r[0] not in ("More...", "Back.")]
            for j, (map_label, map_first) in enumerate(maps):
                count += 1
                if count % EVERY:
                    continue
                take(N, page, map_label)
                mpages = pages_from(N, map_first)
                for mk, mp in enumerate(mpages):
                    snap(mp, manifest, N)
                    if mk + 1 < len(mpages):
                        take(N, mp, "More...")
                take(N, mpages[-1], "Back.")      # back to the act's first page
                for back in pages[:k]:
                    take(N, back, "More...")      # and forward to this page again
            if k + 1 < len(pages):
                take(N, page, "More...")
        take(N, pages[-1], "Back.")               # the act's last page goes back to the root
        (OUT / "manifest.json").write_text(json.dumps(manifest, indent=1), encoding="utf-8")
    b.step("captured %d pages" % len(manifest))
    b.quit_game()


if __name__ == "__main__":     # importing this (lhfont's learner reads OUT and safe) must not start a run
    main()
