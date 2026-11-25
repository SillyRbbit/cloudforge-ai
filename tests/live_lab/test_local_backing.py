"""Directory checks use a temporary tree and a simulated Docker response."""
from importlib.util import module_from_spec, spec_from_file_location
import os
from pathlib import Path
import subprocess
from tempfile import TemporaryDirectory
import unittest
from unittest.mock import patch

spec = spec_from_file_location("backing", Path(__file__).resolve().parents[2] / "scripts/cka_local_backing.py")
backing = module_from_spec(spec)
spec.loader.exec_module(backing)

RUN = "e9dee7ec-eca6-40d9-972a-54325e24fd81"
UID = "1e5c203f-cf3f-474e-89e5-ecc4644acfbd"
NAMESPACE = "cloudforge-cka-" + RUN
PV = "pvc-" + UID
ENTRY = PV + "_" + NAMESPACE + "_marker-claim"
FACTS = '"' + ('a' * 64) + '" "/' + backing.NODE + '" true "cloudforge-cka" "server"'


class BackingTests(unittest.TestCase):
    def observe(self, path=backing.ROOT + "/" + ENTRY):
        return backing.observe_backing(backing.NODE, UID, path, run_namespace=NAMESPACE,
                                       claim_name="marker-claim", pv_name=PV)

    def test_uses_immutable_node_and_matching_cluster_before_reading(self):
        for status in ("present", "absent"):
            with patch.object(backing, "_local_endpoint", return_value="unix:///local"), \
                 patch.object(backing, "_docker", side_effect=[FACTS, UID, status]) as read:
                self.assertEqual(self.observe(), status)
                first, second, third = (call.args for call in read.call_args_list)
                self.assertEqual(first[-1], backing.NODE)
                self.assertEqual(second[3], "a" * 64)
                self.assertEqual(third[3], second[3])
                self.assertEqual(third[-2:], (backing.ROOT, ENTRY))

    def test_unrelated_storage_and_remote_engine_are_refused(self):
        with patch.object(backing, "_docker") as read, self.assertRaises(backing.BackingUnavailable):
            self.observe(backing.ROOT + "/other")
        read.assert_not_called()
        with patch.dict(os.environ, {"DOCKER_HOST": "tcp://example.invalid"}, clear=True), \
             patch.object(backing, "_docker") as read, self.assertRaises(backing.BackingUnavailable):
            self.observe()
        read.assert_not_called()

    def test_wrong_node_or_cluster_never_observes_the_path(self):
        for replies in ([FACTS.replace('"server"', '"agent"')], [FACTS, RUN], [FACTS, UID, "unknown"]):
            with patch.object(backing, "_local_endpoint", return_value="unix:///local"), \
                 patch.object(backing, "_docker", side_effect=replies) as read, \
                 self.assertRaises(backing.BackingUnavailable):
                self.observe()
            self.assertEqual(read.call_count, len(replies))

    def test_directory_probe_distinguishes_absence_from_unobservable(self):
        with TemporaryDirectory() as tmp:
            root = Path(tmp).resolve()
            def probe():
                return subprocess.run(["sh", "-c", backing.PROBE, "observe", str(root), ENTRY],
                                      capture_output=True, text=True)
            self.assertEqual(probe().stdout.strip(), "absent")
            entry = root / ENTRY
            entry.mkdir()
            self.assertEqual(probe().stdout.strip(), "present")
            entry.rmdir()
            entry.symlink_to(root / "unrelated")
            self.assertNotEqual(probe().returncode, 0)
            entry.unlink()
            entry.touch()
            self.assertNotEqual(probe().returncode, 0)
            root = root / "missing-parent"
            self.assertNotEqual(probe().returncode, 0)
