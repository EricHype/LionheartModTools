# Bot QA: planning, judging and reporting an unattended run

The play bot (`playbot.py`, `bot_qa.py`) can walk a set of QA rows overnight and leave a save behind for each stage.
This is how such a run is planned, how a result is judged, and how it is reported. It came out of the Fixt 0.99.61
crypt QA (2026-12-10), which found a real defect but also reported one my own save reader invented, left another
undiagnosed with the answer sitting in a save, and found out mid-run which rows the bot could never judge.

## Before the run: sort every row

Give each row one of four classes, and for the first two name the evidence that decides it **before** the run:

| Class | Meaning | Evidence |
|---|---|---|
| **Save** | The bot can drive it and the save proves it | a flag (`savequery.py flags`), a creature's state (`state`, `specs`), a position, or a combat-log line (`log`) |
| **Shot** | The bot can reach it; a screenshot proves it | the node text, an icon, a reply count (`playbot.replies`) |
| **Needs** | The bot cannot drive it yet | name the missing capability |
| **You** | Only a person can judge it | colour, feel, timing, sound |

Rows classed **You** go straight to the report as "needs you". The bot does not spend the night on them. A row with no
nameable evidence is not ready to automate: rewrite the row or class it **You**.

### Worked example: Fixt's crypt rows (qa.md CK)

| Row | Class | Evidence |
|---|---|---|
| CK1, CK2, CK5 | Save + Shot | `Fixt door stopped you` / `Fixt door warned you` on; the node's text in a shot |
| CK3, CK4 | Save | `knights are frickin pissed at player` on; a door knight's `valid targets` include Player; the "To arms!" line in the log |
| CK6 | Save | after Escape, a second save shows the player moved |
| CK7 | Save | no `Fixt door stopped you` after the walk |
| CK8 | Save | the hostility flag; `specs` for every knight group shows only GetCloseThenTriggerAndFight; a plain click puts "Claude Villain hit Undead Templar" in the log |
| CK9 | Needs | killing Jehanne (a hard-to-kill player still has to win the fight) |
| CK10 | You | needs Jehanne in the party |
| CK11 | Save | `Fixt oath honoured` on; the oath line in the log; a click's balloon in the log |
| CK12, CK15, CK24b | Save | `bot_qa.py attack` (holds K): "Claude Villain missed/hit X" in the log; the oath or truce flag flips; the target's category gains Enemy |
| CK13 | Save | the herald's position equal in saves a minute apart |
| CK14, CK16 | Save | `touch`: the Gangler alive (CK14) or gone with a hit on the player (CK16) |
| CK17, CK18 | Save + You | the captain's position; its colours and size from a brightened shot (`playbot.brighten`) |
| CK18's fight, CK20 | Needs | killing a captain |
| CK19 | Save | the Bonecaller's position |
| CK21, CK25 | You | colours; "no extra wait you would notice" |
| CK22, CK23 | Save | in the joined log, the herald's arrival comes after the party's last blow, within about four seconds |
| CK24 | Save | `Fixt undead truce` on 12 s after accepting; no "You struck" line |
| CK26, CK27 | Shot | each node's text and icons |

## During the run

* **Memory.** `playbot.run` refuses to start under 3 GB free (`MIN_FREE_MB`) and logs why. A run that started short was
  killed by Windows mid-test. If it refuses, say so in the report rather than retrying all night.
* **Checkpoints.** Every stage ends in a named save. Names are lowercase (Windows writes them that way whatever is
  typed), and `playbot.save` never overwrites one: a taken name gets `v2`, and the log names the file it used. Letters and digits only: the game drops a typed `-`.
* **Dump the suspect before moving on.** When anything misbehaves, run `bot_qa.suspect(save, name, tag)`, or
  `python savequery.py state SAVE NAME`, before the next stage. It logs the creature's targets, categories, live
  specifiers, what is marked for deletion, its touch ovals, and who hit the player. The Bonewright "attacking under the
  truce" was a burning oval with no flag check. The save said so all night, and nobody read it until the morning.

## Judging a result: try to disprove it first

A failure goes in the report as one of two kinds:

* **Confirmed:** two independent kinds of evidence agree (the save's state and the log, or the save and a shot), and
  you have asked "what would make this wrong?" and checked it.
* **Suspected:** anything less. Say what would confirm it.

Questions that would have caught the false alarm of 2026-12-10:

* Is the reader right? A save keeps a removed AI, marked `Marked For Deletion=1`, until the creature next updates, so
  an off-screen knight still listed the talk specifier it had lost. `savequery` skips marked AIs; a one-off script did not.
* Is the log read in order and whole? It is oldest first, and one message wraps over several lines. Use
  `savequery.combat_log`, which joins them.
* Is a missing line "never printed"? No. A save keeps only the last 300 raw log lines, and a full log does not
  only lose its oldest: `qaforcek` (2026-12-11) had lost `qamc4`'s newest lines and kept older ones. The log can
  prove a line printed, never that it did not; for that, take a shot. Compare logs with `savequery.new_messages`,
  not by slicing at the old length. `bot_qa.py attack` saves right after the first blow that lands for this reason.
* Is a missing field "off"? A save omits fields left at their default: `Active=` when on, `Triggered By Players` when 0.
* Is the save from when you think? Check the player's position and the flags in the report line before judging.

## The report

1. A table of every row: pass, fail (confirmed), fail (suspected), or not run, with the save and the evidence named.
2. Each confirmed defect with its cause and a proposed fix; each suspected one with what would confirm it.
3. The rows that need a person, and the capabilities the **Needs** rows are waiting for.
4. What the run left behind: saves, screenshots, and uncommitted tool changes.
5. For every defect: what automated check would have caught it.
