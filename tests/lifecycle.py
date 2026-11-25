#!/usr/bin/env python3
"""Exercise detach cleanup against a private tmux server and real PTYs."""
import fcntl
import os
from pathlib import Path
import pty
import signal
import struct
import subprocess
import tempfile
import termios
import time
import unittest

ROOT = Path(__file__).resolve().parents[1]

class LifecycleTests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory(prefix="popup-lifecycle-")
        self.socket = str(Path(self.tmp.name) / "socket")
        self.clients = []
        self.env = dict(os.environ, TERM="xterm-256color")
        self.env.pop("TMUX", None)
        self.addCleanup(self.cleanup)
        self.tmux("-f", "/dev/null", "new-session", "-d", "-s", "agent", "sleep 600")
        self.session = self.tmux("display-message", "-p", "#{session_id}").strip()
        self.env["TMUX"] = self.socket + "," + self.tmux("display-message", "-p", "#{pid}").strip() + ",0"
        self.load()

    def tmux(self, *args):
        return subprocess.check_output(["tmux", "-S", self.socket, *args], env=self.env, text=True, stderr=subprocess.DEVNULL)

    def load(self):
        subprocess.run(["bash", str(ROOT / "agent-popup.tmux")], env=self.env, check=True, capture_output=True)

    def cleanup(self):
        for pid, fd in self.clients:
            try: os.close(fd)
            except OSError: pass
            try: os.kill(pid, signal.SIGTERM)
            except ProcessLookupError: pass
            try: os.waitpid(pid, 0)
            except ChildProcessError: pass
        subprocess.run(["tmux", "-S", self.socket, "kill-server"], env=self.env, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
        self.tmp.cleanup()

    def wait_for(self, predicate):
        deadline = time.monotonic() + 5
        while time.monotonic() < deadline:
            if predicate(): return
            time.sleep(0.05)
        self.fail("Timed out waiting for tmux lifecycle change")

    def attach(self):
        pid, fd = pty.fork()
        if pid == 0:
            fcntl.ioctl(0, termios.TIOCSWINSZ, struct.pack("HHHH", 24, 80, 0, 0))
            env = dict(self.env, AGENT_POPUP_SESSION="agent", AGENT_POPUP_HOST="/dev/host")
            os.execve(str(ROOT / "scripts/attach-agent"), [str(ROOT / "scripts/attach-agent")], env)
        self.clients.append((pid, fd))
        self.wait_for(lambda: str(pid) in self.tmux("list-clients", "-F", "#{client_pid}" ).splitlines())
        rows = self.tmux("list-clients", "-F", "#{client_pid} #{client_name}").splitlines()
        client = next(row.split()[1] for row in rows if row.split()[0] == str(pid))
        return pid, client

    def metadata(self):
        return [line for line in self.tmux("show-options", "-t", self.session).splitlines()
                if line.startswith(("@agent_popup_host_", "@agent_popup_relay_"))]

    def test_repeated_detach_cleans_metadata_without_stopping_agent(self):
        for _ in range(5):
            pid, client = self.attach()
            self.assertEqual(len(self.metadata()), 2)
            self.tmux("detach-client", "-t", client)
            self.wait_for(lambda: not self.metadata())
            self.tmux("has-session", "-t", self.session)
            self.wait_for(lambda: "cleanup-client" not in self.tmux("show-hooks", "-g", "client-detached"))

    def test_client_hangup_cleans_metadata(self):
        pid, _ = self.attach()
        os.kill(pid, signal.SIGHUP)
        self.wait_for(lambda: not self.metadata())
        self.wait_for(lambda: "cleanup-client" not in self.tmux("show-hooks", "-g", "client-detached"))

    def test_two_clients_keep_independent_metadata(self):
        _, first = self.attach()
        _, second = self.attach()
        self.assertEqual(len(self.metadata()), 4)
        self.tmux("detach-client", "-t", first)
        self.wait_for(lambda: len(self.metadata()) == 2)
        self.assertTrue(all(second in line for line in self.metadata()))

    def test_delayed_cleanup_preserves_new_owner(self):
        client = "/dev/test-client"
        self.tmux("set-option", "-t", self.session, "@agent_popup_host_" + client, "/dev/new-host")
        self.tmux("set-option", "-t", self.session, "@agent_popup_relay_" + client, "222:333")
        subprocess.run([str(ROOT / "scripts/cleanup-client"), self.session[1:], client, "111:444", "global", "111"], env=self.env, check=True)
        self.assertEqual(len(self.metadata()), 2)

    def test_existing_global_and_session_hooks_still_run(self):
        self.tmux("set-hook", "-g", "client-detached[123]", "set-option -g @global_hook_ran yes")
        _, client = self.attach()
        self.tmux("detach-client", "-t", client)
        self.wait_for(lambda: self.tmux("show-option", "-gqv", "@global_hook_ran").strip() == "yes")
        self.wait_for(lambda: not self.metadata())
        self.tmux("set-hook", "-t", self.session, "client-detached[124]", "set-option -g @session_hook_ran yes")
        _, client = self.attach()
        self.tmux("detach-client", "-t", client)
        self.wait_for(lambda: self.tmux("show-option", "-gqv", "@session_hook_ran").strip() == "yes")
        self.wait_for(lambda: not self.metadata())
        self.assertIn("@global_hook_ran", self.tmux("show-hooks", "-g", "client-detached"))
        self.assertIn("@session_hook_ran", self.tmux("show-hooks", "-t", self.session, "client-detached"))

    def test_destroyed_session_does_not_leave_global_hook(self):
        self.attach()
        self.tmux("new-session", "-d", "-s", "keep-server", "sleep 600")
        self.tmux("kill-session", "-t", self.session)
        self.wait_for(lambda: "cleanup-client" not in self.tmux("show-hooks", "-g", "client-detached"))

    def test_reload_preserves_attachment_cleanup(self):
        _, client = self.attach()
        self.load()
        self.load()
        self.assertEqual(self.tmux("show-hooks", "-g", "client-detached").count("scripts/cleanup-client"), 1)
        self.tmux("detach-client", "-t", client)
        self.wait_for(lambda: not self.metadata())

if __name__ == "__main__":
    unittest.main()
