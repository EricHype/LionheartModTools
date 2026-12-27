# Art check: does a new creature belong in the game?

`artcheck.py` is an art director's first pass on a creature model. It measures the model, compares it with every
shipped creature and NPC model, and renders it beside its peers at the size the player sees it. The numbers say what
is unusual; the lineup is for the judgement, which is yours.

    python artcheck.py check "Characters/Monsters/Undead/Grave Ghoul" --mod mods/my-mod --peers "Ghoul Male,Zombie"

It writes `artcheck_out/<name>/report.md` and `lineup.png` in about 30 seconds. Without `--peers` it picks the four
shipped models nearest on the measures. It needs Blender 5.x (`--blender`, or `LH_BLENDER`).

## The lineup

Top row: each creature at game size, every game pixel drawn 3x3. Bottom row: the same renders at 4x, for detail. All
stand in the first frame of their Idle clip, seen from 30 degrees above the ground, under the same flat studio light.
Scale: a human (the Thug Boss) is 65 game pixels tall, measured on Raymundo in game on 2026-12-22. The 30 degrees is
an assumption from the floor tiles' 2:1 diamonds; the flat light is not the game's, so judge light and colour
against the peers in the same picture, not against memory of the game.

## The measures

`artcheck_baseline.json` holds them for 184 shipped models (every Characters/Monsters and Characters/NPC model),
made by `python artcheck.py baseline` in about 40 minutes. The report gives each one with the shipped 5% / median /
95% and the peers' values.

| Measure | Why |
|---|---|
| texture lightness, light-dark spread, colourfulness, share with a clear hue | the palette, on the texture's opaque pixels |
| UV islands on the body, texture area in big pieces (islands of 2% or more) | shipped art is painted in a few dozen big pieces; a generated mesh's texture comes in hundreds of crumbs |
| triangles | detail level |
| height on screen | size next to the rest |
| on screen: lightness, spread, colourfulness | the palette as the player sees it, shading included |
| on screen: big shapes kept | the share of light-dark variation left after a blur of a twelfth of the height: big painted masses survive it, noise does not |

**Judge the combination, not one measure.** Shipped art can be extreme on a measure or two: Disedira has 859 UV
islands, the Alchemist has no big pieces at all, the black wolf has no colour. So the report flags a measure outside
5-95% only as a fact, and counts the measures in the outer 15% on one side ("at the edge"). The median shipped model
is at the edge on 3; the report says what share of shipped models has as many as the new one. The peers matter more
than the whole range: a new undead should sit near the shipped undead.

**The on-screen measures separate little.** Under the flat light most creatures render dark, and the Grave Ghoul's
big-shapes score (0.26) sits among its peers' (0.18 to 0.38). They are kept for creatures that are far off; the
lineup shows the rest.

## The review

`report.md` ends with six questions. Each "no" has a change, cheapest first:

| Question | If no |
|---|---|
| 1. At game size, can you tell what it is and which way it faces? | Change the silhouette: a template whose clips fit the creature (`gr2_fit.py build` on a different shipped model), proportions (`reproportion.py`), a weapon or crest. |
| 2. Does it break into three or four big light and dark masses? | Rebuild the mesh and re-bake the texture into a few big UV islands: `rebake.py` (below). |
| 3. Are its light and colour in the family of its peers? | Grade it to a peer's palette (`rebake.py --like`), or regenerate the source image with the peers' look in the prompt. |
| 4. Does it look painted like its peers, not scanned? | Regenerate in a painted style, or paint over the re-baked texture. |
| 5. Is its size right for what it is? | Render Scaling in its MODEL.TXT. |
| 6. Is it different enough from its peers to be worth adding? | Silhouette first, colour second. |

## Rebake: big islands and a peer's palette

