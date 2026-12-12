# UI proposals (goal 5, ui-simple)

Kept changes of the visible goal. Each one is a PROPOSAL: it lowered the words players see on Wuber's screens, the
whole layout check (every window, size and language) found no new problem, the button and probe gates and the whole
test suite passed with the same counts. Where "tests to update" is not 0, that many tests failed on the change only
because they check the old wording (or a layout built on it): the page names each one and the text that ties it to
the change; every other test passed. Nothing here reaches Wuber without the maintainer's look: he approves them
in batches, and an approved one becomes an ordinary pull request (its listed tests are updated in it, and its new
English texts then go through Wuber's own translation step). Each line links its page: the idea, the numbers, the
texts before and after on the screens that changed, the tests to update, and the changed file (winners/).

| when (UTC) | id | file | idea | words | tests to update | page | look |
|---|---|---|---|---|---|---|---|
