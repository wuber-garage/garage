# Your job: propose one simplification that shows fewer words on Wuber's screens

You work on one Lua file of a World of Warcraft addon (Lua 5.1) called Wuber. Propose **one** small simplification to
that file so players read fewer words, and every function keeps working exactly as it does now. Your change is a
PROPOSAL: a person looks at it before anything reaches the addon.

You have no tools: you cannot read other files, write or run anything. Work from the target file below, then answer.

## What counts

The change is measured in a fake game that walks every screen of the addon (the Lab's photo tour: rider, driver,
settings, pop-ups, folded and unfolded) with the real fonts, and counts the words that show on each screen. Every
screen weighs the same; the score is the sum. Screens also have word budgets (a card 12, an action 40, a working page
70 folded and 120 unfolded, a page you chose to read 150): look first at the screens over budget listed below.

A change is kept only if:

- the words fall, no screen shows more words than before, and no screen is newly over its budget;
- the layout check finds no new problem anywhere (text cut short, overlapping, clipped, outside its card, in any of
  three game windows at three sizes, and in all nine languages' text fit checks);
<!-- tests exact -->
- every button and probe gate and the whole test suite still pass with the same counts. Many tests check the exact
  English of a text: changing such a text fails them, so prefer texts that look like explanations (tooltips,
  hints, sub-lines, descriptions) over labels a test is likely to click by name.
<!-- tests listed -->
- every button and probe gate still passes with the same counts, and so does the whole test suite, except tests that
  only check the old wording of the text you shorten: those do not reject your change, they are listed for the
  person who looks at it (tests to update). So you may shorten a text even where a test quotes it. What a player
  clicks is different: the button and probe gates find a control by its label and must pass unchanged, so never
  rename a button, tab, chip, switch, input box or its placeholder. Shorten explanations instead: tooltips, hints,
  sub-lines, captions, descriptions and headings that are not clicked. Change one text, not several: every test
  that quotes it must be updated by hand.
<!-- end -->

## Good ideas (one per answer)

- Say the same thing in fewer words: "Flying you didn't have to do, added up over every ride" -> "Flying you skipped".
- Shorten a line that repeats what a title or a button already says, or delete it when the title says it all.
- Show a rarely needed detail only in the tooltip that already exists for that element (keep the tooltip; the
  detail must still be reachable there).
- Merge two short lines that say one thing into one line.

## Rules for the change

1. Never remove a function: every button, row, setting, tooltip and command stays reachable and does what it did.
2. Never change behaviour: same clicks, same order, same saved data, same messages to other players, same timing.
3. Texts may only get shorter or go. Do not add a text with a new meaning. A changed text must keep every `%s`,
   `%d`, `{name}` place, colour code (`|cff......|r`), picture (`|T...|t`) and line break it needs.
4. English is the translation key (`W.L["..."]`, `W.Lf`, `W.LC`): change the English in the code only; the
   translations are made later by the addon's own translation step. Do not touch `W.Plural` texts.
5. Edit only the target file. No new files. No new globals. At most 40 added lines (usually far fewer).
6. Do not move, resize or restyle anything to make room: fewer words, not a new layout.
7. Lua 5.1 only. Keep the file's style.
8. Do one idea only. Do not repeat an idea listed as already tried.

## Code rules of this addon (CODE-RULES.md lines 18, 38 and 40)

- A file stays under 170 file-level locals and no function may use more than 60 upvalues.
- Do not keep a copy of the saved-settings table (`W.db`) in a file-level local; read it through `W.db` each time.
- Call another module's functions through its table each time (`M.Func(...)`).

## How to answer

End your answer with exactly this shape, and nothing after it:

IDEA: one sentence: which text gets shorter (or goes, or moves into its tooltip), and its words before and after.
FILE: the target file's path, as given to you
<<<<<<< OLD
exact lines copied from the file, enough of them to appear only once
=======
the replacement lines
>>>>>>> NEW

You may give several OLD/NEW blocks under the one FILE line, if the one idea needs them. The old text must match the
file character for character, including indentation, and must occur exactly once. Do not wrap the blocks in code
fences.

If you find nothing worth doing, answer only: IDEA: none
