# Route check

`routecheck.py` answers one question about a new mesh before any fitting starts: can a shipped skeleton animate it,
should a shipped skeleton be reproportioned for it, or does it need a skeleton of its own?

    python routecheck.py check ghoul_rebaked.gltf
    python routecheck.py baseline        # once, after a game update: every distinct shipped skeleton (~15 min)

The mesh goes in as `gr2_fit.py` takes it: one mesh, Z up, front -Y (a Y-up Blender export is turned by
`gr2_fit.read_mesh`). It takes about 10 seconds. The answer is one of three routes, each with the next command:

| Route | Means | Next |
|---|---|---|
| shipped fit | a shipped skeleton's bones reach every limb, at about the same lengths | `gr2_fit.py build` (Recipe G) |
| reproportion | the nearest skeleton has the right limbs at the wrong lengths | `reproportion.py` with the printed `--scale` arguments (Recipe D), then Recipe G onto the result (below) |
| new skeleton | a limb no close skeleton's bones reach, or a body plan nothing shipped has | `gr2_extend.py build` from the skeleton named (Recipe F), which adds bones along the extra limbs and fits the mesh |

For the reproportion route, both steps write into the same mod, and `gr2_fit.py build` reads its template from that
mod before the game's archive, so it fits onto the stretched skeleton and its stretched clips:

    python reproportion.py "Characters/Monsters/Thugs/Hired Goon Sword" "Characters/Monsters/Thugs/Long Rig" \
        --scale "Bip01 ? Forearm=1.5" --scale "Bip01 ? Hand=1.5" --mod mods/my-mod
    python gr2_fit.py build "Characters/Monsters/Thugs/Long Rig" "Characters/Monsters/Thugs/Long Ghoul" \
        mesh.glb --mod mods/my-mod

(`--template-mod` names another mod that holds the template.) Both add what they write to `mod.json`. Proven in game
2026-12-25: the generated ghoul with its arms stretched x1.8, built onto the Ghoul Male reproportioned to arms x1.5,
spawned from Raymundo's test menu, walked, swung its long arms and killed the player in four hits.

When one arm is flagged and the other could not be compared at all, the `--scale` arguments cover both sides
(`Bip01 ? ...`): bodies are symmetric, and a lopsided skeleton is never what was meant.

It checks shape only. Whether the creature looks like it belongs in Lionheart is the art check's lineup
(`artcheck.py`, `docs/art-check.md`), and that judgement is the user's.

## How it decides

**Body plan.** The mesh is scaled to each skeleton's height, placed on it (by the median of its vertices, which a tail
or a wing hardly moves), its arms posed onto the arm bones if the skeleton is a two-legged Biped, and every vertex given
to its nearest bone. Two numbers come out: how differently the mesh shares out over the parts (arms, legs, head, tail,
body) than the skeleton's own mesh does, and the share of vertices further from their bone than the skeleton's own
mesh ever is. Lower is closer. In the first validation (an earlier form of this score), own skeletons scored 0.00 to 0.16 and a different body
plan 0.35 or more, and 78% of models ranked their own skeleton first; nearly all the rest ranked another human's,
which is harmless. The score only ranks the candidates and catches a body plan far from everything; the limbs decide.

**Limbs.** The mesh becomes a solid of voxels (2% of its longest side): its surface sampled finer than a voxel, grown a voxel
to close the cracks generated meshes have, filled from outside, and shrunk back. Limb tips are the ends of the solid's
branches, found by distance along the inside of the body, so a bent arm is as long as a straight one. A limb's length
runs from its tip to where its shortest paths to any two other tips part (the Gromov product, which does not care how
thick the limb is). Then each limb's path in to the body is checked against the bones: a part's bones reach the limb if
30% or more of the path lies within 0.08 heights of them or has a straight line to them inside the body. Failing
that, a limb that points the same way from the trunk as a part's far end (within 45 degrees, both on the ground or
neither) takes that part, if no other limb has: a narrower stance or an A-posed arm puts a limb beside its bones, and
it still points where they do. The best-aimed pairs go first, and a limb clearly behind the trunk (or in front of it,
by 0.12 heights) cannot take a part that ends on the other side: a tail dragging behind a man points within 45 degrees
of his legs, but his feet point there more closely, and no leg of his skeleton ends behind him. A limb 0.25 heights or longer that no bones reach is an extra limb. So is a second long limb on one arm's or leg's bones
whose path does not overlap the first: a held sword runs back along the arm, a second arm does not.

