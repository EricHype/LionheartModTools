# A GUI map editor for Lionheart — design notes

Status: **phase 1 complete** — every item below is implemented in `mapedit.py` over
`mapedit_core.py`, with `zax_render.py` (phases 0/0.5) still available as a headless
renderer. This records why a
visual map editor is now tractable, what it should and shouldn't try to do, and the order
to build it in.

Context: the retail game's own editor was stripped from the build (see the
`lionheart-modding` skill — the F6 handler is gone, not hidden), so hand-editing `.zax`
text is currently the only way to author a map. That works, but placing scenery by
computing tiling vectors and clearance radii in a Python REPL is slow and error-prone;
three bad layouts were caught by assertions during the Test Pocket arena work, and one
(a chest placed inside a rock) only surfaced in-game.

## Why this is feasible now

Four things are already true, measured rather than assumed:

**1. Byte-identical round-trip on real maps.** All 14 shipped `.zax` files tested parse
and reserialize byte-for-byte through `resource_format.py`, including Gate District at
2.3MB / 1139 entities in 0.06s. An editor can load a large map, change one entity, and
write it back with provably zero collateral damage. This is the property the whole idea
rests on.

**2. World coordinates are screen pixels, 1:1.** There is no isometric projection to
reverse-engineer — the iso look is baked into pre-rendered sprite art. Confirmed
empirically: the chest-inside-rock bug was predicted correctly by comparing a sprite's
half-width in pixels (169) against world distance (166 units). Placement math in world
units and pixel math over sprites are the same math.

**3. Sprites decode fast enough for live preview.** 17ms per environment sprite; a whole
map's distinct models (215 for Gate District) is ~4s one-time, then cacheable. 4787
environment sprites exist in total. This only became possible when the `.mdl16` per-row
offset table was cracked — before that `decode_icon()` was wrong on every file in the
game (see `mdl16-icon-format.md`).

**4. The validation rules already exist.** The clearance and corner-closure checks
written as throwaway assertions during the arena work are exactly what the GUI should
surface continuously.

## The rendering model

```
screen_x = entity.Position X - sprite.hotspot_x      (hotspot as stored in the file)
screen_y = entity.Position Y - sprite.hotspot_y
draw order: ascending Position Y  (painter's algorithm)
```

**Hotspot convention** — the stored hotspot is roughly the sprite's centre for
ground-standing objects, which is what makes the subtraction above the natural reading:

| sprite | size | hotspot | as fraction of w/h |
|---|---|---|---|
| Tree1 A | 229x191 | (131, 100) | 0.57, 0.52 |
| Rock B | 311x494 | (195, 252) | 0.63, 0.51 |
| Chest2 | 74x74 | (46, 39) | 0.62, 0.53 |
| Wall 01 A | 130x174 | (65, 137) | 0.50, 0.79 |
| Fence A | 157x117 | (99, **-23**) | 0.63, **-0.20** |

Note the loader *negates* the hotspot into memory (`*(short *)(in_ECX + 10) = -local_20`
in `FUN_0055d0a0`), and `GetColorAt` then subtracts the in-memory value. Using the
in-memory (negated) form for blitting would place the anchor outside the sprite entirely
for Rock B, so **as-stored is the correct form for rendering**. Fence A's negative Y is
unexplained and is the one loose end.

**Depth sorting** is by Y, per the container class name `CSortList2D`. Model
`Properties.txt` files carry a `Sorting Y` offset, but it is almost never used — of the
10 `Properties.txt` files in the entire game, 8 have `Sorting Y=0` and only two are
nonzero (23 and 51). Treat it as an optional per-model bias, not a core mechanism.

**This whole model needs exactly one confirmation test** before building UI on it: render
a shipped map and compare against an in-game screenshot of the same area. That is the
purpose of phase 0.

## Phase 0 — read-only renderer (do this first)

A single command: `.zax` in, PNG out. No UI.

It exercises the entire risky core — sprite decode, hotspot convention, depth sort,
coordinate mapping — against ground truth that already exists (screenshots of shipped
maps). If the PNG matches the game, everything after it is UI work over a proven engine.
If it doesn't, that is discovered in an afternoon rather than after building an editor.

