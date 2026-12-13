#!/usr/bin/env python3
"""claude-overflow: hand Claude Code work to ChatGPT (Codex CLI / GPT-6.3 Astra)
when Claude hits its usage limit.

Entry points
  overflow.py hook            StopFailure hook (reads hook JSON on stdin)
  overflow.py handoff [opts]  manual handoff of the latest Claude session
  overflow.py last            print the newest handoff file path
  overflow.py log [-n N]      show recent hook events

Python 3.9 compatible, stdlib only.
"""
import argparse
import datetime as dt
import glob
import json
import os
import re
import shlex
import subprocess
import sys

HOME = os.path.expanduser("~")
STATE_DIR = os.path.join(HOME, ".claude-overflow")
HANDOFF_DIR = os.path.join(STATE_DIR, "handoffs")
CONFIG_PATH = os.path.join(STATE_DIR, "config.json")
LOG_PATH = os.path.join(STATE_DIR, "events.jsonl")
PROJECTS_DIR = os.path.join(HOME, ".claude", "projects")

DEFAULT_CONFIG = {
    "codex": "codex",          # absolute path written by install.sh
    "model": None,             # e.g. "gpt-6.3-astra"; None = Codex default
    "mode": "terminal",        # "terminal" = open Codex in Terminal, "notify" = notification only
    "debounce_minutes": 20,    # one handoff per Claude session per window
    "codex_args": [],          # extra args for interactive codex
    "max_brief_chars": 24000,
}

FILE_TOOLS = {"Edit", "Write", "MultiEdit", "NotebookEdit"}
PLAN_TOOLS = {"mcp__ccd_turn__update_plan", "TodoWrite"}
REMINDER_RE = re.compile(r"<system-reminder>.*?</system-reminder>", re.S)
TAG_ONLY_RE = re.compile(r"^\s*<([a-z-]+)[^>]*>.*</\1>\s*$", re.S)
# terminal echoes and slash-command wrappers the app logs as user turns
ECHO_TAG_RE = re.compile(r"^\s*<(bash-input|bash-stdout|bash-stderr|local-command-[a-z]+|command-[a-z]+)>")


# ---------------------------------------------------------------- utilities

def load_config():
    cfg = dict(DEFAULT_CONFIG)
    try:
        with open(CONFIG_PATH) as f:
            cfg.update(json.load(f))
    except (OSError, ValueError):
        pass
    if os.environ.get("OVERFLOW_MODE"):
        cfg["mode"] = os.environ["OVERFLOW_MODE"]
    return cfg


def now():
    return dt.datetime.now().astimezone()


def log_event(rec):
    os.makedirs(STATE_DIR, exist_ok=True)
    rec = dict(rec, ts=now().isoformat(timespec="seconds"))
    with open(LOG_PATH, "a") as f:
        f.write(json.dumps(rec) + "\n")


def clip(s, n):
    s = s.strip()
    return s if len(s) <= n else s[: n - 20].rstrip() + "\n…[truncated]"


def notify(title, msg):
    script = 'display notification {} with title {}'.format(
        applescript_str(msg[:200]), applescript_str(title))
    subprocess.run(["osascript", "-e", script], check=False,
                   stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)


def applescript_str(s):
    return '"' + s.replace("\\", "\\\\").replace('"', '\\"') + '"'


# ---------------------------------------------------------- transcript parse

def project_dir_for(cwd):
    return os.path.join(PROJECTS_DIR, re.sub(r"[^A-Za-z0-9]", "-", cwd))


def latest_transcript(cwd=None):
    dirs = [project_dir_for(cwd)] if cwd else glob.glob(os.path.join(PROJECTS_DIR, "*"))
    files = []
    for d in dirs:
        files += glob.glob(os.path.join(d, "*.jsonl"))
    return max(files, key=os.path.getmtime) if files else None


def block_text(content):
    if isinstance(content, str):
        return content
    out = []
    for b in content or []:
        if isinstance(b, dict) and b.get("type") == "text":
            out.append(b.get("text", ""))
    return "\n".join(out)


