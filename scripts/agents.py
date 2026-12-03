#!/usr/bin/env python3
"""The agent picker (prefix u): one floating pane, the size of a shown agent,
with the selected agent's screen at the top and the list of agents below.

The preview is a copy of the agent's screen, read over one control-mode
connection (tmuxcm) as often as 60 times a second while it changes, and only
the rows that changed are drawn: no programs start as you move or as agents
write. Opening an agent closes the picker and shows the agent itself
(floating.sh). The picker and a shown agent are one or the other: an agent
shown in the window goes home when the picker opens.

Which agents run, and their states, come from agentstate.py; the scan for
agents started by hand and Claude Code's own status run on a thread.

  agents.py      in the picker pane started by choose-session

prefix u notes where it was pressed in the window options
@agent_popup_picker_client and @agent_popup_picker_pane: formats can't go
into a pane's command.

Keys: j/k or down/up move, g/G the ends, l or enter opens, / searches
(esc back, keeping the filter), n starts a new agent (the agent menu),
ctrl-x stops the selected agent, h, q, esc or ctrl-c closes.
"""
import codecs
from functools import lru_cache
import os
import select
import signal
import subprocess
import sys
import termios
import threading
import time
import tty

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import agentstate as st  # noqa: E402
from tmuxcm import Control, Disconnected, quote  # noqa: E402

SCRIPTS = os.path.dirname(os.path.abspath(__file__))
FAST, SLOW = 1 / 60, 0.2  # preview reads while the agent changes / is still
TITLE = "\ue0b3 {} \ue0b1"  # Powerline thin chevrons


def interactive():
    """macOS runs programs started by tmux's server at a background quality
    of service. Ask for the interactive class, as a program on screen
    should."""
    if sys.platform != "darwin":
        return
    try:
        import ctypes
        QOS_CLASS_USER_INTERACTIVE = 0x21
        ctypes.CDLL(None).pthread_set_qos_class_self_np(QOS_CLASS_USER_INTERACTIVE, 0)
    except Exception:
        pass


# Attribute groups changed by capture-pane's SGR sequences. A row is drawn
# after a reset, so default attributes need no prefix.
SGR_OFF = {22: (1, 2), 23: (3,), 24: (4,), 25: (5,), 27: (7,),
           28: (8,), 29: (9,), 39: (38,), 49: (48,), 55: (53,), 59: (58,)}


@lru_cache(maxsize=512)
def sgr_changes(sequence):
    fields = sequence[2:-1].split(b";")
    changes = []
    i = 0
    while i < len(fields):
        field = fields[i]
        value, _, sub = field.partition(b":")
        code = int(value or b"0")
        i += 1
        if code == 0:
            changes.append((0, None))
        elif code in SGR_OFF:
            changes.extend((key, None) for key in SGR_OFF[code])
        elif code in (38, 48, 58):
            # In semicolon form the palette index or RGB components are
            # parameters of this colour, including literal zeroes.
            if not sub and i < len(fields):
                count = {b"5": 2, b"2": 4}.get(fields[i], 0)
                field = b";".join([field, *fields[i:i + count]])
                i += count
            changes.append((code, field))
        elif code == 4 and sub == b"0":
            changes.append((4, None))
        else:
            if 30 <= code <= 37 or 90 <= code <= 97:
                key = 38
            elif 40 <= code <= 47 or 100 <= code <= 107:
                key = 48
            else:
                key = {21: 4, 6: 5}.get(code, code)
            changes.append((key, field))
    return changes


def rows_with_colours(lines):
    """Prefix each row with the effective attributes carried from above."""
    out, active = [], {}
    for line in lines:
        prefix = b"\033[" + b";".join(active.values()) + b"m" if active else b""
        out.append(prefix + line)
        for match in st.SGR.finditer(line):
            for key, value in sgr_changes(match.group()):
                if key == 0:
                    active.clear()
                elif value is None:
                    active.pop(key, None)
                else:
                    active[key] = value
    return out