**Lengths.** Each limb against the same limb on the skeleton's own mesh, over the median of all the comparable parts
and the trunk, so the parts that did not change read 1.0. With fewer than three comparable parts, height is the
reference instead (the mesh is scaled to the skeleton's height). Outside 0.83 to 1.2, and by 0.04 heights or more, is
worth reproportioning; the report prints the `--scale` arguments. Lengths can explain a body-plan score above 0.35
(arms longer than the skeleton's put vertices past its hands, which the score counts as far), but only up to 0.6. `reproportion.py` scales a bone's offset from its
parent, so a longer arm is `Forearm` and `Hand` (the upper arm and forearm lengths), a longer leg `Calf` and `Foot`.

When no skeleton fits, the new skeleton starts from the one needing least change: the fewest extra limbs plus limbs of
its own the mesh leaves unused, then the closest body plan. The Thug Boss's body with a tail 0.9 heights long scores
far on every body plan, a wolf's a little less than a man's; it starts from a man's skeleton plus a tail, not a wolf's
with its legs unused and arms to add.

Limbs and lengths are found on the mesh as it stands, not posed: posing is a blend, and it shortened a lifted arm from
0.63 to 0.55 heights; on a skeleton shaped unlike the mesh it merged two legs into one, or the arms into the body.
Only the body-plan score poses the mesh (and keeps whichever of posed and unposed scores better).

## What it cannot see

- **What a limb is for.** A robe, a sleeve, a horn or a held staff can read as a limb no bones reach. Against their own
  skeletons, 5 of the 189 shipped models do: the Deer (antlers), the Demonic Spirit (horns), the Grand Inquisitor (his
  staff), the Assasin Master (something 0.27 heights long beside the right arm, a blade or a cloak flap) and the Priest
  (his robe's hem, trailing on the floor 0.21 heights behind him, which reads as a tail; a robe and a dragging tail are
  the same shape). In earlier runs the Ogre strong's horns and something by the War Golems' right leg did too. The report names the bones the limb runs nearest, and says "an extra
  limb, or a robe, sleeve, horn or held item": look at the lineup. Tips near the length limits come and go with the
  voxel size (the War Golems passed at a slightly different one), so treat one such limb as a question, not a verdict.
- **Legs under cloth.** On a two-legged skeleton, legs are compared only if they part at 75% of the hip height or
  higher. A tunic, coat or skirt joins them lower, and then the length is the cloth's: the Thug Boss's tunic joins his
  thighs at 0.24 of his height, the hip being at 0.47, which made a loincloth ghoul's legs read 1.47 times his. Most
  shipped humans wear one, so legs are seldom compared against them; the report says when.
- **Legs closer than about 5% of the height** read as one limb (the closing step joins them).
- **Posture.** A hunched body is short for its lengths; the median reference cancels that, the height reference (used
  with fewer than three parts) does not.

## Checked against

- All 189 shipped models, with every shipped skeleton to choose from (2026-12-25, with every rule on this page): 184 a
  shipped fit, and 5 a new skeleton (the Deer, the Demonic Spirit, the Grand Inquisitor, the Assasin Master, the
  Priest). 170 named their own skeleton; the rest named one with the same limbs and lengths within the band.
- The same 189 with their own skeleton taken away (what a new mesh faces): 151 a shipped fit, 14 reproportion, 24 a new
  skeleton. The 24 are creatures nothing else shipped is shaped like: both dragons (wings), the chickens, Demon Aka
  Mana (wings), the wererats (a tail, on a man), the Efreet and the Genie (no legs, a tail of smoke), the two Desert
  Beasts, the Soul Reavers, the Vodyanoi (a frog), the wolves, the Deer, the Demonic Spirit and the Grand Inquisitor. The Vodyanoi and
  the wolves first came out as reproportioning the Bear (the Vodyanoi with its head x0.12), on body-plan scores of 0.74
  and 0.76; lengths may now excuse a body-plan score only up to 0.6.
- Many reproportion answers in that run rested on one big factor on the head (x0.35 to x3.7) on body plans that match
  well (0.01 to 0.18): a head is short and measures roughly, and `reproportion.py` cannot change a head's size anyway,
  only the neck's length. A head's factor is now shown but never flagged, so those answers are shipped fits. The report still warns about any other factor outside 0.5 to 2.
- The Thug Boss's body with arms half as long again: reproportion, arms x1.46.
- The same body with a second pair of arms, or a tail: new skeleton, starting from the Assasin (a humanoid).
- The sand dragon: new skeleton, starting from the wolf (wings, the long neck and the tail have no bones there).
- The generated grave ghoul (`docs/art-check.md`): a shipped fit on shipped humanoids. It was fitted to the Thug Boss
  and walked in game on 2026-12-22.
- `tests/test_routecheck.py`: a stick figure and its variants, and the Thug Boss.
