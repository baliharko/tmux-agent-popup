"""Cursor regressions: python3 tests/cursor.py (integration needs pyte)."""
import importlib.util
import os
from pathlib import Path
import pty
import re
import select
import shlex
import subprocess
import sys
import tempfile
import time
import unittest

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT / "tests"))
RELAY = ROOT / "scripts/popup-client.py"
spec = importlib.util.spec_from_file_location("popup_client", RELAY)
relay = importlib.util.module_from_spec(spec)
spec.loader.exec_module(relay)
HIDE, SHOW = relay.CursorFrames.hide, relay.CursorFrames.show
BEGIN, END = b"\x1b[?2026h", b"\x1b[?2026l"


class FramesTest(unittest.TestCase):
    def test_frame_hides_first_and_ends_with_the_clients_cursor(self):
        frames = relay.CursorFrames()
        self.assertEqual(frames.feed(b"\x1b[8;20Hpaint"), HIDE + b"\x1b[8;20Hpaint")
        self.assertEqual(frames.feed(b"\x1b[2;3H"), b"\x1b[2;3H")
        self.assertEqual(frames.end(), SHOW)
        self.assertEqual(frames.feed(b"next"), HIDE + b"next")

    def test_clients_own_cursor_changes_wait_for_the_end(self):
        frames = relay.CursorFrames()
        # Shown and hidden mid-frame: the popup must not see it at all.
        self.assertEqual(frames.feed(b"a" + SHOW + b"b" + HIDE), HIDE + b"ab")
        self.assertEqual(frames.end(), b"")
        # Left hidden: later frames need no hide of their own.
        self.assertEqual(frames.feed(b"work"), b"work")
        self.assertEqual(frames.end(), b"")
        self.assertEqual(frames.feed(SHOW), b"")
        self.assertEqual(frames.end(), SHOW)

    def test_every_byte_boundary(self):
        data = (BEGIN + HIDE + b"\x1b[1;1Hpaint" + SHOW + b"\x1b[2;3H" + END)
        expected = HIDE + BEGIN + b"\x1b[1;1Hpaint\x1b[2;3H" + END + SHOW
        for offset in range(len(data) + 1):
            frames = relay.CursorFrames()
            self.assertEqual(frames.feed(data[:offset]) + frames.feed(data[offset:]) +
                             frames.end(), expected, offset)
        frames = relay.CursorFrames()
        self.assertEqual(b"".join(frames.feed(bytes([b])) for b in data) + frames.end(),
                         expected)

    def test_incomplete_sequence_keeps_the_cursor_hidden(self):
        frames = relay.CursorFrames()
        self.assertEqual(frames.feed(b"ab\x1b[?2"), HIDE + b"ab")
        self.assertEqual(frames.end(), b"")
        self.assertEqual(frames.feed(b"5h"), b"")
        self.assertEqual(frames.end(), SHOW)

    def test_unrelated_sequences_and_utf8_pass_unchanged(self):
        data = "\x1b[38;2;1;2;3mhello 日本語\x1b]11;?\x1b\\\x1b[?1006h\x1b[?2004l".encode()
        frames = relay.CursorFrames()
        self.assertEqual(b"".join(frames.feed(bytes([b])) for b in data) + frames.end(),
                         HIDE + data + SHOW)


class RepliesTest(unittest.TestCase):
    def test_awaited_reply_is_dropped_and_keys_kept(self):
        replies = relay.Replies()
        replies.awaiting = 1
        self.assertEqual(replies.feed(b"a\x1b[12;40Rb\x1b[3;4R"), b"ab\x1b[3;4R")
        self.assertEqual(replies.awaiting, 0)

    def test_keys_that_look_like_replies_pass_when_none_is_awaited(self):
        self.assertEqual(relay.Replies().feed(b"\x1b[1;2R"), b"\x1b[1;2R")  # S-F3

    def test_split_reply_and_a_lone_escape(self):
        replies = relay.Replies()
        replies.awaiting = 1
        self.assertEqual(replies.feed(b"x\x1b[12", hold=True), b"x")
        self.assertEqual(replies.feed(b";4R\x1b", hold=True), b"\x1b")
        replies.awaiting = 1
        self.assertEqual(replies.feed(b"\x1b", hold=True), b"")
        self.assertEqual(replies.feed(b""), b"\x1b")  # released after the wait


# Redraws big frames without synchronized output, the cursor parked at its
# input, and logs the keys it gets while drawing.
AGENT = r"""
import os, select, sys, time, tty
tty.setraw(0)
log = open(sys.argv[1], "wb", buffering=0)

def keys():
    while select.select([0], [], [], 0)[0]:
        log.write(os.read(0, 1024))

os.write(1, b"\x1b[2J\x1b[20;3HREADY\x1b[20;9H\x1b[?25h")
assert os.read(0, 1) == b"g"
end = time.monotonic() + 1.5
frame = 0
while time.monotonic() < end:
    frame += 1
    out = [b"\x1b[?25l" if frame % 2 else b""]  # some agents hide it, some don't
    out += [b"\x1b[%d;1H\x1b[3%dm%s\x1b[m\x1b[K" % (row, (row + frame) % 7 + 1,
            b"line %d frame %d " % (row, frame) * 5) for row in range(2, 18)]
    out.append(b"\x1b[20;9H\x1b[?25h")
    os.write(1, b"".join(out))
    time.sleep(0.02)
    keys()
os.write(1, b"\x1b[22;3HDONE\x1b[20;9H")
time.sleep(0.3)
keys()
os.read(0, 1)
"""


