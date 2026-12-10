# Setting up the garage

Do this after you have made the GitHub organisation (Team plan). Five steps, about ten minutes.
The `.cmd` files named below are in the folder `cloud-local`, next to this folder. Double-click them.

## 1. Write down the organisation's name

Put the name, and nothing else, into the file `garage-org.txt` in the jobs "flags" folder.

## 2. Check that nothing can cost money

On github.com open your organisation, then **Settings > Billing and licensing > Budgets and alerts**.
There should be an **Actions** budget of **$0** with **Stop usage when budget limit is reached** switched on.
If there is none, make it. The only thing you pay for is the Team seat: this repository is public and uses
only standard runners, which are free.

## 3. Put the garage on GitHub

Open a terminal once and type `gh auth refresh -s workflow` (it lets the PC upload the test recipes).
The GitHub account the PC is signed in with must be an owner of the organisation.
Then double-click `init.cmd`. It creates the public repository `garage` in your organisation.
If it says "not now", Wuber's own tests are running: try again a little later.

## 4. Run the separation test

Double-click `separation-test.cmd`. It starts 25 empty three-minute jobs and watches Wuber at the same time.
The last line should say **PASS, separate pools**. For the full proof, run it while a Wuber pull request is testing.

## 5. Start it

The garage is paused. Say **"resume garage"** in the chat (that removes the pause), then double-click `start.cmd`.
A small minimised window opens. `check.cmd` shows whether it is paused, whether Wuber's tests are busy
(the garage waits while they are), and which coding agent it found: Pi first, Claude if Pi fails.

## If it stops by itself

Look in the jobs "flags" folder.

- `garage-quota.flag`: the monthly allowance of Pi's Google plan is used up (or it stayed limited through 5 retries,
  one a minute). It does not switch to Claude. Start it again when the allowance is back.
- `garage-relogin.flag`: Pi's sign-in expired. Open Pi, run `/login`, then double-click `start.cmd`.

## Stopping

Say **"pause garage"** in the chat, or make an empty file called `evolve-stop.flag` in the jobs "flags" folder.
The loop stops within a quarter of a minute (after the coding agent finishes, if it is writing).
Tests already running on GitHub finish by themselves; they are free.

## Turning it all off

1. Stop it (above).
2. On github.com: the `garage` repository, **Settings > Actions > General > Disable actions**.
3. To stop paying: organisation **Settings > Billing and licensing**, move the organisation to the Free plan,
   or delete the organisation. Nothing in Wuber depends on it.
