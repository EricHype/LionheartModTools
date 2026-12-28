# A new enemy: the full guide

This guide takes a creature from an idea to a fight in the game that other players can download. Every step was
proven in the game, and the worked examples at the end were built this way:

- **the grave ghoul**, a generated mesh fitted onto a shipped creature's skeleton and animations, and the same ghoul
  as an **archer**;
- **the serpent**, with its own skeleton and its own animations, made in Blender;
- **the sound test wolf**, a shipped wolf given its own sounds and three new animations.

Nearly all of it happens in the enemy editor. The command-line tools behind each step are in
[adding-a-new-character.md](adding-a-new-character.md) (Recipes A to G); you need them only to go further than the
editor does. [enemy-editor.md](enemy-editor.md) describes every card and button.

**You need:** Lionheart with the mod tools set up (double-click `Enemy Editor.bat`; it shares the item editor's
setup), and a mod to save into (**New mod...** at the top of the editor). For the art check and for animating, you
also need [Blender](https://www.blender.org) 4.4 or later.

**Contents**

1. [Plan it](#1-plan-it)
2. [Get a model](#2-get-a-model)
3. [Import it](#3-import-it)
4. [Check its art](#4-check-its-art)
5. [Make it an enemy](#5-make-it-an-enemy)
6. [Give it its own sounds](#6-give-it-its-own-sounds)
7. [Animations](#7-animations)
8. [Try it in the game](#8-try-it-in-the-game)
9. [Put it in the world](#9-put-it-in-the-world)
10. [Share it](#10-share-it)

Then: [a checklist](#before-you-share-a-checklist), [the worked examples](#worked-example-the-grave-ghoul),
[what can't be done](#what-cant-be-done), [when something goes wrong](#when-something-goes-wrong).

## 1. Plan it

Every new enemy is a copy of a shipped creature with your changes. The creature you copy decides more than anything
else, so choose it first. Ask three things.

**How does it fight?** It keeps the attacks of the creature it's made from:

| You want | Make it from |
|---|---|
| A melee fighter | Any creature that fights the player: a ghoul, a wolf, a swordsman. |
| An archer or spitter | A creature the import marks **(shoots)**: the archers, the spitting snake women and vodyanoi, the rock-throwing ogre and lava trolls. Its shots leave from a bone (a hand, the head, a foot), which the fit keeps. |
| A caster | A shipped caster (a shaman, the Caster). Its spells and how it picks between them come with it. |

**Will it fight the player at all?** The **Fights** line on the Basics card says. 398 of the 478 shipped creatures
fight the player. The rest fight for the player, never start a fight (chickens), or, like the sewer thieves and their
dogs, fight only when a quest's script sets them on someone. A copy of one of those placed anywhere else stands still.

**What shape is it?** A model fitted onto a shipped creature moves with that creature's animations, so a humanoid
suits a humanoid and a four-legged beast a wolf or a bear. A shape no shipped creature has (a serpent, something with
wings) needs its own skeleton and animations (step 7).

## 2. Get a model

Any 3D model you can export as glTF (`.glb` or `.gltf`): one you made, one you downloaded, or one generated from a
picture. What makes it fit in:

- **One mesh.** Join the parts into one object before exporting.
- **A shipped creature's pose and shape**, if you want it to use that creature's animations. A biped standing in a
  T-pose suits the humanoids; the fit moves limbs onto bones, it doesn't repose them.
- **A few thousand triangles at most**, and one texture. [character-art-guide.md](character-art-guide.md) has the
  numbers from every shipped model.
- **A PNG texture.** A JPEG can't be read; save it as PNG.
- **Big shapes of light and dark.** At game size a creature is about 50 pixels tall. A dark back and a pale throat,
  bands, a light face and bright eyes survive; fine detail doesn't.

A generated mesh (from an image-to-3D tool) is usually a cracked shell with its texture in crumbs. `rebake.py`
rebuilds it at a shipped creature's triangle count, with its texture in a few big pieces graded to that creature's
colours (needs Blender):

    python rebake.py ghoul.glb ghoul_rebaked.gltf --like "Characters/Monsters/Undead/Ghoul Male"

**Exporting from Blender:** File > Export > glTF 2.0. Keep **+Y Up** ticked for a plain mesh; untick it for a model
you animated in a Blender kit (step 7).

## 3. Import it

Press **Import a model...** at the top of the editor.

1. Choose the file, say which way is up, and name it. Press **Check it**.
2. The editor compares its shape with every shipped skeleton and says what it will do:

   | It says | What happens |
   |---|---|
   | It fits the skeleton of X | It goes onto X's skeleton and moves with X's animations. |
   | It fits once some parts are longer or shorter | The same, after stretching X's skeleton to match. |
   | Some of its limbs have no bones | Bones are added for them (a tail, wings); they sway in every animation. |
   | Its shape matches no skeleton well | It can still be fitted to the nearest; check the animations in the preview. |
   | It brings its own skeleton and animations | It's built as it is (step 7 makes such a file). |

   It suggests a creature some enemy already uses, so the result can be worn. You can change **Build it on** (pick a
   **(shoots)** creature for an archer), set **Size** against that creature (1 is as tall), and choose the
   **Texture**: the model's own, the creature's, or a PNG. **Details** shows the full shape report.
3. Press **Build it into my mod** (up to two minutes). A file wound inside out is refused first: its faces point
   inward and the game would draw it dark and hollow. In Blender, select all in Edit Mode, use Mesh > Normals >
   Recalculate Outside, and export again.
4. The editor lists the creatures that can wear the new model, with the one to copy first. For an archer it names
   the shooter to copy. Pick one and press **Make a new enemy from it**: you get a copy of that creature, with its
   own stats, wearing the new model.

The model is saved as `Characters/Monsters/Imported/<name>`.

## 4. Check its art

The import offers an art check (about a minute, needs Blender). It renders your creature beside the one it was built
on and the shipped models nearest on the art measures, as the player sees them and up close, and lists what stands
out. Ask:

- Can you tell what it is, and which way it faces?
- Do its light and colour sit with the others?
- Is anything at the edge of what the game ships (triangles, texture size, brightness)?

**Open the full report** says what to change for each "no". Fix it before going on. A creature that works in the game
can still look out of place: the first serpent fought fine and was murky, eyeless and wound inside out
([art-check.md](art-check.md)).

## 5. Make it an enemy

The copy starts with the stats, attacks, sounds and behaviour of the creature it came from. Change what you want on
the cards, then press **Save into my mod**.

- **Basics:** its name (the combat log uses it), its level, and the **experience a kill pays**. The creature's file
  names a second number in its death action, but the game pays this one: a Grey Wolf paid 39, its own value, not the
  250 in its death action. Check the **Fights** line here.
- **Stats:** hit points, armour class, resistances (a minus number is a weakness), skills and attributes. Many
  creatures share their stats with others (the Gray Wolf's are also the Horse's); the editor gives yours its own copy
  before the first change, so the original never changes.
- **Attacks:** each attack's damage type, range and reach, and strike effects (a chance of extra damage on a hit). An
  archer's or caster's damage comes from its arrow or spell item, which the card names; change that in the item
  editor (tick "Also show creature weapons").
- **Behaviour:** who it attacks and from how far, how far it chases, whether it answers calls for help, and its
  attack style. Styles that crash the game are refused.
- **Drops:** what it leaves when the player kills it, from the game's 66 shared drop recipes.

## 6. Give it its own sounds

A creature's sounds come from two places, and the Sounds card shows both.

**From its file:** what it plays when hurt and while it's active (barks). **Play** plays one, **Change...** picks from
the game's 1,436 sounds, and **Import...** uses a sound of your own.

**From its model:** most of what you hear. Each animation plays its own sounds (a bite, a fidget growl, a howl), and
the model plays a death cry. A shipped model's animations are shared by every creature that wears it, so first press
**Give it its own animations...**. That copies the model and its animations into your mod and puts your creature in
the copy. Then each sound gets **Change...** and **Import...**. These write straight into your mod, so undo doesn't
reach them.

**Your own sound files** must be Ogg Vorbis, as every sound the game ships is. In Audacity: File > Export Audio, Ogg
Vorbis. A WAV, MP3, FLAC or Opus file is refused. Use 44,100 Hz (or 22,050), and keep it short: most creature sounds
last about a second, and anything over 4 seconds is warned about.

Proven in game: a wolf given its own sounds clucked when hit, clucked on every bite and screamed when it died.

## 7. Animations

What you can do depends on whether the model has animations of its own. A fitted model moves with the animations of
the creature it was built on, shared with every creature that wears them. **Give it its own animations...** (Sounds
card) copies them into your mod, and then everything below works on it.

### When the blow lands

**Strike timing...** on the Model card sets when each strike, launch and sound fires, as a share of its animation, so
the hit lands on the frame where the blow does.

### A new animation for a model

**Add an animation...** on the Model card adds one the model doesn't have, from a glTF file. The name decides who
plays it:

- **`Attack02` beside `Attack01`:** it joins the attacks the creature already makes, picked at random, with no other
  change. Proven: the test wolf bit normally on some bites and spun round clucking on others.
- **Any other name (`Roar`, `Taunt`):** nothing plays it until you say when. Use one of the two buttons below.

The new animation starts with the strikes and sounds of the one it's **like** (`Attack01` for `Attack02`); change
them with Strike timing and the Sounds card.

### Playing an animation it never used

The Model card lists the model's animations that nothing plays: the shipped wolves have a `Howl` no wolf ever uses.

- **Play one after attacks...:** now and then after an attack it stops, plays it, and fights on. You pick how often
  (1 in 4, say). Proven: the wolf howled after about one bite in three and kept attacking.
- **Play one when it first sees someone...:** it plays it once as it notices each new enemy, then fights. Proven: the
  wolf howled once on sight, then attacked.

**Stop** beside either takes it off.

### Making the animations in Blender

1. Press **Make a Blender kit...** on the Model card. The table lists the creature's animations, their lengths, and
   the frame where each STRIKE, LAUNCH or sound fires.
2. Start from **your own rigged model** (a `.glb` that stands up in Blender, facing -Y, with its root bone called
   `Bip01`), or from the creature's own skeleton and animations. Press **Make it...**, save, and **Open it in
   Blender**.
3. Each action in the file is one animation, already named and the right length, with a marker on each frame where
   something fires (Action Editor, View > Show Pose Markers). Make the blow land on STRIKE. Animations marked "loops"
   should end where they start. For a new animation, duplicate an action and rename it.
4. Export: File > Export > glTF 2.0, **+Y Up unticked**, animation mode **Actions**.
5. For a whole creature with its own skeleton, import that file (step 3): it's checked, and you're told if an
   animation is missing, the root isn't `Bip01`, a bone the creature needs to launch from is missing, or it was
   exported lying down. For one new animation, use **Add an animation...** and pick it from the file.

## 8. Try it in the game

1. Press **Spawn it in the game...**. This adds a **Summon:** reply to a test menu in your mod.
2. Press **Install my mod in the game**.
3. In the game, talk to **Raymundo the Bowyer** (the bow seller in the Barcelona Gate District). Choose **[TEST] Show
   me the items I am testing.**, then **Summon: <name>**. It appears beside you, ready to fight. Any save works.

Watch for:

- it appears as your model, not the game's GRANNY MODEL placeholder;
- it walks to you and attacks, and the combat log names it and shows its damage;
- its sounds and any new animations play;
- killing it pays the experience you set.

To watch its attacks for longer, give it a lot of hit points while you test, and set them back afterwards. A save
keeps its own copy of creatures it has already spawned, so changes reach new summons and spawns only.

## 9. Put it in the world

Place it with the map editor (`mapedit.py`):

1. Copy the map you want it in into your mod, under the same path (`files/Levels/...`), and open it there. If another
   enabled mod already changes that map, copy that mod's version instead, or yours replaces its changes.
2. Choose **Edit > Add Creature Spawner...**. Your mod's creatures are listed first. Pick yours, how many it makes,
   and its spread, and press OK. One tier up to party strength 60 meets every party. A creature with Tough and Super
   versions can have a tier each, as the shipped spawners do.
3. The spawner lands at the centre of the view. Drag it where you want it, and save. The map is added to your mod's
   file list, so the install takes it.

You can also put your creature into a shipped spawner with **Edit spawner...**. **Where it appears** in the enemy
editor then lists the map.

A new spawner only appears in a save that has never visited its map, because the save keeps a visited map's state.
Test it by entering the map for the first time, from an earlier save or a new game.

## 10. Share it

1. Take the test menu out with **Test menu...** at the top of the editor.
2. Install the mod once more and check the creature in the world, from a save that hasn't visited the map.
3. Share your mod's folder: `mod.json` lists every file it adds, and players install it with the mod manager.

A generated model carries its generator's licence. FLUX.1-schnell (Apache 2.0) and TRELLIS (MIT), used for the
ghoul, both allow it. Check the licence of any model or sound you downloaded.

## Before you share: a checklist

- [ ] The **Fights** line says it fights the player.
- [ ] The art check: you can tell what it is at game size, and its colour sits with its neighbours.
- [ ] Summoned, it appears as your model, attacks, and its damage shows in the combat log.
- [ ] Its sounds are its own, if you changed them, and play in the game.
- [ ] Each blow lands when the animation strikes.
- [ ] Killing it pays the experience you set.
- [ ] Its spawner appears on a first visit to the map.
- [ ] The test menu is gone, and any downloaded model or sound allows sharing.

## Worked example: the grave ghoul

1. **Picture:** a text-to-image model (FLUX.1-schnell) asked for a ghoul standing in a T-pose, front view.
2. **Mesh:** an image-to-3D model (TRELLIS) made a textured mesh from it; `rebake.py` rebuilt it at the Ghoul Male's
   size.
3. **Import:** "It fits the skeleton of Lava Troll". Texture: the model's own.
4. **Enemy:** made from the Lava Troll, so it kept the troll's fire attacks and smoke.
5. **In game** (2026-12-26): it walked up as the ghoul and killed the player in four hits of fire (12, 6, 7, 9).

**The same ghoul as an archer.** Built on Thug03Bow (marked "(shoots)") and made from Theif3 Bow, it came out holding
the thief's bow and shot the player from range (2026-12-27): "Ghoul Archer hit Antonio Gula for 5 (5 Piercing
Damage)", from 30 hit points to 5 in 25 seconds. Made first from Sewer Theif3 Bow, a copy of the sewer thieves, it
stood beside Raymundo and never drew. The **Fights** line exists because of it. Given its own animations afterwards,
it still drew and shot.

## Worked example: the serpent

1. **Rig:** a snake with a 19-bone skeleton (a tail of eight, a neck of five, a head and a jaw) and a texture with its
   head painted apart from its body. This one was made in code (`examples/serpent/build_serpent.py`); an artist would
   make it in Blender.
2. **Kit:** **Make a Blender kit...** on the Ghoul Male, starting from the serpent's rig. Every action was animated for
   a snake: a sway at rest, waves down the body to move, a strike that draws the neck back into an S and throws the
   head forward with the jaw open on STRIKE, a roll onto its side to die (`examples/serpent/animate_kit.py`).
3. **Import:** "It brings its own skeleton and animations", built on the Ghoul Male. Its bite lands later than the
   Ghoul's, so **Strike timing...** moved that strike from 28% to 55%.
4. **Enemy:** made from the Ghoul Male, so it kept the ghoul's diseased bite.
5. **In game** (2026-12-26): it came out beside the player, faced them, and killed them in three strikes (6, 5, 6).
6. **In the world** (2026-12-26): a spawner placed in the Crossroads with **Add Creature Spawner**. Walking in from a
   save that had never been there, the player met it and was killed, and it went on to fight Fang, the wolf who waits
   there.

**It worked, and it didn't fit in.** The first serpent never had its art checked. Checked afterwards it was murky and
grey on screen, three times the triangles, one flat olive with no eyes, and its strike nodded its head into the
ground. Its triangles were wound inside out, so the game drew it dark whatever its texture. The rebuilt one (640
triangles, dark saddles with pale rims, a pale throat, amber eyes) reads in the game. The art check and the
inside-out refusal exist because of it.

## Worked example: the sound test wolf

Made from the Gray Wolf, with 500 hit points so it lived long enough to watch (2026-12-27).

1. **Sounds:** its hurt sound imported (a chicken's cluck). Then **Give it its own animations...**, and its bites set
   to the cluck and its death cry to a scream. In game it clucked when hit and on every bite, and screamed when it died.
2. **A second attack:** **Add an animation...** with `Attack02`, a bite with a full turn added, clucking. With no other
   change it bit normally on some bites and spun round clucking on others.
3. **An unused animation:** the wolf's model has a `Howl` no wolf plays. With **Play one after attacks...** at 1 in 3,
   it howled now and then between bites and kept fighting. Moved to **Play one when it first sees someone...**, it
   howled once as it noticed the player, then attacked.
4. **An animation made in Blender:** a kit for its model, the Howl action duplicated as `Roar` with a rear-up keyed
   on top, exported with Blender's glTF exporter (+Y Up unticked, Actions), and added with **Add an animation...**
   like Howl. Set to play on sight, it reared up and howled once, then attacked. The keying was done by
   `examples/wolf_roar/roar_blender.py`; by hand it is a rotation keyed on the root bone in the Action Editor.

## What can't be done

- **New kinds of behaviour.** It uses the game's own attack and AI setups: there is no fleeing, calling for help or
  using items, and the game never runs the retreat setting.
- **A shot from a bone the model lacks.** An archer or caster needs the bone its shots leave from; a model with its
  own skeleton (a serpent) may not have one, and the editor won't put a shooter on it.
- **Size for one creature.** Size belongs to the model, so every creature on it changes. Make a model of its own
  instead.
- **Reaching an existing save's spawned creatures.** A save keeps its own copy of them.

## When something goes wrong

| What you see | Why, and what to do |
|---|---|
| It stands still and never attacks | Its **Fights** line says it attacks only what a script names, or nothing. You copied a creature such as a sewer thief. Make the enemy again from one that fights the player; for an archer, the one the wizard names. |
| "No creature can wear it" after building | It was built on a creature no enemy uses, or one whose animations no enemy calls. Build it on the suggested creature. |
| GRANNY MODEL in the game where your creature should be | The creature asks for an animation the model doesn't have. Change the model with the editor, which checks this, or make the enemy from a creature that uses the model you built on. |
| "It is lying down" on import | It was exported with +Y Up ticked. Export again with it unticked. |
| "Its own texture ... can't be read" | The texture is a JPEG. Save it as PNG and choose it under Texture. |
| "It is inside out" on import | In Blender, select all in Edit Mode, Mesh > Normals > Recalculate Outside, and export again. |
| It looks much darker than in Blender | The game lights models less than Blender's preview: brighten the texture and check its art again. |
| It's hard to tell what it is at game size | Paint big masses (a dark back and a pale throat, bands, a light face) and bright eyes, and check its art again. |
| A long creature's tail seems to stand up | The camera looks down at an angle, so a tail pointing away rises up the screen. Its shadow on the ground tells you. |
| The hit lands before or after the blow | Move it with **Strike timing...**, or put the blow on the kit's STRIKE marker. |
| It wears another creature's head, gloves or boots | A fitted model keeps the other parts of the creature it's built on. Build it on a creature with one mesh. |
| Your sound is refused | It isn't Ogg Vorbis. Export it from Audacity as Ogg Vorbis. |
| You still hear the old sounds | Most come from its model. Press **Give it its own animations...** and change them under **From its model**. |
| Change... and Import... are missing under From its model | The model is shared. Press **Give it its own animations...** first. |
| Add an animation is greyed out | The model's animations are shared. Press **Give it its own animations...** first. |
| A new animation never plays | Only `Attack02`-style names join on their own. For any other name use **Play one after attacks...** or **Play one when it first sees someone...**. |
| The summon shows nothing | Test menus made before 2026-12-26 could place a summon out of sight. Remove the summon with **Test menu...** and add it again. |
| An existing save doesn't show your changes | A save keeps its own copy of creatures already spawned. New spawns and summons use your changes. |

## Where to read more

- [enemy-editor.md](enemy-editor.md): every card and button in the editor.
- [adding-a-new-character.md](adding-a-new-character.md): the command-line tools, Recipes A to G.
- [route-check.md](route-check.md): how the import decides which skeleton a model fits.
- [character-art-guide.md](character-art-guide.md) and [art-check.md](art-check.md): whether art will look at home.
