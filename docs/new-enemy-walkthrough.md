# A new enemy, start to finish

This takes a creature from a picture to a fight in the game. Two creatures made this way have fought in the game,
and they are the worked examples at the end:

- **the grave ghoul**, a generated mesh fitted onto a shipped creature's skeleton and animations;
- **the serpent**, with its own skeleton and its own animations, made in Blender.

Most of it happens in the enemy editor. The command-line tools behind each step are in
[adding-a-new-character.md](adding-a-new-character.md) (Recipes F and G); you need them only to go further than the
editor does.

**You need:** Lionheart with the mod tools set up (double-click `Enemy Editor.bat`; it shares the item editor's
setup), and a mod to save into (**New mod...** at the top of the editor). For a creature with its own skeleton you
also need [Blender](https://www.blender.org) 4.4 or later.

## 1. Get a model

Any 3D model you can export as glTF (`.glb` or `.gltf`): one you made, one you downloaded, or one generated from a
picture. What makes it fit in:

- **One mesh.** Join the parts into one object before exporting.
- **A shipped creature's pose and shape**, if you want it to use that creature's animations. A biped standing in a
  T-pose suits the humanoids; the fit moves limbs onto bones, it doesn't repose them.
- **A few thousand triangles at most**, and one texture. [character-art-guide.md](character-art-guide.md) has the
  numbers from every shipped model.
- **A PNG texture.** A JPEG can't be read; save it as PNG.

A generated mesh (from an image-to-3D tool) is usually a cracked shell with its texture in crumbs. `rebake.py`
rebuilds it at a shipped creature's triangle count, with its texture in a few big pieces graded to that creature's
colours (needs Blender):

    python rebake.py ghoul.glb ghoul_rebaked.gltf --like "Characters/Monsters/Undead/Ghoul Male"

**Exporting from Blender:** File > Export > glTF 2.0. Keep **+Y Up** ticked for a plain mesh (the editor's usual
setting); untick it for a model you animated in a Blender kit (step 3).

## 2. Import it

Press **Import a model...** at the top of the editor.

1. Choose the file, say which way is up, and name it. Press **Check it**.
2. The editor compares its shape with every shipped skeleton and says what it will do:

   | It says | What happens |
   |---|---|
   | It fits the skeleton of X | It goes onto X's skeleton and moves with X's animations. |
   | It fits once some parts are longer or shorter | The same, after stretching X's skeleton to match. |
   | Some of its limbs have no bones | Bones are added for them (a tail, wings); they sway in every animation. |
   | Its shape matches no skeleton well | It can still be fitted to the nearest; check the animations in the preview. |
   | It brings its own skeleton and animations | It's built as it is (step 3 makes such a file). |

   It suggests a creature some enemy already uses, so the result can be worn. You can change **Build it on**, set
   **Size** against that creature (1 is as tall), and choose the **Texture**: the model's own, the creature's, or a
   PNG. **Details** shows the full shape report.

   **For an enemy that shoots,** build it on a creature marked **(shoots)**: the archers, the spitting snake women
   and vodyanoi, the rock-throwing ogre and lava trolls. They are offered whatever your mesh's shape. The fit keeps
   that creature's skeleton, so the bone its shots start from (a hand, the head, a foot) is still there, and any
   bow it holds stays in your creature's hands. The wizard names the creature to make your enemy from; copy that
   one. Some shipped archers, such as the sewer thieves, only fight when a quest's script sets them on someone, and a
   copy of one stands still. The **Fights** line on the Basics card tells you which kind you have.
3. Press **Build it into my mod** (up to two minutes). A file wound inside out is refused first: its faces point
   inward and the game would draw it dark and hollow. In Blender, select all in Edit Mode, use Mesh > Normals >
   Recalculate Outside, and export again.
4. **Check its art.** The editor renders it beside the creature it was built on and the shipped models nearest on
   the art measures, as the player sees them and up close, and lists what stands out (it needs Blender; about a
   minute). Ask: can you tell what it is and which way it faces, and do its light and colour sit with the others?
   **Open the full report** says what to change for each "no". Fix it before going on: passing in the game proves it
   works, not that it fits in.
5. The editor lists the creatures that can wear the new model. Pick one and press **Make a new enemy from it**: you
   get a copy of that creature, with its own stats, wearing the new model. Go to step 4.

The model is saved as `Characters/Monsters/Imported/<name>`.

## 3. Its own skeleton: animate it in Blender

Skip this unless the model has bones no shipped creature has and you want to animate them yourself.

A creature with its own skeleton brings an animation for every animation of the creature it's built on, with the
same names. That creature decides when each strike lands, as a share of the animation.

1. In the editor, pick a creature that uses the model you'll build on, and press **Make a Blender kit...** on its
   Model card. The table lists its animations, their lengths, and the frame where each STRIKE, LAUNCH or sound
   fires.
2. Start from **your own rigged model** (a `.glb` that stands up in Blender, facing -Y, with its root bone called
   `Bip01`), or from the creature's own skeleton and animations. Press **Make it...**, save, and **Open it in
   Blender**.
3. Each action in the file is one animation, already named and the right length, with a marker on each frame where
   something fires (Action Editor, View > Show Pose Markers). Make the blow land on STRIKE. Animations marked
   "loops" should end where they start. An animation can be longer or shorter; move its markers with it.
4. Export: File > Export > glTF 2.0, **+Y Up unticked**, animation mode **Actions**.
5. Import that file as in step 2. It's checked first, and you're told if an animation is missing, the root isn't
   `Bip01`, a bone the creatures need to launch from is missing, or it was exported lying down.
6. If a blow lands on a different frame from the STRIKE marker, press **Strike timing...** on the Model card after
   importing, and move the strike to your frame.

**A new animation, such as a second attack,** works on any model with its own animations, fitted ones included: press
**Give it its own animations...** on the Sounds card first. Then make a kit, duplicate an action in Blender, animate it,
export, and use **Add an animation...** on the Model card. Name it `Attack02` beside an `Attack01` and the creature
mixes it into its attacks by itself. Name it anything else (`Roar`) and use **Play one after attacks...** to have it
played now and then between attacks, or **Play one when it first sees someone...** for a roar as it notices you.

## 4. Make it an enemy

The new enemy is a copy of an existing creature, so it starts with that creature's stats, attacks, sounds and
behaviour. Change what you want on the cards: name, level, stats, resistances, drops, sounds, and its combat
behaviour. **Import...** on the Sounds card brings in a sound of your own, as an Ogg Vorbis file. Press **Save into
my mod**. [enemy-editor.md](enemy-editor.md) covers each card.

Sounds come from two places. The Sounds card's first rows are the ones in the creature's file: when hurt, and
while active. **From its model** lists the rest, which its model plays from its animations (a bite, a fidget growl,
a death cry). Press **Give it its own animations...** first, so changing them doesn't change every creature on the
same model, then change or import each one.

What it can't get: a new kind of behaviour. It uses the game's own attack and AI setups, so there is no fleeing or
calling for help.

## 5. Try it in the game

1. Press **Spawn it in the game...**. This adds a **Summon:** reply to a test menu in your mod.
2. Press **Install my mod in the game**.
3. In the game, talk to **Raymundo the Bowyer** (the bow seller in the Barcelona Gate District). Choose **[TEST] Show
   me the items I am testing.**, then **Summon: <name>**. It appears beside you, ready to fight. Any save works.

Watch that it appears as your model, walks, attacks and deals damage (the combat log names it).

## 6. Put it in the world and share it

Place it with the map editor (`mapedit.py`):

1. Copy the map you want it in into your mod, under the same path (`files/Levels/...`), and open it there. If
   another enabled mod already changes that map, copy that mod's version instead, or yours replaces its changes.
2. Choose **Edit > Add Creature Spawner...**. Your mod's creatures are listed first. Pick yours, how many it makes,
   and its spread, and press OK. One tier up to party strength 60 meets every party. A creature with Tough and Super
   versions can have a tier each, as the shipped spawners do.
3. The spawner lands at the centre of the view. Drag it where you want it.
4. Save. The map is added to your mod's file list, so the install takes it.

Select any spawner and press **Edit spawner...** in Properties to change what it makes. You can also put your
creature into a shipped spawner. **Where it appears** in the enemy editor then lists the map.

A new spawner only appears in a save that has never visited its map, because the game keeps a visited map's state in
the save. Test it by going into the map for the first time, from an earlier save or a new game.

Before you share the mod, take the test menu out with **Test menu...** at the top of the editor. A generated model
carries its generator's licence: FLUX.1-schnell (Apache 2.0) and TRELLIS (MIT), used for the ghoul, both allow it.

## Worked example: the grave ghoul

1. **Picture:** a text-to-image model (FLUX.1-schnell) asked for a ghoul standing in a T-pose, front view.
2. **Mesh:** an image-to-3D model (TRELLIS) made a textured mesh from it; `rebake.py` rebuilt it at the Ghoul Male's
   size.
3. **Import:** "It fits the skeleton of Lava Troll". Texture: the model's own.
4. **Enemy:** made from the Lava Troll, so it kept the troll's fire attacks and smoke.
5. **In game** (2026-12-26): it walked up as the ghoul and killed the player in four hits of fire (12, 6, 7, 9).

**The same ghoul as an archer.** Built on Thug03Bow (marked "(shoots)") and made from Theif3 Bow, it came out
holding the thief's bow and shot the player from range (2026-12-27): "Ghoul Archer hit Antonio Gula for 5 (5 Piercing
Damage)", with misses between, from 30 hit points to 5 in 25 seconds. Made first from Sewer Theif3 Bow, a copy of the
sewer thieves, it stood beside Raymundo and never drew: those fight only when the sewer quest sets them on someone.
The **Fights** line and the wizard's choice of creature exist because of it.