It is also independently useful: reviewing a map without launching the game, and
diffing two versions of a map visually.

## Phase 0 result

Done. `zax_render.py` renders a `.zax` to PNG using stdlib only (`zlib`/`struct`), reusing
`resource_format.py` and `mdl16_format.py`. Gate District: 607 renderable entities, 215
distinct sprites, 0 skipped, 4.5s at `--scale 0.25`.

**The rendering model in this document is confirmed correct** -- and independently
verified against ground truth since: a full-scale render of `Test Pocket.zax`, which uses
`Num Textures=1` and so has no procedural-texture confound, matches an in-game screenshot
of the same arena closely (same flagstone ground, same wall layout, same prop placement).
The output is also recognisably Gate District — continuous fortified walls, the gatehouse, red-roofed buildings, roads
curving between them, with sensible occlusion. So `pos - hotspot_as_stored` and
painter's-algorithm-by-Y are right, and phase 1 can be built on them.

Terrain is absent as designed, which reads as flat dark background.

One real bug surfaced: `find_header`'s plausibility bound rejected every sprite over
512px — 321 of them, including the Cathedral (1707x1709) and Main Gate. Fixed by keying
on buffer 1's size prefix rather than dimensions; see that function's docstring for the
two approaches that were tried and rejected. `Fence A`'s negative-Y hotspot remains open
(neither test map uses that asset).

## Terrain — SOLVED

`Plasma Ground=CPlasmaTileMap`. Ground now renders correctly, confirmed against an
in-game screenshot. This section is the reference; the investigation that produced it,
including two wrong turns worth not repeating, is at the end.

### The model

```
grid              (Width/64 + 1) x (Height/64 + 1) vertices, 64 world units apart
index(vertex)   = Elevations byte * Num Textures // 256
index(pixel)    = bilinear blend of the tile's four corner indices
texel           = textures[round(index(pixel))] sampled at (x % 128, y % 128)
light(pixel)    = bilinear blend of the tile's four corner Light Overlay RGB
out             = clamp(texel * light / 128)
```

The two data layers, per vertex:

| layer | bytes/vertex | meaning |
|---|---|---|
| `Elevations Row N` | 1 | **texture index** (see below), 0-255 |
| `Light Overlay Row N` | 3 | per-vertex RGB light; 128,128,128 is neutral |

A third layer, `Fog Of War N Row`, deserialises but is runtime state, not authored art.

**"Elevations" is a misnomer** — the byte is the ground-texture selector, not a height.
Proven from the binary: the deserialiser reads those rows straight into the plane at
object offset `0x2c40`

```
0F AF 8E B8 2D 00 00    IMUL ECX, [ESI+0x2db8]     ; count = grid_w * grid_h
51 6A 00 6A 00          PUSH count, 0, 0
8D 8E 40 2C 00 00       LEA  ECX, [ESI+0x2c40]     ; <- the selector plane
E8 7C 4E F7 FF          CALL 0x0055ec50
```

and `FUN_005ed3e0` samples that same plane (vtable `+0xf4`) to choose each tile's
texture. Nothing in the class treats it as a height.

**Blending across four corners is not optional.** `FUN_005ed990` reads a tile's four
corner values and interpolates across the tile, so the index varies per *pixel*.
Rendering one texture per cell makes any mapping look like blocky noise regardless of
whether the mapping is right.

### The texture art

All 217 files under `Cache/Textures/**.frm16` are **raw uncompressed 16bpp RGB565**,
128x128 (one is 32x32): `flags=0x40` — mode bits `0x40 & 6 == 0` (raw), depth bits `0x40`
(16bpp). Buffer 1 is exactly `width * height * 2` bytes; no RLE, no row table, no opcode
grammar. `mdl16_format.decode_icon()` handles this mode as of phase 0.5.

Each has a `Textures/<name>.TXT` sidecar (`CGroundTextureFrame`) with `Damage`,
`Damage Type`, `Surface Type` — gameplay properties, irrelevant to rendering.

Texture lists are grouped families with numbered variants (`grnd3, grnd3_1, grnd3_2`,
`RethrGrass2..6`), the classic anti-tiling pattern. `Num Textures` runs 0-28 across
shipped maps; only 25 maps use exactly 1.