class Picker:
    def __init__(self):
        # Raw first, keeping keys typed while the picker starts (TCSAFLUSH,
        # setraw's default, would drop them).
        fd = sys.stdin.fileno()
        self.saved_tty = termios.tcgetattr(fd)
        tty.setraw(fd, termios.TCSANOW)
        sock, _, session = os.environ["TMUX"].rsplit(",", 2)
        env = {k: v for k, v in os.environ.items() if k not in ("TMUX", "TMUX_PANE")}
        # Attached to the session the picker's window is in ($TMUX names it).
        self.c = Control(["-S", sock], "$" + session, env=env)
        self.c.ready.wait()
        self.me = os.environ.get("TMUX_PANE", "")
        self.lock = threading.Lock()  # agents, hand, claude
        self.agents = []
        self.hand = []          # agents started by hand, from the scan
        self.claude = {}        # Claude Code's own states, by tty
        self.opts = {}
        self.sel_key = None     # (kind, name) of the selected agent
        self.query = None       # None: moving; a string: searching
        self.search_decoder = codecs.getincrementaldecoder("utf-8")(errors="ignore")
        self.filter = ""        # a search kept after esc
        self.drawn = {}         # preview row -> bytes on screen
        self.preview_key = None
        self.preview_lines = None
        self.changed_at = 0.0
        self.dirty = True
        self.activity = None
        self.setup()
        self.c.run("refresh-client -B 'act::#{S:#{session_name}=#{window_activity} }'")
        r = self.c.run("display-message -p '#{focus-events} #{@agent_popup_picker_timeout}'")
        focus, _, timeout = r.text.partition(" ")
        self.focus_events = focus in ("1", "on")  # a format gives flags as 1
        self.timeout = int(timeout) if timeout.isdigit() else 1800
        self.load()
        if self.shown_before:
            for a in self.agents:
                if a.pane == self.shown_before:
                    self.sel_key = a.key
        self.wake_r, self.wake_w = os.pipe()  # the scan thread wakes the loop
        threading.Thread(target=self.scanner, daemon=True).start()

    # -- where -----------------------------------------------------------------

    def measure(self):
        """The window and the agents' place in it, from the options: sets
        self.window, self.geometry (w, h, x, y), self.lines and self.style.
        Returns the client and pane prefix u noted."""
        r = self.c.run(f"display-message -p -t {self.me} " + quote("\t".join((
            "#{window_id}", "#{window_width}", "#{window_height}",
            "#{@agent_popup_picker_client}", "#{@agent_popup_picker_pane}",
            # display-message runs strftime too: %% for a literal %.
            "#{?@agent_popup_width,#{@agent_popup_width},90%%}",
            "#{?@agent_popup_height,#{@agent_popup_height},90%%}",
            "#{?@agent_popup_border,#{@agent_popup_border},rounded}",
            "#{?@agent_popup_border_style,#{@agent_popup_border_style},fg=green}"))))
        (self.window, ww, wh, client, origin, opt_w, opt_h, lines,
         style) = r.text.split("\t")
        ww, wh = int(ww), int(wh)

        def size(opt, whole, least):
            n = whole * int(opt[:-1]) // 100 if opt.endswith("%") else int(opt)
            return max(min(n, whole), least)
        w, h = size(opt_w, ww, 10), size(opt_h, wh, 5)  # as floating.sh's float_size
        self.geometry = (w, h, (ww - w) // 2, (wh - h) // 2)
        self.lines = "single" if lines == "rounded" else lines  # pane frames aren't rounded
        self.style = style
        return client, origin

    def frame_cmds(self, pane, title):
        """A floating pane's frame and title, as the pane's own options:
        nothing of the window's own is changed."""
        return [f"set-option -p -t {pane} pane-border-lines {quote(self.lines)}",
                f"set-option -p -t {pane} pane-border-style {quote(self.style)}",
                f"set-option -p -t {pane} pane-active-border-style {quote(self.style)}",
                f"set-option -p -t {pane} pane-border-status top-floating",
                f"set-option -p -t {pane} @agent_popup_title {quote(TITLE.format(title))}",
                f"set-option -p -t {pane} pane-border-format "
                + quote("#{?@agent_popup_title,#{@agent_popup_title},#{pane_title}}")]

    def checked(self, command):
        response = self.c.run(command)
        if response.error:
            raise RuntimeError(f"tmux command failed: {command}: {response.text}")
        return response

    def send_home(self, pane):
        """Return a shown agent before replacing its popup or stopping it."""
        r = self.checked(f"display-message -p -t {pane} "
                         "'#{@agent_popup_home}\t#{@agent_popup_return}\t#{pane_width}\t#{pane_height}"
                         "\t#{?@agent_popup_tree,1,0}\t#{window_id}'")
        home, back, pw, ph, group, window = r.text.split("\t")
        grouped = group == "1"
        if not home:
            return back, grouped
        target = quote("=" + home + ":")
        if not self.c.run(f"has-session -t {target}").error:
            r = self.checked(f"list-panes -s -t {target} "
                             f"-f '#{{==:#{{@agent_popup_placeholder_for}},{pane}}}' -F '#{{pane_id}}'")
            placeholder = r.text.strip()
            if not (placeholder.startswith("%") and placeholder[1:].isdigit()):
                raise RuntimeError(f"Missing or ambiguous placeholder for {pane} in {home}")
            if grouped:
                subprocess.run([os.path.join(SCRIPTS, "popup-layout"), "stash", pane], check=True)
            # tmux stops a command group at its first error. Keep the swap
            # and disposal together, and check ownership at execution time.
            owner = f"#{{==:#{{@agent_popup_placeholder_for}},{pane}}}"
            at_home = f"#{{!=:#{{window_id}},{window}}}"
            commands = (f"resize-window -t {placeholder} -x {pw} -y {ph} ; "
                        f"swap-pane -d -s {pane} -t {placeholder} ; kill-pane -t {placeholder}")
            result = subprocess.run(["tmux", "if-shell", "-F", "-t", placeholder,
                                     f"#{{&&:{owner},{at_home}}}", commands,
                                     "display-message -p stale-placeholder"],
                                    capture_output=True, check=True)
            if result.stdout.strip():
                raise RuntimeError(f"Placeholder for {pane} moved before the swap")
        for option in ("home", "return", "title"):
            self.checked(f"set-option -pu -t {pane} @agent_popup_{option}")
        return back, grouped

    def setup(self):
        """Where the picker was opened, and its place: where a shown agent
        would be. An agent shown in the window goes home first."""
        me = self.me
        self.client, self.origin = self.measure()
        w, h, x, y = self.geometry
        # An agent shown here goes home; the picker takes its place, and
        # closing it goes back to the pane under the agent.
        self.shown_before = ""
        r = self.c.run(f"list-panes -t {self.window} -f '#{{@agent_popup_home}}' -F '#{{pane_id}}'")
        cmds = []
        for pane in r.text.split():
            back, _ = self.send_home(pane)
            self.shown_before = pane
            if back.startswith("%"):
                self.origin = back
        cmds += [f"resize-pane -t {me} -x {w} -y {h}",
                 f"move-pane -t {me} -X {x} -Y {y}",
                 f"move-pane -t {me} -z 0",
                 f"set-option -p -t {me} remain-on-exit off",
                 f"set-option -p -t {me} @agent_popup_list on",
                 # What prefix a and prefix u go back to (floating.sh).
                 f"set-option -w -t {self.window} @agent_popup_picker_pane {self.origin}",
                 *self.frame_cmds(me, "Agents"),
                 f"select-pane -t {me}"]
        self.c.send(*cmds)[-1].wait()

    def run_cmds(self, commands):
        return [r.wait(5).lines for r in self.c.send(*commands)] if commands else []

    # -- which agents ------------------------------------------------------------

    def load(self):
        agents, opts = st.discover(self.run_cmds, scan=False)
        with self.lock:
            self.opts = opts
            self.agents = agents + self.hand
        self.update_states()

    def scanner(self):
        """Agents started by hand and Claude Code's states, off the main
        loop: at once, then every 3 seconds; not while the terminal is in the
        background, where nobody sees them (and an endpoint scanner would
        look at every process started)."""
        while True:
            if getattr(self, "_away_since", None) is not None:
                time.sleep(1)
                continue
            try:
                agents, opts = st.discover(self.run_cmds, scan=True)
                hand = [a for a in agents if a.kind == "pane"]
                claude = st.cached_claude_states(self.run_cmds, opts, agents)
            except Disconnected:
                return
            except Exception:
                # A slow answer, say: the next round tries again.
                log_error()
                time.sleep(3)
                continue
            with self.lock:
                changed = ([a.process_identity for a in hand] !=
                           [a.process_identity for a in self.hand]
                           or claude != self.claude)
                self.hand, self.claude = hand, claude
            if changed:
                os.write(self.wake_w, b"s")
            time.sleep(3)

    def update_states(self):
        with self.lock:
            agents = list(self.agents)
            claude = self.claude
        st.apply_states(agents, self.run_cmds(st.captures(agents)), claude)

    def away(self):
        """Seconds the terminal has been in the background, by tmux's
        focus-events; 0 while in front, or when tmux can't tell."""
        if not self.focus_events:
            return 0
        now = time.monotonic()
        if now - getattr(self, "_focus_checked", 0) >= 1:
            self._focus_checked = now
            r = self.c.run(f"list-clients -f {quote('#{==:#{client_name},' + self.client + '}')} "
                           "-F '#{client_flags}'")
            if b"focused" in b"".join(r.lines):
                self._away_since = None
            elif getattr(self, "_away_since", None) is None:
                self._away_since = now
        since = getattr(self, "_away_since", None)
        return 0 if since is None else now - since

    def visible(self):
        with self.lock:
            agents = list(self.agents)
        q = (self.query if self.query is not None else self.filter).lower()
        if not q:
            return agents
        return [a for a in agents if q in (a.label + " " + a.path + " " + a.note).lower()]

    def selected(self, vis=None):
        vis = self.visible() if vis is None else vis
        for a in vis:
            if a.key == self.sel_key:
                return a
        if vis:
            self.sel_key = vis[0].key
            return vis[0]
        return None

    # -- drawing ---------------------------------------------------------------

    def layout(self):
        """Rows of the pane: the preview's, then the separator, the keys and
        the list's. The list has a third of them, however many agents run,
        so the preview keeps its size; more agents than fit scroll."""
        cols, rows = os.get_terminal_size()
        list_rows = max(1, rows // 3 - 2)  # with the separator and keys: a third
        preview = max(0, rows - list_rows - 2)
        return cols, rows, preview, list_rows

    def draw_list(self):
        cols, rows, preview, list_rows = self.layout()
        vis = self.visible()
        current = self.selected(vis)
        out = ["\033[?2026h\033[?7l\033[?25l"]
        # The separator, then the keys.
        out.append(f"\033[{preview + 1};1H\033[0m\033[2m{'─' * cols}\033[0m")
        if self.query is None:
            head = "j/k: move · l: open · n: new · /: search · ctrl-x: stop · q: close"
            if self.filter:
                head = f"filter: {self.filter} · " + head
        else:
            head = f"search: {self.query}█   enter: open · esc: back"
        out.append(f"\033[{preview + 2};1H\033[2m{head}\033[0m\033[K")
        width = max([len(a.label) + 1 for a in vis] + [12])
        pos = vis.index(current) if current in vis else 0
        top = pos - list_rows + 1 if pos >= list_rows else 0
        home = os.environ.get("HOME", "\0")
        shown = vis[top:top + list_rows]
        for i in range(list_rows):
            out.append(f"\033[{preview + 3 + i};1H")
            if i >= len(shown):
                out.append("\033[K")
                continue
            a = shown[i]
            dot = {"working": "\033[33m●\033[39m working",
                   "waiting": "\033[1;31m●\033[22;39m \033[1mwaiting\033[22m"}.get(
                       a.state, "\033[32m●\033[39m idle   ")
            place = ("~" + a.path[len(home):]) if a.path == home or a.path.startswith(home + "/") else a.path
            line = (f"{'▌' if a is current else ' '}{dot}  {a.label.ljust(width)} "
                    f"\033[1m{os.path.basename(a.path)[:20]:20}\033[22m "
                    f"{(a.note + '  ') if a.note else ''}\033[2m{place}\033[22m")
            if a is current:
                out.append("\033[7m" + line + "\033[K\033[27m")
            else:
                out.append(line + "\033[K")
        out.append("\033[?2026l")
        sys.stdout.write("".join(out))
        sys.stdout.flush()

    def draw_preview(self, force=False):
        """The selected agent's screen, its last rows that fit, drawn where
        they changed. Returns whether anything did."""
        cols, rows, preview, _ = self.layout()
        a = self.selected()
        if a is None:
            lines = []
        else:
            r = self.c.run(f"capture-pane -epN -t {a.pane}")
            lines = [] if r.error else list(r.lines)
        key = a.key if a else None
        if key == self.preview_key and lines == self.preview_lines and not force:
            return False
        if key != self.preview_key:
            self.drawn = {}  # a different agent: every row anew
        self.preview_key, self.preview_lines = key, lines
        # Its screen to its last non-blank row; the rows that fit, from the
        # end: the newest output and the agent's input are at the bottom.
        last = 0
        for i, line in enumerate(lines):
            if st.SGR.sub(b"", line).strip():
                last = i + 1
        shown = rows_with_colours(lines[:last])[-preview:] if preview else []
        out = []
        for i in range(preview):
            row = (b"\033[0m" + shown[i] + b"\033[0m\033[K") if i < len(shown) else b"\033[0m\033[K"
            if force or self.drawn.get(i) != row:
                out.append(b"\033[%d;1H" % (i + 1) + row)
                self.drawn[i] = row
        if out:
            sys.stdout.flush()
            os.write(sys.stdout.fileno(),
                     b"\033[?2026h\033[?7l\033[?25l" + b"".join(out) + b"\033[?2026l")
        return True

    # -- acting ----------------------------------------------------------------

    def open(self, a):
        """Closes the picker. A session's agent is shown in its place; one
        started by hand, in its pane, where the terminal goes."""
        if a.kind == "pane":
            self.c.send(f"select-pane -t {self.origin}",
                        f"switch-client -c {quote(self.client)} -t {a.pane}")[-1].wait()
            return
        # Shown in another window: home first, as floating.sh does. And the
        # window as it is now: it may have been resized since the picker opened.
        _, grouped = self.send_home(a.pane)
        self.measure()
        w, h, x, y = self.geometry
        target = quote("=" + a.name + ":")
        # A placeholder where the picker is, then the agent swapped into it,
        # as floating.sh shows one; the picker's pane closes after.
        placeholder = self.c.run(
            f"new-pane -d -P -F '#{{pane_id}}' -t {self.window} -x {w} -y {h} -X {x} -Y {y} "
            f"-B {quote(self.lines)} -S {quote(self.style)} -R {quote(self.style)} "
            "'exec sleep 2147483647'").text.strip()
        self.c.send(f"set-option -w -t {target} window-size manual",
                    f"resize-window -t {target} -x {w - 2} -y {h - 2}",
                    f"set-option -p -t {placeholder} @agent_popup_placeholder_for {a.pane}",
                    f"set-option -p -t {a.pane} @agent_popup_home {quote(a.name)}",
                    f"set-option -p -t {a.pane} remain-on-exit off",
                    f"set-option -p -t {a.pane} @agent_popup_return {self.origin}",
                    *self.frame_cmds(a.pane, a.label),
                    "set-option -gF @agent_popup_seq "
                    "'#{e|+:#{?@agent_popup_seq,#{@agent_popup_seq},0},1}'",
                    f"set-option -F -t {target} @agent_popup_used '#{{@agent_popup_seq}}'",
                    f"swap-pane -d -s {a.pane} -t {placeholder}",
                    f"select-pane -t {a.pane}",
                    # Looked at: its bell no longer counts.
                    f"kill-session -C -t {quote('=' + a.name)}")[-1].wait()
        if grouped:
            subprocess.run([os.path.join(SCRIPTS, "popup-layout"), "restore", a.pane], check=True)

    def stop(self, a):
        """ctrl-x: a session goes entirely, and each of its panes' process
        groups gets a SIGTERM; an agent started by hand, its own process."""
        if a.kind == "pane":
            # The pane can outlive several agents between scans. Verify the
            # displayed process against the current pane, tty and start time.
            agents, _ = st.discover(self.run_cmds)
            hand = [item for item in agents if item.kind == "pane"]
            if any(item.process_identity == a.process_identity for item in hand):
                try:
                    os.kill(int(a.pid), signal.SIGTERM)
                except (OSError, ValueError):
                    pass
                time.sleep(0.3)
                agents, _ = st.discover(self.run_cmds)
                hand = [item for item in agents if item.kind == "pane"]
            with self.lock:
                self.hand = hand
            self.load()
            return
        # Shown somewhere, its session holds only its placeholder: home
        # first, so it goes with the session.
        self.send_home(a.pane)
        r = self.c.run(f"list-panes -s -t {quote('=' + a.name)} -F '#{{pane_pid}}'")
        self.c.run(f"kill-session -t {quote('=' + a.name)}")
        for pid in r.text.split():
            try:
                os.killpg(int(pid), signal.SIGTERM)
            except OSError:
                try:
                    os.kill(int(pid), signal.SIGTERM)
                except OSError:
                    pass
        time.sleep(0.1)
        self.load()

    # -- input -------------------------------------------------------------------

    @staticmethod
    def keys(data):
        """Splits input into keys: escape sequences whole."""
        i = 0
        while i < len(data):
            if data[i:i + 1] == b"\033" and i + 1 < len(data) and data[i + 1:i + 2] in b"[O":
                j = i + 2
                while j < len(data) and not (0x40 <= data[j] <= 0x7e):
                    j += 1
                yield data[i:j + 1]
                i = j + 1
            else:
                yield data[i:i + 1]
                i += 1

    def move(self, step, to=None):
        vis = self.visible()
        if not vis:
            return
        pos = vis.index(self.selected(vis))
        pos = to if to is not None else (pos + step) % len(vis)
        self.sel_key = vis[pos].key

    def handle(self, k):
        """Returns "open", "close", "new" or None."""
        current = self.selected()
        if k == b"\x03":
            return "close"  # ctrl-c, in either mode
        if self.query is not None:
            if len(k) == 1 and k >= b" " and k != b"\x7f":
                self.query += self.search_decoder.decode(k)
                return None
            self.search_decoder.reset()
            if k == b"\033":
                # Back to moving, keeping the filter.
                self.filter, self.query = self.query, None
            elif k in (b"\r", b"\n"):
                return "open" if current else None
            elif k in (b"\x7f", b"\x08"):
                self.query = self.query[:-1]
            elif k in (b"\033[A", b"\033OA", b"\x10"):
                self.move(-1)
            elif k in (b"\033[B", b"\033OB", b"\x0e"):
                self.move(1)
            elif k == b"\x18" and current:
                self.stop(current)
            return None
        if k in (b"j", b"\033[B", b"\033OB", b"\t"):
            self.move(1)
        elif k in (b"k", b"\033[A", b"\033OA"):
            self.move(-1)
        elif k == b"g":
            self.move(0, 0)
        elif k == b"G":
            self.move(0, -1)
        elif k in (b"l", b"\r", b"\n", b"\033[C", b"\033OC"):
            return "open" if current else None
        elif k in (b"q", b"h", b"\033", b"\033[D", b"\033OD"):
            return "close"
        elif k == b"/":
            self.query = self.filter
        elif k == b"n":
            return "new"
        elif k == b"\x18" and current:
            self.stop(current)
        return None

    def run(self):
        def resized(*_):
            self.dirty = True
        signal.signal(signal.SIGWINCH, resized)
        fd = sys.stdin.fileno()
        action = "close"
        try:
            while True:
                if self.dirty:
                    self.dirty = False
                    sys.stdout.write("\033[2J")
                    self.draw_list()
                    self.draw_preview(force=True)
                elif self.draw_preview():
                    self.changed_at = time.monotonic()
                # Fast while the agent's screen changes, slower once it's still.
                wait = FAST if time.monotonic() - self.changed_at < 1 else SLOW
                ready, _, _ = select.select([fd, self.wake_r], [], [], wait)
                if self.wake_r in ready:
                    os.read(self.wake_r, 64)
                    self.load()
                    self.dirty = True
                if fd not in ready:
                    away = self.away()
                    # Nobody sees it: no reading, no drawing, until the
                    # terminal is back, a key comes, or the timeout ends it.
                    while away and not (self.timeout and away >= self.timeout):
                        if select.select([fd], [], [], 1)[0]:
                            break
                        away = self.away()
                    if self.timeout and away >= self.timeout:
                        break  # closes the picker
                    self.events()
                    continue
                data = os.read(fd, 1024)
                if not data:
                    break
                # A lone esc: wait a moment for the rest of a sequence.
                if data == b"\033" and select.select([fd], [], [], 0.03)[0]:
                    data += os.read(fd, 1024)
                done = None
                before = (self.sel_key, self.query, self.filter)
                for k in self.keys(data):
                    done = self.handle(k)
                    if done:
                        break
                if done:
                    action = done
                    break
                # The list first, so the highlight moves at once; the
                # preview follows in the same turn of the loop.
                self.draw_list()
                if (self.sel_key, self.query, self.filter) != before:
                    self.draw_preview()
                    self.changed_at = time.monotonic()
        except Disconnected:
            action = "gone"
        except Exception:
            log_error()
            action = "close"
        finally:
            # A signal (a resize, say) can interrupt this; Python doesn't
            # retry it as it does most calls.
            for _ in range(5):
                try:
                    termios.tcsetattr(fd, termios.TCSADRAIN, self.saved_tty)
                    break
                except termios.error:
                    continue
        try:
            if action == "open":
                self.open(self.selected())
            elif action in ("close", "new"):
                self.c.send(f"select-pane -t {self.origin}")[-1].wait()
            if action == "new":
                # The agent menu for the pane the picker was opened over. Its
                # own session, so closing this pane doesn't take it along.
                subprocess.Popen([os.path.join(SCRIPTS, "choose-agent"), self.client, self.origin,
                                  "picker"],
                                 stdin=subprocess.DEVNULL, stdout=subprocess.DEVNULL,
                                 stderr=subprocess.DEVNULL, start_new_session=True)
            # Last: this ends the picker's own process.
            if self.me:
                self.c.send(f"kill-pane -t {self.me}")
            self.c.close()
        except Disconnected:
            pass

    def events(self):
        changed = False
        while not self.c.notes.empty():
            _, line = self.c.notes.get()
            if line == b"%disconnected":
                raise Disconnected()
            if line.startswith(b"%sessions-changed") or line.startswith(b"%unlinked-window-close"):
                changed = True
            elif line.startswith(b"%subscription-changed act "):
                act = line.split(b" : ", 1)[1]
                if self.activity is not None and act != self.activity:
                    with self.lock:
                        before = [(a.key, a.state) for a in self.agents]
                    self.update_states()
                    with self.lock:
                        now = [(a.key, a.state) for a in self.agents]
                    if before != now:
                        self.draw_list()
                self.activity = act
        if changed:
            self.load()
            self.dirty = True


def log_error():
    """Shown nowhere else: the pane closes with the picker."""
    import traceback
    log = os.path.join(os.environ.get("TMPDIR", "/tmp"), "agent-popup-picker.log")
    with open(log, "a") as f:
        traceback.print_exc(file=f)


if __name__ == "__main__":
    if os.environ.get("AGENT_POPUP_DEBUG"):
        import faulthandler
        faulthandler.register(signal.SIGUSR1, file=open(os.path.join(
            os.environ.get("TMPDIR", "/tmp"), "agent-popup-stack.log"), "a"), all_threads=True)
    try:
        interactive()
        Picker().run()
    except Exception:
        log_error()
        raise
