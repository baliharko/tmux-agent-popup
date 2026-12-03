#!/usr/bin/env python3
"""Which agents run and what state they're in, for the picker (agents.py)
and the status line (status). Python 3.9, standard library only.

An agent is either
  - a session of this plugin's ("session"): its pane is in the session, or,
    while it's shown (floating.sh), floating in some window, with a
    placeholder in the session;
  - a configured agent started by hand in an ordinary pane ("pane"): a
    process on the pane's tty named like one (for node, bun, deno or python,
    the script's name counts).

States: "waiting" (needs you), "working" or "idle". Claude Code's own status
(`claude agents --json`) wins where there is one; otherwise the last screen
rows say ("esc to cancel": waiting, "esc to interrupt": working), and a bell
since you last looked means waiting.

All tmux access goes through run(commands) -> [lines of output per
command]: a control-mode connection in the picker, one tmux process per
batch for the status line (Runner).

  agentstate.py --status     the status-line summary
  agentstate.py --any        succeeds if any agent runs
"""
import json
import os
import re
import subprocess
import sys
import time

# As KNOWN_AGENTS and agent_default in helpers.sh. Unlike the menu, not only
# those installed: one that runs is recognised wherever it came from.
DEFAULT_AGENTS = ("claude codex copilot opencode pi aider amp auggie crush "
                  "cursor-agent droid gemini kimi kiro-cli qwen")
LABELS = {"claude": "Claude Code", "codex": "Codex", "copilot": "Copilot",
          "opencode": "OpenCode", "pi": "Pi",
          "aider": "Aider", "amp": "Amp", "auggie": "Auggie", "crush": "Crush",
          "cursor-agent": "Cursor", "droid": "Droid", "gemini": "Gemini",
          "kimi": "Kimi", "kiro-cli": "Kiro", "qwen": "Qwen Code"}
SGR = re.compile(rb"\033\[[0-9;:]*m")
INTERPRETERS = re.compile(r"^(node|bun|deno|python[0-9.]*)$")

SESSION_FIELDS = ("used", "agent", "session", "pane", "placeholder_for", "number",
                  "model", "label", "path")
SESSION_FORMAT = "\t".join((
    "#{?@agent_popup_used,#{@agent_popup_used},0}", "#{@agent_popup_agent}",
    "#{session_name}", "#{pane_id}", "#{@agent_popup_placeholder_for}",
    "#{@agent_popup_number}", "#{@agent_popup_model}", "#{@agent_popup_label}",
    "#{@agent_popup_path}"))
PANE_FIELDS = ("pane", "tty", "dead", "bell", "session", "place", "in_agent_session",
               "home", "placeholder_for", "path")
PANE_FORMAT = "\t".join((
    "#{pane_id}", "#{pane_tty}", "#{pane_dead}", "#{window_bell_flag}",
    "#{session_name}", "#{window_index}.#{pane_index}", "#{@agent_popup_agent}",
    "#{@agent_popup_home}", "#{@agent_popup_placeholder_for}", "#{pane_current_path}"))


def quote(arg):
    return "'" + str(arg).replace("'", "'\\''") + "'"


class Runner:
    """run(commands) through one tmux process per batch."""

    def __init__(self, tmux_args=()):
        self.tmux_args = list(tmux_args)

    def __call__(self, commands):
        marker = "agent-popup-%d-%d" % (os.getpid(), time.monotonic_ns())
        # One tmux call: the commands as lines of a file tmux reads itself,
        # each followed by a line that prints the marker.
        lines = []
        for c in commands:
            lines += [c, f"display-message -p {marker}"]
        out = subprocess.run(["tmux", *self.tmux_args, "source-file", "-"],
                             input="\n".join(lines).encode(), capture_output=True).stdout
        results, current = [], []
        for line in out.split(b"\n"):
            if line == marker.encode():
                results.append(current)
                current = []
            else:
                current.append(line)
        while len(results) < len(commands):
            results.append([])
        return results