### The one inferred step

`index = elevation * Num Textures // 256` is a **stand-in, not read from the binary**.

The engine indexes a 256-entry table of 28-byte records at object offset `0x1040`
(confirmed by arithmetic: `0x2c40 - 0x1040 = 256 * 0x1c`, i.e. the table runs exactly up
to the planes). Field `+0x00` is the texture, `+0x18` a flag. What *populates* those 256
slots was never found — `Texture N` parsing writes into a different 4-byte-stride list at
`0x1038`. So the scaling above stands in for whatever expands the declared textures
across the slots.

It produces output matching the screenshot's character. If ground boundaries ever look
consistently offset from the real game, this is the thing to fix.

### `CPlasmaTileMap` object layout

Class size `0x2dfc`, vtable `0x006da568`, descriptor `DAT_00807ca4`.

| offset | contents |
|---|---|
| `0x1038` | texture list (count via vtable `+0x88`, item N via `+0x04`) |
| `0x103c` | `Blending` float, default 0.25 |
| `0x1040` | 256 x 28-byte texture-entry table (population unknown) |
| `0x2c40` | **texture-selector plane** (fed by `Elevations Row N`) |
| `0x2c80` `0x2cc0` `0x2d00` `0x2d40` | further `CStandAloneFrame` data planes |
| `0x2d80` `0x2d81` | fog-enabled / lighting-enabled flags |
| `0x2dac` `0x2db0` | tile size in pixels |
| `0x2db4` `0x2db8` | grid cols / rows |
| `0x2dcc` | composed-tile cache |
| `0x2dd0` | per-cell 12-byte state array |
| `0x2dec` | destination surface |

### The render pipeline

```
FUN_005a88f0 / FUN_005a9540   world draw
  -> FUN_005ea350             ground pass (dispatches on DAT_00711168)
    -> FUN_005ea3f0           clip to visible tiles, loop
      -> FUN_005ed730         per-tile, backed by the cache at 0x2dcc
         -> FUN_005ed3e0      compose tile (cache miss only)
            fast path         all four corners agree -> blit one texture
            -> FUN_005ed990   slow path: four-corner blend (the common case)
  -> FUN_005ebb70             lighting + fog, over the textured result
    -> FUN_005eba30           per-tile shading: flat if the four corner colours
                              match (0x808080 neutral), else Gouraud
      -> FUN_005ebdd0         fog overlay, gated on the 0x2d81 flag
        -> FUN_005ebf10       fixed-point span rasteriser
```

The constructor (`FUN_005e8c40`) builds a 64K-entry RGB565 colour-grading LUT at
`DAT_007e7c88` (constants `DAT_00715248` / `DAT_0071524c`) that the rasteriser consumes.
Tiles are composed once and cached, which is why the composer sits behind a cache-miss
branch rather than running every frame.

### Two wrong turns, and why

Both cost real time and both are easy to re-enter.

**1. "Light Overlay might be a blend index."** It is 3 bytes/vertex, which invites the
guess. It is vertex colour.

**2. "Elevation is not the texture index" — asserted, wrongly, on a bad test.** Rendering
`elev * n // 256` one-texture-per-cell produced blocky noise, and that was recorded as
disproving the hypothesis. The mapping was right; the *fill method* was wrong, because
the engine blends four corners per tile. The correct conclusion from that evidence was
"this test is invalid", not "this hypothesis is dead".

What made it seductive: plotting the elevation grid collapsed to texture *families*
(`grnd` vs `RethrGrass`) produced coherent regions matching real map features — but a
two-bucket plot looks convincing for almost any mapping, and it hid that the
within-family index is scattered cell to cell.

The general lesson, and the reason this is written down: when a test refutes a
hypothesis, check that the test exercises the mechanism the hypothesis describes. Here
the blending detail had already been discovered and written into this very document two
commits before it was connected back to the failed test.

### Authoring ground (done once, for Test Pocket)

Because the elevation byte *is* the texture index, authoring ground means writing
elevation bytes — no separate paint layer exists. The recipe, as used on
`mods/test-pocket/`:

1. Declare the textures light-to-dark in `Texture 0..N-1`. **Order matters**: adjacent
   indices are what a blend passes *through*, so a light base at 0 and a worn variant at
   2 get a soft edge for free via index 1. Ordering by name instead gives hard seams.
2. Write each vertex's byte as the centre of its index band, `i * (256//N) + (256//N)//2`,
   so blending between neighbours lands cleanly rather than on a band boundary.
3. Keep the row lengths identical — one hex byte pair per grid vertex,
   `(Width/64 + 1)` per row.

Two traps hit while doing this:

- **Pick textures by measured luminance, not by name.** The Rethgorad palette is
  uniformly dark and warm: `grnd1` ("dirt") is lum 28 and renders essentially black,
  while `grnd5` is the brightest ground in the set at lum 103. `RethrGrass5` is the only
  genuinely green one (hue 126); the other `RethrGrass*` are brown. A first pass chose by
  name and produced a black ring around the arena.
- **Clear inherited junk.** Test Pocket carried an 18-cell patch of elevation 142 from
  the scratch template. Invisible at `Num Textures=1` (everything maps to index 0), it
  would have appeared as a stray texture patch the moment more textures were declared.

The script is kept at `scratchpad/author_ground.py` in the session that produced it; it
is short enough to rewrite from this description.

### Ground truth for future changes

`bugs/Screen Shot 05.TGA` — Gate District main gate, 800x600 RLE 24-bit TGA (the game's
own screenshot format; `Screen Shot NN.TGA` files land in the game directory).

Compare against the same crop of a full-scale render:

```
python zax_render.py "<data>/Levels/1 Barcelona/Gate District.zax" out.png
# then crop world x1500-2500, y1900-2650  (Main Gate is at 2150,2401)
```

`Test Pocket.zax` is the other useful reference: `Num Textures=1`, so its render is exact
and isolates the renderer from any texture-selection question.

## Phase 1 — entity placement

The 90% case. Everything a scenery pass needs:

- **Palette** of the 4787 environment sprites, searchable, grouped by directory
  (`Rethgorad/Town/...`, `Mountain/Inside/Walls/...`).
- **Place / drag / delete** entities, with the sprite drawn where it will actually land.
- **Snap to measured tiling vectors** for assets that tile — `Wall 01 A` at `(124,-7)`,
  `C` at `(10,88)`, etc. The vectors are derivable from shipped maps by finding collinear
  runs (method and caveats in the `lionheart-modding` skill). Assets that do *not* tile
  (the whole `Fence` set) should be marked as such in the palette so nobody tries to build
  a wall out of them again.
- **Property panel**: `Collideable`, `Half Height` / `Full Height`, `Visible`, `Name`,
  `Model`. A small, well-understood field set — copy the rest from a template entity.
- **Live validation overlay** — the real differentiator:
  - footprint circles from actual sprite dimensions
  - overlap warnings against other props, walls, and any entity that must stay reachable
  - corner-gap detection on wall runs
  - off-map coordinates
- **Export** writing only the `Tree List` entries that changed, leaving the rest of the
  file byte-identical.

### The wall-run tool

Shift-snap places one piece per click, which is how the arena got built and how it
shipped with an open south-east corner. The **Wall Run** tool (`R`) lays a whole run in
one drag: press, drag, release, one undo step.

The rule it works by is that **the drag chooses direction and length only — the piece's
measured vector decides where every copy lands.** Those vectors carry a perpendicular
component (`Wall 01 A` steps `(124, -7)`, so a ten-piece run genuinely climbs 70 units),
and eyeballing that drift is precisely what produces crooked runs. The tool reports how
far the drag missed the axis by rather than honouring it.

### Where the step comes from

Only **8 of the 4787** placeable sprites have a hand-measured vector, and a sweep of all
200 vanilla maps for collinear runs turns up barely a dozen more — most environment art
is scatter decoration, so the shipped corpus has no runs to measure. Of the fourteen
candidates that sweep produced, only two were worth keeping (`Wall 03 A`, an 8-piece run
that steps exactly like `Wall 01 A`; and `Supports F`, a 4-piece run). The rest rested on
a single 3-piece chain, which three scattered props hit by coincidence — several were not
even scenery. **This closes open question 5: automatic derivation from the corpus is not
worth doing, because the corpus does not contain the answer.**