## Worked example: the serpent

1. **Rig:** a snake with a 19-bone skeleton (a tail of eight, a neck of five, a head and a jaw) and a texture with
   its head painted apart from its body. This one was made in code (`examples/serpent/build_serpent.py`); an artist
   would make it in Blender.
2. **Kit:** **Make a Blender kit...** on the Ghoul Male, starting from the serpent's rig. Every action was animated
   for a snake: a sway at rest, waves down the body to move, a strike that draws the neck back into an S and throws
   the head forward with the jaw open on STRIKE, a roll onto its side to die. (This was done by
   `examples/serpent/animate_kit.py`, keying it as an artist would.)
3. **Import:** "It brings its own skeleton and animations", built on the Ghoul Male. Texture: the serpent's PNG.
   Its Attack01 bite lands later than the Ghoul's, so **Strike timing...** moves that strike from 28% to 55%.
4. **Enemy:** made from the Ghoul Male, so it kept the ghoul's diseased bite.
5. **In game** (2026-12-26): it came out beside the player, faced them, and killed them in three strikes (6, 5, 6).
6. **In the world** (2026-12-26): a spawner placed in the Crossroads with **Add Creature Spawner**, 260 from where
   the road from Barcelona arrives. Walking in from a save that had never been there, the player met it and was
   killed (6, 5, 7), and it went on to fight Fang, the wolf who waits there.

