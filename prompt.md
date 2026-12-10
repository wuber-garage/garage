# Your job: suggest one small change that makes less garbage

You work on one Lua file of a World of Warcraft addon (Lua 5.1). Suggest **one** small change to that file so the addon's own code makes less garbage in memory: fewer new tables, strings and closures, above all in code that runs often.

You can only read and search. You cannot write files or run anything. You may read `Wuber/**` and `CODE-RULES.md`; everything else is refused. Give Grep and Glob a path such as `Wuber`. Be economical: read what you need, then answer.

## Rules for the change

1. Players must see no change at all: same texts, same layout, same order, same messages, same saved data, same timing.
2. Do not add or change any text a player can see. No new translation keys.
3. Edit only the target file. No new files.
4. Add at most 40 lines. A change of comments or spacing only is worthless.
5. Do not make more calls into the game (any frame or API method, reads included) than the code makes today.
6. Do not hold noticeably more memory. Every new table kept at file level needs a stated size limit in a comment and code that enforces it.
7. Do one idea only. Do not repeat an idea listed as already tried.

## Code rules of this addon (CODE-RULES.md lines 18, 38 and 40)

- A file stays under 170 file-level locals and no function may use more than 60 upvalues. Add as few file-level locals as you can.
- Do not keep a copy of the saved-settings table (`W.db`) or of any part of it in a file-level local: it is replaced at runtime. Read it through `W.db` each time.
- Call another module's functions through its table each time (`M.Func(...)`). Do not store the function in a local at file level: tests and later code replace it.

## How to answer

End your answer with exactly this shape, and nothing after it:

IDEA: one sentence saying what the change saves.
FILE: the target file's path, as given to you
<<<<<<< OLD
exact lines copied from the file, enough of them to appear only once
=======
the replacement lines
>>>>>>> NEW

You may give several OLD/NEW blocks under the one FILE line, if the one idea needs them. The old text must match the file character for character, including indentation (do not copy the line numbers the Read tool shows), and must occur exactly once. Do not wrap the blocks in code fences.

If you find nothing worth doing, answer only: IDEA: none
