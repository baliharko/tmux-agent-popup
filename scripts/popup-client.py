#!/usr/bin/env python3
"""Keep the cursor hidden while the nested tmux client paints a frame.

tmux draws a popup's output on the terminal as it reads it, with the cursor
showing, and ignores synchronized output (mode 2026) there, even in tmux
3.8. The nested client only hides the cursor in frames the agent marked as
synchronized; a cursor an agent hides and shows within one frame never
reaches its output. So the cursor flashes wherever the terminal happens to
look: on the spinner, in the middle of a line being redrawn.

Instead, treat each burst of output as a frame: hold it until the client goes
quiet, hide the cursor, then pass the frame on with the cursor the client
asked for last. Use a pty so tmux still gets a terminal, including input and
resize events.
"""
import errno
import fcntl
import os
import pty
import re
import select
import signal
import sys
import termios
import time
import tty

# The nested client writes a frame in one go; a gap this long ends it.
QUIET = 0.002
# Pass on long bursts this often, still hidden, so output keeps flowing.
MAX_HOLD = 0.03
# Asks for the cursor position. tmux answers it for the popup, after it has
# applied what came before; the nested client never asks it.
QUERY = b"\x1b[6n"
# How long to wait for the answer; after a few misses, stop asking.
REPLY_WAIT = 0.05
MISSES = 3


class CursorFrames:
    """Owns the cursor's visibility: the client's own requests are recorded,
    not passed on, and applied once its frame is complete."""
    pattern = re.compile(rb"\x1b\[\?25([hl])")
    hide = b"\x1b[?25l"
    show = b"\x1b[?25h"

    def __init__(self):
        self.pending = b""   # an incomplete sequence held for the next read
        self.visible = True  # what the client asked for
        self.shown = True    # what the popup last received

    def feed(self, data):
        """Return data for the popup, with the cursor hidden first."""
        data = self.pending + data
        self.pending = b""
        # Hold back a suffix that could still become one of our sequences:
        # a read need not end at a sequence boundary.
        tail = data.rfind(b"\x1b")
        if tail >= 0 and (self.show.startswith(data[tail:]) or
                          self.hide.startswith(data[tail:])) and \
                data[tail:] not in (self.show, self.hide):
            self.pending, data = data[tail:], data[:tail]
        out = [self.hide] if self.shown and data else []
        self.shown = self.shown and not data
        start = 0
        for match in self.pattern.finditer(data):
            out.append(data[start:match.start()])
            self.visible = match.group(1) == b"h"
            start = match.end()
        out.append(data[start:])
        return b"".join(out)

    def end(self):
        """Return what finishes a frame: the cursor the client asked for."""
        if self.pending or self.shown == self.visible:
            return b""  # a sequence is still arriving: stay hidden
        self.shown = self.visible
        return self.show if self.visible else self.hide


def write_all(fd, data):
    while data:
        count = os.write(fd, data)
        data = data[count:]


class Replies:
    """Keys typed into the popup, less tmux's replies to our queries."""
    pattern = re.compile(rb"\x1b\[[0-9]+;[0-9]+R")
    partial = re.compile(rb"\x1b(\[([0-9]+(;[0-9]*)?)?)?\Z")

    def __init__(self):
        self.awaiting = 0  # replies still to come
        self.held = b""    # what may be the start of one

    def feed(self, data, hold=False):
        """Return the keys in data, without the replies awaited. With hold,
        keep back what may be the start of a reply, for the next read."""
        data = self.held + data
        self.held = b""
        out, start = [], 0
        for match in self.pattern.finditer(data):
            if not self.awaiting:
                break
            out.append(data[start:match.start()])
            start = match.end()
            self.awaiting -= 1
        rest = data[start:]
        if hold and self.awaiting:
            match = self.partial.search(rest)
            if match:
                self.held, rest = rest[match.start():], rest[:match.start()]
        out.append(rest)
        return b"".join(out)


