# Test an app without a person

Read only the section you need.

## Test kit

A test kit is a folder, `testkit/`. With it, any agent can start the app, use it, and prove what happened. If the project has one, use it, and correct what is wrong in it. If it has none, get the app running first ("See it" in `guides.md`). Then make the kit from the commands that really worked.

Commit it with the project. In a hackathon, make only the start and stop commands and the journeys of the demo. In a repository that is not the user's, keep it in `.mstack/testkit/`, where git does not see it. Then use that path wherever this file says `testkit/`, and add `--map .mstack/testkit/features` to the check.

Look for what exists first: Playwright or Cypress files, seed scripts, a Makefile. Call those instead of writing new ones. Then make one executable script, `testkit/run`, in a language that the project already uses:

- `start` builds the real app and starts it on a free port, with a new data folder and test data. It waits until the app can be used, then prints the address. Ready means that a real page or command works, not that the port is open.
- `check` changes nothing. It answers three questions about this copy: is it the right version, is it healthy, and did this script start it?
- `stop` stops only what `start` started, by its saved process ID, never by name. It deletes that test data and keeps the evidence.

Two copies must be able to run at the same time. If they cannot, `start` must refuse when one is already running.

`testkit/README.md` is one page. It says how to start, drive, and stop the app, and which test logins to use. Evidence goes in `.mstack/sweep/`. Name the variable that holds a password, never the password. Never use real accounts or live payment keys.

Prove the kit before you rely on it: from a fresh worktree, start, check, do one journey, save its evidence, stop. Then make sure that the process is gone and the evidence is still there.

## Feature map

`testkit/features/` has one file for each thing that a user can do with the app. Find them in the routes, menus, commands, settings, and the README, not only in the code you changed. Each file says what the feature is for, every way to reach it, and then its journeys, one line each:

```markdown
# Cart

Reach it from the cart icon, or `/cart`.

- `cart-remove`: Show one category, then delete the second item. Proof: that item is gone, the others stay after a reload.
- `cart-empty`: Check out with nothing in the cart. Proof: a message, and no order in the database.

Watch out: the total updates half a second after the list.
```

The name in backquotes must be unique, and only journeys start with one. The proof is what a user or the database shows at the end, taken from what the app promises, not from what it does today. Cover the normal path, one likely mistake, and any two features that touch the same data. Name buttons by their visible text.

When a change adds, moves, or removes something that a user can do, change the map in the same commit. If the app and the map disagree, find out which one is wrong. Never make a journey easier so that it passes.

## Full test

Use this before a release or a demo, and for any request to test everything. In a hackathon, "everything" means the journeys of the demo.

1. Make sure that the map is complete: compare it with the routes, menus, and commands. Add what is missing, and commit that. Then make a fresh worktree at the new commit. If the kit is in `.mstack/testkit/`, there is nothing to commit, so copy that folder into the worktree.
2. Run the project's own tests, type checks, and lint rules.
3. Start the real build with `testkit/run start`: the one that users get, not the development server.
4. Drive every journey as a user does. For more than about ten, give each tester one group of features, and its own copy of the app. Give each tester the map, the kit, and the brief from `SKILL.md`. It saves one piece of evidence for each journey, and that evidence shows the end state. A script that calls the app's inside functions is not a journey.
5. Then let each tester try to break its group for a few minutes, in ways the map does not list. Run "Random input" at the same time.
6. Open the evidence yourself for each journey that passed. Look for what the tester did not mention: a wrong total, an error in the corner, a cut-off button.
7. Write `.mstack/sweep/results.md` and run the check:

```text
commit 3f2c1ab
PASS cart-remove | cart-remove.png
FAIL cart-empty | cart-empty.txt
SKIP cart-scan | needs a real barcode scanner
```

`python3 <this folder>/scripts/check_sweep.py .mstack/sweep/results.md`

Exit 0 means that every journey passed on this commit. Exit 1 lists what is not ready. Exit 2 means that the results do not fit this commit or this map. The script cannot see what a screenshot shows, so step 6 is the only check on that. Before you remove the worktree, copy its `.mstack/sweep/` to the user's folder.

Fix each failure through the loop in `SKILL.md`, one commit for each bug, and add a journey for each bug that the map did not cover. Then do the full test again on the new commit, all of it, until it exits 0. The five-round limit applies here too. Do not release on exit 1, unless the only lines left are `SKIP` and the user accepts them.

If a journey fails only sometimes, run it ten times and report how many failed. That is a bug in the app or in the kit. Running it again until it passes is not a fix.

## Random input

People test the cases they think of. These tools try thousands of others. They need a rule that must always hold. Examples: the shares add up to the total, a saved file loads the same again, no input crashes the app.

- **Python:** Hypothesis. **JavaScript or TypeScript:** fast-check. **Other languages:** look for a property-based testing library.
- **Web pages:** Bombadil clicks and types at random, and reports crashes, unhandled errors, and failed requests. It needs Chrome: `npx -y @antithesishq/bombadil browser test --headless --time-limit=2m <local address>`. Exit 2 means that it found something, and the output has a command that repeats it.

Take the rule from the README, the types, or the user's words. Run it only on your own copy with test data, because it really clicks Delete and Send. Turn each case that it finds into a normal test with that exact input, so it runs the same way each time. A run that finds nothing is a good sign, not a proof.
