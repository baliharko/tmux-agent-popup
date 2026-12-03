"""Regression tests for the picker's terminal rendering and input and process handling."""
import codecs
import sys
import threading
import unittest
from pathlib import Path
from unittest.mock import Mock, patch

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "scripts"))
from agents import Picker, rows_with_colours
from agentstate import Agent
from tmuxcm import Disconnected


class PreviewTests(unittest.TestCase):
    def test_only_effective_colours_are_carried_to_the_next_row(self):
        row = b"\033[31mx\033[32my" * 40
        result = rows_with_colours([row] * 160)
        self.assertEqual(result, [row] + [b"\033[32m" + row] * 159)

    def test_attributes_survive_colour_changes_and_selective_resets(self):
        rows = [b"\033[1;2;4:3;38;2;0;22;48;48;5;0mA", b"\033[22;39mB",
                b"\033[4:0;49mC", b"D"]
        self.assertEqual(rows_with_colours(rows), [
            rows[0], b"\033[1;2;4:3;38;2;0;22;48;48;5;0m" + rows[1],
            b"\033[4:3;48;5;0m" + rows[2], rows[3]])


class StopTests(unittest.TestCase):
    def test_ctrl_x_refreshes_replaced_process_without_signaling_it(self):
        picker = Picker.__new__(Picker)
        picker.lock = threading.Lock()
        picker.load = Mock()
        original = Agent(kind="pane", name="%1", tty="/dev/ttys001", agent="codex",
                         pid="1234", started="Mon Nov 30 12:00:00 2026")
        for pid in ("1234", "1235"):
            with self.subTest(pid=pid):
                replacement = Agent(kind="pane", name="%1", tty=original.tty, agent="codex",
                                    pid=pid, started="Mon Nov 30 12:01:00 2026")
                with patch("agents.st.discover", return_value=([replacement], {})), \
                     patch("agents.os.kill") as kill:
                    picker.stop(original)
                kill.assert_not_called()
                self.assertEqual(picker.hand, [replacement])

    def test_scanner_wakes_picker_when_same_pane_gets_a_new_agent(self):
        picker = Picker.__new__(Picker)
        picker.lock = threading.Lock()
        picker.hand = [Agent(kind="pane", name="%1", agent="codex", pid="12")]
        picker.claude = {}
        picker.wake_w = 123
        replacement = Agent(kind="pane", name="%1", agent="codex", pid="34")
        with patch("agents.st.discover", side_effect=[([replacement], {}), Disconnected()]), \
             patch("agents.time.sleep"), patch("agents.os.write") as wake:
            picker.scanner()
        wake.assert_called_once_with(123, b"s")
        self.assertEqual(picker.hand, [replacement])


class SearchTests(unittest.TestCase):
    def test_utf8_across_reads_filters_and_edits_by_character(self):
        picker = Picker.__new__(Picker)
        picker.lock = threading.Lock()
        picker.query, picker.filter, picker.sel_key = None, "", None
        picker.search_decoder = codecs.getincrementaldecoder("utf-8")(errors="ignore")
        cafe = Agent(kind="pane", name="%1", path="/café/猫")
        picker.agents = [cafe, Agent(kind="pane", name="%2", path="/cafe/cat")]
        for chunk in (b"/caf\xc3", b"\xa9/\xe7", b"\x8c", b"\xab"):
            for key in picker.keys(chunk):
                picker.handle(key)
        self.assertEqual(picker.query, "café/猫")
        self.assertEqual(picker.visible(), [cafe])
        picker.handle(b"\x7f")
        self.assertEqual(picker.query, "café/")
        picker.handle(b"\xc3")
        picker.handle(b"\x1b")
        picker.handle(b"/")
        picker.handle(b"\xa9")
        self.assertEqual(picker.query, "café/")


if __name__ == "__main__":
    unittest.main()
