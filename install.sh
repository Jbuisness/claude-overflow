#!/bin/bash
# claude-overflow installer (macOS).  bash install.sh   |   bash install.sh --uninstall
set -euo pipefail
export PATH="/opt/homebrew/bin:/usr/local/bin:$PATH"

DIR="$(cd "$(dirname "$0")" && pwd)"
STATE="$HOME/.claude-overflow"
SETTINGS="$HOME/.claude/settings.json"
CLAUDE_JSON="$HOME/.claude.json"
DESKTOP_JSON="$HOME/Library/Application Support/Claude/claude_desktop_config.json"
SKILL_LINK="$HOME/.claude/skills/claude-overflow"
SKILL_ZIP="$STATE/claude-overflow-skill.zip"
MCP_SCRIPT="$DIR/codex_mcp.py"
HOOK_CMD="/usr/bin/python3 $DIR/overflow.py hook"
BIN_DIR="$( [ -d /opt/homebrew/bin ] && echo /opt/homebrew/bin || echo /usr/local/bin )"
LINK="$BIN_DIR/overflow"

say() { printf '\n\033[1m%s\033[0m\n' "$*"; }

edit_settings() {  # $1 = add|remove : StopFailure hook in ~/.claude/settings.json
  /usr/bin/python3 - "$SETTINGS" "$HOOK_CMD" "$1" <<'PY'
import json, os, shutil, sys
path, cmd, op = sys.argv[1:]
s = json.load(open(path)) if os.path.exists(path) else {}
if os.path.exists(path):
    shutil.copy(path, path + ".bak-overflow")
groups = s.setdefault("hooks", {}).setdefault("StopFailure", [])
groups[:] = [g for g in groups if not any("overflow.py hook" in h.get("command", "") for h in g.get("hooks", []))]
if op == "add":
    groups.append({"matcher": "rate_limit", "hooks": [{"type": "command", "command": cmd, "timeout": 30}]})
if not groups:
    del s["hooks"]["StopFailure"]
os.makedirs(os.path.dirname(path), exist_ok=True)
json.dump(s, open(path, "w"), indent=2)
print(("added" if op == "add" else "removed") + " StopFailure hook in " + path)
PY
}

edit_mcp() {  # $1 = file, $2 = add|remove : MCP server "chatgpt" in a Claude JSON config
  [ "$2" = "remove" ] && [ ! -f "$1" ] && return 0
  /usr/bin/python3 - "$1" "$MCP_SCRIPT" "$2" <<'PY'
import json, os, shutil, sys
path, script, op = sys.argv[1:]
d = json.load(open(path)) if os.path.exists(path) else {}
if os.path.exists(path):
    shutil.copy(path, path + ".bak-overflow")
servers = d.setdefault("mcpServers", {})
if op == "add":
    servers["chatgpt"] = {"type": "stdio", "command": "/usr/bin/python3", "args": [script], "env": {}}
else:
    servers.pop("chatgpt", None)
tmp = path + ".tmp-overflow"
json.dump(d, open(tmp, "w"), indent=2)
os.replace(tmp, path)
print(("registered" if op == "add" else "removed") + " MCP server 'chatgpt' in " + path)
PY
}

if [ "${1:-}" = "--uninstall" ]; then
  edit_settings remove
  edit_mcp "$CLAUDE_JSON" remove
  edit_mcp "$DESKTOP_JSON" remove
  [ -L "$LINK" ] && rm "$LINK" && echo "removed $LINK"
  [ -L "$SKILL_LINK" ] && rm "$SKILL_LINK" && echo "removed $SKILL_LINK"
  echo "Left $STATE (handoff history) in place. Remove the skill from claude.ai yourself if you uploaded it."
  exit 0
fi

say "1/7  Codex CLI"
if ! command -v codex >/dev/null; then
  npm install -g @openai/codex
fi
CODEX="$(command -v codex)"
codex --version

say "2/7  Sign in with your ChatGPT account"
if [ -f "$HOME/.codex/auth.json" ]; then
  echo "already signed in ($HOME/.codex/auth.json exists)"
else
  echo "A browser window opens: choose 'Sign in with ChatGPT'."
  codex login
fi

say "3/7  Config + overflow command"
mkdir -p "$STATE/handoffs"
/usr/bin/python3 - "$STATE/config.json" "$CODEX" <<'PY'
import json, os, sys
path, codex = sys.argv[1:]
cfg = json.load(open(path)) if os.path.exists(path) else {}
cfg["codex"] = codex
cfg.setdefault("model", None)
cfg.setdefault("mode", "terminal")
cfg.setdefault("debounce_minutes", 20)
cfg.setdefault("codex_args", [])
json.dump(cfg, open(path, "w"), indent=2)
print("wrote " + path)
PY
chmod +x "$DIR/overflow.py" "$MCP_SCRIPT"
ln -sf "$DIR/overflow.py" "$LINK" && echo "linked $LINK"

say "4/7  Claude Code: usage-limit hook (all projects)"
edit_settings add

say "5/7  Claude Code: ask_chatgpt MCP tool (all projects)"
edit_mcp "$CLAUDE_JSON" add

say "6/7  Claude Code: claude-overflow skill (all projects)"
mkdir -p "$(dirname "$SKILL_LINK")"
if [ -e "$SKILL_LINK" ] && [ ! -L "$SKILL_LINK" ]; then
  echo "skipped: $SKILL_LINK exists and is not a link"
else
  ln -sfn "$DIR/skill" "$SKILL_LINK" && echo "linked $SKILL_LINK"
fi

say "7/7  Claude desktop app chat: ask_chatgpt MCP tool + skill zip"
if [ -d "$(dirname "$DESKTOP_JSON")" ]; then
  edit_mcp "$DESKTOP_JSON" add
  echo "Quit and reopen the Claude app to load it."
else
  echo "skipped: Claude desktop app not found"
fi
/usr/bin/python3 - "$DIR/skill/SKILL.md" "$SKILL_ZIP" <<'PY'
import sys, zipfile
src, out = sys.argv[1:]
with zipfile.ZipFile(out, "w", zipfile.ZIP_DEFLATED) as z:
    z.write(src, "claude-overflow/SKILL.md")
print("built " + out)
PY
echo "For Claude chat (claude.ai and the app's Chat tab): upload that zip under Settings > Capabilities > Skills."

say "Done."
echo "Preview a handoff without waiting for a real limit:   overflow handoff --print"
echo "Start a new Claude Code session so the hook, tool and skill load."
