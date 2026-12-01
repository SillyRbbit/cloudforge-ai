import io
import json
from contextlib import redirect_stdout
from datetime import datetime, timedelta, timezone
from pathlib import Path
import tempfile
import unittest

import facilitator as log


START = datetime(2030, 1, 1, 10, tzinfo=timezone.utc)
DEADLINE = (START + timedelta(minutes=30)).isoformat()
FIXTURE = Path(__file__).with_name("synthetic-five-minutes.jsonl")


class TimingTest(unittest.TestCase):
    def setUp(self):
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.file = Path(temp.name, "session.jsonl")

    def run_console(self, opened, commands, form=None, deadline=None):
        second = opened
        commands = iter(commands)

        def read(_prompt):
            nonlocal second
            try:
                second, key = next(commands)
            except StopIteration:
                raise EOFError from None
            return key

        def clock():
            return START + timedelta(seconds=second)

        output = io.StringIO()
        with log.open_log(self.file, True) as stream, redirect_stdout(output):
            log.console(stream, form, deadline, clock=clock, read=read)
        return output.getvalue()

    def report(self, at):
        with log.open_log(self.file, False) as stream:
            return log.report(stream, START + timedelta(seconds=at))

    def test_five_minutes_through_console(self):
        rows = [json.loads(row) for row in FIXTURE.read_text().splitlines()]
        keys = [(300 if sec == "debrief" else sec, key) for sec, key in rows[2:]]
        self.run_console(0, keys, "B", DEADLINE)
        self.assertEqual(self.file.read_bytes(), FIXTURE.read_bytes())
        report = self.report(1900)
        for evidence in ("Session elapsed: 5:00", "Start to observed terminal access: 0:28",
                         "| Confirmed work | 3:12 |", "| Environment wait | 0:48 |",
                         "| Other observed | 0:30 |", "| Unknown | 0:30 |",
                         "| 1 | 0:00 | 1:30 | 1:30 | 1:02 | 0:28 |",
                         "| 2 | 1:30 | 3:00 | 1:30 | 0:50 | 0:20 |",
                         "| 1 | 3:30 | 5:00 | 1:30 | 1:20 | 0:00 |",
                         "1 = 3:00, 2 = 1:30", "Instructions reread: ticket 1 · wording",
                         "Decisions that took time: ticket 2 · approach"):
            self.assertIn(evidence, report)
        self.assertEqual(self.file.stat().st_mode & 0o777, 0o600)

    def test_unexpected_exit_does_not_extend_last_confirmed_work(self):
        self.run_console(5, [(7, "1"), (10, "+"), (20, "h")], "A", DEADLINE)
        self.assertIn("| Unknown | 0:35 |", self.report(50))
        self.run_console(60, [(70, "2"), (80, "f")])
        report = self.report(100)
        self.assertIn("| Unknown | 0:45 |", report)
        self.assertIn("| Confirmed work | 0:10 |", report)
        self.assertIn("1 = 0:13, 2 = 0:10", report)
        self.assertIn("Session elapsed: 1:20", report)
        self.assertEqual(self.file.read_text().count("cka-timing-1"), 1)

    def test_pause_then_reopen_preserves_observed_span_and_anchor(self):
        self.run_console(0, [(2, "3"), (22, "q")], "A", DEADLINE)
        original = self.file.read_bytes()
        with self.assertRaisesRegex(ValueError, "differs"):
            self.run_console(40, [], "B")
        with self.assertRaisesRegex(ValueError, "differs"):
            self.run_console(40, [], "A", "2030-01-01T10:31:00Z")
        self.assertEqual(self.file.read_bytes(), original)
        self.run_console(40, [(41, "3"), (60, "f")])
        self.assertIn("3 = 0:39", self.report(60))
        self.assertIn("| Unknown | 0:18 |", self.report(60))

    def test_reject_duplicate_out_of_order_and_unstructured_input(self):
        self.run_console(0, [(1, "1"), (2, "1"), (3, "h"), (3, "h"), (4, "+"),
                             (3, "-"), (5, "accidental paste"), (8, "f")], "B", DEADLINE)
        rows = [json.loads(row) for row in self.file.read_text().splitlines()]
        self.assertEqual(rows[1:], [[0, "open"], [1, "1"], [3, "h"], [4, "+"], [8, "f"]])

    def test_wait_spanning_two_visits_and_help_points_counts_once(self):
        self.run_console(0, [(0, "1"), (0, "+"), (10, "w"), (12, "h"), (15, "2"),
                             (17, "H"), (20, "e"), (25, "f")], "A", DEADLINE)
        report = self.report(100)
        self.assertIn("| Environment wait | 0:10 |", report)
        self.assertIn("| Confirmed work | 0:10 |", report)
        self.assertIn("| Other observed | 0:05 |", report)
        self.assertIn("| 1 | 0:00 | 0:15 | 0:15 | 0:10 | 0:05 |", report)
        self.assertIn("| 2 | 0:15 | 0:25 | 0:10 | 0:00 | 0:05 |", report)

    def test_clean_quit_caps_observed_work_at_deadline(self):
        for quit_at in (1800, 1801):
            with self.subTest(quit_at=quit_at):
                self.file = self.file.with_name(f"quit-{quit_at}.jsonl")
                self.run_console(0, [(0, "1"), (60, "+"), (quit_at, "q")], "B", DEADLINE)
                report = self.report(1900)
                self.assertIn("| Confirmed work | 29:00 |", report)
                self.assertIn("| Other observed | 1:00 |", report)
                self.assertIn("| Unknown | 0:00 |", report)
                self.assertIn("Session elapsed: 30:00", report)
                self.assertIn("| 1 | 0:00 | 30:00 | 30:00 | 29:00 | 0:00 |", report)
                self.assertIn("Outcome: Deadline reached without an observed submission", report)

                self.run_console(1900, [(1900, "x")])
                reopened = self.report(2000)
                self.assertIn("Outcome: Confirmed expiry", reopened)
                self.assertIn("| Confirmed work | 29:00 |", reopened)
                self.assertIn("| Unknown | 0:00 |", reopened)

    def test_deadline_with_no_observed_submission(self):
        self.run_console(0, [(10, "4"), (30, "+")], "B", DEADLINE)
        before = self.file.read_bytes()
        report = self.report(2000)
        self.assertIn("Deadline reached without an observed submission", report)
        self.assertIn("Session elapsed: 30:00", report)
        self.assertIn("| Unknown | 29:30 |", report)
        self.assertEqual(self.file.read_bytes(), before)
        self.run_console(2000, [(2000, "f"), (2000, "d4 order"), (2000, "x")])
        self.assertIn("Outcome: Confirmed expiry", self.report(2100))
        self.assertIn("| Unknown | 29:30 |", self.report(2100))
        self.assertNotIn('[1800,"f"]', self.file.read_text())

    def test_refuse_second_console_and_incomplete_log(self):
        self.run_console(0, [], "B", DEADLINE)
        with log.open_log(self.file, True), self.assertRaisesRegex(ValueError, "in use"):
            self.run_console(10, [])
        with self.file.open("a") as stream:
            stream.write('[3,')
        with self.assertRaisesRegex(ValueError, "incomplete"):
            self.run_console(10, [])
        self.assertTrue(self.file.read_text().endswith("[3,"))


if __name__ == "__main__":
    unittest.main()