def clean_user_text(t):
    t = REMINDER_RE.sub("", t).strip()
    if not t or TAG_ONLY_RE.match(t) or ECHO_TAG_RE.match(t):
        return ""
    return t


def parse_transcript(path):
    info = {"cwd": None, "title": None, "prompts": [], "assistant": [],
            "files": [], "commands": [], "plan": None}
    with open(path) as f:
        for line in f:
            try:
                d = json.loads(line)
            except ValueError:
                continue
            t = d.get("type")
            if t == "custom-title":
                info["title"] = d.get("customTitle")
            if d.get("cwd") and not info["cwd"]:
                info["cwd"] = d["cwd"]
            if t == "relocated" and d.get("relocatedCwd"):
                info["cwd"] = d["relocatedCwd"]
            if d.get("isSidechain") or d.get("isMeta"):
                continue
            msg = d.get("message")
            if not isinstance(msg, dict):
                continue
            content = msg.get("content")
            if t == "user":
                is_tool_result = isinstance(content, list) and any(
                    isinstance(b, dict) and b.get("type") == "tool_result" for b in content)
                if not is_tool_result:
                    txt = clean_user_text(block_text(content))
                    if txt:
                        info["prompts"].append(txt)
            elif t == "assistant" and isinstance(content, list):
                for b in content:
                    if not isinstance(b, dict):
                        continue
                    if b.get("type") == "text" and b.get("text", "").strip():
                        info["assistant"].append(b["text"])
                    elif b.get("type") == "tool_use":
                        name, inp = b.get("name"), b.get("input") or {}
                        if name in FILE_TOOLS:
                            p = inp.get("file_path") or inp.get("notebook_path")
                            if p and p not in info["files"]:
                                info["files"].append(p)
                        elif name == "Bash" and inp.get("command"):
                            info["commands"].append(inp["command"])
                        elif name in PLAN_TOOLS:
                            items = inp.get("items") or inp.get("todos")
                            if items:
                                info["plan"] = items
                            elif info["plan"] and (inp.get("advance") or inp.get("done")):
                                info["plan"] = advance_plan(info["plan"], inp)
    return info


def advance_plan(items, inp):
    items = [dict(i) for i in items]
    if inp.get("advance"):
        for idx, it in enumerate(items):
            if it.get("status") == "in_progress":
                it["status"] = "completed"
                for nxt in items[idx + 1:]:
                    if nxt.get("status") == "pending":
                        nxt["status"] = "in_progress"
                        break
                break
    for n in inp.get("done") or []:
        if 0 < n <= len(items):
            items[n - 1]["status"] = "completed"
    if inp.get("start") and 0 < inp["start"] <= len(items):
        items[inp["start"] - 1]["status"] = "in_progress"
    return items


# --------------------------------------------------------------- brief build

def build_brief(info, cwd, session_id, reason, handoff_path, max_chars):
    mark = {"completed": "[x]", "in_progress": "[>]", "pending": "[ ]"}
    lines = [
        "# Handoff from Claude Code",
        "",
        "You are taking over a coding session from Claude Code, which stopped because: "
        + reason + ".",
        "Project directory: " + cwd,
        "Claude session: " + (session_id or "unknown")
        + ((" (" + info["title"] + ")") if info.get("title") else ""),
        "Handoff file: " + handoff_path,
        "",
        "## Your job",
        "- Continue the user's task from where Claude stopped. Do not redo finished steps.",
        "- Check the current state on disk first (files below); Claude may have stopped mid-edit.",
        "- Follow the user's standing instructions quoted in the requests below.",
        "- When you finish or stop, append a short `## Codex log` section to the handoff file "
        "above: what you did, files changed, what is left. Claude reads it when it resumes.",
        "",
    ]
    if info["plan"]:
        lines.append("## Claude's task list at the time it stopped")
        for it in info["plan"]:
            lines.append("{} {}".format(mark.get(it.get("status"), "[ ]"), it.get("content", "")))
        lines.append("")
    prompts = info["prompts"]
    if prompts:
        lines.append("## User requests (oldest first; the last one is current)")
        first, rest = prompts[0], prompts[1:]
        lines.append("### First request\n" + clip(first, 3000))
        for p in rest[-6:]:
            lines.append("### Later\n" + clip(p, 1500))
        lines.append("")
    if info["files"]:
        lines.append("## Files Claude created or edited")
        lines += ["- " + p for p in info["files"][-40:]]
        lines.append("")
    if info["commands"]:
        lines.append("## Last shell commands Claude ran")
        lines += ["- `" + clip(c.replace("\n", " "), 240).replace("\n", " ") + "`" for c in info["commands"][-8:]]
        lines.append("")
    if info["assistant"]:
        lines.append("## Claude's last messages (most recent last)")
        for a in info["assistant"][-3:]:
            lines.append("> " + clip(a, 1500).replace("\n", "\n> "))
            lines.append("")
    return clip("\n".join(lines), max_chars)


