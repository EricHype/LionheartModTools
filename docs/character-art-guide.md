# Finding character art that fits Lionheart

How to judge whether a model found elsewhere (an asset store, a commission, a free library) will work in Lionheart, technically and visually. The numbers come from a survey of every shipped character model: 260 models exported to glTF under `exports/`, and the 215 character manifests in `data.dat` (`Cache/Models/Characters/*.mdl16`). Measured 2026-12-22.

Read **"What the pipeline can import today"** first. It decides what kind of art is worth looking for at all.

## What the pipeline can import today

| Kind of change | Status |
|---|---|
| Retexture an existing model | **Works** (`gr2_texture_writer.py`): a PNG of any power-of-two size, with or without alpha, encoded by the game's own codec. Proven in game at 512×512. |
| Reshape an existing model, same vertex, triangle and bone counts | **Works** (`gr2_to_gltf.py` → Blender → `gltf_to_gr2.py`). |
| A new mesh with its own topology, on a shipped model's skeleton | **Works** (`gr2_mesh_writer.py`, 2026-12-22): any vertex and triangle count, for all 260 character models, player heads and helmets included (rigid, one bone), and the Terror, whose adjacency tables are rebuilt. |
| A new model under its own name, beside the original | **Works** (`model_manifest.py`, 2026-12-22): a new manifest cloned from a shipped creature's, naming the new mesh and reusing that creature's animations. Proven in game (`docs/adding-a-new-character.md`, Recipe C). |
| Different proportions on a shipped skeleton (longer legs, shorter arms) | **Works** (`reproportion.py`, 2026-12-22): skeleton, mesh and clips changed together, as a new creature. Proven in game. |
| New or edited animation clips | **Works** (`gr2_anim_writer.py`, 2026-12-22): a glTF animation written onto a shipped clip of the same skeleton, in game. On a shipped skeleton or a new one (below). |
| A generated or downloaded mesh, with no bones, as a new creature | **Works** (`gr2_fit.py`, 2026-12-22, proven in game): fitted onto a shipped creature's skeleton (limbs moved onto its bones, skinned by distance) and playing that creature's clips. A text-to-3D ghoul on the Thug Boss (`docs/adding-a-new-character.md`, Recipe G). |
| A new skeleton (own bones, names, hierarchy, rest pose) | **Works** (`gr2_rig_writer.py`, 2026-12-22, proven in game): a rigged glTF (armature, skinned mesh, every clip) becomes a new creature. The root must be `Bip01`, and any launch bone the creature's ability scripts name must exist. |

What this means for sourcing:
- **Textures and reference art** are useful for any model: a new painted skin, or a look to reshape a mesh toward.
- **With `gr2_mesh_writer.py`,** the best finds are models that can be **rigged to an existing Lionheart skeleton** (same bone names, same bind pose). Such a model reuses that creature's shipped animations, so no animation writer is needed. That is far less work than new animation, so treat "can it wear a vanilla skeleton?" as the main technical question for any model.
- **A model built on different proportions** can still reuse a shipped skeleton's clips: `reproportion.py` makes the shipped creature match it first.
- New or edited motion on a shipped skeleton works (`gr2_anim_writer.py`).
- A model with its own bone set can be written (`gr2_rig_writer.py`), but it brings its own animation for every clip the creature uses, which is the most work. Rename its root `Bip01` and keep the names of any bones its abilities launch from (`Bip01 R Hand` and the like).

## Technical budget

### Size of the mesh

| Kind | Models | Triangles (p25 / median / p75) | Range | Bones |
|---|---|---|---|---|
| NPC (humans, townsfolk, named characters) | 90 | 570 / 650 / 800 | 460 to 1,420 | 29 to 58, median 40 |
| Enemy (monsters, soldiers, beasts) | 116 | 710 / 880 / 1,030 | 74 to 1,970 | 30 to 64, median 40 |
| Player body (one per armour, per gender) | 14 | 430 to 870 | | 44 |
| Player head or helmet (rigid, one bone) | 40 | 120 to 260 | | 1 |