def main():
    original = termios.tcgetattr(0)
    size = fcntl.ioctl(0, termios.TIOCGWINSZ, b"\0" * 8)
    pid, fd = pty.fork()
    if pid == 0:
        fcntl.ioctl(0, termios.TIOCSWINSZ, size)
        os.environ["AGENT_POPUP_RELAY"] = str(os.getppid())
        os.execv(sys.argv[1], sys.argv[1:])

    def resize(*_):
        fcntl.ioctl(fd, termios.TIOCSWINSZ,
                    fcntl.ioctl(0, termios.TIOCGWINSZ, b"\0" * 8))

    def stop(*_):
        raise SystemExit(0)

    signal.signal(signal.SIGWINCH, resize)
    for sig in (signal.SIGHUP, signal.SIGTERM, signal.SIGINT):
        signal.signal(sig, stop)
    replies = Replies()
    misses = 0

    def write_frame(data):
        """Pass a frame on with the cursor hidden first, if it is to be.

        tmux applies a popup's cursor mode once it has handled a read, but
        draws the cells of that read straight away: hiding the cursor in the
        same write still shows it moving over the start of the frame. So hide
        it on its own, and wait until tmux has handled that."""
        nonlocal misses
        if data.startswith(CursorFrames.hide):
            data = data[len(CursorFrames.hide):]
            if misses < MISSES:
                write_all(1, CursorFrames.hide + QUERY)
                replies.awaiting += 1
                deadline = time.monotonic() + REPLY_WAIT
                while replies.awaiting:
                    left = deadline - time.monotonic()
                    if left <= 0 or not select.select([0], [], [], left)[0]:
                        break
                    keys = os.read(0, 65536)
                    if not keys:
                        break  # the popup is closing
                    write_all(fd, replies.feed(keys, hold=True))
                write_all(fd, replies.feed(b""))
                misses = misses + 1 if replies.awaiting else 0
            else:
                # Without answers, wait until tmux has read the hide (on
                # macOS; elsewhere tcdrain may not wait for a pty's reader).
                write_all(1, CursorFrames.hide)
                try:
                    termios.tcdrain(1)
                except termios.error:
                    pass  # the popup is closing; the write below will tell
        write_all(1, data)

    frames = CursorFrames()
    held = []          # output of the frame in progress, not yet passed on
    held_since = 0.0   # when the first of it arrived
    last_output = None  # while a frame is in progress, its latest output
    ready_for_input = False
    try:
        # Do not flush keys typed while the popup was opening. tmux flushes
        # its own pty on startup, so hold input until its first output too.
        tty.setraw(0, termios.TCSANOW)
        while True:
            timeout = None
            if last_output is not None:
                now = time.monotonic()
                timeout = last_output + QUIET - now
                if held:
                    timeout = min(timeout, held_since + MAX_HOLD - now)
                timeout = max(0, timeout)
            ready, _, _ = select.select([0, fd] if ready_for_input else [fd],
                                        [], [], timeout)
            now = time.monotonic()
            if fd in ready:
                try:
                    data = os.read(fd, 65536)
                except OSError as exc:
                    if exc.errno != errno.EIO:
                        raise
                    break
                if not data:
                    break
                if not held:
                    held_since = now
                held.append(frames.feed(data))
                last_output = now
                ready_for_input = True
            # Before write_frame, which may read keys itself.
            if 0 in ready:
                data = os.read(0, 65536)
                if not data:
                    break
                write_all(fd, replies.feed(data))
            if last_output is not None and now - last_output >= QUIET:
                # The frame is complete (or a sequence in it is still on its
                # way, and the cursor stays hidden until the next frame).
                held.append(frames.end())
                last_output = None
            if held and (last_output is None or now - held_since >= MAX_HOLD):
                write_frame(b"".join(held))
                held = []
    finally:
        if held:
            write_all(1, b"".join(held))
        os.close(fd)  # HUP the client; the agent's session keeps running.
        try:
            termios.tcsetattr(0, termios.TCSADRAIN, original)
        except termios.error as exc:
            if exc.args[0] != errno.EIO:  # popup already closed
                raise
        finally:
            _, status = os.waitpid(pid, 0)
    return os.WEXITSTATUS(status) if os.WIFEXITED(status) else 128 + os.WTERMSIG(status)


if __name__ == "__main__":
    sys.exit(main())
