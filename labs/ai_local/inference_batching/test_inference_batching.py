from contextlib import redirect_stdout
from io import StringIO
import json
from pathlib import Path
import unittest

from labs.ai_local.inference_batching.__main__ import main, timings
from labs.ai_local.inference_batching.simulation import Request, simulate


def schedule(requests, window):
    return [(b.start, b.finish, [r.id for r in b.members]) for b in simulate(requests, window)]


class SchedulingTests(unittest.TestCase):
    def test_hand_calculated_burst(self):
        burst = [Request(f"B{i+1}", i, 4) for i in range(4)]
        self.assertEqual(schedule(burst, None), [
            (0, 8, ["B1"]), (8, 16, ["B2"]), (16, 24, ["B3"]), (24, 32, ["B4"])])
        self.assertEqual(schedule(burst, 5), [(3, 11, ["B1", "B2", "B3", "B4"])])
        self.assertEqual(timings(simulate(burst, 5)), {"B1": (3, 11), "B2": (2, 10),
                                                      "B3": (1, 9), "B4": (0, 8)})

    def test_partial_batch_waits_for_deadline(self):
        work = [Request("A", 10, 1), Request("B", 11, 3)]
        self.assertEqual(schedule(work, 5), [(15, 22, ["A", "B"])])

    def test_arrival_at_deadline_counts_but_later_arrival_does_not(self):
        work = [Request("A", 0, 1), Request("B", 5, 1), Request("C", 6, 1)]
        self.assertEqual(schedule(work, 5), [(5, 10, ["A", "B"]), (11, 16, ["C"])])

    def test_fourth_arrival_at_deadline(self):
        work = [Request(str(i), at, 1) for i, at in enumerate([0, 2, 4, 5])]
        batch, = simulate(work, 5)
        self.assertEqual((batch.start, batch.reason, len(batch.members)), (5, "four waiting", 4))

    def test_deadline_during_service_and_arrival_at_release(self):
        work = [Request("long", 0, 10), Request("early", 6, 2), Request("at-release", 19, 3)]
        first, second = simulate(work, 5)
        self.assertEqual((first.start, first.finish), (5, 19))
        self.assertEqual(second.reason, "oldest deadline at 11 (worker busy until 19)")
        self.assertEqual((second.start, second.finish), (19, 26))
        self.assertEqual([r.id for r in second.members], ["early", "at-release"])

    def test_zero_window_and_overflow_in_fixture_order(self):
        work = [Request("first", 0, 10)] + [Request(name, 1, 2) for name in "ZYXWVU"]
        self.assertEqual(schedule(work, 0), [
            (0, 14, ["first"]), (14, 20, list("ZYXW")), (20, 26, list("VU"))])

    def test_exactly_once_and_single_worker_across_fixtures(self):
        scenarios = json.loads(Path(__file__).with_name("scenarios.json").read_text())
        for name, rows in scenarios.items():
            work = [Request(**row) for row in rows]
            for window in (None, 0, 1, 5, 20, 120):
                with self.subTest(scenario=name, window=window):
                    batches = simulate(work, window)
                    self.assertEqual([r for b in batches for r in b.members], sorted(work, key=lambda r: r.arrival))
                    self.assertTrue(all(a.finish <= b.start for a, b in zip(batches, batches[1:])))
                    for b in batches:
                        self.assertLessEqual(len(b.members), 1 if window is None else 4)
                        self.assertTrue(all(r.arrival <= b.start for r in b.members))
                        self.assertEqual(b.finish - b.start, 4 + max(r.work for r in b.members))

    def test_sparse_report_counts_elapsed_from_first_arrival(self):
        with redirect_stdout(StringIO()) as output:
            main(["--compare", "--scenario", "sparse", "--window-ms", "0"])
        for label in ("Single", "Bounded"):
            self.assertRegex(output.getvalue(), label + r"\s+3\s+68\s+44\.12\s+8")

    def test_negative_window_rejected(self):
        with self.assertRaisesRegex(ValueError, "nonnegative"):
            simulate([Request("A", 0, 1)], -1)
