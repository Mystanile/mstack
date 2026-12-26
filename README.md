# mstack

A skill (an instruction file for coding agents) that lets one agent finish a task without asking you a question at every step. It works in Claude Code, Codex, and T3 Code.

1. A strong model finds the cause and writes the code.
2. A model from another company reviews it.
3. A cheap model hunts edge cases. Whoever finds a bug writes the failing test for it.
4. The loop repeats until a full round reproduces nothing.

Two rules hold it together. If nobody can show a bug with a command, mstack drops it, and the final report says what was dropped and why. If a test still passes when you take its fix out, mstack rejects the test.

## Install

```sh
npx skills add Mystanile/mstack -g
```

Then ask for it by name:

> Use mstack. Totals are wrong when I buy more than one of something. Fix it.

In Codex, type `$mstack`. New Codex versions do not show skill descriptions to the model, so it does not start the skill without the name.

mstack works best in T3 Code, where one chat can hand work to models from several companies. The Codex sandbox blocks commits and other agent programs by default. There, mstack still fixes and proves the bug, but the outside review does not run unless you approve those commands. The report says so.

## Check that it understood you

The install also adds a second, very small skill. Type `/in-your-own-words` (`$in-your-own-words` in Codex) before a long or messy request. The agent says back what it thinks you want, changes nothing, and waits for your correction. mstack never starts it by itself.

## When it stops

mstack makes choices that you can undo, and lists them at the end. It stops only before an action that cannot be undone or that reaches other people. Examples are a force-push, a production deploy, deleted data, spent money, or a pull request to a repository that is not yours.

If your own `CLAUDE.md` or `AGENTS.md` tells the agent to wait for approval, the two instructions compete. Add this line there: `When mstack is active, its rules for when to stop replace the ones here.`

## Choose your models

mstack picks from the models you already have. To choose them yourself, create `~/.config/mstack/models.md`, with the best choice first on each line:

```text
builder: Claude Opus
reviewer: Gemini 4 Hydrogen (high), GPT-6-Luna (xhigh)
tester: GPT-6-Luna (medium), Claude Haiku
local: ollama run qwen3
```

The `local` line is optional. A plain local model only reads text, so it can suggest edge cases, but it cannot run them.

## The scripts

You can use the three scripts without the rest. They need Python 3.9 or later and git, on macOS or Linux. Each one has a `--help`.

### Does the test catch the bug?

```sh
python3 skills/mstack/scripts/prove_test.py -- npx vitest run src/auth.test.ts
```

It makes two temporary copies of your repository, one with the fix and one without. The test must pass in the first and fail in the second. The script does not edit your working folder. It links installed packages such as `node_modules` instead of copying them, so a test that writes there changes the originals, as in a normal run.

| Exit code | Meaning |
| --- | --- |
| 0 | Proven. Read the printed failure to make sure that it shows the bug. |
| 1 | The test passes without the fix, so the test or the fix is wrong. |
| 2 | The script cannot tell. The message says why. |

It cannot separate a test from a fix in the same file, which is common in Rust.

### What do the tests miss?

```sh
python3 skills/mstack/scripts/find_gaps.py src/price.py -- python3 -m unittest tests.test_price
```

It breaks the code one small piece at a time, in a temporary copy, and lists each break that the tests do not notice. Without a file name, it checks only the lines that your branch changed. Each break is one test run, so give it a fast test command. The broken code really runs, so do not use it on code that deletes files or reaches a live service, unless your tests use fakes for those parts.

### Are the quotes real?

```sh
python3 skills/mstack/scripts/check_quotes.py report.md
```

A cheap model can read a large codebase for you, but it can also invent things. mstack makes it quote the code for each claim. This script finds the quotes that are not in the code, and prints the real lines around the others.

## How well do the reviewers do?

Each model got the review brief from `SKILL.md` and code with one known bug. There were six real bugs from T3 Code, the set that ostack uses. A bug counts as caught only if the reviewer's own test fails on the buggy code and passes on the real fix. A script does the grading.

| Reviewer | Run 1 | Run 2 |
| --- | --- | --- |
| GPT-6-Luna (xhigh) | 2 of 6 | 2 of 6 |
| Claude Haiku 5.5 | 2 of 6 | 4 of 6 |
| Both together, as in a normal round | 3 of 6 | 5 of 6 |
| Claude Opus 5.6 | 5 of 6 | not run |

No reviewer wrote a test that passes on the code it complains about. Most of the other findings also fail on the real fix, so the script cannot say if they are bugs. The sample is small, from December 26, 2026, so expect other numbers when you run it again.

One round with cheaper reviewers misses bugs. That is why mstack repeats the loop, and why a risky change gets a last look from the strongest model.

To measure your own models, add them to `SEATS` in `evals/review.py`. This uses your own plan or credits, and needs Node 22.18 or later:

```sh
python3 evals/review.py my-results --seats luna-xhigh,haiku
```

## Safety

mstack is three text files and three scripts. Those three scripts use only the Python standard library and make no network calls. (`evals/review.py` is not part of the install. It downloads the test cases from GitHub and starts the models that you name.) Two of the three run the test command that you give them, with your permissions. Reviewers work in separate git worktrees. mstack tells agents not to turn off a sandbox, but instructions are not a guarantee, so keep your own permission settings on.

## Tests

```sh
python3 -m unittest discover -s tests
```

## Credits

The method comes from [pstack](https://github.com/cursor/plugins/tree/main/pstack) by [Lauren Tan](https://github.com/poteto): reproduce first, keep the change small, and let other models try to break it. The split between strong and cheap models, the idea of a script that runs new tests without the fix, and the ideas behind `find_gaps.py` and `check_quotes.py`, come from [ostack](https://github.com/omaribrahim6/ostack) by [Omar Ibrahim](https://github.com/omaribrahim6). The idea for `in-your-own-words` is the pstack skill of the same name. Both are MIT licensed. The text and code here are new.

If you want 22 playbooks and long unattended runs, use pstack. If you want the cheapest reviews, use ostack.
