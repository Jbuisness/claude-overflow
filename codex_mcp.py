#!/usr/bin/env python3
"""Minimal stdio MCP server exposing ChatGPT (Codex CLI, GPT-6.3 Astra) to Claude.

Tool: ask_chatgpt(prompt, cwd?, mode="read"|"write", model?)
Runs `codex exec` non-interactively and returns Codex's final message.
Python 3.9, stdlib only.
"""
import json
import os
import subprocess
import sys
import tempfile

CONFIG_PATH = os.path.expanduser("~/.claude-overflow/config.json")
TIMEOUT_S = 30 * 60

TOOL = {
    "name": "ask_chatgpt",
    "description": (
        "Offload a task to ChatGPT (OpenAI GPT-6.3 Astra via Codex CLI, billed to the user's "
        "ChatGPT plan, not Claude usage). Codex works as an autonomous coding agent in `cwd`. "
        "mode='read' (default): it can read files and run read-only commands, nothing is changed. "
        "mode='write': it can edit files inside cwd. Give a self-contained prompt: Codex cannot see "
        "this conversation. Returns Codex's final answer. Can take several minutes."
    ),
    "inputSchema": {
        "type": "object",
        "properties": {
            "prompt": {"type": "string", "description": "Complete, self-contained task."},
            "cwd": {"type": "string", "description": "Absolute working directory (default: home)."},
            "mode": {"type": "string", "enum": ["read", "write"], "default": "read"},
            "model": {"type": "string", "description": "Optional Codex model override."},
        },
        "required": ["prompt"],
    },
}


def codex_bin():
    try:
        with open(CONFIG_PATH) as f:
            return json.load(f).get("codex") or "codex"
    except (OSError, ValueError):
        return "codex"


def run_codex(args):
    prompt = args.get("prompt", "").strip()
    if not prompt:
        return "Error: empty prompt", True
    cwd = os.path.expanduser(args.get("cwd") or "~")
    if not os.path.isdir(cwd):
        return "Error: cwd does not exist: " + cwd, True
    sandbox = "workspace-write" if args.get("mode") == "write" else "read-only"
    fd, out_path = tempfile.mkstemp(prefix="codex-mcp-", suffix=".txt")
    os.close(fd)
    cmd = [codex_bin(), "exec", "--skip-git-repo-check", "--color", "never",
           "-C", cwd, "-s", sandbox, "-o", out_path]
    if args.get("model"):
        cmd += ["-m", args["model"]]
    cmd.append(prompt)
    env = dict(os.environ, PATH="/opt/homebrew/bin:/usr/local/bin:" + os.environ.get("PATH", ""))
    try:
        r = subprocess.run(cmd, stdin=subprocess.DEVNULL, capture_output=True, text=True,
                           timeout=TIMEOUT_S, env=env)
    except subprocess.TimeoutExpired:
        return "Error: Codex timed out after {} min".format(TIMEOUT_S // 60), True
    except OSError as e:
        return "Error launching Codex: {}".format(e), True
    try:
        with open(out_path) as f:
            answer = f.read().strip()
    finally:
        os.unlink(out_path)
    if r.returncode != 0 or not answer:
        tail = (r.stderr or r.stdout or "").strip()[-3000:]
        return "Codex failed (exit {}):\n{}".format(r.returncode, tail or answer), True
    return answer, False


def reply(msg_id, result=None, error=None):
    msg = {"jsonrpc": "2.0", "id": msg_id}
    if error:
        msg["error"] = error
    else:
        msg["result"] = result
    sys.stdout.write(json.dumps(msg) + "\n")
    sys.stdout.flush()


def handle(req):
    method, msg_id, params = req.get("method"), req.get("id"), req.get("params") or {}
    if msg_id is None:  # notification
        return
    if method == "initialize":
        reply(msg_id, {
            "protocolVersion": params.get("protocolVersion", "2025-06-18"),
            "capabilities": {"tools": {}},
            "serverInfo": {"name": "chatgpt-overflow", "version": "1.0.0"},
        })
    elif method == "ping":
        reply(msg_id, {})
    elif method == "tools/list":
        reply(msg_id, {"tools": [TOOL]})
    elif method == "tools/call":
        if params.get("name") != TOOL["name"]:
            reply(msg_id, error={"code": -32602, "message": "unknown tool"})
            return
        text, is_err = run_codex(params.get("arguments") or {})
        reply(msg_id, {"content": [{"type": "text", "text": text}], "isError": is_err})
    else:
        reply(msg_id, error={"code": -32601, "message": "method not found: " + str(method)})


def main():
    for line in sys.stdin:
        line = line.strip()
        if not line:
            continue
        try:
            req = json.loads(line)
        except ValueError:
            continue
        try:
            handle(req)
        except Exception as e:  # keep serving
            if req.get("id") is not None:
                reply(req["id"], error={"code": -32603, "message": repr(e)})


if __name__ == "__main__":
    main()
