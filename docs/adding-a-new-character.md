# Adding a new character to the game

Making a whole new enemy? Start with [new-enemy-walkthrough.md](new-enemy-walkthrough.md), which takes one from a
picture to a fight in the game and points back here for the detail.

"A new character" is really two independent things that combine: a **game-logic
identity** (name, stats, AI behavior, dialogue, quest hooks) and a **visual appearance**
(mesh, texture, animations). Each half already has its own deep-dive reference — this
doc is the bridge between them, plus the one missing piece neither covered yet: how a
Character Template's `Model=` field actually resolves to real `.gr2` files.

- Game-logic identity: `.claude/skills/lionheart-modding/SKILL.md`'s **"Adding a
  brand-new NPC to a level"** section (Character Template `.can` + `DialogTree` +
  `CGeneratorAI` spawner in a `.zax`) — confirmed working end-to-end via Marco the
  Pickpocket and Lucia (the "Test Pocket" mod). Don't duplicate that work here, follow
  it directly.
- Visual pipeline internals: `docs/gr2-format.md` (container format), `docs/gltf-
  roundtrip.md` (mesh/skeleton edit pipeline via Blender), `docs/bink-texture-
  format.md` (texture codec).

## What's achievable today vs. not

**Fully supported, proven in-game:**
- A new NPC identity wearing an **existing, unmodified** model+animation set. This is
  all Lucia Wererat and Marco the Pickpocket are — clone a `.can`, point `Model=` at an
  existing `Characters/...` resource, wire it into a `.zax` via `CGeneratorAI`. Zero
  `.gr2` work needed.
- **Same-topology edits** to an existing model's mesh/skeleton/texture (reshape,
  rescale, retexture-prep, reweight) via the GR2↔glTF pipeline, patched back over the
  *original* file path. This changes that model for **every** character that
  references it (e.g. `wererat-2x-test` scales every wererat, not one instance) — good
  for "reskin this whole creature type," not "one unique-looking individual" — unless
  you target an already-separate variant path (see "Recipe B" below).
- **Viewing** a model's animation clips in Blender (`gr2_to_gltf.py` auto-discovers and
  exports every associated `.ANIMATION.GR2` file as glTF `animations[]` — see "How
  `Model=` actually resolves" below for the two directory layouts this handles).

**Not yet supported (real gaps, not attempted):**
- ~~**Editing an animation clip and patching it back.**~~ **Now supported (2026-12-22):**
  `gr2_anim_writer.py` writes a glTF animation onto a shipped clip of the same skeleton.
  See Recipe E. A new skeleton: `gr2_rig_writer.py`, Recipe F.
- ~~**Authoring a brand-new `.mdl16` manifest**~~ **Now supported (2026-12-22):**
  `model_manifest.py clone` makes a new manifest from a shipped one, so a new model
  coexists beside the original under its own `Characters/...` path. See Recipe C.
- ~~**New mesh topology**~~ **Now supported (2026-12-22):** `gr2_mesh_writer.py
  <template.MODEL.GR2> <mesh.glb> <out.MODEL.GR2>` writes a mesh with any vertex and
  triangle count onto a shipped model's skeleton. It appends new vertex, index, group and
  bone-binding arrays and repoints the old references, so nothing else in the file moves.
  Proven in game (the bear cub, subdivided to 4x the triangles). Every bone the mesh is
  weighted to must exist in the template skeleton. It works on all 260 character
  models, including the rigid, unweighted parts (player heads and helmets, also proven in
  game): a rigid part follows its one bone, so a mesh weighted to any other is refused.
  The Terror's adjacency tables are rebuilt for the new triangles (proven in game, 2026-12-22).
  `tests/test_gr2_mesh_writer.py`.
- ~~**Encoding a new texture as BinkTC0**~~ **Now supported:** `gr2_texture_writer.py
  <model.gr2> <skin.png> <out.gr2>` encodes through the game's own `granny2.dll` (BinkTC0,
  like all 923 shipped textures), any power-of-two size, alpha included. No shipped
  texture is raw (`Encoding=1`), so that path is untested in the engine; don't use it.