class PopupTest(unittest.TestCase):
    """An agent in its own session, shown through a nested client in a
    popup, as the plugin does."""

    def test_cursor_stays_put_while_an_agent_redraws(self):
        import pyte
        from pty_client import Screen
        import fcntl
        import struct
        import termios

        with tempfile.TemporaryDirectory(prefix="popup-cursor-") as temp:
            sock = temp + "/s"
            tmux = ["tmux", "-S", sock]
            env = dict(os.environ, TERM="xterm-256color", LANG="en_US.UTF-8")
            env.pop("TMUX", None)

            def run(*args):
                return subprocess.run(tmux + list(args), env=env, check=True,
                                      stdout=subprocess.PIPE, stderr=subprocess.PIPE)

            agent, log = Path(temp) / "agent.py", Path(temp) / "keys"
            agent.write_text(AGENT)
            attach = Path(temp) / "attach"
            attach.write_text("#!/bin/sh\nunset TMUX\nexec tmux -S %s attach-session -t agent\n"
                              % shlex.quote(sock))
            attach.chmod(0o755)
            run("-f", "/dev/null", "new-session", "-d", "-s", "main", "-x", "100", "-y", "30")
            # A terminal with synchronized output, like Ghostty or kitty:
            # what tmux brackets is drawn at once.
            run("set", "-g", "status", "off", ";",
                "set", "-as", "terminal-features", "xterm*:sync")
            run("new-session", "-d", "-s", "agent", "-x", "96", "-y", "26",
                shlex.join([sys.executable, str(agent), str(log)]))
            child = master = popup = None
            try:
                child, master = pty.fork()
                if child == 0:
                    fcntl.ioctl(0, termios.TIOCSWINSZ, struct.pack("HHHH", 30, 100, 0, 0))
                    os.execvpe("tmux", tmux + ["-u", "attach-session", "-t", "main"], env)
                screen = Screen(100, 30)
                stream = pyte.ByteStream(screen)
                syncing = False
                seen = []  # the cursor whenever the terminal may show it

                def pump(timeout):
                    nonlocal syncing
                    if not select.select([master], [], [], timeout)[0]:
                        return
                    for part in re.split(rb"(\x1b\[\?2026[hl])", os.read(master, 65536)):
                        if part in (BEGIN, END):
                            syncing = part == BEGIN
                            if not syncing:
                                seen.append((screen.cursor.hidden, screen.cursor.y,
                                             screen.cursor.x))
                        else:
                            stream.feed(part)
                    if not syncing:
                        seen.append((screen.cursor.hidden, screen.cursor.y, screen.cursor.x))

                def until(predicate, timeout=10):
                    end = time.monotonic() + timeout
                    while time.monotonic() < end:
                        pump(0.02)
                        if predicate():
                            return
                    self.fail("timed out waiting for the popup:\n" + "\n".join(screen.display))

                shown = lambda text: text in "\n".join(screen.display)
                until(lambda: bool(run("list-clients", "-F", "#{client_name}").stdout))
                # Baseline mode proves the test sees the flashes without the relay.
                command = [str(attach)] if os.environ.get("CURSOR_BASELINE") else [
                    sys.executable, str(RELAY), str(attach)]
                popup = subprocess.Popen(tmux + [
                    "display-popup", "-w", "98", "-h", "28", "-E", shlex.join(command)], env=env)
                until(lambda: shown("READY") and not screen.cursor.hidden)
                time.sleep(0.2)
                pump(0)
                rest = (screen.cursor.y, screen.cursor.x)
                seen.clear()
                os.write(master, b"g")
                for key in b"hello":
                    until(lambda: len(seen) > 10)
                    os.write(master, bytes([key]))
                    seen_so_far = len(seen)
                    until(lambda: len(seen) > seen_so_far + 10)
                until(lambda: shown("DONE") and not screen.cursor.hidden)
                self.assertEqual((screen.cursor.y, screen.cursor.x), rest)
                strays = [(y, x) for hidden, y, x in seen if not hidden and (y, x) != rest]
                # A frame split by a stall can show one; without the relay
                # there are dozens.
                self.assertLessEqual(len(strays), 2, "cursor shown away from the input: %s"
                                     % strays[:10])
                until(lambda: len(log.read_bytes()) >= 5, timeout=3)
                time.sleep(0.4)  # anything after them, such as a leaked reply
                self.assertEqual(log.read_bytes(), b"hello", "keys lost or replies leaked")
                os.write(master, b"q")
            finally:
                subprocess.run(tmux + ["kill-server"], env=env, stdout=subprocess.DEVNULL,
                               stderr=subprocess.DEVNULL)
                if popup is not None:
                    popup.wait(timeout=5)
                if master is not None:
                    os.close(master)
                if child:
                    os.waitpid(child, 0)


if __name__ == "__main__":
    unittest.main()
