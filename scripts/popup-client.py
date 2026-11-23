#!/usr/bin/env python3
"""Show the nested tmux client's frames in a popup without cursor flashes.

tmux draws a popup's output on the terminal as it reads it, with the cursor
showing at each step, and ignores synchronized output (mode 2026) in popups,
even in tmux 3.8. So the terminal can show the cursor anywhere in a frame:
on the spinner, in the middle of a line being redrawn. Hiding the cursor
does not help: tmux applies that only after drawing what came with it, and
a hide on its own is drawn too, as a cursor that blinks off every frame.

tmux does bracket a read with synchronized output when the first thing it
draws is a clear. So give the nested client one column less than the popup,
which leaves the popup's bottom-right cell to us, and start each write with
a clear of that cell. Each burst of the client's output is one frame (it
ends when the client goes quiet), passed on in writes that tmux reads whole
(macOS ptys pass at most 1024 bytes a read), one at a time: a cursor
position query after each tells when tmux is done with it. A frame that
takes more than one write is drawn with the cursor hidden.

Use a pty so tmux still gets a terminal, including input and resize events.
"""
import errno
import fcntl
import os
import pty
import re
import select
import signal
import struct
import sys
import termios
import time
import tty

# The nested client writes a frame in one go; a gap this long ends it.
QUIET = 0.002
# Pass on long bursts this often, still hidden, so output keeps flowing.
MAX_HOLD = 0.03
# Starts each write: save the cursor, clear the popup's bottom-right cell
# (never the client's), restore the cursor. tmux brackets the read with
# synchronized output, so the terminal draws it all at once.
SYNC = b"\x1b7\x1b[m\x1b[9999;9999H\x1b[J\x1b8"
# Ends each write: asks for the cursor position. tmux answers once it has
# handled the write; the nested client never asks it.
QUERY = b"\x1b[6n"
# What may follow SYNC in one write: the rest of a 1024-byte pty read.
PIECE = 1024 - len(SYNC) - len(QUERY) - 16
# How long to wait for the answer; after a few misses, stop asking.
REPLY_WAIT = 0.05
MISSES = 3


class CursorFrames:
    """Records the cursor visibility the client asks for, taking it out of
    its output so it can be applied when a frame is complete."""
    pattern = re.compile(rb"\x1b\[\?25([hl])")
    hide = b"\x1b[?25l"
    show = b"\x1b[?25h"

    def __init__(self):
        self.pending = b""   # an incomplete sequence held for the next read
        self.visible = True  # what the client asked for

    def feed(self, data):
        data = self.pending + data
        self.pending = b""
        # Hold back a suffix that could still become one of our sequences:
        # a read need not end at a sequence boundary.
        tail = data.rfind(b"\x1b")
        if tail >= 0 and (self.show.startswith(data[tail:]) or
                          self.hide.startswith(data[tail:])) and \
                data[tail:] not in (self.show, self.hide):
            self.pending, data = data[tail:], data[:tail]
        out, start = [], 0
        for match in self.pattern.finditer(data):
            out.append(data[start:match.start()])
            self.visible = match.group(1) == b"h"
            start = match.end()
        out.append(data[start:])
        return b"".join(out)


def pieces(data, size=PIECE):
    """Split data into parts of about size bytes, before control sequences,
    so nothing is cut in half."""
    if len(data) <= size or b"\x1bP" in data:  # DCS strings may hold ESC [
        return [data]
    parts, start = [], 0
    while len(data) - start > size:
        cut = data.rfind(b"\x1b[", start + 1, start + size + 1)
        if cut < 0:
            cut = data.find(b"\x1b[", start + size)
            if cut < 0:
                break
        parts.append(data[start:cut])
        start = cut
    parts.append(data[start:])
    return parts


class Replies:
    """Keys typed into the popup, less tmux's replies to our queries, and
    with its window size replies narrowed like the client's pty: tmux asks
    its terminal for its size when the pty has no pixel size."""
    pattern = re.compile(rb"\x1b\[[0-9]+;[0-9]+R")
    partial = re.compile(rb"\x1b(\[([0-9]+(;[0-9]*)?)?)?\Z")
    size = re.compile(rb"\x1b\[8;([0-9]+);([0-9]+)t")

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
        return self.size.sub(lambda m: b"\x1b[8;%s;%dt" % (
            m.group(1), max(1, int(m.group(2)) - 1)), b"".join(out))


def write_all(fd, data):
    while data:
        count = os.write(fd, data)
        data = data[count:]


def client_size():
    """The popup's size, less the column kept for SYNC."""
    rows, cols, x, y = struct.unpack("HHHH", fcntl.ioctl(0, termios.TIOCGWINSZ, b"\0" * 8))
    return struct.pack("HHHH", rows, max(1, cols - 1), x, y)


def main():
    original = termios.tcgetattr(0)
    size = client_size()
    pid, fd = pty.fork()
    if pid == 0:
        fcntl.ioctl(0, termios.TIOCSWINSZ, size)
        os.environ["AGENT_POPUP_RELAY"] = str(os.getppid())
        os.execv(sys.argv[1], sys.argv[1:])

    def resize(*_):
        fcntl.ioctl(fd, termios.TIOCSWINSZ, client_size())

    def stop(*_):
        raise SystemExit(0)

    signal.signal(signal.SIGWINCH, resize)
    for sig in (signal.SIGHUP, signal.SIGTERM, signal.SIGINT):
        signal.signal(sig, stop)
    frames = CursorFrames()
    replies = Replies()
    misses = 0
    shown = True  # the cursor visibility the popup last got

    def settle():
        """Wait until tmux has handled our writes, passing keys on."""
        nonlocal misses
        deadline = time.monotonic() + REPLY_WAIT
        while replies.awaiting and misses < MISSES:
            left = deadline - time.monotonic()
            if left <= 0 or not select.select([0], [], [], left)[0]:
                misses += 1
                break
            keys = os.read(0, 65536)
            if not keys:
                break  # the popup is closing
            write_all(fd, replies.feed(keys, hold=True))
        else:
            if not replies.awaiting:
                misses = 0
        write_all(fd, replies.feed(b""))

    def send(piece):
        """Pass one read's worth on, after tmux is done with the last."""
        settle()
        if misses < MISSES:
            write_all(1, SYNC + piece + QUERY)
            replies.awaiting += 1
        else:
            # Without answers, wait until tmux has read it (on macOS;
            # elsewhere tcdrain may not wait for a pty's reader).
            write_all(1, SYNC + piece)
            try:
                termios.tcdrain(1)
            except termios.error:
                pass  # the popup is closing

    def write_frame(data, complete):
        nonlocal shown
        parts = pieces(data)
        # Drawn over several reads, the frame would show the cursor between
        # them: hide it until the frame is complete.
        if shown and (len(parts) > 1 or not complete):
            parts[0] = CursorFrames.hide + parts[0]
            shown = False
        if complete and not frames.pending and shown != frames.visible:
            shown = frames.visible
            parts[-1] += CursorFrames.show if shown else CursorFrames.hide
        if parts == [b""]:
            return
        for part in parts:
            send(part)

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
            complete = last_output is not None and now - last_output >= QUIET
            if complete or (held and now - held_since >= MAX_HOLD):
                write_frame(b"".join(held), complete)
                held = []
                if complete:
                    last_output = None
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
