---
name: claude-overflow
description: Offload work from Claude to ChatGPT (OpenAI Codex CLI on the user's ChatGPT plan) and resume work Codex did while Claude was out of usage. Use when the user says "send this to ChatGPT/Codex/Astra/GPT", "offload this", "save my Claude usage", "get a second opinion from ChatGPT", "read my last overflow handoff", "what did Codex do", "hand off to Codex", or mentions running low on Claude usage. Also use when a session starts right after a Claude usage limit and a recent handoff file exists.
---

# claude-overflow

The user runs claude-overflow, which connects Claude to ChatGPT through the official OpenAI Codex CLI. Codex is signed in with the user's ChatGPT plan, so work sent there uses ChatGPT usage, not Claude usage.

It has three parts:
1. **`ask_chatgpt` MCP tool** (server `chatgpt`). Runs `codex exec` and returns Codex's final answer.
2. **Automatic failover.** When Claude Code stops on a usage limit (a `StopFailure` hook with `rate_limit`), the hook writes a handoff brief to `~/.claude-overflow/handoffs/<time>-<session>.md` and opens Terminal running Codex in the same project.
3. **`overflow` command.** `overflow handoff`, `overflow last`, `overflow log`.

## Offloading a task with `ask_chatgpt`

Use it when the user asks for it, or when they say Claude usage is tight and the task is large but routine: bulk refactors, boilerplate, test writing, long file sweeps, first drafts, or a second opinion. Keep judgment-heavy, ambiguous or high-stakes work, and anything that needs this conversation's context, with Claude.

- **Write a self-contained prompt.** Codex cannot see this conversation. Include the goal, the relevant file paths, constraints, the user's standing preferences that matter, and what "done" looks like. Ask it to end with a short summary of what it changed.
- **`cwd`**: the absolute project directory. **`mode`**: `read` (default; can't change files) for questions, reviews and analysis; `write` only when the user wants Codex to make changes inside `cwd`.
- Expect several minutes on big tasks. Don't send it two overlapping write tasks at once.
- **Check the result before reporting it.** In write mode, look at the diff or the files Codex touched and run tests where they exist. Tell the user plainly that the work came from ChatGPT/Codex and what you verified. Never pass off its output as checked when it isn't.
- If the tool returns `Codex failed`, show the error. The usual fixes are `codex login` (the session expired) or ChatGPT usage running out too.

## Resuming after a handoff

When the user says "read my last overflow handoff", or a session starts after a usage-limit stop:
1. Run `overflow last` to get the newest handoff file and read it. If the shell isn't available, read the newest file in `~/.claude-overflow/handoffs/`.
2. The top part is the brief Claude's session left behind. The `## Codex log` section, if present, is what Codex did afterwards. If it's missing, Codex didn't record anything: check the files listed in the brief and `git status`/`git diff` to see what changed.
3. Summarize for the user what Codex finished, what's still open, and anything that looks wrong. Then continue from the brief's task list.

## Manual handoff and troubleshooting
- `overflow handoff` (newest session), `overflow handoff --cwd DIR`, `overflow handoff --print` (preview only, launches nothing).
- `overflow log` shows recent hook events, including the exact error text Claude Code reported.
- Settings live in `~/.claude-overflow/config.json`: `mode` is `terminal` or `notify`, plus `model`, `debounce_minutes` and `codex_args`.
- `codex login status` checks the ChatGPT sign-in.

## Privacy
A handoff brief and every `ask_chatgpt` prompt go to OpenAI. Don't send secrets, credentials or content the user has marked private; leave those out of the prompt, or ask the user first.