# ------------------------------------------------------------------ handoff

def recent_handoff(session_id, minutes):
    if not session_id or not os.path.exists(LOG_PATH):
        return False
    cutoff = now() - dt.timedelta(minutes=minutes)
    with open(LOG_PATH) as f:
        for line in f:
            try:
                r = json.loads(line)
            except ValueError:
                continue
            if r.get("action") in ("launched", "notified") and r.get("session_id") == session_id:
                if dt.datetime.fromisoformat(r["ts"]) >= cutoff:
                    return True
    return False


def make_handoff(transcript, cwd, session_id, reason, cfg):
    info = parse_transcript(transcript) if transcript and os.path.exists(transcript) else {
        "cwd": None, "title": None, "prompts": [], "assistant": [], "files": [],
        "commands": [], "plan": None}
    cwd = cwd or info.get("cwd") or os.getcwd()
    os.makedirs(HANDOFF_DIR, exist_ok=True)
    stamp = now().strftime("%Y%m%d-%H%M%S")
    base = os.path.join(HANDOFF_DIR, "{}-{}".format(stamp, (session_id or "manual")[:8]))
    brief_path = base + ".md"
    brief = build_brief(info, cwd, session_id, reason, brief_path, cfg["max_brief_chars"])
    with open(brief_path, "w") as f:
        f.write(brief + "\n")
    return brief_path, cwd


def launcher_script(brief_path, cwd, cfg):
    cmd = [cfg["codex"]]
    if cfg.get("model"):
        cmd += ["-m", cfg["model"]]
    cmd += list(cfg.get("codex_args") or [])
    run_path = brief_path[:-3] + ".sh"
    body = "\n".join([
        "#!/bin/bash",
        "export PATH=\"/opt/homebrew/bin:/usr/local/bin:$PATH\"",
        "cd " + shlex.quote(cwd) + " || exit 1",
        "echo 'claude-overflow: Claude is out of usage — continuing in Codex (ChatGPT).'",
        "echo 'Handoff: " + brief_path.replace("'", "") + "'",
        "exec " + " ".join(shlex.quote(c) for c in cmd) + " \"$(cat " + shlex.quote(brief_path) + ")\"",
        "",
    ])
    with open(run_path, "w") as f:
        f.write(body)
    os.chmod(run_path, 0o755)
    return run_path


def open_terminal(run_path):
    script = ('tell application "Terminal"\n  activate\n  do script {}\nend tell'
              .format(applescript_str("bash " + shlex.quote(run_path))))
    r = subprocess.run(["osascript", "-e", script], capture_output=True, text=True)
    return r.returncode == 0, r.stderr.strip()


