"""Minimal tmux control-mode client (Phase 2 prototype, Python 3.9 stdlib).

One `tmux -C attach` process per connection, read as bytes on a reader
thread. Command responses are matched to requests in order; a block ends only
at "%end"/"%error" carrying the same time and command number as its "%begin",
so a captured screen line that happens to start with "%end" cannot end it.
Notifications (lines starting with "%" outside a block) go to a queue.

Only blocks flagged 1 answer this client's commands. Blocks flagged 0 come
from elsewhere, such as hooks run while this client is the current one, and
the attach itself: they are read and dropped, or every later answer would go
to the wrong request.
"""
import os
import queue
import re
import subprocess
import threading
import time

BEGIN = re.compile(rb"^%begin (\d+) (\d+) (\d+)$")


def quote(arg):
    """Quote one argument for tmux's command parser."""
    return "'" + str(arg).replace("'", "'\\''") + "'"


class Disconnected(Exception):
    pass


class Response:
    __slots__ = ("lines", "error", "event", "sent", "done")

    def __init__(self):
        self.lines = []
        self.error = False
        self.event = threading.Event()
        self.sent = time.monotonic()
        self.done = None

    def wait(self, timeout=5.0):
        if not self.event.wait(timeout):
            raise TimeoutError("tmux did not answer")
        if self.error is None:
            raise Disconnected()
        return self

    @property
    def text(self):
        return b"\n".join(self.lines).decode("utf-8", "replace")


class Control:
    def __init__(self, tmux_args, session, flags="no-output,ignore-size,read-only",
                 env=None):
        self.started = time.monotonic()
        cmd = ["tmux", *tmux_args, "-C", "attach-session", "-t", session]
        if flags:
            cmd += ["-f", flags]
        self.proc = subprocess.Popen(cmd, stdin=subprocess.PIPE, stdout=subprocess.PIPE,
                                     stderr=subprocess.DEVNULL, env=env, bufsize=0)
        self.pending = queue.Queue()  # Responses in send order
        self.notes = queue.Queue()  # (arrival, line)
        self.lock = threading.Lock()
        self.closed = threading.Event()
        # Set when the attach's own block (flagged 0) has been read.
        self.ready = Response()
        self.reader = threading.Thread(target=self._read, daemon=True)
        self.reader.start()

    def _read(self):
        out = self.proc.stdout
        buf = b""
        block = None  # (time, number) of the open block
        current = None
        try:
            while True:
                chunk = os.read(out.fileno(), 65536)
                if not chunk:
                    break
                buf += chunk
                *lines, buf = buf.split(b"\n")
                now = time.monotonic()
                for line in lines:
                    if block is None:
                        m = BEGIN.match(line)
                        if m:
                            block = (m.group(1), m.group(2))
                            if m.group(3) == b"1":
                                current = self.pending.get()
                            else:
                                current = Response()  # not ours: dropped
                                if not self.ready.event.is_set():
                                    current = self.ready
                        elif line.startswith(b"%"):
                            self.notes.put((now, line))
                        continue
                    if line.startswith(b"%end ") or line.startswith(b"%error "):
                        parts = line.split(b" ")
                        if len(parts) == 4 and (parts[1], parts[2]) == block:
                            current.error = parts[0] == b"%error"
                            current.done = now
                            current.event.set()
                            block = current = None
                            continue
                    current.lines.append(line)
        finally:
            self.closed.set()
            if current is not None:
                current.error = None
                current.event.set()
            while True:
                try:
                    r = self.pending.get_nowait()
                except queue.Empty:
                    break
                r.error = None
                r.event.set()
            self.notes.put((time.monotonic(), b"%disconnected"))

    def send(self, *commands):
        """Send commands, one per line; returns their Responses."""
        if self.closed.is_set():
            raise Disconnected()
        rs = []
        data = b""
        with self.lock:
            for c in commands:
                r = Response()
                self.pending.put(r)
                rs.append(r)
                data += c.encode() + b"\n"
            try:
                self.proc.stdin.write(data)
            except (BrokenPipeError, OSError):
                raise Disconnected()
        return rs

    def run(self, command, timeout=5.0):
        return self.send(command)[0].wait(timeout)

    def close(self, timeout=2.0):
        try:
            self.proc.stdin.close()
        except OSError:
            pass
        try:
            self.proc.wait(timeout)
        except subprocess.TimeoutExpired:
            self.proc.kill()
            self.proc.wait()
        self.reader.join(timeout)
