# Overnight bot plan: the crypt, 0.99.63 to 0.99.66

Everything the play bot can test unattended in one night, against the Fixt 0.99.66 now in data.dat (playtest kit on).
Method and judging rules: [bot-qa.md](bot-qa.md). Status of the bot: [bot-qa-status.md](bot-qa-status.md).

**Nothing runs until you say so.** The harness stops a background run when memory runs short, so the whole plan runs as
one `bot_qa.batch("crypt66", ...)`: a stop resumes at the next unfinished row.

## Before the runs: four small additions (about an hour, no Fixt changes)

| Addition | Why | How |
|---|---|---|
| `tide(n)` order | the recovery rows need the tide moved without walking four crypts | the levers' own write: a permanent, accumulating modifier on `Crypt War Tide` |
| `kill_all()` order | "every knight and Jehanne dead" is a hunt the bot cannot do | `kill()` on the seven knight spawn names and Jehanne's, the names the line-break check counts |
| `weaken` in rounds | one pass left Sahar at 28 of 165, not 5 | the ladder three times, a second apart |
| a lever probe | TI1 and TI2 need a crypt switch clicked | `bot_qa.touch` or a click on the switch part; one probe run decides it |

The first run also checks its precondition: a map the save has not entered still carries the new
`Fixt Crypt Tide Report` call in the saved layer after the jump. If `beforefloor2` has entered a Misc Crypt, those
lever rows move to **Needs** and the tide rows run on `tide(n)` alone.

## The runs, most valuable first

All from `beforefloor2` (a level-19 Necromancer Wielder that has not entered the Doomed Plateau). About 12 minutes a run.

| # | Rows | Set-up | Bot step | Evidence (class) |
|---|---|---|---|---|
| 1 | **OB1-OB3** the oathbreaker, and the berserk question | truce, swear ("Keep your orders"), `near` the Bonecaller | `expose` + `weaken` in rounds, then the bot's own blows | log: the truce-over line, *"The Bonecaller falls, and the oath falls with it..."*, the standing line; save: `Fixt Oathbreaker`=1, sworn 0, tide one higher, journal state; **log lines with a dead attacker and a dead target settle whether berserk works** (Save) |
| 2 | **OB5, OB8** after the break | from run 1's save | `kill_all`; `kit_jump` to the Ante Chamber and stand 20 s | no line-broken line or XP, `Fixt Crypt Line Broken` unset; hits on the player from the chamber's dead (Save) |
| 3 | **OB9, TI3** forgiven, not trusted | from run 1's save | `kit_jump` to Retreat of Souls; talk to a garrison knight, pick a join reply; then the Garrison Camp commander's *"How does the line stand today?"* | shot of node 45's text; quest state `CRY1KNGT`; the commander's answer matches the journal (Shot + Save) |
| 4 | **OB11** no betrayal without a blow | sworn, `near` the Bonecaller | `kill()` order on it (script damage, no player blow) | no oath-broken line, still sworn. Script damage broke Sahar's truce, so this may fail on the bot's method rather than the build: dump the Bonecaller's state either way (Save) |
| 5 | **OB12, TI6** never sworn | truce, then refuse the Bonecaller | `weaken`, the bot's blow, walk away 400 px | claim knights spawn, *"...This ground is held."*, the standing line, tide +1 (Save) |
| 6 | **HO1-HO5, HO7** the Sergeant's duel | swear as master (*"I raise the dead too..."*, *"Then follow me."*), `near` the Sergeant | click it (shot of the challenge); *"Then I will put you on your knees."*; `weaken` in rounds | the kneel conversation opens on its own at 25% (shot); no *"You struck one of the dead"*; companions' targets cleared in the save (Shot + Save) |
| 7 | **HO3, HO8, HO9** bind one, destroy one | from run 6 at the kneel | bind the Sergeant; `near` the Bonewright, duel the same way, *"You end here."*, the bot's blows | the Sergeant targets the knights only; *"Both captains answer to you now..."* once (Save) |
| 8 | **HO10, TI12** the line breaks for the master | from run 7 | `kill_all` | *"The line breaks. The horde goes through the door behind you."* (mixed), `Fixt Crypt Line Broken`=2, 4,000 XP in the log, *The Doomed Line* finished (Save) |
| 9 | **HO11** a captain still undealt with | master, both captains untouched | `kill_all`, then duel and bind one, then the other | no break until the second captain is done (Save) |
| 10 | **HO12, HO13** the instrument | swear by the bargain, `near` the Sergeant | click it; then `kill_all` | the brush-off balloon in the log; *"...The Bonecaller owes you nothing."*, 2,000 XP, value 4 (Save) |
| 11 | **TI7, TI8** the recovery | truce not taken; `tide(-1)`, walk onto the Plateau (the slip); `tide(+2)`, leave and come back; leave and come back again | | the slip line; then the recovery line, `Fixt line recovered` on, breach dead now corpses, relief knights alive, and **no** hold line; the third visit adds nothing (Save) |
| 12 | **TI9** hold first | `tide(+1)`, walk on | | the hold line, no recovery line (Save) |
| 13 | **TI10** sworn, no recovery | swear (the slip), `tide(+4)`, come back | | no recovery line, `Fixt line recovered` off (Save) |
| 14 | **TI4, TI1, TI2** the standing lines | swear (TI4); the lever probe's result for TI1 and TI2 | | the standing line after each change, and the journal's state matching the tide (Save) |
| 15 | **HO15, HO16, OB13** regressions | truce only (HO15, HO16); a fresh character's save at Retreat of Souls (OB13) | click a captain; strike an ordinary dead; talk to a garrison knight | an ordinary dead line; the truce breaks as before; node 40 (Save + Shot) |

Then, if the night has room, the leftovers from bot-qa-status.md: DN16, DN7a and PK7 with a `near` order instead of the
walk-up; LT12's own run; and MA6 again with `weaken` in rounds, so the player's blow is the killing one.

About 15 runs plus the leftovers: five to six hours, inside one night.

## Not tonight

* **TI5, OB10** need a Templar character.
* **TI11** needs the Efreeti's quest chain finished.
* **HO14, OB6** are end slides: the game has to be finished.
* **HO6** needs a way out of a conversation without choosing; Escape does not close one when the bot presses it.
* **Yours, whatever the bot finds:** how it feels, whether the text is useful news or noise, the knights' difficulty, and
  whether the new lines sound like the game. Also whether berserk *looks* like berserk, even if the log says it works.

## In the morning

A table of every row above: pass, fail (confirmed), fail (suspected), or not run, each with the save and the evidence
named, as bot-qa.md asks. The berserk answer first, since no file can tell us, then any defect with its cause and a
proposed fix.
