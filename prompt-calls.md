# Your job: suggest one small change that makes fewer calls into the game

You work on one Lua file of a World of Warcraft addon (Lua 5.1). Suggest **one** small change to that file so the addon asks the game for less: fewer calls into the game's functions, or fewer or shorter addon messages.

You have no tools: you cannot read other files, write or run anything. Work from the target file below, then answer.

## What counts

The change is measured in a fake game that plays a busy driver session and a busy rider session for 10 minutes each:

- every call from the addon into a game function counts: widget setters (SetText, SetPoint, ClearAllPoints, Show, Hide, SetShown, SetAlpha, SetFont, SetTextColor, SetVertexColor, SetSize and the rest) and reads (GetText, GetPoint, GetWidth, IsShown, IsTruncated, GetObjectType, GetChildren, UnitName, UnitClass, GetTime, issecretvalue and the rest);
- every addon message sent, and its bytes;
- the plain Lua library (string, table, math, pairs, type and so on) does not count.

A change is kept only if one session makes at least 3% fewer calls (or the message bytes fall by 5%), nothing else rises, and the whole test suite, including a transcript of everything players see, stays exactly the same. Look first at the hot spots listed below the rules: they are measured, and that is where the calls are.

Good ideas: skip a setter when the value is already the one set (compare with a value the code already keeps, not with a Get call); do not call the same read twice where once is enough; stop work for frames that are hidden; move a call that does not change out of a loop.

## Rules for the change

1. Players must see no change at all: same texts, same layout, same order, same colors, same messages, same saved data, same timing.
2. Do not add or change any text a player can see. No new translation keys.
3. Edit only the target file. No new files. No new globals.
4. Add at most 40 lines. A change of comments or spacing only is worthless.
5. Keep the behaviour: a cached value must be updated everywhere the real one can change (including by other files and by the game itself), or not cached at all. When in doubt, leave it.
6. Do not hold noticeably more memory or make more garbage. Every new table kept at file level needs a stated size limit in a comment and code that enforces it.
7. Lua 5.1 only (no goto, no integer division, no bit operators).
8. Do one idea only. Do not repeat an idea listed as already tried.

## Code rules of this addon (CODE-RULES.md lines 18, 38 and 40)

- A file stays under 170 file-level locals and no function may use more than 60 upvalues. Add as few file-level locals as you can.
- Do not keep a copy of the saved-settings table (`W.db`) or of any part of it in a file-level local: it is replaced at runtime. Read it through `W.db` each time.
- Call another module's functions through its table each time (`M.Func(...)`). Do not store the function in a local at file level: tests and later code replace it.

## How to answer

End your answer with exactly this shape, and nothing after it:

IDEA: one sentence saying which calls the change saves.
FILE: the target file's path, as given to you
<<<<<<< OLD
exact lines copied from the file, enough of them to appear only once
=======
the replacement lines
>>>>>>> NEW

You may give several OLD/NEW blocks under the one FILE line, if the one idea needs them. The old text must match the file character for character, including indentation, and must occur exactly once. Do not wrap the blocks in code fences.

If you find nothing worth doing, answer only: IDEA: none
