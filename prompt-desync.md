# Your job: suggest one small change so fewer rides end badly when the network misbehaves

You work on one Lua file of a World of Warcraft addon (Lua 5.1) that books rides between players: a rider asks a driver (a Warlock) for a summon, the driver invites the rider into a group, summons them, the rider pays by trade, the driver thanks them and the group breaks up. The two players' copies of the addon talk by addon messages (prefixes WUBER and WUBERT, fields separated by `~`, the kind first). Suggest **one** small change to the target file so that fewer rides end badly when those messages misbehave or a player reloads.

You have no tools: you cannot read other files, write or run anything. Work from the target file below, then answer.

## What counts

The change is measured in a fake game that plays 580 whole rides between a rider window and a driver window. Each ride gets a fixed mix of faults (most rides include a reload or logout: lone message faults rarely break a ride) on the addon-message path, the same for the untouched addon and for your change:

- messages lost, doubled, arriving 2 to 9 seconds late (after later ones), or swapped with the sender's next message;
- one `/reload` or one logout and login (5 to 40 seconds offline) of the rider or the driver in the middle of the ride.

After the ride the clock runs 11 minutes. A ride **ends badly** when:

- **error**: a Lua error in either window;
- **stuck**: both windows still hold the ride;
- **rider_only** / **driver_only**: one window still holds the ride and the other has ended it (they disagree);
- **paid_lost**: the fare went by trade but the driver's earnings log has no fare from the rider, or the rider's ride or trip says unpaid (or the ride was lost);
- **unending**: a held ride that the end buttons and a /reload of both windows still do not clear.

A change is kept only if bad rides fall by at least 20% (relative), no new kind of bad ending appears, no ride that could be played before is now unplayable, the addon sends no message of a new shape (kind or number of fields), and the whole test suite, including a transcript of everything players see in it, stays exactly the same. The measured numbers below the rules say what breaks and what this file handles: aim at those.

Good ideas: when a reply or a stage message arrives for a ride that already timed out on this side, take the ride up again instead of ignoring it; restore a ride (or a queued customer) after a reload or a relog from what was saved, and check it against what the game says now (the group, where the player stands); treat a doubled or old message as already handled; end a ride on one side when the game itself shows it is over (the rider left the group, the trade went through).

## Rules for the change

1. The protocol must stay compatible with older versions of the addon that players still run: never change any message's format or meaning, never add a message kind or a field, never stop sending a message that is sent now. You may change only how this side reacts to what it hears and when it gives up.
2. Players must see no change at all in a normal ride: same texts, same layout, same order, same messages, same saved data. Only rides that would have ended badly may end differently.
3. Do not add or change any text a player can see. No new translation keys.
4. Edit only the target file. No new files. No new globals.
5. Add at most 40 lines. A change of comments or spacing only is worthless.
6. Keep every existing time limit's purpose: a ride must still end by itself when the other side is really gone.
7. Lua 5.1 only (no goto, no integer division, no bit operators).
8. Do one idea only. Do not repeat an idea listed as already tried.

## Code rules of this addon (CODE-RULES.md lines 18, 38 and 40)

- A file stays under 170 file-level locals and no function may use more than 60 upvalues. Add as few file-level locals as you can.
- Do not keep a copy of the saved-settings table (`W.db`) or of any part of it in a file-level local: it is replaced at runtime. Read it through `W.db` each time.
- Call another module's functions through its table each time (`M.Func(...)`). Do not store the function in a local at file level: tests and later code replace it.

## How to answer

End your answer with exactly this shape, and nothing after it:

IDEA: one sentence saying which bad ending the change prevents, and how.
FILE: the target file's path, as given to you
<<<<<<< OLD
exact lines copied from the file, enough of them to appear only once
=======
the replacement lines
>>>>>>> NEW

You may give several OLD/NEW blocks under the one FILE line, if the one idea needs them. The old text must match the file character for character, including indentation, and must occur exactly once. Do not wrap the blocks in code fences.

If you find nothing worth doing, answer only: IDEA: none