So the step is resolved in two stages:

1. the hand-measured table, if the model is in it;
2. otherwise **learned from the map being edited** — `learn_vector_from_map`. Place two
   copies where you want them and the spacing is defined, for any sprite in the game.
   Two placements give exactly one candidate; three or more must actually chain, so a
   handful of scattered props does not hand back a meaningless step.

This is what makes the tool usable at all. The first version consulted only the 8-entry
table, so it refused for 4779 sprites — and said so in the status bar only, which reads
as "I clicked and nothing happened". The cursor now shows the forbidden sign whenever the
selected piece has no step, so the refusal is visible before the click rather than after.

### Two more behaviours worth knowing

- **Pressing on an existing piece of the same model anchors the run to it**, using that
  entity's exact coordinates as the origin. This is how you extend a wall without
  starting a second lattice a few units off the first. The hit-test is by proximity, not
  `scene.itemAt`: `QGraphicsPixmapItem` tests against the pixmap's alpha mask, and an
  entity's position is its hotspot — for a wall that is the sprite's base, usually a
  transparent pixel, so item hit-testing missed the piece being clicked on nearly every
  time.

- **Positions that already hold the piece are skipped**, and the tool says how many it
  skipped. This started as a bug fix and turned into a feature. Anchoring alone dropped
  only the first position, so dragging back along a wall you had already built placed a
  second copy of *every* piece, exactly on top of the first — invisible duplicate
  geometry. Skipping all occupied positions kills that, and as a side effect makes a drag
  along a holed run **fill just the holes** and leave the rest untouched. That is the
  arena's open-corner case, repaired in one drag.

  The same episode is why every outcome now produces a status message. A release that
  added nothing used to report nothing at all, which is indistinguishable from a broken
  tool — and was in fact reported as one. "Drag further — the next piece sits 124, -7
  from here" is the message that was missing.
- **A drag closer to perpendicular than parallel (|cos| < 0.5) is refused**, and names the
  family members that do run that way. It cannot silently pick one for you: the letters
  are compass facings, not directions of travel, so `A` (north) and `E` (south) both run
  east-west and only the author knows which face they meant. Auto-picking would be a coin
  flip, so the tool asks instead of guessing.

`plan_wall_run` in `mapedit_core.py` is pure and headless. It reproduces all three
multi-piece runs in the shipped maps (`StrateWall A` in both Druid Council levels,
`Wall 01 G` in Chamber of Torment) exactly from their endpoints.

Corner pieces are *not* placed automatically — nothing in the data model identifies a
piece as a corner. Two runs meeting at a right angle still leave a gap, which is what
`find_wall_gaps` exists to flag; validation reruns after every run is laid.

## Layers and selection

The `.zax` has no layers. `Child List` is empty on all 74,016 placed objects in the
shipped maps and `Category` is blank on all but ~530, so there is nothing to read
grouping from. The editor derives a layer per object (`entity_layer` in
`mapedit_core.py`): loot & secrets, characters, triggers & logic, effects, areas,
scenery, in that order of precedence, so a chest carrying loot is Loot and a Secret Icon
is Loot rather than Effects. Nothing is written back.

Visibility, interactivity and depth are decided in one place, `MainWindow.refresh_item`.
Show Markers, Isolate, the Visible box, the layer toggles and the tools that switch
entities off (terrain paint, pan, wall run) all feed it, so no toggle can quietly undo
another.

### Why hidden treasures could not be clicked

Not depth, mostly. **The Secret Icon sprite decodes to nothing but transparent pixels**,
and a pixmap item hit-tests against its opaque pixels, so every hidden treasure was both
invisible and unclickable. ~1,900 placed objects decode blank the same way -- Dwarf
brick walls, candles, smoke. These files hold several frames; `decode_icon` takes the
first, and for these the first is empty (Wall 01 A's art is frame 5 of 6; Secret Icon's
main colour plane is near-empty in every frame). Choosing another frame would move
hotspots and so every wall, which is a decoder decision of its own, not made here.
Instead a blank sprite is drawn as a hatched box of the same size and hotspot, and
hit-tests on its bounding rect.