class Agent:
    __slots__ = ("kind", "name", "pane", "agent", "label", "path", "used", "note",
                 "bell", "tty", "pid", "started", "state")

    def __init__(self, **kw):
        for k in self.__slots__:
            setattr(self, k, kw.get(k, ""))

    @property
    def key(self):
        return (self.kind, self.name)

    @property
    def process_identity(self):
        return self.key, self.tty, self.agent, self.pid, self.started


def options(lines):
    """@agent_popup_* global options from show-options -g output."""
    out = {}
    for line in lines:
        line = line.decode(errors="replace")
        if line.startswith("@agent_popup_"):
            name, _, value = line.partition(" ")
            if value.startswith('"') and value.endswith('"'):
                value = value[1:-1].replace('\\"', '"').replace("\\\\", "\\")
            out[name] = value
    return out


def configured(opts):
    names = opts.get("@agent_popup_agents") or DEFAULT_AGENTS
    return [n for n in names.split() if re.fullmatch(r"[A-Za-z0-9_-]+", n)]


def label_of(agent, model, number, opts):
    base = agent.split("+")[0]
    label = opts.get(f"@agent_popup_{base}_label") or LABELS.get(base, base)
    return label + (f" · {model}" if model else "") + (f" #{number}" if number else "")


def discover(run, scan=True):
    """Every agent, plugin sessions first (most recently used first), then
    hand-started ones. scan=False skips the process scan (and so the
    hand-started agents)."""
    opts_lines, sessions, panes = run([
        "show-options -g",
        f"list-sessions -f '#{{@agent_popup_agent}}' -F {quote(SESSION_FORMAT)}",
        f"list-panes -a -F {quote(PANE_FORMAT)}"])
    opts = options(opts_lines)
    by_pane = {}
    for line in panes:
        p = dict(zip(PANE_FIELDS, line.decode(errors="replace").split("\t", len(PANE_FIELDS) - 1)))
        if len(p) == len(PANE_FIELDS):
            by_pane[p["pane"]] = p
    agents = []
    for line in sessions:
        s = dict(zip(SESSION_FIELDS, line.decode(errors="replace").split("\t", len(SESSION_FIELDS) - 1)))
        if len(s) < len(SESSION_FIELDS):
            continue
        pane = s["placeholder_for"] or s["pane"]  # shown: the agent floats elsewhere
        info = by_pane.get(pane, {})
        agents.append(Agent(
            kind="session", name=s["session"], pane=pane, agent=s["agent"],
            label=s["label"] or label_of(s["agent"], s["model"], s["number"], opts),
            path=s["path"], used=int(s["used"] or 0), bell=info.get("bell", "0"),
            tty=info.get("tty", ""), note=""))
    agents.sort(key=lambda a: (-a.used, a.name))
    if scan:
        agents += hand_started(by_pane, opts)
    return agents, opts


def hand_started(by_pane, opts):
    """Configured agents running in ordinary panes: not in an agent session,
    not shown or held by this plugin, not dead."""
    ordinary = {p["tty"]: p for p in by_pane.values()
                if not p["in_agent_session"] and not p["home"] and not p["placeholder_for"]
                and p["dead"] != "1" and p["tty"]}
    if not ordinary:
        return []
    ttys = ",".join(t.replace("/dev/", "") for t in ordinary)
    try:
        ps = subprocess.run(["ps", "-t", ttys, "-ww", "-o", "tty=,pid=,lstart=,args="],
                            capture_output=True, text=True, errors="replace", timeout=2,
                            env={**os.environ, "LC_ALL": "C"}).stdout
    except (OSError, subprocess.SubprocessError):
        return []
    known = set(configured(opts))
    found, out = set(), []
    for line in ps.splitlines():
        parts = line.split()
        # lstart is a five-word ctime timestamp in the C locale.
        if len(parts) < 8:
            continue
        tty = "/dev/" + parts[0] if not parts[0].startswith("/dev/") else parts[0]
        if tty not in ordinary or tty in found:
            continue
        exe = os.path.basename(parts[7])
        if INTERPRETERS.match(exe):
            exe = next((os.path.basename(a) for a in parts[8:] if not a.startswith("-")), exe)
        if exe not in known:
            continue
        found.add(tty)
        p = ordinary[tty]
        out.append(Agent(kind="pane", name=p["pane"], pane=p["pane"], agent=exe,
                         label=label_of(exe, "", "", opts), path=p["path"], used=0,
                         bell=p["bell"], tty=tty, pid=parts[1], started=" ".join(parts[2:7]),
                         note=f"pane {p['session']}:{p['place']}"))
    return out


