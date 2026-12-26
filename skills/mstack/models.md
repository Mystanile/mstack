# Models

If `~/.config/mstack/models.md` exists, it decides. It has one line per role, best choice first. A value is a model name, or a shell command that reads a brief on stdin:

```text
builder: Claude Opus
reviewer: Gemini 4 Hydrogen (high), GPT-6-Luna (xhigh)
tester: GPT-6-Luna (medium), Claude Haiku
local: ollama run qwen3
```

If the file is missing, pick from what this machine has. Do not ask:

- **Builder:** the strongest coding model, usually the newest Opus.
- **Reviewer:** the strongest model from a company other than the builder's. A second reviewer is optional and can be from the builder's company.
- **Tester:** the cheapest model that can run commands, and not the reviewer.
- **Local:** optional. A plain local model only reads text, so use it to list edge cases or shorten logs. The tester must still run whatever it suggests. If it does not answer, go on without it.

Do not use a model that bills extra unless the file names it.

## Starting a helper

**In T3 Code** use `delegate_task` with `isolation: "worktree"`. `orchestrator_capabilities` lists the models. Commit first, because uncommitted edits do not reach the new worktree.

**Anywhere else** give each helper a worktree, and run it in the background from there:

```sh
dir=$(mktemp -d)/copy && git worktree add --detach "$dir" <commit>
cd "$dir"
codex exec -s workspace-write -m <model> - < brief.md > report.md           # OpenAI
claude -p --model <model> --permission-mode auto < brief.md > report.md     # Anthropic
agy --sandbox --mode auto --model <model> -p "$(cat brief.md)" > report.md  # Google
```

Keep `brief.md` and `report.md` outside the worktree. Remove the worktree when the round ends: `git worktree remove --force "$dir"`.

Never pass a flag that turns off the sandbox or the permission checks.