Text-to-3D meshes are cracked shells: patches that touch without sharing edges. Their texture lies in as many crumbs
as there are patches, and no unwrap can join them (Smart UV Project made the Grave Ghoul's 142 islands into 430).
`rebake.py` rebuilds the mesh before the fit:

    python rebake.py ghoul.glb ghoul_rebaked.gltf --like "Characters/Monsters/Undead/Ghoul Male"
    python gr2_fit.py build "Characters/Monsters/Undead/Ghoul Male" "Characters/Monsters/Undead/Grave Ghoul" ghoul_rebaked.gltf --mod mods/my-mod

1. In Blender: voxel-remesh into one watertight surface (`--voxel`, default 0.012 of a 1-unit mesh; raise it if
   the log reports many pieces), decimate to `--tris` (default 750, the shipped median), cut seams between head,
   torso, arms and legs, front and back of each (`--arm`, `--head`, `--leg` move the boundaries), unwrap, and
   bake the old texture onto the new surface.
2. Grade the baked texture: its lightness at 10/50/90% and its median colourfulness move to the peer's (`--like`)
   or to four numbers (`--grade`), keeping each pixel's hue. Raw bakes are usually the right hue and too dark
   and dull, which is what a grade fixes; a wrong hue needs a new source image.

The mesh must be T-posed, as `gr2_fit.py` wants it. Takes about 10 seconds.

## First use: the Grave Ghoul (2026-12-23)

The ghoul from Recipe G in adding-a-new-character.md, against Ghoul Male, Ghoul Female, Zombie, Festering Undead
and the Thug Boss it was fitted to.

- Numbers: at the edge on 5 measures (28% of shipped models have 5 or more; its peers have 0 to 2): a flat, grey
  texture (spread 0.18, clear hue on 16% against the peers' 28% to 85%), in 142 UV islands with 37% of it in big
  pieces (peers: 16 to 30 islands, 85% to 99%), and 1,160 triangles (peers about 700).
- Review: (1) no: with the Thug Boss's Idle and sword it reads as a thin swordsman, where the shipped ghouls hunch;
  (2) no: one dark mass at game size, where the shipped ghouls show pale flesh; (3) borderline: the dullest of the
  undead; (4) mostly yes; (5) yes, 60 px against 50 to 66; (6) yes, a skeletal ghoul is new.
- Changes, in order: fit it to the Ghoul Male (a 50-bone Biped with one mesh, no sword, and ghoul clips) instead
  of the Thug Boss; then re-bake the texture into big pieces and lighten it toward the peers' pale flesh.

**After fix 1 (refit to the Ghoul Male, `--height 96.6 --weights template`):** the silhouette question now passes. It
crouches and attacks on the shipped ghoul clips, and the sword is gone. At game size it reads as a dark lump, 42 px
tall against the Ghoul Male's 50 (whose crest adds about 10 units), and the edge count rose to 7 (14% of shipped
models have that many): the same texture measures, plus height and on-screen spread. The texture is now the main
problem, as the review said, and some stretched flaps remain at the shoulders and on the rags.

**After fix 2 (`rebake.py --like "Characters/Monsters/Undead/Ghoul Male"`, then the same fit):** at the edge on 1
measure, height (90% of shipped models have 1 or more). 22 UV islands with 95% of the area in big ones (Ghoul Male
16, 99%), 750 triangles, and the texture's lightness, spread and colour at the Ghoul Male's (0.25, 0.36, 0.10
against 0.26, 0.37, 0.11). At game size it reads as a pale, hunched ghoul, a little more olive than the Ghoul Male.
Stretched vertices in Idle and Attack01 match the Ghoul Male's rate (6% and 7%); in Walk they are 12% against 7%,
from the loincloth, which sits between the thighs and is weighted to both.

**After fix 3 (gr2_fit's pelvis blend and weight smoothing, now on by default):** stretched vertices fell from
67 / 37 / 32 of 543 in Walk / Attack01 / Idle to 8 / 4 / 7, below the Ghoul Male's own rate, and the loincloth no
longer tears into a plate over the back in the crawl. Two tries that failed on the way: pinning the cloth wholly to
the pelvis (it turned with the hips and stuck out behind like a tail) and blending by position alone (the cloth
sits 6 units in front of the thighs, so the boundary landed on single short edges and stretched them 12 times).
Smoothing the weights over the mesh did most of the work. At the edge on 2 measures now (78% of shipped models
have that many): height, 41 px, and on-screen lightness, 0.17, just past the light side.

**After fix 4 (wrists):** the user saw the wrists look off in the clips. The generated arm curved forward from the
elbow, its hand 5 units in front of the hand bone (the Ghoul Male's sits within 2), so the hand swung about a wrist
behind it. gr2_fit's warp now centres each slice of the outstretched forearm and hand on the arm line before the
A-pose swing; the hand sits 0.9 units off it, and the hands hang straight from the forearms in the walk. What is
left is shape: the generated hands are short red mittens where the Ghoul Male has long claws.

## Second use: the serpent (2026-12-26)

The serpent was built, animated in a Blender kit, imported and fought in the game before anyone ran this. The user
saw at once that it didn't fit in: wrong colour and no eyes. Run then, the check said the same: at the edge on 6
measures (20% of shipped models have that many), on screen murky (light-dark spread 0.09) and grey (0.01), 2,328
triangles.

- **Inside out.** Nearly all its triangles faced inward (0.7% facing out). The game and the render both drew it
  dark whatever the texture held; repainting alone would not have fixed it. No
  measure names winding: it shows only as murky on screen. The import and `blender_kit.py check` now refuse a model
  under 50% facing out and warn under 90%; every shipped body mesh has 98% or more (median 99.8%).
- **The wrong side painted.** Its one pale area was the belly, which the game's camera never sees. The rebuilt
  texture puts the light and dark where the camera looks: big dark saddles with pale rims down the back, a dark
  cap, a pale throat, and amber eyes painted on the head (the shipped creatures' eyes are painted too).
- **Graded too far.** The first repaint was black and cream, and the check flagged it light (0.41), harsh (0.53)
  and saturated (0.22) against the Ghoul Male's 0.26, 0.37 and 0.11. Muted to a dull olive-brown, it sits at 0.32,
  0.35 and 0.14.

After: 640 triangles, at the edge on 3 measures (the shipped median; 61% of shipped models have as many), on-screen
spread 0.13 against the shipped 5% mark of 0.14. In game its saddles, pale throat and eyes read at play size.

**The import runs it now.** The import wizard's last page runs the check as soon as the model is built, before a
creature is made from it. With no peers named it puts the creature the model was built on first, if the game ships
it, and fills the lineup with the nearest on the measures (`check(..., fill=)`); a full model path names one model
exactly, where a name fragment takes the first match.