## How `Model=` actually resolves to `.gr2` files

A Character Template's `Model=Characters/Monsters/Wererat` field is **not** a direct
path to a `.gr2`. It's a `Resources/`-relative path (no extension) that resolves to a
`Cache/Models/<same path>.mdl16` entry **inside `data.dat`** (not a loose file — use
`zipfile`/`archive.py` to read it). `.mdl16` is a compact binary manifest, mostly
length-prefixed strings, readable without a full parser:

```python
import zipfile
with zipfile.ZipFile(r"<game>\data.dat") as zf:
    data = zf.read("Cache/Models/Characters/Monsters/Wererat.mdl16")
```

Confirmed content for `Characters/Monsters/Wererat`, byte-inspected directly (not a
written spec — treat as "known from one real example," not exhaustive):
- The base model path, no extension: `Models3D/Enemies/Wererats/Models/Wererat/WereRat`
  (resolves to `WereRat.MODEL.GR2` next to a `WereRat.MODEL.TXT` sidecar — see
  `docs/gltf-roundtrip.md`'s `Render Scaling` note).
- A list of animation clip paths, also extensionless:
  `Models3D/Enemies/Wererats/Shared Animations/Attack01`, `.../Idle`, `.../GetHit`,
  etc. — note these sit in a directory shared across that creature's variant folders,
  *not* next to `WereRat.MODEL.GR2` itself (only `Walk.ANIMATION.GR2` is a direct
  sibling of the model there). This split-directory layout affects ~4% of models
  (checked across 200 real `MODEL.GR2` files) at an *inconsistent* depth — e.g.
  `Wererat/WereRat.MODEL.GR2` → `Shared Animations` two levels up, but
  `Black Wolf/BlackWolf.MODEL.GR2` → only one level up (no intermediate `Models`
  folder for wolves). `gr2_to_gltf.py`'s animation auto-discovery
  (`_discover_animation_paths`) walks up looking for a `Shared Animations` sibling
  rather than assuming a fixed depth, specifically because of this.
- "Character Slot Types" entries (`Arm`, `Hand`, `Head`, `Weapon`, `Body`, ...) —
  equipment/attachment slots, with `Body` mapped to `WereRat` here (a material/skin
  selector, not independently investigated further).

**The base game already ships multiple `.mdl16` variants for at least this one
creature type** — found by listing `data.dat`'s `Cache/Models/Characters/Monsters/`
entries:

| `.mdl16` file | Model path it points at |
|---|---|
| `Wererat.mdl16` | `Models3D/Enemies/Wererats/Models/Wererat/WereRat` |
| `Wererat variant.mdl16` | `Models3D/Enemies/Wererats/Models/Wererat variant/WereRat` |
| `Wererat boss.mdl16` | `Models3D/Enemies/Wererats/Models/Wererat Alpha/AlphaWereRat` |
| `Wererat PRIME.mdl16` | `Models3D/Enemies/Wererats/Models/Wererat PRIME boss/AlphaWereRat` |

These are the same size tiers `Render Scaling` tracks (base/Alpha/PRIME) — the game
already has, and presumably already references from some existing `.can` template,
distinct model folders for "bigger/tougher wererat." **This matters a lot for Recipe B
below**: it means a visually-distinct variant of an existing creature type can very
likely be built *without* writing a new `.mdl16` at all, just by checking whether your
creature type already ships one of these alternates and pointing your new `.can`'s
`Model=` at it instead of the base path.

## Recipe A — new identity, existing look

Fully proven, zero `.gr2` work. Follow `.claude/skills/lionheart-modding/SKILL.md`'s
**"Adding a brand-new NPC to a level"** section directly: clone a Character Template
`.can`, point its `Model=` at any existing `Characters/...` path, author (or reuse) a
`DialogTree`, and wire a `CGeneratorAI` spawner into the target `.zax`. This is exactly
what Lucia Wererat and Marco the Pickpocket both are.

## Recipe B — new identity, modified/reskinned look

For a creature that should look different from the vanilla version. Two variants,
depending on whether you found a spare `.mdl16` alternate for your creature type (see
table above):

**B1 — a spare variant path exists (preferred, keeps ordinary instances untouched):**
1. Point your new `.can`'s `Model=` at the alternate path (e.g.
   `Characters/Monsters/Wererat boss` instead of `Characters/Monsters/Wererat`).