With that, 13 of the 116 shipped treasures are still drawn under scenery in the game's
order. **Markers on Top** (View, Shift+M, on by default) adds a fixed offset to the depth
of everything but scenery, which frees all 13; markers still sort among themselves by y.
The "drawn behind X" hint on Find respects it. The remaining 3 sit under other markers
(an enemy spawner, two Spirit Generators), which is what layer hiding and click-through
are for.

### Locking, and what a click hits

**Lock Scenery** (View, Shift+L) leaves scenery drawn but not selectable, movable or
box-selectable. Clicks pass through to what is below, so a chest can be placed on top of
a rock. The eyedropper still reads locked items -- it edits nothing.

What a click lands on is `MainWindow.entity_at`: the topmost *visible, selectable entity*.
It replaced `scene.itemAt`, which also returns the terrain picture and the validation
circles. Since the terrain covers the whole map, "nothing under the cursor" was never
true over ground, and **click-to-place had never fired on any map with terrain** -- only
drag-and-drop placed things.

### The Layers panel

One row per layer with Show and Lock boxes and a count. Counts come from the document,
not the scene, so a layer whose objects are not drawn still says what is there.
Right-click a row for Show only / Show all / Select all in the layer. **Show Markers**
(M) is now a shortcut over every layer except scenery, and the panel and View menu keep
each other in step both ways. Isolate still overrides everything while it is on.
Layer state is per session.

### Selecting through a stack

**Right-click** lists every visible, selectable object under the cursor, topmost first,
with its layer; pick one to select it. **Clicking the selection again** (no drag) steps
to the object beneath it and wraps at the bottom. That step is deferred by the system
double-click interval, because a double-click opens the item's dialogue and its first
click must not already have moved the selection away. When the selection is buried, a
click keeps it rather than letting Qt reselect the topmost item, which would restart the
cycle every other click.

Testing this offscreen: QTest stamps mouse events with its own clock, which `qWait`
does not advance, so unspaced synthetic clicks arrive as double-clicks. Give each click
an explicit delay.

**Multi-selection drags** used to save only the item under the mouse. Qt moves every
selected item, but only the grabbed one's release wrote its position back, so the rest
moved on screen and not in the file. `commit_drag` now writes back every item that moved,
as one undo step.

### Areas

~9,100 objects in the shipped maps have no sprite and no position, only a `Polygon=`
vertex list: `CFreeRangePoly` (3,717), `CRenderablePolygon` (3,338), `CWayPointsPolygon`
(2,028). None were drawn. They are now `PolygonItem` outlines, coloured by class and
labelled by class only -- what each does in-game is not established here. The Areas
layer starts hidden. The 73 that carry loot are in Loot instead, shown by default.

- **Anchor.** `Entity.anchor` is Position X/Y, or the vertex centroid for an area;
  `move_anchor_to` moves either. Dragging, paste, prefabs and the properties panel's X/Y
  all work through it. An area move shifts every vertex by a whole-unit delta, so the
  file's decimals ("1312.67") survive unchanged, and no Position X/Y is ever added.
- **Clicks hit the outline**, an 8-screen-pixel band kept constant across zoom, not the
  fill, or a walkable area spanning a room would swallow every click inside it.
- 6 waypoint paths are open (last vertex is not the first); they are drawn open.
- No vertex editing. **Pasting an area makes a new one**, and per "Interaction zones"
  below, hand-made `CFreeRangePoly` zones have not been seen to work in-game.

## Spawners

`mapedit_spawners.py` reads, edits and creates creature spawners, and `mapedit_spawner_ui.py` is the dialog:
**Edit > Add Creature Spawner...** places one, and **Edit spawner...** in Properties changes any selected one. A
spawner is an invisible `Editor/Enemy Generator Spot` whose `CGeneratorAI` has an area (an oval with a Radius, or a
rectangle) and tiers (`CGeneratorAIGroup`: the party strength it is used up to, how many, and weighted creature cans).

Measured over the 2,405 spawners in the shipped maps (2026-12-26): 2,045 of 2,046 generator spots write the generator
in one field order, which a new spawner copies; strengths can be fractional (1.5, 19.9); three groups carry a
`Dynamic Properties` block; 11 spawners give two tiers the same strength; 966 entries make NPCs from Character
Templates under `Levels/`, not monster cans. An edit therefore updates each group's own node in place, in the order
written, and read-then-write leaves all 2,405 spawners and all 161 shipped maps byte-identical
(`tests/test_mapedit_spawners.py`).

