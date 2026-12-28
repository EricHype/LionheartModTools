# The enemy editor

Making a whole new enemy? Start with [new-enemy-walkthrough.md](new-enemy-walkthrough.md), which takes one from a
picture to a fight in the game and points back here for the detail.

`enemyedit.py` lets you change Lionheart's creatures without opening the game's files. You
can change their stats, give them another creature's look, watch every animation their
model has, and make new creatures. Everything you save goes into your own mod.

## Starting it

Double-click **`Enemy Editor.bat`** in the LionheartModTools folder.

It shares everything with the item editor: the setup, the game folder, the backup of the
game's original files and your mod. If the item editor already opens, this opens straight
away. If not, the first run sets itself up as `Item Editor.bat` does (about 100 MB, once,
and it needs Python 3.9 or newer); see [the item editor's guide](item-editor.md#starting-it).

If the 3D view says this computer can't draw 3D inside the editor, everything else still
works; only the preview is missing. Updating the graphics driver usually fixes it.

If something goes wrong, the editor shows the error and saves a copy in
`%LOCALAPPDATA%\LionheartModTools\itemedit-error.log` (the same log the item editor
uses), which you can send to whoever helps you.

From a terminal, `python enemyedit.py` does the same, with `--game` and `--mod` to skip
the questions and `--open <creature file>` to open one creature.

## Finding a creature

The list on the left holds every creature, grouped as the game files group them:
Animals, Undead, Thugs, Toulouse and so on.

**Tough** and **Super** are separate creatures, not a setting. The game spawns them for
stronger parties: one wasp spawner, for example, makes a single Wasp for a weak party, 2-3
Wasp Tough for a stronger one and 3-4 Wasp Super for the strongest. So changing a Gray Wolf
doesn't change a Gray Wolf Tough.

## The preview

The 3D view shows the creature's model. Pick an animation below it and choose **Loop**,
the speed, or **Play again**. To look around:
- **Drag** to turn it, and **scroll** to zoom toward the spot under the mouse.
- **Right-drag** to slide the view (pan), or press **Pan** so a plain drag slides it.
- **Double-click** a part, such as the head or a weapon, to turn and zoom around that part.
- **Reset view** shows the whole creature again.

The first time a model is shown, the editor prepares it, which takes about six seconds.
After that it's instant.

## The cards

- **Basics:** the name the combat log uses, the level, and the experience a kill pays. A
  creature's file names two experience numbers, its own and one in its death action; the game
  pays its own. Kills logged in saves showed it: a Grey Wolf paid 39, its own value, not the
  250 in its death action, and six other kinds of kill matched the same way.
  **Fights** says what it attacks on sight. 398 of the 478 shipped creatures fight the player (all but 5 their companions too);
  21 (the sewer thieves and their dogs) fight only what the sewer quest's script sets them on, so a copy placed
  anywhere else stands still; 23 fight for the player; 36 (chickens and the like) never start a fight.
- **Stats:**
  - hit points, armour class, resistances (percentages; a minus number is a weakness) and
    skills;
  - the seven attributes;
  - **Add a resistance, stat or skill...** adds one the creature doesn't have.
- **Attacks:** for each of its attacks:
  - the damage type and range, and its reach;
  - strike effects: a chance on a hit to deal extra damage, at once or over time, built
    as the item editor builds them;
  - an archer's or caster's shots get their damage from an item (an arrow or projectile).
    The card names it, and the item editor changes it (tick "Also show creature weapons").
  - Strike effects on a creature's own attack haven't been checked in the game yet.
- **Behaviour:** the can editor's Combat AI panel:
  - who it attacks and from how far;
  - how far it chases;
  - whether it answers calls for help;
  - its attack style and distances.
  It refuses the three attack styles that crash the game. Retreat is shown greyed out,
  because the engine never runs it.
- **Drops:**
  - the drop recipes it uses when the player kills it, such as a gold pile at 1 in 2 or
    a spirit health drop. Each is one of the game's 66 shared recipes, shown with the
    line its author wrote. Change, remove or add them.
  - Items its death action makes directly (a wolf's pelt) are listed but not changed here.
  - A few creatures have no place in their death action for drops, and the editor says so
    instead of guessing.
- **Sounds:** what it plays when hurt, when it dies and while it's active. **Play** plays
  one; **Change...** picks from the game's 1,436 sounds and plays each as you pick.
  **Import...** uses a sound of your own: it copies the file into your mod under
  `Sounds/Imported/<mod id>/`, lists it in `mod.json`, sets the sound and plays it. Every
  sound the game ships is Ogg Vorbis, so the file must be too; a WAV, MP3, FLAC or Ogg Opus
  file is refused with how to export one from Audacity (File > Export Audio, Ogg Vorbis). A
  rate other than 44,100 or 22,050 Hz, or a sound over 4 seconds, is warned about: most
  creature sounds last about a second. Proven in game 2026-12-27: a wolf whose hurt sound
  was imported clucked like a chicken each time it was hit.
  **From its model** lists the sounds its model plays: each animation's (a bite, a fidget
  growl, a howl, with when in the animation it plays) and the model's death and activate
  sounds. On the wolf that is most of what you hear. A shipped model's animations are shared
  by every creature that wears it, so first press **Give it its own animations...**: for a
  shipped creature it copies the model and every animation into your mod (byte for byte;
  only the model's paths change) and the creature wears the copy; for a model you imported,
  it copies the animations and keeps the model's path. Then each sound has **Change...** and
  **Import...**. These write straight into your mod, like Strike timing, so undo doesn't
  reach them. Strike timing works on the copy too. When the game plays the activate sound
  hasn't been seen. Proven in game 2026-12-27: a wolf with its own animations clucked on
  every bite and screamed when it died, and the Ghoul Archer with its own animations still
  drew and shot.
- **Model:**
  - its model, its animations (click one to play it), and the animations this creature
    uses;
  - **Change the model...** lists every creature model, including ones your mod adds. It
    only lets you pick one that has every animation this creature uses: the game's unused
    Horse calls an attack its model doesn't have, and that kind of mismatch breaks a creature.
    An animation counts if its name is the one asked for, or that name and a number (`Attack`
    finds `Attack01`), not any longer name: `Attack` on `AttackOneHanded01` shows the game's
    GRANNY MODEL placeholder;
  - it also checks bones. A creature that casts or shoots names the bone its spell or arrow
    leaves from, usually `Bip01 R Hand`. A model with its own skeleton, such as a serpent,
    may not have one, so the editor won't put an archer on it. The halfway `... Rig` model
    `gr2_extend.py` leaves beside a new one is not listed.

**Shared stats.** Many creatures share their stats with others: the Gray Wolf's are also
the Horse's. Before your first stat change, the editor asks whether to give the creature
its own copy, so only it changes. **Give it its own stats** does the same at any time.

**Size** belongs to the model, not the creature, so it can't be changed for one creature.

## Making a new enemy

Press **Make a new enemy from this...** and give it a name. The copy gets its own stats
from the start, so changing it never changes the original. A new creature isn't in the
game until something spawns it.

## Importing a model

Press **Import a model...** at the top to bring in a model made elsewhere (generated, downloaded or made in
Blender), as a `.glb` or `.gltf` file:

1. Choose the file, say which way is up (Blender's usual glTF export is Y up), and name it. Press **Check it**.
2. The editor compares its shape with every shipped skeleton (`routecheck.py`) and says what it will do:
   - **fit:** it goes onto the skeleton of the creature it suits and moves with that creature's animations;
   - **stretched:** the same, after making some parts of that skeleton longer or shorter;
   - **new bones:** it has limbs no shipped skeleton has, such as a tail. Bones are added for them, and they sway in
     every animation;
   - **its own skeleton:** a file with a skeleton and animations is built as it is, on a creature whose animation
     names it shares, which supplies when each strike lands. **Make a Blender kit...** on the Model card makes the
     Blender file to animate it in (below).

   It suggests a creature that some enemy already uses, so the result can be worn. Creatures marked **(shoots)**,
   the archers and spitters on a two-legged skeleton, are offered whatever the mesh's shape: build on one for an
   enemy with a ranged attack, then make it from the creature the wizard names. **Build it on** picks another,
   and **Size** scales it against that creature (1 is as tall). **Texture** uses the model's own texture when the
   file has one (a PNG; save a JPEG as PNG first), keeps that creature's, or takes a PNG you choose. **Details**
   shows the full shape report.
3. Press **Build it into my mod**. It takes up to two minutes. A model wound inside out (its faces pointing inward,
   so the game draws it dark and hollow) is refused first, with how to fix it in Blender; one with some faces turned
   in is built with a warning. Every shipped body mesh has 98% or more of its triangles facing out; the first
   serpent had 0.7%.
4. The page then runs the **art check** (`artcheck.py`, which needs Blender): the new model beside the creature it
   was built on and the shipped models nearest on the art measures, at game size and up close, with what stands out
   and a link to the full report and its six questions. **Check its art again** reruns it. See
   [art-check.md](art-check.md).
5. The editor lists the creatures that can wear it: every animation and bone they use is on it. Pick one and press
   **Make a new enemy from it**. You get a copy of that creature, with its own stats, wearing the new model.

Proven in game 2026-12-26: the generated grave ghoul, imported this way, went onto the Lava Troll; a new enemy made
from the Lava Troll wearing it was summoned from the test menu and killed the player with the troll's fire attacks
(12, 6, 7, 9), drawn as the ghoul inside the troll's smoke. The serpent animated in a Blender kit, imported with its
own scale texture chosen under **Texture**, was summoned the same way and killed the player (6, 5, 6); it showed in
the serpent's olive rather than the Ghoul's dark banded skin it wore without one. That serpent passed in game and
did not fit in (see [art-check.md](art-check.md), "Second use"); the art check now runs on this page.

The model is saved under `Characters/Monsters/Imported/<name>`. A model with new bones or a stretched skeleton also
leaves a `<name> Rig` beside it, which the model list hides. The command-line tools behind it are in
`docs/adding-a-new-character.md` (Recipes F and G).

## Animating a model in Blender

**Make a Blender kit...** on the Model card makes a Blender file for animating a model that will be built on this
creature's model. It lists the animations that model has, their lengths and the frames where something fires (STRIKE
when a hit lands, LAUNCH when a spell or arrow leaves). Choose what to start from: the creature's own skeleton and
animations, or your own rigged model (`.glb` or `.gltf`, standing up, facing -Y). Then press **Make it...** and save
the file. It needs Blender 4.4 or later; the editor finds it in the usual place or asks you to.

In the file, each action is one animation, already named and the right length, with a marker on the frame where each
strike lands (the Action Editor shows them with View > Show Pose Markers). Animate, then export with File > Export >
glTF 2.0, **+Y Up unticked** and animation mode **Actions**, and bring it in with **Import a model...**. The import
checks the file first and says what's wrong if it can't be used: a missing animation, a root bone not called `Bip01`,
a bone the creatures need to launch from, or a model exported lying down. The command-line version is
`blender_kit.py` (`docs/adding-a-new-character.md`, Recipe F).

## Strike timing

**Strike timing...** on the Model card sets when each of a model's strikes, launches and sounds fires, as a share of
its animation, so the hit lands on the frame where your blow lands. The frame beside each is counted at 30 frames a
second, as in the Blender kit. Save writes the animations' timing files into your mod.

It is only for a model with animations of its own: one made in a Blender kit and imported, one with a new
skeleton, or one given its own with **Give it its own animations...** on the Sounds card. Otherwise the model moves
with animations shared by every creature that wears them, and the button is greyed out.


A strike placed after the animation's **Can Interrupt After** point is flagged: past it, something may cut the attack
off before the blow lands. Twelve shipped attacks strike that late (the Ghoul Male's Attack02 at 73% against 60%), so
it is allowed. Shipped strikes all fall between 20% and 89%.

Proven in game 2026-12-26: the kit serpent with its strikes moved (Attack01 from 28% to 55%, Attack02 from 73% to
45%) was summoned and killed the player in three hits (5, 6, 4), so the game reads the rewritten files. The bot's
frames are too far apart to time the blow itself.

## Add an animation

**Add an animation...** on the Model card gives a model an animation it doesn't have, such as a second attack. Give
it its own animations first (Sounds card). Make a Blender kit, add a new action in Blender (copy an existing one to
start from: Action Editor, the duplicate button beside the action's name), animate it, export as for the kit, and
choose the file. Pick which of its animations to add and its name.

The name decides who plays it. A creature calls an animation by its name, or its name plus a number, so an
`Attack02` beside `Attack01` joins the attacks a creature already makes: one that calls `Attack` picks between them
at random. A name nothing calls is only played by a creature set to call it. The new animation starts with the
strikes and sounds of the one it's **like** (`Attack01` for `Attack02`); change them afterwards with Strike timing and
the Sounds card.

Proven in game 2026-12-27: a wolf given an `Attack02` (its bite with a full turn added, and a chicken's cluck) spun
and clucked on some bites and bit normally on others, with no change to the wolf itself. And a `Roar` made in
Blender (its Howl duplicated in a kit, a rear-up keyed on top, exported with Blender's own glTF exporter) went in the
same way and played: set to play on sight, the wolf reared up and howled once, then attacked
(`examples/wolf_roar/roar_blender.py`).

The model's list of animations is a count followed by their paths in all 190 shipped models that have any, so a new
one is added to the end and the count goes up by one (`enemyedit_addanim.py`).

### Playing it after attacks

An animation under any other name, such as a `Roar` or a `Taunt`, is played only if the creature is set to play it.
The Model card lists the model's animations that nothing plays (the shipped wolves have a `Howl` no wolf ever uses).
**Play one after attacks...** picks one and how often: now and then after an attack, the creature stops, plays it,
and fights on. **Stop** beside it takes it off again.

This is how the Swordsman Dual casts a spell now and then: after each attack a creature can make a random choice
(its attack AI's Shoot Completed, used by 64 shipped creatures), and one of the choices plays an animation. Each
choice is equally likely. For a creature that makes no choice yet, the editor adds the animation and enough choices
that do nothing to give the odds you picked, so its attacks don't change. A creature that already makes one (mostly
picking its next attack, as spellcasters do) gets the animation as one more choice, so the odds are 1 in one more
than it had. A few creatures do something other than a random choice there, and the button is greyed out for them.

Proven in game 2026-12-27: a wolf set to howl after 1 in 3 attacks howled after some bites and kept attacking.

### Playing it when it first sees someone

**Play one when it first sees someone...** has the creature play an animation (a roar, a howl) each time it notices
someone new, then fight. **Stop** beside it takes it off. It is added as the first of the creature's transitions into
attacking, set to happen once per new target.

Never set a transition like this to happen every time it enters combat: playing the animation pauses the creature's AI,
which starts over afterwards and enters combat again, so it would roar forever and never fight. The editor only ever
uses once per new target. (Read in the game's code with Ghidra; `docs/engine-notes.md` in Lionheart Fixt has the
addresses.)

Proven in game 2026-12-27: the test wolf set to howl on sight howled once as it noticed the player, then attacked,
and didn't howl again.

## Where it appears

Beside the preview, **Where it appears** lists:
- the maps whose spawners make this creature, and the party strengths it's chosen for;
- anything else that creates it by name;
- its Tough or Super versions, each a separate creature.

Developer test maps are listed separately, because players never visit them. A new
creature shows "Nothing in the game spawns this creature" until you place it with the map
editor's **Edit > Add Creature Spawner...** ([new-enemy-walkthrough.md](new-enemy-walkthrough.md),
step 6).

## Spawning it in the game

Press **Spawn it in the game...**. The editor saves the creature if needed and adds a
**Summon:** reply to the test menu in your mod, the same menu the item editor uses:

1. Press **Install my mod in the game** at the top.
2. In the game, talk to **Raymundo the Bowyer**, the bow seller in the Barcelona Gate
   District.
3. Choose **[TEST] Show me the items I am testing.**, then **Summon: <name>**. It appears
   beside you, ready to fight.

It works on a save you already have. Summoning from a conversation uses the same action as
the developers' own "companion" cheat, but it hasn't been checked inside a conversation in
the game yet.

The test menu stays in your mod until you take it out with the **Test menu...** button at
the top. Take it out before you share the mod.

## Saving and testing

**Save into my mod** writes the creature (and its stats, if you changed them) into your
mod and runs the engine checks.

**A saved game keeps the creatures it has already spawned**, and each map's creatures from
your first visit. Your change shows on creatures spawned after you install the mod, and in
a new game.

## For maintainers

- `enemyedit_core.py` is the core: a creature is its can plus its race, and both round-trip
  byte-identically.
- `enemyedit_preview.py` holds the model cache, the localhost viewer server and the
  preview widget.
- `viewer/creature.html` is the three.js page.
- `enemyedit_reach.py` scans the maps' spawners for **Where it appears**.
- E0's findings, which these rest on, are in `docs/enemy-editor-e0.md`.
- The script for a first user trial is `docs/enemy-editor-trial.md`.
- Tests: `tests/test_enemyedit_core.py`, `tests/test_enemyedit_reach.py` and
  `tests/test_enemyedit_window.py`. The window
  tests run headless; the 3D view needs the real display, because WebGL loses its context
  under Qt's offscreen platform.