2. Edit *that* variant's `.gr2` (e.g. `Wererat Alpha/AlphaWereRat.MODEL.GR2`) via the
   pipeline below — ordinary wererats using the base path are untouched.

**B2 — no spare variant (edits affect every instance of that creature type):**
1. Export the model to glTF: `python gr2_to_gltf.py <Model>.MODEL.GR2 out.gltf`
   (animations auto-attach from sibling `.ANIMATION.GR2` files).
2. Edit in Blender — reshape/reweight/retexture-prep, **keeping vertex, triangle, and
   bone counts unchanged** (same-topology only, see `docs/gltf-roundtrip.md`). Don't
   apply a coordinate-system-compensating rotation to the object (see that doc's Z-up
   note). Export back to `.gltf`/`.glb`.
3. Patch back over a **copy** of the original: `python gltf_to_gr2.py
   <original>.MODEL.GR2 edited.glb <output>.MODEL.GR2`.
4. For a whole-model uniform size change specifically, prefer the `WereRat.MODEL.TXT`
   sidecar's `Render Scaling` field (see `docs/gltf-roundtrip.md`) over patching the
   `.gr2` at all — simpler, and doesn't interact with the animation-curve-override
   problem that whole-model `.gr2` scaling hit.
5. For a new texture: `python gr2_texture_writer.py <model.gr2> <skin.png> <out.gr2>`.
   It needs the 32-bit Python that `binktc0_encode.py` names, and finds it itself.
6. Package as a mod (`files/` mirroring the `Resources/` path of whatever you patched)
   and install/build: `python modmanager.py install <mod-dir> <game-dir>` then
   `python modmanager.py build <game-dir>`.

## Recipe C — a new creature model beside the original

Proven in game 2026-12-22 (a blue, subdivided bear under its own name, with the stock
Bear Cub left vanilla). Nothing shipped is replaced, so ordinary bears are untouched.