- **Aim for 500 to 1,000 triangles** for a human-sized character, and **up to about 2,000** for a boss. The largest shipped models are the dragons (1,967), Joan of Arc (1,418) and the Rock Titan (1,303).
- **Vertices** (counted the way GR2 stores them, split at UV seams) usually run 1 to 1.3 times the triangle count. A few Cursed Elves are unwelded outliers (12,000 to 15,000), which is not a target.
- **Why the budget matters:** a crypt fight puts dozens of skinned characters on screen in a 2003 engine. A 10,000-triangle store model is not "more detailed" here, it is a frame-rate problem and will read as noise at game scale.
- **Meshes per model:** usually 1 or 2, up to about 4 for an NPC with separate parts.

### Skeleton

- **3ds Max Biped** naming: `Bip01`, `Bip01 Pelvis`, `Bip01 Spine` to `Spine3`, `Bip01 L/R Thigh/Calf/Foot/Toe0`, `Clavicle/UpperArm/Forearm/Hand`, two fingers (`Finger0`, `Finger1`, one joint each), `Neck`, `Neck1`, `Head`, `Bip01 Footsteps`.
- **Dummy bones** (`Dummy01` to `Dummy07`) sit at the hands, feet and head. Keep them with the rig. They look like attachment points for weapons and effects, though that is inferred from where they sit, not confirmed.
- A typical human NPC has **41 bones**. Tails, wings and extra limbs take creatures up to 64 (the wererat's tail has four bones).
- **At most 4 bone influences per vertex,** stored as 0 to 255 weights.
- The assets were built in 3ds Max with Granny 2.1 ("Icewind Art" source paths: the shared art base with Icewind Dale). A model rigged in Biped converts most cleanly. A Mixamo or Unreal skeleton has different names and proportions and would need retargeting to Biped.

### Scale and orientation

- A **human stands about 95 units tall** in the model's own space (NPC median 94.6). Enemies run from about 80 to 125.
- Size tiers (base, Alpha, PRIME) use the `Render Scaling` field in the model's `.MODEL.TXT` sidecar, not a rescaled mesh. Build one size and let the sidecar scale it.
- Keep the source Z-up and do not bake a rotation into the object (`docs/gltf-roundtrip.md`).

### Textures and materials

- **Diffuse only.** Materials carry one base-colour texture; there are no normal, specular or roughness maps. Lighting and folds are **painted into the texture**.
- **256×256 per material** is the standard (364 of 498 enemy and NPC textures). Small parts use 128×128 or 64×64. A model usually has 1 or 2 textures; NPCs go up to 6, and one enemy has 17.
- A store asset that depends on PBR maps loses its look here. Judge it by its **base-colour map alone**; if that looks flat, the asset will look flat in the game.
- Downscale a 2K or 4K map to 256 and check it still reads. Fine detail like stitching, scratches and photo grain turns to mud at this size.

### Animations

Clips run at **15 frames per second**. A character's manifest lists its clips. Weapons, skills and creature definitions ask for clips by **sequence name**. With random selection on, the engine appears to pick among the clips whose names start with that sequence name (`AttackOneHanded` matches `AttackOneHanded01` and `02`). That is inferred from the data, not yet confirmed in the exe.

**The core set** (share of the 104 monster and 84 NPC manifests that have it):

| Clip | Monsters | NPCs | Typical length | Used for |
|---|---|---|---|---|
| `Idle` | 100% | 100% | 4.0 s | Standing. |
| `Walk` | 96% | 94% | 1.2 s, a loop | Moving. |
| `Death` | 97% | 98% | 1.7 s | Dying; ends lying down. |
| `GetUp` | 88% | 94% | 2.7 s | Rising after being knocked down. |
| `GetHit` | 69% | 88% | 1.4 s | Flinching when struck. |
| `Attack...` | 79% | 37% | 1.3 s | Fighting (see below). |
| `Fidget` | 67% | 38% | 2.7 s | Idle variety. |
| `Run` | 36% | 67% | 0.7 s, a loop | Fast movement. |
| `SpellCast` | 36% | 38% | 2.2 s | Any caster. Skills ask for it by name (59 skills). |

**Attack clips are named for what the creature's definition asks for.** The sequence names in the data, by use:
- `Attack` (432), the generic one for most monsters;
- `AttackOneHanded` (72), `AttackTwoHanded` (9), `AttackPunch` (29);
- `AttackBow` (42), `AttackCrossBow` (7), `Throw` (6);
- `AttackBite01`, `AttackBite02L`, `AttackBite03R`, `AttackFire01`/`02` (beasts and dragons).

Give a new creature **two attack clips** (`Attack01`, `Attack02`), so the random pick has variety.

**Other names the engine knows:** `Hit`, `Talk`, `Sleep`, `Bow`, `IdleCrouch`, `FidgetCrouch`. Scripts play `Appear`, `Disappear` and `Dead` by name in some scenes.

**The player** uses one shared clip set for every body: `Idle`, `Walk`, `Fidget`, `GetHit`, `GetUp`, `Death`, `AttackOneHanded01`, `AttackOneHanded02`, `AttackTwoHanded01`, `AttackPunch01`, `AttackBow`, `AttackCrossbow`, `SpellCast`, `CreationIdle`. The player has no `Run` clip.

### Checklist for a candidate model

- [ ] 500 to 1,000 triangles for a human-sized character (up to about 2,000 for a boss), or it reduces to that cleanly.
- [ ] Rigged, or riggable, to a Biped skeleton of about 40 bones, at most 4 weights per vertex.
- [ ] Ideally matches the bind pose of the Lionheart creature it would replace, so that creature's animations play on it.
- [ ] Looks right with **only** its base-colour map, at 256×256.
- [ ] Clean, welded mesh with one UV set.
- [ ] Has, or can be given, the core clip set at 15 fps: Idle, Walk, Death, GetUp, GetHit, two attacks and a Fidget, plus Run or SpellCast if its role needs them.
- [ ] Its licence allows redistribution inside a free mod, with credit (CC0 or CC-BY). Not ripped from another game, and not a likeness of another game's character.

## Design: does it look like Lionheart?

### How it will be seen

- **From high above, at an angle,** at about 70 to 90 pixels tall in an 800×600 frame. Judge a candidate by rendering it **that small, from that angle** before anything else. A face, a belt buckle or an engraving will not be seen; the silhouette and two or three colour masses will.
- **Next to vanilla characters.** Put it beside the creature it shares a scene with (a townie for a citizen, a Templar for a knight, a skeleton for the crypt). If it is the first thing you notice in the screenshot, it does not match.

### The look

- **Painted, not photographed.** Vanilla textures are hand-painted, with soft baked shading, folds drawn in, and no photo grain. A photo-scanned or PBR-realistic asset will look pasted in.
- **Muted, earthy palette.** Browns, dull leather, grey steel and bone, with one strong accent per faction: the Templars' red cross on white, the Inquisition's dark robes, the Saladin knights' desert colours. Avoid saturated fantasy colours, glowing trims and neon.
- **Plain shapes, readable at a distance.** Realistic proportions (about 7 heads tall), shapes that hold up small, and weapons large enough to see. Avoid fine filigree, huge pauldrons or anime proportions.
- **The setting is late 16th-century Europe and the Near East with magic.** Fit the period: arming swords, mail, plate, cloaks, robes, turbans. A modern-fantasy or sci-fi silhouette breaks it even with a matching texture.
- **The dead and the monsters** follow the same rule: dirty, desaturated, bone and rot colours, with a little glow at most (the undead's eyes).

### How to check a find

1. Render it at **game scale and camera angle** beside the vanilla creature it will stand with (export the vanilla one with `gr2_to_gltf.py`).
2. Turn off every map except base colour, and shrink that to 256×256.
3. Ask: would a player notice it as new? If yes, repaint, recolour or keep looking.

## Where the numbers came from

- **Meshes, skeletons, textures, heights and clip lengths:** the glTF exports in `exports/` (`batch_export_characters.py`), read for accessor counts, skin joints, embedded PNG sizes and animation sampler times.
- **Clip lists:** the character manifests in `data.dat`, read as length-prefixed paths.
- **Sequence names:** every `Sequence Name=` and `Animation=` in vanilla's resources.
- **Engine names:** strings in `Lionheart.exe`.

The prefix-matching rule for sequence names is still an inference. Confirm it in Ghidra (`CPlugInBehaviorPlaySequence`) before building on it.