def screen_state(lines):
    rows = [SGR.sub(b"", l).decode(errors="replace").lower() for l in lines if l.strip()][-8:]
    state = "idle"
    for row in rows:
        if re.search(r"esc (to )?cancel", row):
            return "waiting"
        if re.search(r"esc (to )?interrupt", row):
            state = "working"
    return state


def claude_states(timeout=2.0):
    """{tty: busy|waiting|idle} from Claude Code itself, or {}."""
    try:
        out = subprocess.run(["claude", "agents", "--json"], capture_output=True,
                             timeout=timeout).stdout
        agents = [a for a in json.loads(out or b"[]") if a.get("kind") == "interactive"]
    except (OSError, subprocess.SubprocessError, ValueError):
        return {}
    pids = {str(a.get("pid")): a.get("status") for a in agents if a.get("pid")}
    if not pids:
        return {}
    try:
        ps = subprocess.run(["ps", "-o", "pid=,tty=", "-p", ",".join(pids)],
                            capture_output=True, text=True, timeout=timeout).stdout
    except (OSError, subprocess.SubprocessError):
        return {}
    out = {}
    for line in ps.splitlines():
        parts = line.split()
        if len(parts) == 2 and parts[0] in pids:
            out["/dev/" + parts[1]] = pids[parts[0]]
    return out


def apply_states(agents, screens, claude=None):
    """Sets each agent's state from its screen (lines) and Claude's own."""
    claude = claude or {}
    for a, lines in zip(agents, screens):
        own = claude.get(a.tty) if a.agent.split("+")[0] == "claude" else None
        if own == "busy":
            a.state = "working"
        elif own in ("waiting", "idle"):
            a.state = own
        else:
            a.state = screen_state(lines)
            if a.state == "idle" and a.bell == "1":
                a.state = "waiting"


def captures(agents):
    return [f"capture-pane -p -t {a.pane}" for a in agents]


CLAUDE_TTL = 3


def cached_claude_states(run, opts, agents):
    """Claude's states, shared by every picker and status line through the
    global option @agent_popup_claude_states for CLAUDE_TTL seconds."""
    if not any(a.agent.split("+")[0] == "claude" for a in agents):
        return {}
    cached = opts.get("@agent_popup_claude_states", "")
    asked, _, rest = cached.partition(":")
    now = int(time.time())
    if asked.isdigit() and 0 <= now - int(asked) < CLAUDE_TTL:
        try:
            return json.loads(rest or "{}")
        except ValueError:
            return {}
    states = claude_states()
    run([f"set-option -g @agent_popup_claude_states {quote(str(int(time.time())) + ':' + json.dumps(states))}"])
    return states


def status_line(run):
    """'#[fg=red]#[bold]●#[fg=default] 1#[nobold]  #[fg=yellow]● 2 ...',
    or nothing without agents (see the README for themes)."""
    agents, opts = discover(run, scan=True)
    if not agents:
        return ""
    apply_states(agents, run(captures(agents)), cached_claude_states(run, opts, agents))
    count = {s: sum(a.state == s for a in agents) for s in ("waiting", "working", "idle")}
    parts = []
    if count["waiting"]:
        parts.append(f"#[fg=red]#[bold]●#[fg=default] {count['waiting']}#[nobold]")
    if count["working"]:
        parts.append(f"#[fg=yellow]●#[fg=default] {count['working']}")
    if count["idle"]:
        parts.append(f"#[fg=green]●#[fg=default] {count['idle']}")
    return "  ".join(parts)


if __name__ == "__main__":
    if sys.argv[1:] == ["--status"]:
        print(status_line(Runner()))
    elif sys.argv[1:] == ["--any"]:
        # Whether any agent runs at all, hand-started ones included.
        sys.exit(0 if discover(Runner(), scan=True)[0] else 1)