A spawner naming a can that no mod or game file provides is an error in the issue list: a missing can crashes the
map on load. Saving a map that sits in a mod also lists it in the mod's `mod.json`; without that, modmanager refused
to install a mod holding a map copied in by hand.

Proven in game 2026-12-26: a Sand Serpent spawner placed in the Crossroads this way spawned it for a save entering the
map for the first time (`bot_door.py`), and it killed the player and fought Fang.

## Explicitly out of scope for v1

- **Terrain *editing*.** Rendering it is solved and implemented (see "Terrain" above); authoring
  heightmaps and texture sets is not. Note the scratch template ships an inconsistent
  `Height` vs its actual row count, and a garbage `Blending` value.
- **Interaction zones.** `CFreeRangePoly` hover does not work in hand-authored maps — four
  construction variants were tried and none produced an interaction cursor. A GUI must not
  offer a tool whose output silently doesn't work. Place model-based doors instead. The
  untested lead is that cloned maps lack the `CWayPointsPolygon` entries every real map
  has (1-7 per map).
- **Quest / dialogue / AI scripting.** Different problem, well served by text editing.

## Architecture

The real fork is the UI layer. The backend is settled either way: reuse
`resource_format.py`, `mdl16_format.py`, and `modmanager.py` directly.

**Option A — PySide6 + `QGraphicsScene`.** Pan, zoom, z-ordering, rubber-band selection
and an undo stack come for free, and it handles thousands of items. Scene management is
the bulk of the work and Qt has already solved it. Cost: a heavy dependency in a project
that is currently pure-stdlib plus Pillow-free.

**Option B — local web app.** Flask/FastAPI backend, browser canvas frontend, sprites
served as PNG on demand. Richest widgets, no GUI toolkit to fight, trivially
cross-platform, easy to screenshot and share. Cost: client/server plumbing, and
hand-rolling the scene management Qt gives away.

**Recommendation: A**, for a single-user desktop tool that must stay responsive while
panning a 4096x960 canvas with a thousand sprites. Option B becomes more attractive if
sharing maps or running the tool elsewhere ever matters.

Either way, phase 0 has no UI and commits to neither.

## Gotchas the tool must surface

These are all documented in the `lionheart-modding` skill and all cost real debugging time:

- **New entities do not appear on a save that already visited the level.** Warn on export.
  This failure looks exactly like a broken edit.
- **`build` reads from `mods/installed/`, not the mod source** — the tool should run
  `install` then `build`, never `build` alone.
- **The loose `data\` mirror shadows `data.dat`** — handled by `modmanager build`, but
  anything bypassing it must sync too.
- **Don't build while the game is running.** `build` now keeps a completed archive and
  resumes, but the tool should just refuse and say so.
- **Line endings and encoding**: `.zax` is `latin-1`, and line endings vary per file.
  Always read/write bytes and preserve what was there.

## Open questions

1. **What populates the 256-entry texture table at `0x1040`** — the one inferred step in
   an otherwise-confirmed terrain model. See "Terrain / The one inferred step".
2. Fence A's negative Y hotspot — does the convention hold for every sprite, or is there
   a second case? Phase 0 rendered two maps correctly without hitting it, since neither
   uses that asset, so it remains open but is evidently not common.
3. Does anything read `Rendering Height` / `Rendering Height Float`? Every scenery entity
   examined has both at 0.
4. `CUnderConstructionLayerPart` (15 instances in Gate District) and `CRenderablePolygon`
   (8) are unexamined. Probably editor leftovers, worth confirming before an editor
   silently drops or mangles them.
5. ~~Is the tiling-vector snap worth deriving automatically from shipped maps?~~
   **Answered: no.** A sweep of all 200 vanilla maps yields 14 candidates, 12 of which
   rest on a single 3-piece chain and are indistinguishable from coincidence. The corpus
   has too few runs to be worth mining. Steps now come from the hand table plus
   `learn_vector_from_map`, which reads the map being edited. See "The wall-run tool".
