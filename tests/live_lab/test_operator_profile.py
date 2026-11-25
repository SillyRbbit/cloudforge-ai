from importlib.util import module_from_spec, spec_from_file_location
import json
import os
from pathlib import Path
from tempfile import TemporaryDirectory
import unittest
from unittest.mock import patch


loader = spec_from_file_location("profile_loader", Path(__file__).resolve().parents[2] / "scripts/live_lab_profile.py")
profile = module_from_spec(loader)
loader.loader.exec_module(profile)


class OperatorProfileTests(unittest.TestCase):
    def setUp(self):
        temporary = TemporaryDirectory()
        self.addCleanup(temporary.cleanup)
        self.root = Path(temporary.name)
        (self.root / ".data").mkdir()
        self.path = self.root / ".data/live-lab-operator.json"
        for name in ("kubeconfig", "owner.sqlite3"):
            (self.root / name).touch()
        self.target = dict(context="dedicated", api_endpoint="https://127.0.0.1:16443",
                           cluster_uid="c6179db2-24e4-4873-b522-a37920637cae", witness_namespace="lab-witness",
                           kubeconfig=str(self.root / "kubeconfig"), sqlite_database=str(self.root / "owner.sqlite3"))
        self.path.write_text(json.dumps(self.target))
        self.path.chmod(0o600)

    def test_fresh_terminal_uses_only_pinned_profile(self):
        with patch.dict(os.environ, {}, clear=True):
            profile.load_operator_profile(self.root)
            self.assertEqual(os.environ["KUBECONFIG"], self.target["kubeconfig"])
            self.assertEqual(os.environ["CLOUDFORGE_DATABASE_URL"], "sqlite:///" + self.target["sqlite_database"])
            self.assertEqual(os.environ["LAB_CLUSTER_UID"], self.target["cluster_uid"])
            self.assertNotIn("LAB_APPROVED_RUN", os.environ)

    def test_partial_environment_does_not_borrow_profile_approval(self):
        for name in (*profile.TARGET_ENV.values(), *profile.STORAGE_ENV.values(), "LAB_APPROVED_RUN"):
            with self.subTest(name=name), patch.dict(os.environ, {name: "explicit"}, clear=True):
                profile.load_operator_profile(self.root)
                self.assertEqual(dict(os.environ), {name: "explicit"})

    def test_untrusted_profile_leaves_environment_empty(self):
        self.path.chmod(0o644)
        with patch.dict(os.environ, {}, clear=True), self.assertRaisesRegex(ValueError, "0600"):
            profile.load_operator_profile(self.root)
        self.path.chmod(0o600)
        self.path.write_text(json.dumps({**self.target, "command": "unused"}))
        with patch.dict(os.environ, {}, clear=True):
            with self.assertRaisesRegex(ValueError, "six fields"):
                profile.load_operator_profile(self.root)
            self.assertFalse(os.environ)

    def test_storage_pins_must_be_a_pair(self):
        self.target["storage_class"] = "local-path"
        self.path.write_text(json.dumps(self.target))
        with patch.dict(os.environ, {}, clear=True), self.assertRaisesRegex(ValueError, "both storage"):
            profile.load_operator_profile(self.root)
        self.target["storage_class_uid"] = "524b3395-2cb6-4f07-96c8-42bd7e8b2a98"
        self.path.write_text(json.dumps(self.target))
        with patch.dict(os.environ, {}, clear=True):
            profile.load_operator_profile(self.root)
            self.assertEqual(os.environ["LAB_STORAGE_CLASS_UID"], self.target["storage_class_uid"])
            self.assertEqual(os.environ["LAB_STORAGE_CLASS"], "local-path")
