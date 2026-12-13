# claude-overflow

When Claude runs out of usage, keep working on ChatGPT.

claude-overflow connects Claude to your ChatGPT plan (Plus, Pro, Business, Edu or Enterprise) through OpenAI's official [Codex CLI](https://github.com/openai/codex). It doesn't scrape the ChatGPT website or need an API key. Codex signs in with your ChatGPT account and uses that plan's usage.

## What you get

| Piece | Where it works | What it does |
|---|---|---|
| **Usage-limit failover** | Claude Code, every project | When Claude Code stops on a usage limit, a `StopFailure` hook writes a handoff brief and opens Terminal with Codex in the same folder, starting from that brief. |
| **`ask_chatgpt` tool** | Claude Code, every project; Claude desktop chat | An MCP server that runs `codex exec` and returns the answer. Say "send this to ChatGPT" to save Claude usage. |
| **`claude-overflow` skill** | Claude Code, every project; claude.ai (by upload) | Tells Claude when and how to offload work, and how to resume from a handoff. |
| **`overflow` command** | Terminal | `overflow handoff`, `overflow last`, `overflow log` |

### The handoff loop
1. Claude stops on its usage limit. The brief goes to `~/.claude-overflow/handoffs/`. It holds your requests, Claude's task list, the files Claude changed, its last commands and its last messages.
2. Codex continues the work and adds a `## Codex log` section to the brief.
3. Once Claude resets, say **"read my last overflow handoff"**. The skill reads the log and picks up from there.

The hook runs only after Claude Code's own retries fail, and it hands off at most once per session every 20 minutes.

## Requirements
- macOS: the failover opens Terminal through `osascript`.
- Node.js (for `npm install -g @openai/codex`) and the system `/usr/bin/python3`.
- A ChatGPT plan that includes Codex.
- Claude Code 2.1.78 or later, the first version with the `StopFailure` hook.

## Install
```bash
git clone https://github.com/Jbuisness/claude-overflow.git ~/claude-overflow
bash ~/claude-overflow/install.sh
```
The installer:
- installs Codex and runs `codex login` (choose **Sign in with ChatGPT**)
- writes `~/.claude-overflow/config.json` and links the `overflow` command
- adds the hook to `~/.claude/settings.json`
- registers the `chatgpt` MCP server in `~/.claude.json` and in the Claude desktop app's config
- links the skill into `~/.claude/skills/`
- builds a skill zip that you can upload to claude.ai under Settings > Capabilities > Skills

It backs up every file it edits as `*.bak-overflow`. Running it again is safe.

Afterwards, start a new Claude Code session and restart the Claude desktop app.

Uninstall with `bash install.sh --uninstall`.

## Use
- In Claude: "send this refactor to ChatGPT", "get a second opinion from ChatGPT on this diff", "read my last overflow handoff".
- `overflow handoff --print` previews a handoff without launching anything.
- `overflow handoff` hands off the newest Claude session now. Add `--here` to run Codex in the current terminal.
- `overflow log` shows recent hook events, including the exact error text Claude Code reported.

## Config: `~/.claude-overflow/config.json`
| Key | Default | Meaning |
|---|---|---|
| `mode` | `terminal` | `terminal` opens Codex automatically. `notify` only posts a notification with the command to run. |
| `model` | `null` | Codex model override, e.g. `gpt-6.3-astra`. `null` uses Codex's default. |
| `debounce_minutes` | `20` | Minimum time between handoffs for one Claude session |
| `codex_args` | `[]` | Extra arguments for interactive `codex` |

## Limits
- **Claude chat has no failover.** claude.ai and the desktop app's Chat tab have no hooks, so they can't hand off on their own. They do get the `ask_chatgpt` tool (desktop app) and the skill.
- **Codex starts with only the brief.** It doesn't share Claude's memory or context, so tasks that rely on a long conversation lose detail.
- **Prompts go to OpenAI.** Handoff briefs and `ask_chatgpt` prompts include text from your Claude session. Don't use either for work you wouldn't send to ChatGPT.
- Not affiliated with Anthropic or OpenAI.

## License
MIT
