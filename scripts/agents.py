#!/usr/bin/env python3
"""The agent picker (prefix u), run by choose-session in a floating pane.

The list sits over the top of the slot where an agent is shown (see
floating.sh). Moving through the list shows the selected agent's own pane in
the slot, swapped in as floating.sh shows one: the preview is the agent
itself, drawn by tmux, live. Opening it closes the list and leaves the agent
shown. An agent started by hand in an ordinary pane stays where it is: the
slot shows a copy of its screen, and opening it switches to its pane.

All tmux work goes through one control-mode connection (tmuxcm), so a key
starts no processes. Which agents run, and their states, come from
agentstate.py; the scan for hand-started agents and Claude Code's own status
run on a thread.

  agents.py      in the list's pane, as prefix u (agent-popup.tmux) or
                 choose-session start it

prefix u notes where it was pressed in the window options
@agent_popup_picker_client and @agent_popup_picker_pane.

Keys: j/k or down/up move, g/G the ends, l or enter opens, / searches
(esc back), n starts a new agent (the agent menu), ctrl-x stops the
selected agent, h, q or esc closes.
"""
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


class Picker:
    def __init__(self, argv):
        # Raw first, keeping keys typed while the picker starts (TCSAFLUSH,
        # setraw's default, would drop them).
        fd = sys.stdin.fileno()
        self.saved_tty = termios.tcgetattr(fd)
        tty.setraw(fd, termios.TCSANOW)
        sock, _, session = os.environ["TMUX"].split(",")
        env = {k: v for k, v in os.environ.items() if k not in ("TMUX", "TMUX_PANE")}
        # Attached to the session the picker's window is in ($TMUX names it).
        self.c = Control(["-S", sock], "$" + session, env=env)
        self.c.ready.wait()
        self.me = os.environ.get("TMUX_PANE", "")
        self.setup()
        self.lock = threading.Lock()  # agents, hand, claude
        self.agents = []
        self.hand = []          # hand-started agents, from the scan
        self.claude = {}        # Claude Code's own states, by tty
        self.opts = {}
        self.sel_key = None     # (kind, name) of the selected agent
        self.query = None       # None: navigation; a string: searching
        self.filter = ""        # a search kept after esc, in navigation
        self.previewed = self.shown_before  # agent pane in the slot
        self.home = ""          # its session
        self.copying = None     # a hand-started agent whose screen the slot shows
        self.copied = None
        self.fifo = self.fifo_fd = None
        self.dirty = True
        self.activity = None
        self.c.run("refresh-client -B 'act::#{S:#{session_name}=#{window_activity} }'")
        # Pausing needs tmux to know when the terminal is in the background.
        r = self.c.run("display-message -p '#{focus-events} #{@agent_popup_picker_timeout}'")
        focus, _, timeout = r.text.partition(" ")
        self.focus_events = focus in ("1", "on")  # a format gives flags as 1
        self.timeout = int(timeout) if timeout.isdigit() else 1800
        self.load()
        if not self.agents:
            # Maybe agents started by hand (the scan takes a moment); else
            # the agent menu, to start one, as prefix A.
            agents, _ = st.discover(self.run_cmds, scan=True)
            with self.lock:
                self.hand = [a for a in agents if a.kind == "pane"]
            self.load()
        self.none = not self.agents
        for a in self.agents:
            if a.pane == self.previewed:
                self.sel_key, self.home = a.key, a.name
        self.wake_r, self.wake_w = os.pipe()  # the scan thread wakes the loop
        threading.Thread(target=self.scanner, daemon=True).start()

    def setup(self):
        """What choose-session used to do, over the connection: where the
        picker was opened (prefix u notes the client and pane on the window,
        as formats can't go into the list pane's command), the slot (an
        agent shown there already, or a placeholder of the picker's own),
        and the list's place over it."""
        me = self.me
        r = self.c.run(f"display-message -p -t {me} " + quote("\t".join((
            "#{window_id}", "#{session_id}", "#{window_width}", "#{window_height}",
            "#{@agent_popup_picker_client}", "#{@agent_popup_picker_pane}",
            # display-message runs strftime too: %% for a literal %.
            "#{?@agent_popup_width,#{@agent_popup_width},90%%}",
            "#{?@agent_popup_height,#{@agent_popup_height},90%%}",
            "#{?@agent_popup_border,#{@agent_popup_border},rounded}",
            "#{?@agent_popup_border_style,#{@agent_popup_border_style},fg=green}"))))
        f = r.text.split("\t")
        (self.window, self.wsession, ww, wh, self.client, self.origin,
         opt_w, opt_h, lines, style) = f
        ww, wh = int(ww), int(wh)

        def size(opt, whole):
            n = whole * int(opt[:-1]) // 100 if opt.endswith("%") else int(opt)
            return max(min(n, whole), 5)
        w, h = size(opt_w, ww), size(opt_h, wh)
        x, y = (ww - w) // 2, (wh - h) // 2
        lines = "single" if lines == "rounded" else lines  # pane frames aren't rounded
        self.frame = [lines, style, style]
        # An agent shown in the window: it's the slot; the picker goes back
        # to the pane under it.
        self.shown_before = self.slot = ""
        r = self.c.run(f"list-panes -t {self.window} -F "
                       "'#{pane_id} #{@agent_popup_home} #{@agent_popup_return}'")
        for line in r.text.splitlines():
            pane, _, rest = line.partition(" ")
            home, _, back = rest.partition(" ")
            if home:
                self.shown_before = pane
                if back.startswith("%"):
                    self.origin = back
                r2 = self.c.run(f"display-message -p -t {quote('=' + home + ':')} '#{{pane_id}}'")
                self.slot = r2.text.strip()
                break
        if not self.slot:
            self.slot = self.c.run(
                f"new-pane -d -P -F '#{{pane_id}}' -t {self.window} -x {w} -y {h} -X {x} -Y {y} "
                f"-B {quote(lines)} -S {quote(style)} -R {quote(style)} 'exec sleep 2147483647'"
            ).text.strip()
        title = quote("\ue0b3 Agents \ue0b1")
        # The list in front, over the top of the slot (place() moves it to
        # where it hides least), as wide as the slot.
        self.c.send(f"move-pane -t {me} -z 0",
                    f"resize-pane -t {me} -x {w}",
                    f"move-pane -t {me} -X {x} -Y {y}",
                    f"set-option -p -t {me} remain-on-exit off",
                    f"set-option -p -t {me} @agent_popup_list on",
                    f"set-option -p -t {me} @agent_popup_title {title}",
                    f"set-option -p -t {me} pane-border-lines {quote(lines)}",
                    f"set-option -p -t {me} pane-border-style {quote(style)}",
                    f"set-option -p -t {me} pane-active-border-style {quote(style)}",
                    f"set-option -w -t {self.window} pane-border-status top-floating",
                    f"set-option -w -t {self.window} pane-border-format "
                    + quote("#{?@agent_popup_title,#{@agent_popup_title},#{pane_title}}"))

    def run_cmds(self, commands):
        return [r.wait(5).lines for r in self.c.send(*commands)] if commands else []

    # -- which agents -------------------------------------------------------

    def load(self):
        agents, opts = st.discover(self.run_cmds, scan=False)
        with self.lock:
            self.opts = opts
            self.agents = agents + self.hand
            count = len(self.agents)
        self.update_states()
        self.fit(count)

    def place(self, lines):
        """Puts the list where it hides the least of the agent under it:
        just below its screen, given as its rows, if there's room there,
        else over the top of it (its oldest output; an agent's newest output
        and its input are at the bottom of a full screen)."""
        if not self.me:
            return
        if getattr(self, "_slot_top", None) is None:
            # Whatever is in the slot now: the agent just swapped in.
            r = self.c.run(f"display-message -p -t {self.previewed or self.slot} "
                           "'#{pane_top} #{pane_height}'")
            try:
                top, height = r.text.split()
            except ValueError:
                return  # gone from under us; the next preview places it
            self._slot_top, self._slot_h = int(top), int(height)
        used = 0
        for i, line in enumerate(lines):
            if st.SGR.sub(b"", line).strip():
                used = i + 1
        h = getattr(self, "_height", 0)
        # The list's frame starts on the row after the agent's last one.
        y = self._slot_top + used if used and used + h <= self._slot_h else self._slot_top - 1
        if y != getattr(self, "_list_y", None):
            self._list_y = y
            self.c.send(f"move-pane -t {self.me} -Y {y}")

    def fit(self, count):
        """The list's pane: a row per agent, the keys and its frame, up to
        half the slot."""
        if not self.me:
            return
        w, h = self.slot_size()
        want = min(count + 3, max(4, (h + 2) // 2))
        if want != getattr(self, "_height", None):
            self._height = want
            self.c.send(f"resize-pane -t {self.me} -y {want}")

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
            if b"focused" in b"".join(r.lines) or not self.focus_events:
                self._away_since = None
            elif getattr(self, "_away_since", None) is None:
                self._away_since = now
        since = getattr(self, "_away_since", None)
        return 0 if since is None else now - since

    def scanner(self):
        """Hand-started agents and Claude Code's states, off the main loop:
        at once, then every 3 seconds; not while the terminal is in the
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
            except Exception:
                return
            with self.lock:
                changed = ([a.key for a in hand] != [a.key for a in self.hand]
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

    # -- the slot -----------------------------------------------------------

    def slot_size(self):
        """The size of an agent in the slot (it changes with the window)."""
        pane = self.previewed or self.slot
        r = self.c.run(f"display-message -p -t {pane} '#{{pane_width}} #{{pane_height}}'")
        try:
            w, h = r.text.split()
        except ValueError:
            return getattr(self, "_last_size", (80, 24))
        self._last_size = (int(w), int(h))
        return self._last_size

    def put_back_cmds(self):
        """Commands that put the previewed agent back in its session, at its
        present size, and the slot placeholder back in the slot."""
        if not self.previewed:
            return []
        w, h = self.slot_size()
        pane = self.previewed
        return [f"resize-window -t {quote('=' + self.home + ':')} -x {w} -y {h}",
                f"swap-pane -d -s {pane} -t {self.slot}",
                # Back in the slot, the placeholder holds nobody's place:
                # float-reap would take it once that agent is gone.
                f"set-option -pu -t {self.slot} @agent_popup_placeholder_for",
                f"set-option -pu -t {pane} @agent_popup_home",
                f"set-option -pu -t {pane} @agent_popup_return",
                f"set-option -pu -t {pane} @agent_popup_title"]

    def put_back(self):
        cmds = self.put_back_cmds()
        if cmds:
            self.c.send(*cmds)[-1].wait()
        self.previewed = self.home = ""

    def preview(self, a):
        """Shows <a> in the slot. One batch, not waited for: the answers are
        read and dropped as they come."""
        if a.kind == "pane":
            if self.previewed:
                self.put_back()
            if self.copying != a.pane:
                self.copying, self.copied = a.pane, None
                self.copy_screen()
            return
        self.copying = None
        if a.pane == self.previewed:
            return
        w, h = self.slot_size()
        cmds = self.put_back_cmds()
        target = quote("=" + a.name + ":")
        title = quote(" " + a.label + " ")
        cmds += [f"set-option -w -t {target} window-size manual",
                 f"resize-window -t {target} -x {w} -y {h}",
                 f"swap-pane -d -s {a.pane} -t {self.slot}",
                 f"set-option -p -t {self.slot} @agent_popup_placeholder_for {a.pane}",
                 f"set-option -p -t {a.pane} @agent_popup_home {quote(a.name)}",
                 f"set-option -p -t {a.pane} remain-on-exit off",
                 *([f"set-option -p -t {a.pane} pane-border-lines {quote(self.frame[0])}",
                    f"set-option -p -t {a.pane} pane-border-style {quote(self.frame[1])}",
                    f"set-option -p -t {a.pane} pane-active-border-style {quote(self.frame[2])}"]
                   if self.frame else []),
                 f"set-option -p -t {a.pane} @agent_popup_return {self.origin}",
                 f"set-option -p -t {a.pane} @agent_popup_title {title}",
                 # Looked at: its bell no longer counts.
                 f"kill-session -C -t {quote('=' + a.name)}"]
        rs = self.c.send(*cmds, f"capture-pane -p -t {a.pane}")
        self.previewed, self.home = a.pane, a.name
        self.place(rs[-1].wait().lines)

    def copy_screen(self):
        """The slot shows a copy of a hand-started agent's screen: its
        placeholder becomes `cat` of a FIFO the picker writes frames to.
        Lines are clipped (no wrap); the bottom rows show."""
        if not self.copying:
            return
        if self.fifo_fd is None:
            self.fifo = os.path.join(os.environ.get("TMPDIR", "/tmp"),
                                     f"agent-popup-copy-{os.getpid()}")
            try:
                os.unlink(self.fifo)
            except OSError:
                pass
            os.mkfifo(self.fifo, 0o600)
            # Read-write: opening doesn't wait for cat.
            self.fifo_fd = os.open(self.fifo, os.O_RDWR | os.O_NONBLOCK)
            self.c.run(f"respawn-pane -k -t {self.slot} {quote('exec cat ' + quote(self.fifo))}")
        r = self.c.run(f"capture-pane -epN -t {self.copying}")
        if r.error or r.lines == self.copied:
            return
        self.copied = r.lines
        w, h = self.slot_size()
        lines = list(r.lines)
        while lines and not st.SGR.sub(b"", lines[-1]).strip():
            lines.pop()
        lines = lines[-h:]
        self.place(lines)
        frame = (b"\033[?2026h\033[?25l\033[?7l\033[H\033[2J\033[0m"
                 + b"\033[0m\r\n".join(lines) + b"\033[0m\033[?2026l")
        try:
            os.write(self.fifo_fd, frame)
        except OSError:
            pass  # cat is behind: the next change brings it up to date

    def open(self, a):
        if a.kind == "pane":
            self.close()
            self.c.run(f"switch-client -c {quote(self.client)} -t {a.pane}")
            return
        self.preview(a)
        self.c.send("set-option -gF @agent_popup_seq "
                    "'#{e|+:#{?@agent_popup_seq,#{@agent_popup_seq},0},1}'",
                    f"set-option -F -t {quote('=' + a.name + ':')} @agent_popup_used "
                    "'#{@agent_popup_seq}'",
                    f"select-pane -t {self.previewed}")[-1].wait()
        self.previewed = ""  # stays shown

    def close(self):
        """Nothing shown: the preview goes home, the slot closes."""
        self.put_back()
        self.c.send(f"kill-pane -t {self.slot}", f"select-pane -t {self.origin}")[-1].wait()

    def stop(self, a):
        """ctrl-x: a session goes entirely, and each of its panes' process
        groups gets a SIGTERM; a hand-started agent, its own process."""
        if a.kind == "pane":
            try:
                os.kill(int(a.pid), signal.SIGTERM)
            except (OSError, ValueError):
                pass
            time.sleep(0.3)  # let it exit before the list is loaded again
            with self.lock:
                self.hand = [h for h in self.hand if h.key != a.key]
            self.load()
            return
        if a.pane == self.previewed:
            self.put_back()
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

    # -- drawing ------------------------------------------------------------

    def draw(self):
        cols, rows = os.get_terminal_size()
        vis = self.visible()
        current = self.selected(vis)
        # No wrapping: a long path is cut at the edge, not carried onto the
        # next row.
        out = ["\033[?2026h\033[?7l\033[H\033[?25l"]
        if self.query is None:
            head = "j/k: move · l: open · n: new · /: search · ctrl-x: stop · q: close"
            if self.filter:
                head = f"filter: {self.filter} · " + head
        else:
            head = f"search: {self.query}█   enter: open · esc: back"
        # Each row placed, not ended with a newline: one after the last row
        # would scroll the header away.
        out.append(f"\033[2m{head[:cols]}\033[0m\033[K")
        width = max([len(a.label) + 1 for a in vis] + [12])
        avail = rows - 1
        pos = vis.index(current) if current in vis else 0
        top = pos - avail + 1 if pos >= avail else 0
        home = os.environ.get("HOME", "\0")
        for row, a in enumerate(vis[top:top + avail], start=2):
            out.append(f"\033[{row};1H")
            dot = {"working": "\033[33m●\033[39m working",
                   "waiting": "\033[1;31m●\033[22;39m \033[1mwaiting\033[22m"}.get(
                       a.state, "\033[32m●\033[39m idle   ")
            place = a.path.replace(home, "~", 1) if a.path.startswith(home) else a.path
            line = (f"{'▌' if a is current else ' '}{dot}  {a.label.ljust(width)} "
                    f"\033[1m{os.path.basename(a.path)[:20]:20}\033[22m "
                    f"{(a.note + '  ') if a.note else ''}\033[2m{place}\033[22m")
            if a is current:
                out.append("\033[7m" + line + "\033[K\033[27m")
            else:
                out.append(line + "\033[K")
        out.append("\r\n\033[J" if len(vis) - top < avail else "")
        out.append("\033[?2026l")
        sys.stdout.write("".join(out))
        sys.stdout.flush()

    # -- input --------------------------------------------------------------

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
            elif len(k) == 1 and k >= b" ":
                self.query += k.decode(errors="ignore")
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
        elif k in (b"q", b"h", b"\033", b"\x03", b"\033[D", b"\033OD"):
            return "close"
        elif k == b"/":
            self.query = self.filter
        elif k == b"n":
            return "new"
        elif k == b"\x18" and current:
            self.stop(current)
        return None

    def run(self):
        if self.none:
            self.close()
            subprocess.Popen([os.path.join(SCRIPTS, "choose-agent"), self.client, self.origin],
                             stdin=subprocess.DEVNULL, stdout=subprocess.DEVNULL,
                             stderr=subprocess.DEVNULL, start_new_session=True)
            self.c.send(f"kill-pane -t {self.me}")
            self.c.close()
            return

        def resized(*_):
            # The window changed: the slot moved, and the list with it.
            self.dirty = True
            self._slot_top = self._list_y = None
        signal.signal(signal.SIGWINCH, resized)
        fd = sys.stdin.fileno()
        action = "close"
        try:
            while True:
                # A key first: the list, so the highlight moves before tmux
                # redraws the slot, then the preview. tmux's notifications
                # (states) only when no key is waiting.
                if self.dirty:
                    self.draw()
                    self.dirty = False
                current = self.selected()
                if current:
                    self.preview(current)
                ready, _, _ = select.select([fd, self.wake_r], [], [],
                                            0.1 if self.copying else 0.2)
                if self.wake_r in ready:
                    os.read(self.wake_r, 64)
                    self.load()
                    self.dirty = True
                if fd not in ready:
                    away = self.away()
                    if self.timeout and away >= self.timeout:
                        break  # closes the picker
                    if not away:
                        self.events()
                        # The list moves down as the agent's screen grows.
                        if self.previewed:
                            self.place(self.c.run(f"capture-pane -p -t {self.previewed}").lines)
                    continue
                data = os.read(fd, 1024)
                if not data:
                    break
                # A lone esc: wait a moment for the rest of a sequence.
                if data == b"\033" and select.select([fd], [], [], 0.03)[0]:
                    data += os.read(fd, 1024)
                done = None
                self.dirty = True
                for k in self.keys(data):
                    done = self.handle(k)
                    if done:
                        break
                if done:
                    action = done
                    break
        except Disconnected:
            action = "gone"
        except Exception:
            # Still close: a picker that dies leaves its slot and agent out.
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
                self.close()
            if action == "new":
                # The agent menu for the pane the picker was opened over. Its
                # own session, so closing this pane doesn't take it along.
                subprocess.Popen([os.path.join(SCRIPTS, "choose-agent"), self.client, self.origin,
                                  "picker"],
                                 stdin=subprocess.DEVNULL, stdout=subprocess.DEVNULL,
                                 stderr=subprocess.DEVNULL, start_new_session=True)
            if self.me:
                self.c.send(f"kill-pane -t {self.me}")
            self.c.close()
        except Disconnected:
            pass
        finally:
            if self.fifo:
                try:
                    os.unlink(self.fifo)
                except OSError:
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
                        self.dirty |= before != [(a.key, a.state) for a in self.agents]
                self.activity = act
        if changed:
            self.load()
            self.dirty = True
        # A hand-started agent's copy follows its screen.
        self.copy_screen()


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
        Picker(sys.argv[1:]).run()
    except Exception:
        log_error()
        raise
