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

**Anywhere else** give each helper its own folder, with the brief and the report outside the code:

```sh
job=$(mktemp -d)    # then write the brief to $job/brief.md
git worktree add --detach "$job/copy" <commit>
cd "$job/copy"
# OpenAI
codex exec -s workspace-write -m <model> - < ../brief.md > ../report.md &
# Anthropic
claude -p --model <model> --permission-mode auto < ../brief.md > ../report.md &
# Google
agy --sandbox --mode auto --model <model> -p "$(cat ../brief.md)" > ../report.md &
```

When you have read the report and copied the failing tests that you keep, run `git worktree remove --force "$job/copy"`.

## Reviewing uncommitted work

If the user only wants a review, do not commit for them. Make a snapshot that touches no branch, no staging area, and no file:

```sh
export GIT_INDEX_FILE=$(mktemp -d)/index
git read-tree HEAD && git add -A && git commit-tree "$(git write-tree)" -p HEAD -m snapshot
unset GIT_INDEX_FILE
```

It prints a commit id. In the brief, use `git diff <id>^ <id>`, and have them run `git checkout --detach <id>` in their own worktree.

**A local model in LM Studio** can be a full reviewer or tester, because Codex can run it as an agent. Change `qwen4-35b` to part of your model's name:

```sh
id=$(curl -sf ${CODEX_OSS_BASE_URL:-http://localhost:1234/v1}/models | grep -o '[^"]*qwen4-35b[^"]*' | head -1); [ -n "$id" ] && codex exec --oss --local-provider lmstudio -s workspace-write -m "$id" - < ../brief.md > ../report.md &
```

Keep the check at the start. Without it, Codex downloads a missing model without asking. If the model runs on another computer, set `CODEX_OSS_BASE_URL` to its address, such as `http://<host>:1234/v1`.

Never pass a flag that turns off the sandbox or the permission checks. If the sandbox blocks a helper, request approval for that one command if your tool can. Otherwise use your own subagents on a different model, and report that no other company reviewed the work.
