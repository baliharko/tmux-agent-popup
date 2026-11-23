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
    def test_clients_cursor_changes_are_recorded_not_passed_on(self):
        frames = relay.CursorFrames()
        self.assertEqual(frames.feed(b"a" + HIDE + b"b"), b"ab")
        self.assertFalse(frames.visible)
        self.assertEqual(frames.feed(SHOW + b"c"), b"c")
        self.assertTrue(frames.visible)

    def test_every_byte_boundary(self):
        data = BEGIN + HIDE + b"\x1b[1;1Hpaint" + SHOW + b"\x1b[2;3H" + END + HIDE
        expected = BEGIN + b"\x1b[1;1Hpaint\x1b[2;3H" + END
        for offset in range(len(data) + 1):
            frames = relay.CursorFrames()
            self.assertEqual(frames.feed(data[:offset]) + frames.feed(data[offset:]),
                             expected, offset)
            self.assertFalse(frames.visible)
        frames = relay.CursorFrames()
        self.assertEqual(b"".join(frames.feed(bytes([b])) for b in data), expected)

    def test_incomplete_sequence_is_held(self):
        frames = relay.CursorFrames()
        self.assertEqual(frames.feed(b"ab\x1b[?2"), b"ab")
        self.assertTrue(frames.pending)
        self.assertEqual(frames.feed(b"5l"), b"")
        self.assertFalse(frames.visible)

    def test_unrelated_sequences_and_utf8_pass_unchanged(self):
        data = "\x1b[38;2;1;2;3mhello 日本語\x1b]11;?\x1b\\\x1b[?1006h\x1b[?2004l".encode()
        frames = relay.CursorFrames()
        self.assertEqual(b"".join(frames.feed(bytes([b])) for b in data), data)


class PiecesTest(unittest.TestCase):
    def test_small_frames_stay_whole(self):
        data = b"\x1b[1;1Hspinner\x1b[3;9H"
        self.assertEqual(relay.pieces(data), [data])

    def test_big_frames_split_before_sequences(self):
        data = b"".join(b"\x1b[%d;1H\x1b[33m%s\x1b[m" % (row, "日本語 ".encode() * 20)
                        for row in range(1, 30))
        parts = relay.pieces(data, 500)
        self.assertEqual(b"".join(parts), data)
        self.assertGreater(len(parts), 1)
        for part in parts:
            self.assertLessEqual(len(part), 500)
            self.assertTrue(part.startswith(b"\x1b["))

    def test_dcs_strings_are_not_split(self):
        data = b"\x1bPtmux;" + b"\x1b\x1b[1mx" * 300 + b"\x1b\\"
        self.assertEqual(relay.pieces(data, 100), [data])


class RepliesTest(unittest.TestCase):
    def test_awaited_reply_is_dropped_and_keys_kept(self):
        replies = relay.Replies()
        replies.awaiting = 1
        self.assertEqual(replies.feed(b"a\x1b[12;40Rb\x1b[3;4R"), b"ab\x1b[3;4R")
        self.assertEqual(replies.awaiting, 0)

    def test_window_size_replies_leave_the_relays_column_out(self):
        self.assertEqual(relay.Replies().feed(b"a\x1b[8;26;96tb"), b"a\x1b[8;26;95tb")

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


# Redraws <rows> lines a frame without synchronized output, the cursor
# parked at its input, and logs the keys it gets while drawing.
AGENT = r"""
import os, select, signal, sys, time, tty
tty.setraw(0)
log, rows = open(sys.argv[1], "wb", buffering=0), int(sys.argv[2])

def ready(*_):  # redrawn when resized, as agents do
    os.write(1, b"\x1b[2J\x1b[20;3HREADY\x1b[20;9H\x1b[?25h")

signal.signal(signal.SIGWINCH, ready)

def keys():
    while select.select([0], [], [], 0)[0]:
        log.write(os.read(0, 1024))

ready()
assert os.read(0, 1) == b"g"
end = time.monotonic() + 1.5
frame = 0
while time.monotonic() < end:
    frame += 1
    out = [b"\x1b[?25l" if frame % 2 else b""]  # some agents hide it, some don't
    out += [b"\x1b[%d;1H\x1b[3%dm%s\x1b[m\x1b[K" % (row, (row + frame) % 7 + 1,
            b"line %d frame %d " % (row, frame) * 5) for row in range(2, 2 + rows)]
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
    popup, as the plugin does, on a terminal with synchronized output (like
    Ghostty or kitty) that draws whatever tmux has sent outside it."""

    def test_small_frames_never_show_the_cursor_elsewhere_or_blink(self):
        strays, hidden = self.watch(rows=3)
        self.assertLessEqual(len(strays), 2, "cursor shown away from the input: %s"
                             % strays[:10])
        # Hiding the cursor for a frame shows as a blink at the input.
        self.assertLessEqual(hidden, 3, "cursor blinked off %d times" % hidden)

    def test_big_frames_never_show_the_cursor_elsewhere(self):
        strays, _ = self.watch(rows=16)  # several pty reads a frame
        self.assertLessEqual(len(strays), 2, "cursor shown away from the input: %s"
                             % strays[:10])

    def watch(self, rows):
        """Run the agent, typing while it draws. Return where the terminal
        showed the cursor away from the input, and how often it hid it."""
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
            run("set", "-g", "status", "off", ";",
                "set", "-as", "terminal-features", "xterm*:sync")
            run("new-session", "-d", "-s", "agent",
                shlex.join([sys.executable, str(agent), str(log), str(rows)]))
            child = master = popup = None
            try:
                child, master = pty.fork()
                if child == 0:
                    fcntl.ioctl(0, termios.TIOCSWINSZ, struct.pack("HHHH", 30, 100, 0, 0))
                    os.execvpe("tmux", tmux + ["-u", "attach-session", "-t", "main"], env)
                screen = Screen(100, 30)
                stream = pyte.ByteStream(screen)
                syncing = False
                seen = []  # the cursor whenever the terminal may draw it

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
                for key in b"hello":  # typed while it draws, however slowly
                    end = time.monotonic() + 0.1
                    while time.monotonic() < end:
                        pump(0.01)
                    os.write(master, bytes([key]))
                until(lambda: shown("DONE") and not screen.cursor.hidden)
                self.assertEqual((screen.cursor.y, screen.cursor.x), rest)
                until(lambda: len(log.read_bytes()) >= 5, timeout=3)
                time.sleep(0.4)  # anything after them, such as a leaked reply
                self.assertEqual(log.read_bytes(), b"hello", "keys lost or replies leaked")
                os.write(master, b"q")
                return ([(y, x) for hidden, y, x in seen if not hidden and (y, x) != rest],
                        sum(1 for hidden, _, _ in seen if hidden))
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