def dispatch(brief_path, cwd, cfg, session_id, mode):
    run_path = launcher_script(brief_path, cwd, cfg)
    if mode == "terminal":
        ok, err = open_terminal(run_path)
        log_event({"action": "launched" if ok else "launch_failed", "session_id": session_id,
                   "brief": brief_path, "error": err or None})
        if ok:
            notify("Claude → ChatGPT", "Claude is out of usage. Codex picked up in Terminal.")
            return run_path
        mode = "notify"
    log_event({"action": "notified", "session_id": session_id, "brief": brief_path})
    notify("Claude is out of usage", "Run: bash " + run_path)
    return run_path


# ---------------------------------------------------------------- commands

def cmd_hook(args):
    raw = sys.stdin.read()
    try:
        payload = json.loads(raw) if raw.strip() else {}
    except ValueError:
        payload = {}
    cfg = load_config()
    err = payload.get("error")
    sid = payload.get("session_id")
    log_event({"action": "hook", "event": payload.get("hook_event_name"), "error": err,
               "error_details": payload.get("error_details"),
               "message": payload.get("last_assistant_message"), "session_id": sid})
    if err != "rate_limit":
        return 0
    if payload.get("agent_id"):           # a subagent failed, not the main session
        return 0
    if recent_handoff(sid, cfg["debounce_minutes"]):
        log_event({"action": "debounced", "session_id": sid})
        return 0
    reason = "it reached its usage limit ({})".format(
        clip(str(payload.get("last_assistant_message") or err or "rate limit"), 200))
    brief, cwd = make_handoff(payload.get("transcript_path"), payload.get("cwd"), sid, reason, cfg)
    dispatch(brief, cwd, cfg, sid, cfg["mode"])
    return 0


def cmd_handoff(args):
    cfg = load_config()
    transcript = args.transcript or latest_transcript(args.cwd)
    if not transcript:
        sys.exit("No Claude transcript found" + (" for " + args.cwd if args.cwd else ""))
    sid = os.path.splitext(os.path.basename(transcript))[0]
    brief, cwd = make_handoff(transcript, args.cwd, sid, "the user asked to hand off", cfg)
    if args.print:
        print(open(brief).read())
        print("---\nbrief: " + brief)
        print("launcher: " + launcher_script(brief, cwd, cfg))
        return 0
    if args.here:
        run = launcher_script(brief, cwd, cfg)
        os.execv("/bin/bash", ["bash", run])
    print(dispatch(brief, cwd, cfg, sid, "terminal"))
    return 0


def cmd_last(args):
    files = sorted(glob.glob(os.path.join(HANDOFF_DIR, "*.md")))
    if not files:
        sys.exit("No handoffs yet.")
    print(files[-1])
    return 0


def cmd_log(args):
    if not os.path.exists(LOG_PATH):
        sys.exit("No events yet.")
    with open(LOG_PATH) as f:
        for line in f.readlines()[-args.n:]:
            print(line.rstrip())
    return 0


def main():
    p = argparse.ArgumentParser(prog="overflow", description=__doc__.split("\n")[0])
    sub = p.add_subparsers(dest="cmd")
    sub.add_parser("hook", help="StopFailure hook entry (stdin JSON)")
    h = sub.add_parser("handoff", help="hand the latest Claude session to Codex")
    h.add_argument("--cwd", help="project dir (default: newest session anywhere)")
    h.add_argument("--transcript", help="explicit transcript .jsonl")
    h.add_argument("--print", action="store_true", help="write brief + launcher, print, don't launch")
    h.add_argument("--here", action="store_true", help="run Codex in this terminal instead of a new window")
    sub.add_parser("last", help="path of the newest handoff file")
    lg = sub.add_parser("log", help="recent hook events")
    lg.add_argument("-n", type=int, default=20)
    args = p.parse_args()
    fn = {"hook": cmd_hook, "handoff": cmd_handoff, "last": cmd_last, "log": cmd_log}.get(args.cmd)
    if not fn:
        p.print_help()
        return 1
    try:
        return fn(args)
    except Exception as e:  # never let the hook break Claude
        log_event({"action": "crash", "error": repr(e)})
        if args.cmd == "hook":
            return 0
        raise


if __name__ == "__main__":
    sys.exit(main())
