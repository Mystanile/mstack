# mstack

A skill (an instruction file for coding agents) that lets an agent finish a coding task alone and prove that its fixes work. It runs in Claude Code, Codex and T3 Code.

1. A strong model finds the cause and writes the code.
2. A model from another company reviews it, and a cheaper model hunts edge cases.
3. Whoever finds a bug writes a failing test for it.
4. The loop repeats until a full round finds nothing that can be reproduced, for at most five rounds.

## Install

```sh
npx skills add Mystanile/mstack -g
```

Then ask for it by name:

> Use mstack. Totals are wrong when I buy more than one of something. Fix it.

In Codex, type `$mstack`. The Codex sandbox blocks the outside review unless you approve those commands.

## Bigger jobs

- **"Test everything before the demo."** Agents start the real app, use every feature, and save proof for each one. The first time, mstack adds a `testkit/` folder to your project: a script that starts and stops the app, and a list of its features. The next agent uses it again.
- **"Do all of these", with a list.** Each task gets its own agent, branch and review. It stops at "ready to merge", unless you allow merging for that list.
- **"Set up this new project."** Folders, strict types and lint rules that stop common agent mistakes.
- **"Keep a list of bad patterns" or "handle new bug reports."** These can run on a schedule, only if you ask. They use your plan while you are away. Strangers write bug reports, so read "Bug reports" in `skills/mstack/many.md` before you connect a public repository.

## Design decisions

- **A bug counts only if a command shows it.** Reviewers report many things that are not bugs. mstack drops what it cannot reproduce and lists it in the report.
- **A test counts only if it fails without the fix.** Agents often write tests that pass either way. `prove_test.py` runs the test with and without the fix, in two temporary copies of the repository.
- **The reviewer comes from another company.** A model is a poor judge of its own work.
- **It commits often.** Each step that works is one commit, and each finished feature is one pull request, in repositories that you own. It never makes empty commits, and it does not merge without your approval.
- **It stops only when it must.** It makes choices that you can undo and lists them at the end. It asks before a force-push, a deploy, deleted data, spent money or a message to other people.
- **"I tested everything" needs proof.** `check_sweep.py` fails if a feature has no result, or no evidence file of its own from this commit. It cannot see if a screenshot shows the right thing, so the agent must open it.
- **Cheap models must quote the code.** `check_quotes.py` finds quotes that are not in the files, because a model can invent them.

## Does the review work?

I gave each model six real bugs from T3 Code, one at a time. A catch counts only if the model's own test fails on the buggy code and passes on the real fix. A script does the grading.

| Reviewer | Run 1 | Run 2 |
| --- | --- | --- |
| GPT-6.3-Astra (medium) | 6 of 6 | 6 of 6 |
| GPT-6.2-Sol (high) | 6 of 6 | 5 of 6 |
| GPT-6.1-Terra (high) | 5 of 6 | 5 of 6 |
| Claude Opus 5.6 | 5 of 6 | not run |
| Claude Haiku 5.5 | 2 of 6 | 4 of 6 |
| GPT-6-Luna (xhigh) | 2 of 6 | 2 of 6 |

So the strongest model reviews, a middle model tests, and the cheapest one only reads. At OpenAI's credit prices, a review cost about 5.7 credits with Astra, 3.4 with Sol and 0.6 with Terra. Sol took almost three times as long as Astra.

The sample is small, from December 26 and 28, 2026, and a real change is harder to review than one file. That is why the loop repeats, and why a risky change gets a last look from a second strong model. `evals/review.py` runs it again with your own plan or credits.

## The scripts

They also work without the skill. They need Python 3.9 or later and git, on macOS or Linux, and use only the standard library. Each one has a `--help`.

```sh
# Does the test catch the bug?
python3 skills/mstack/scripts/prove_test.py -- npx vitest run src/auth.test.ts

# Which code do the tests not check?
python3 skills/mstack/scripts/find_gaps.py src/price.py -- python3 -m unittest tests.test_price

# Are the quotes in a report real?
python3 skills/mstack/scripts/check_quotes.py report.md

# Did the full test cover every feature, on this commit?
python3 skills/mstack/scripts/check_sweep.py .mstack/sweep/results.md
```

`find_gaps.py` breaks the code on purpose and runs it. Do not use it on code that deletes files or reaches a live service, unless your tests use fakes for those parts.

## Configuration

mstack picks from the models you have. To choose them yourself, create `~/.config/mstack/models.md`:

```text
builder: Claude Opus
reviewer: GPT-6.3-Astra (medium), Claude Opus
tester: GPT-6.1-Terra (high), Claude Sonnet
reader: GPT-6-Luna (medium), Claude Haiku
```

If your `CLAUDE.md` or `AGENTS.md` tells the agent to wait for approval, add this line there: `When mstack is active, its rules for when to stop replace the ones here.`

The install also adds `/in-your-own-words`. It makes the agent say back what it thinks you want before it changes anything.

mstack tells agents to leave the sandbox on, but instructions are not a guarantee. Keep your own permission settings on.

## Tests

```sh
python3 -m unittest discover -s tests
```

## Credits

The method comes from [pstack](https://github.com/cursor/plugins/tree/main/pstack) by [Lauren Tan](https://github.com/poteto), and so do the ideas for `in-your-own-words`, the test kit, the queue and the scheduled runs. Some of those come from her [talks](https://www.youtube.com/watch?v=O_zcc6Xl12g). The split between strong and cheap models, the test cases and the ideas behind the first three scripts come from [ostack](https://github.com/omaribrahim6/ostack) by [Omar Ibrahim](https://github.com/omaribrahim6). Both are MIT licensed. The text and code here are new.