1. **Mesh.** Rig the new mesh to the template creature's skeleton, export glTF, and write
   it over a copy of that creature's model: `python gr2_mesh_writer.py <template>.MODEL.GR2
   new.glb Bear.MODEL.GR2`. Put it in its own folder, e.g.
   `files/Resources/Models3D/Enemies/Animals/BlueBear/Bear.MODEL.GR2`, with a copy of the
   template's `Bear.MODEL.TXT` sidecar beside it.
2. **Skin.** `python gr2_texture_writer.py Bear.MODEL.GR2 skin.png Bear.MODEL.GR2`.
3. **Manifest.** `python model_manifest.py clone "Characters/Monsters/Animals/Bear Cub"
   "Characters/Monsters/Animals/BlueBear" --model "Models3D/Enemies/Animals/BlueBear/Bear"
   -o "files/Cache/Models/Characters/Monsters/Animals/BlueBear.mdl16"`. The animations stay
   the template's (`--anim-dir` points them at copies instead), and `--footprint-scale`
   resizes the creature's outline on the ground if the new model is bigger or smaller.
4. **Use it.** Point a Character Template's `Model=` at `Characters/Monsters/Animals/BlueBear`.

Two traps, both found the hard way on 2026-12-22 with a generated ghoul on the Thug Boss. In each case the creature
spawned (it was in the save, with its target and sequence) but the model was missing, and nothing reported an error:

- **The slot table names the model file.** A manifest's `Character Slot Types/Body` slot holds the model's file name
  without its folder (`Thug Boss`); in all 188 shipped creatures with one it matches, case aside. The ghoul's file was
  renamed to `Ghoul` with the slot still saying `Thug Boss`: it drew nothing and stood frozen at its spawn point.
  `model_manifest.py clone` now renames the slot with the file, so either name works. The sidecar's `Short Name` does
  not matter here (18 shipped models say `undefined`).
- **Never shrink a mesh to nothing to hide it.** Replacing the Thug Boss's sword with one zero-area triangle made the
  whole model invisible, body included, though the creature walked and fought. `gr2_mesh_writer.py` now refuses a mesh
  under 1 square unit (no shipped mesh, of 528, is that small). To lose a part, keep it or give it a real mesh.

What a manifest is, so its limits make sense: the whole serialized entity (8 to 9 KB),
not a path list. It holds the mesh path, the animation paths, the sounds, a 9-point
footprint, its own path (`Models/Characters/.../-BlueBear`) and a pre-rendered sprite of
the template. Every string is length-prefixed and no size field spans them: rebuilding
`Wererat boss` from `Wererat` by swapping strings and the footprint reproduces the
shipped file except for one sound setting. The sprite still shows the template; what reads
it is unknown, and nothing looked wrong in game. `model_manifest.py show <path>` prints
what a manifest holds.

## Recipe D — a shipped creature with new proportions

Proven in game 2026-12-22: Longbear, the Bear Cub with lower legs x1.8 behind and x1.5
in front, stood taller on long legs with its paws on the floor and walked cleanly.

    python reproportion.py "Characters/Monsters/Animals/Bear Cub" "Characters/Monsters/Animals/Longbear" \
        --scale "Bip01 ? Calf=1.8" --scale "Bip01 ? Foot=1.8" \
        --scale "Bip01 ? Forearm=1.5" --scale "Bip01 ? Hand=1.5" --mod mods/longbear

One command writes a new model, copies of every clip and a manifest into the mod, under
`Models3D/Reproportioned/<name>`; the shipped creature is untouched. Then point a
Character Template's `Model=` at the new path. `--bones` lists a skeleton with lengths.

- **A factor scales a bone's length**: its local translation, the segment from its
  parent. `Bip01 L Calf=1.8` lengthens the thigh-to-calf segment. Rotations and
  thickness don't change, so a bigger head needs its vertices moved instead.
- **Every clip changes too.** Almost every bone carries a position track in every clip,
  mostly a constant equal to its length, and that track wins over the skeleton the moment
  a clip plays. The tool scales the same tracks by the same factors.
- **The ground is levelled in the idle pose**, by raising the root until the lowest
  point at the idle's first frame matches the original. Balance a quadruped's legs
  yourself: equal factors add more length to the longer pair. The bear needed 1.8 behind
  for 1.5 in front. `reproportion.posed_min_z` measures any clip.
- Root bones can't be scaled: a clip stores a root as a world placement, not a length.
- Longer legs take longer strides while the creature moves at the same speed, so expect
  some foot sliding at large factors.

## Recipe E — a new or edited animation clip

Proven in game 2026-12-22: Spinbear, the Bear Cub under its own manifest with a new Idle
written in glTF (lifted, turning a full circle, head nodding), turned in place in game.

    python gr2_to_gltf.py Bear.MODEL.GR2 bear.glb Idle.ANIMATION.GR2     # to Blender
    # edit the action in Blender, export glTF with "Always Sample Animations"
    python gr2_anim_writer.py Idle.ANIMATION.GR2 bear_edited.glb out/Idle.ANIMATION.GR2

The shipped clip is the template: it supplies the file and the track list, and the glTF
supplies every curve and the duration. Ship the new clip beside its `.ANIMATION.TXT`
sidecar under a new folder, and point a cloned manifest at it with
`model_manifest.py clone ... --anim-dir`, so the shipped creature keeps its own clip.

- **Node names must be the bone names**, as `gr2_to_gltf.py` exports them. A bone with
  no channels holds its glTF rest pose for the whole clip.
- **The root is a world placement.** Its channels are copied as they are, which is how
  `gr2_to_gltf.py` exports them. The bear's root idles 79 units up; move it and the
  creature floats or sinks.
- **Keys are written exactly**, as linear curves, so sample densely: Blender's sampled
  export does. Cubic-spline channels are refused; step channels are converted.
- **Every moving curve spans the whole clip.** A clip whose curves stopped short of its
  duration crashed the game, so the writer extends a short channel with its end value.
- Keys that go backwards, non-finite values, non-unit quaternions and multi-buffer
  `.gltf` files are refused. Re-export as one `.glb` if needed.
- A shipped clip played through an export and back stays within 0.1 units and about half
  a degree of the original (`tests/test_gr2_anim_writer.py`).
- Clip names matter: weapons, skills and creatures ask for clips by sequence name. See
  `character-art-guide.md`. Playback rate lives in the `.ANIMATION.TXT` (15 fps).

## Recipe F — a creature with its own skeleton

Proven in game 2026-12-22: Tailbear, the Bear Cub with three new tail bones and a tail mesh, stood wagging its tail
and walked with it streaming behind.

    python gr2_rig_writer.py build "Characters/Monsters/Animals/Bear Cub" "Characters/Monsters/Animals/Tailbear" \
        tailbear.glb --mod mods/tailbear

The glTF holds the armature, the skinned mesh and one animation per clip the template creature has, named the same
(`Idle`, `Walk`, `Attack`, `Death` for the bear; `model_manifest.py show` lists them). One command writes the model,
every clip with its sidecar, and a manifest under `Models3D/Rigged/<name>`. `--map Attack=Swipe` takes a clip from a
differently named animation. The template creature supplies only the file layout, material, texture and sidecars.

- **The root bone must be `Bip01`.** The engine reads that track for movement. One root only.
- **Keep the launch bones the creature's scripts name.** A ranged or casting creature's can names a bone, usually
  `Bip01 R Hand`; the game reports a bone it can't find. Keep the name, or edit the can.
- **The bind pose is the skin's**, from the inverse bind matrices the mesh was skinned against, as Blender exports.
- **Every template clip must be supplied.** A creature missing its Death clip would break, so the tool refuses.
- A shipped bear exported and written back keeps all 31 bones, parents and flags, positions within 0.00002.

**From a generated mesh, in one command.** When the route check answers new skeleton for a mesh, `gr2_extend.py`
builds the skeleton from the one it named and fits the mesh onto it:

    python gr2_extend.py chains "Characters/Monsters/Thugs/Hired Goon Sword" tailed_ghoul.glb      # what it would add
    python gr2_extend.py build "Characters/Monsters/Thugs/Hired Goon Sword" "Characters/Monsters/Undead/Tailed Ghoul" \
        tailed_ghoul.glb --mod mods/my-mod

It finds the limbs no bones reach as the route check does, on the mesh placed where `gr2_fit.py` puts it, and lays a
chain of four bones and a nub along each, parented to the nearest bone of the same side (a tail to the spine or pelvis,
never a thigh). A centre chain below the chest is `Bip01 Tail` .. `Bip01 TailNub`, like the shipped tails; others are
`Bip01 Extra`, or `Bip01 L Extra` and `Bip01 R Extra` (`--name` sets the stem). It writes the template with the chains
as `<new path> Rig` (this recipe's writer, every clip included), then fits the mesh onto it with `gr2_fit.py build`.
The fit leaves the vertices nearest the new bones out of its arm and leg warp, so a tail behind the knees is not pushed
out with the legs, and its skinning never filters tail, wing or extra bones out by height. Every clip also moves the new
bones on top of its own motion: a tail sways side to side about the vertical, a side chain (a wing) beats about the
axis across it. It is 12 degrees at the root in the idle and fidget, 22 walking or running, 32 in an attack or cast, 18
when hit, and in the death it dies away to rest; each bone lags the one before by 0.7 radians, so the motion travels
down the chain, and a clip holds whole cycles so it loops without a jump (`MOTION` in the tool). `--motion 0.5` halves
it, `--still` turns it off. It is procedural, not authored: the same sway whatever the creature is doing within a clip.

- **The creature's can must ask for clips the template has.** A name that matches no clip draws GRANNY MODEL on every
  swing and deals no damage. It is not a plain prefix match: the Hired Goon's swings are `AttackOneHanded01` to `03`,
  and a can saying `Attack` drew the placeholder until it said `AttackOneHanded`, as the shipped Goon cans do (seen in
  game 2026-12-25). The same `Attack` does find the Ghoul Male's `Attack01` and `Attack02` (the serpent below), so it
  is the name, or the name plus a number, not any name that starts with it. The shipped cans agree: of 1,933
  sequence names they call, 1,492 match a clip exactly, 325 by name and number, none any other way. The enemy editor
  checks this rule when you change a creature's model. Make the enemy in the editor from a creature that uses the
  template, as `gr2_fit.py` says, and this holds.
- **The template's other meshes stay**, as in Recipe G: the ghoul on the Hired Goon wore the Goon's head, gloves and
  boots over its own body.
- Proven in game 2026-12-25: the generated grave ghoul with a tail added, built on the Hired Goon Sword, summoned from
  Raymundo's test menu, walked and killed the player in four hits, with the tail's 37 vertices all on the tail bones.
  Built again with the motion, it spawned and fought the same way. Seen from the bot's camera, a dark shape by its hips
  sits somewhere different in each frame, which fits a swaying tail; the camera is too far to show the sway itself.
  One run in between showed no ghoul at all. That was the test menu, not the build: it summoned with
  `Random Location Delta=300`, which can put the creature off screen or somewhere it cannot walk out of, and nothing
  shipped spreads a summon by more than 100. The editors use 80 now, the commonest shipped value.
- Clips can carry track groups for lights left in the export (86 of 1,638 shipped clips, the Thug Boss's among them);
  the writer edits the `Bip01` group, which is always there and always first, and leaves the rest.

**Animating it in Blender: the kit.** `blender_kit.py` sets Blender up for the animations the creature needs:

    python blender_kit.py sheet "Characters/Monsters/Undead/Ghoul Male"                  # names, lengths, trigger frames
    python blender_kit.py make "Characters/Monsters/Undead/Ghoul Male" kit.blend --rig my_rig.glb
    python blender_kit.py check my_export.gltf "Characters/Monsters/Undead/Ghoul Male"

`make` writes a .blend with one action per clip of the creature it will be built on. Each is already named, is the
clip's length at 30 frames a second, and has a marker on the frame where its sidecar fires something: STRIKE (the hit
lands), LAUNCH (a spell or arrow leaves) or sound. With `--rig` the actions go on your own rigged model (a glTF that
stands up in Blender, facing -Y), each at its rest pose; without, the creature's own skeleton, mesh and motion are
loaded to work from. A READ ME text block in the file says the rest. Export with File > Export > glTF 2.0, **+Y Up
unticked** (the game's up is Z, as Blender's) and animation mode **Actions**. `check` then says what would stop the
file being built: a missing clip, a root not called `Bip01`, a launch bone the creatures wearing it need, or a model
exported lying down. A clip may be longer or shorter than the creature's: triggers fire at a share of the clip, so the
markers move with it.

- Measured 2026-12-26: the Ghoul Male's kit, exported from Blender 5.2 untouched and built by this recipe, moves every
  joint within 2% of its height of the shipped motion (Blender resamples at 30 frames a second). The serpent as an
  artist's rig went through `make`, export and `check` to a built creature.
- Proven in game 2026-12-26: the serpent's kit on the Ghoul Male, animated in Blender (by
  `examples/serpent/animate_kit.py`, keying each bone in its own rest frame as an artist's keys are), exported, and
  imported through the enemy editor's code, was summoned as a copy of the Ghoul Male and hit the player for 4 and 10.
  Seen from the game's camera, a tail lying on the ground and pointing away rises up the screen; its shadow beside it
  on the ground is what tells it from a raised tail.
- Two things Blender writes that the writers now read: joint indices as bytes (under 256 bones), and a channel that
  never moves as two STEP keys.

**From nothing shipped.** `examples/serpent/build_serpent.py` makes a whole creature in code: a 32-bone skeleton (a
root, a tail of sixteen bones, a neck of ten, a head and a jaw), a skinned mesh, a scale texture, and the nine clips the
Ghoul Male has, each animated for a snake: the idle sways and breathes, the walk throws waves down the body, the
strikes rear back and lunge with the jaw open at the moment the Ghoul's sidecar fires the hit (28% of `Attack01`, 73%
of `Attack02`), and the death rolls it onto its side. The Ghoul supplies only the container (file layout, material
slot, sidecars and their triggers); none of its bones, vertices or motion survive.

    python examples/serpent/build_serpent.py out
    python gr2_rig_writer.py build "Characters/Monsters/Undead/Ghoul Male" "Characters/Monsters/Serpent" out/serpent.gltf \
        --mod mods/my-mod --texture out/serpent.png

`--texture` replaces the body's texture with a PNG, encoded as `gr2_fit.py` does; without it the template's stays.
The glTF is written in the game's axes (Z up, facing -Y), the way `gr2_to_gltf.py` exports. Size it against the
template: the rig writer does not rescale, and the first serpent was three Ghoul-heights long; the example is at 0.7.

- Proven in game 2026-12-25: built over the test mod's Grave Ghoul and summoned, it came out beside the player, turned
  to face them and killed them in three strikes (13, 9, 11) with the can's `Sequence Name=Attack`; its tail took a
  different curve in each frame. `tests/test_serpent.py`.
- That first serpent read dark and murky in the game, and its art had never been checked. Its triangles were wound
  inside out (0.7% facing out; every shipped body mesh has 98% or more), its only pale part was the belly the camera
  never sees, it had no eyes, and its strike nodded the head into the ground. The example now winds counter-clockwise
  from outside, paints the head apart from the body (cap, eye stripe, amber eyes, pale chin) and the back in big
  saddles with pale rims, has 640 triangles, and strikes by straightening an S-coiled neck with the head held level.
  It sits at the edge on three art measures (the shipped median) and read in game 2026-12-26 as the Sand Serpent.
  The import and the kit's check now refuse a model wound inside out. See [art-check.md](art-check.md).
- **The mouth.** The head's skin splits along the mouth line from the back of the head to the snout: the lips are
  doubled, the upper copy moving with the head and the lower with the jaw, so the jaw opens without stretching the
  head. Inside are a dark-red palate and floor and two ivory fangs on the upper jaw, short enough to stay inside the
  shut mouth (`tests/test_serpent.py` checks it). A positive pitch opens the jaw, forward and down as every bone in
  the example; the jaw opened upward through the head in every clip until 2026-12-26.
- **The strike.** It draws back into an S while the front of the body curls sideways and the jaw opens, holds the
  mouth wide through the throw, and shuts it on the blow, then recoils. Attack01 lands at 55% (`HITS` in the
  script), later than the Ghoul Male's 28%, so the reach back has time to read. **After building it, set Attack01's
  strike to 55% with Strike timing... in the enemy editor**, or the damage lands before the bite; Attack02 keeps the
  Ghoul's 73%. Proven in game 2026-12-26: the Sand Serpent built this way, at 55%, killed the player (6, 5, 5); it
  struck from behind the player, so the bot's frames do not show the mouth.
- **Painted, shaped and given more bones (2026-12-26).** Beside Raymundo it still looked like a clean generated tube:
  even stripes, no painted detail, a capsule for a head, and 19 bones where every shipped monster has 30 or more, so
  its curves bent in segments. The texture now has irregular rough-edged blotches zigzagging down the back with broken
  pale rims, flank spots, a faint scale grid, grime and baked light (the spine lit, the flanks in shade) over a dirty
  tan belly; the head is a viper's (broad at the hinge, flat on top, brow ridges, a blunt snout, set off from a
  narrower neck); the tail and neck have twice the bones, each taking its share of the old bend, so the motion kept
  its shape. 786 triangles (shipped median 838).
- **The walk.** Its sidecar plays at "Pixels Translation Per Second", so the game sets the loop's speed from how far
  the root travels in it. The first walk moved the root nowhere and raced; it now carries it 150 units a loop
  (`WALK_STRIDE`). Seen in game 2026-12-26 with `bot_summon.py ... flee`: it chased a running player across open
  ground, body in an even S.

## Recipe G — a generated or downloaded mesh on a shipped creature

In game 2026-12-22: a grave ghoul generated from text, fitted by hand with the steps `gr2_fit.py` now automates,
walked the Barcelona Gate District on the Thug Boss's skeleton and clips, summoned from Raymundo's test menu. The tool
reproduces that model to 1.24 units per vertex and on 1,346 of 1,358 vertices' main bone, and its own output, built
exactly as below (a Y-up Blender export, `gr2_fit.py build`, the creature from the enemy editor's code), rendered and
walked there too.

1. **Picture.** A text-to-image model, prompted for the creature standing in a T-pose, front view, plain background.
   The ghoul came from FLUX.1-schnell (Apache 2.0) on its Hugging Face space. Ask for the template's pose: the fit
   moves limbs onto bones, it does not repose them.
2. **Mesh.** An image-to-3D model makes a textured mesh. TRELLIS (MIT) gave a clean one with a 1024x1024 texture.
3. **Rebuild** the mesh at about a shipped creature's triangle count, with its texture in a few big pieces and graded
   to a peer's palette:

       python rebake.py ghoul.glb ghoul_rebaked.gltf --like "Characters/Monsters/Undead/Ghoul Male"

   Generated meshes are cracked shells whose texture lies in crumbs; this remeshes, re-unwraps and re-bakes them
   (`docs/art-check.md`, "Rebake"). The ghoul was first decimated by hand in Blender from 6,970 triangles to 1,100;
   that kept the crumbs, and the art check flagged it.
4. **Route.** Check which skeleton can carry it before fitting:

       python routecheck.py check ghoul_rebaked.gltf

   It answers shipped fit (go on to step 5 with the skeleton it names), reproportion (Recipe D with the `--scale`
   arguments it prints into the same mod, then step 5 with the new model's path as the template: `gr2_fit.py` reads
   it from the mod), or new skeleton (Recipe F): a limb no shipped bones reach, such
   as wings, a tail or a second pair of arms. `docs/route-check.md` says how it decides and what it cannot see. The
   ghoul reads as a shipped fit on the shipped humanoids.
5. **Fit and build:**

       python gr2_fit.py build "Characters/Monsters/Thugs/Thug Boss" "Characters/Monsters/Undead/Grave Ghoul" \
           ghoul_rebaked.gltf --mod mods/my-mod

   This scales the mesh to the template's height, moves its arms and legs onto the template's limb bones, skins it to
   the nearest bones, puts its image on the body's texture, and writes the model, sidecar and manifest (see the
   `gr2_fit.py` docstring for each step). The template's other meshes stay: the ghoul carries the Thug Boss's sword.
   `gr2_fit.py fit` writes just the `.MODEL.GR2`, to look at in Blender first (`gr2_to_gltf.py` with the template's
   clips).
6. **Creature.** In the enemy editor, **Make a new enemy from this** on a creature using the template, set its model to
   the new path, and **Spawn it in the game** to summon it from Raymundo.

Limits:
- **Skinning is by distance**, two bones per vertex. Fine for a walk cycle; loose cloth and long hair follow whichever
  bone is nearest and can stretch.
- **The limb warp needs a two-legged Biped skeleton** and, for the arms, a T-posed one. On anything else it is skipped
  (the log says so) and the mesh is only scaled and placed, so pick a template shaped like the mesh.
- **The texture must be PNG**, embedded in the `.glb` or given with `--texture`. It is resized to the body texture's
  size (256x256 for most).

## Testing gotchas (shared with any new-entity mod work)

- New entities placed in a `.zax` don't appear on saves that have already visited that
  level — use a save that's never entered the target level, or a fresh game. See
  SKILL.md's "CRITICAL: new entities in a `.zax`..." section for the full mechanism and
  why there's no workaround.
- Confirm `Lionheart.exe` is not running before repacking/building — the file lock
  causes `PermissionError`/`WinError 5` otherwise.
- `data.dat` must be repacked with `--compression store` — see SKILL.md.
- **A creature that exists but is not drawn and never leaves its spawn point** has no model: the engine created the
  entity (a save lists it, with its target and `Cur Sequence`) but could not build its look, and says nothing. Check
  the manifest's slot table against the model's file name and that no mesh is empty (Recipe C's two traps) before
  suspecting the mesh data. The play bot can't see what it can't see: read the creature's `Position` and `Home Pos` from
  a save to tell "invisible" from "off screen".
