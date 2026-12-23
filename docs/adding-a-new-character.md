# Adding a new character to the game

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

## Testing gotchas (shared with any new-entity mod work)

- New entities placed in a `.zax` don't appear on saves that have already visited that
  level — use a save that's never entered the target level, or a fresh game. See
  SKILL.md's "CRITICAL: new entities in a `.zax`..." section for the full mechanism and
  why there's no workaround.
- Confirm `Lionheart.exe` is not running before repacking/building — the file lock
  causes `PermissionError`/`WinError 5` otherwise.
- `data.dat` must be repacked with `--compression store` — see SKILL.md.