**It worked, and it didn't fit in.** That first serpent never had its art checked. Checked afterwards, it sat at the
edge of the shipped range on six measures: murky and grey on screen, three times the triangles, one flat olive with
no eyes, and a strike that nodded its head into the ground. Two causes were invisible in a summary of the numbers:
its triangles were wound inside out, so the game drew it dark whatever its texture, and its pale belly was
underneath, where the camera never looks. The rebuilt one (640 triangles, dark saddles with pale rims, a dark cap, a
pale throat, amber eyes, the strike above) is at the edge on three, as the median shipped model is, and its saddles
and eyes read in the game. The art check in step 2 and the inside-out refusal exist because of it.

## When something goes wrong

| What you see | Why, and what to do |
|---|---|
| It stands still and never attacks | Its **Fights** line on the Basics card says it attacks only what a script names, or nothing. You copied a creature such as a sewer thief, which fights only when its quest sets it on someone. Make the enemy again from one that fights the player; for an archer, the one the wizard names. |
| "No creature can wear it" after building | It was built on a creature no enemy uses, or one whose animations no enemy calls. Build it on the suggested creature. |
| GRANNY MODEL in the game where your creature should be | The creature asks for an animation the model doesn't have. Change the model with the editor, which checks this, or make the enemy from a creature that uses the model you built on. |
| "It is lying down" on import | It was exported with +Y Up ticked. Export again with it unticked. |
| "Its own texture ... can't be read" | The texture is a JPEG. Save it as PNG and choose it under Texture. |
| The summon shows nothing | Test menus made before 2026-12-26 could place a summon up to 300 units away, out of sight. Remove the summon with **Test menu...** and add it again. |
| It looks much darker than in Blender | First check it isn't inside out (the import refuses that now). Otherwise the game lights models less than Blender's preview: brighten the texture and check its art again. |
| "It is inside out" on import | Its faces point inward. In Blender, select all in Edit Mode, Mesh > Normals > Recalculate Outside, and export again. |
| It's hard to tell what it is at game size | Its light and dark come in pieces too small to survive at 50 pixels tall. Paint big masses (a dark back and a pale throat, bands, a light face) and bright eyes, and check its art again. |
| A long creature's tail seems to stand up | The game's camera looks down at an angle, so a tail lying on the ground and pointing away rises up the screen. Its shadow beside it on the ground tells you. |
| The hit lands before or after the blow | When a strike lands comes from the creature it's built on, as a share of the animation. Move it with **Strike timing...** on the Model card, or put the blow on the kit's STRIKE marker. |
| It wears another creature's head, gloves or boots | A fitted model keeps the other parts of the creature it's built on. Build it on a creature with one mesh. |
| An existing save doesn't show your changes | A save keeps its own copy of creatures already spawned. New spawns and summons use your changes. |

## Where to read more

- [enemy-editor.md](enemy-editor.md): every card and button in the editor.
- [adding-a-new-character.md](adding-a-new-character.md): the command-line tools, Recipes A to G.
- [route-check.md](route-check.md): how the import decides which skeleton a model fits.
- [character-art-guide.md](character-art-guide.md) and [art-check.md](art-check.md): whether art will look at home.
