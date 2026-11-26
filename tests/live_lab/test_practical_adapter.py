"""Check terminal authorization and replay through real run leases, without using a cluster."""
from contextlib import redirect_stderr, redirect_stdout
from io import StringIO
import json
import os
from pathlib import Path
import tempfile
import unittest
from unittest.mock import patch
from uuid import uuid4

from test_terminal import lab
from cloudforge import lab_adapters, live_lab
from cloudforge.database import initialize, make_engine, write_session
from cloudforge.models import LiveLabRun, LivePractical, User
from live_lab_profile import STORAGE_ENV, TARGET_ENV


class PracticalAdapterTests(unittest.TestCase):
    def setUp(self):
        root = Path(self.enterContext(tempfile.TemporaryDirectory()))
        self.enterContext(patch.object(lab, "ROOT", root))
        db = root / "disposable.sqlite3"
        profile_db = root / "owner.sqlite3"
        config = root / "kubeconfig"
        config.touch()
        profile_db.touch()
        profile = dict(context="approved", api_endpoint="https://127.0.0.1:6443",
                       cluster_uid=str(uuid4()), witness_namespace="reporting-witness",
                       kubeconfig=str(config), sqlite_database=str(profile_db),
                       storage_class="approved-storage", storage_class_uid=str(uuid4()))
        self.profile = root / ".data/live-lab-operator.json"
        self.profile.parent.mkdir()
        self.profile.write_text(json.dumps(profile))
        self.profile.chmod(0o600)
        grant = {name: profile[key] for key, name in (TARGET_ENV | STORAGE_ENV).items()}
        grant["CLOUDFORGE_DATABASE_URL"] = "sqlite:///" + str(db)
        self.enterContext(patch.dict(os.environ, grant, clear=True))
        self.engine = make_engine(grant["CLOUDFORGE_DATABASE_URL"])
        self.addCleanup(self.engine.dispose)
        initialize(self.engine)
        with write_session(self.engine) as session:
            owner = str(uuid4())
            session.add(User(id=owner, email="adapter@example.test", display_name="Adapter test", password_hash="unusable"))
            session.flush()
            self.run_id = live_lab.start(session, owner, None, "practical").id
        self.invoke = self.enterContext(patch.object(lab.Target, "invoke", side_effect=AssertionError("Unexpected kubectl")))

    def command(self, stage, *, success=False):
        out = StringIO()
        with patch.object(lab.sys, "argv", ["cka-live-lab.py", self.run_id, stage]), redirect_stderr(out), redirect_stdout(out):
            code = lab.main()
        self.assertEqual(code, 0 if success else 1, out.getvalue())
        self.invoke.assert_not_called()
        return out.getvalue()

    def test_profile_is_an_independent_target_grant_for_preparation_and_cleanup(self):
        for name in ("LAB_CONTEXT", "LAB_API_ENDPOINT", "LAB_CLUSTER_UID", "LAB_WITNESS_NAMESPACE",
                     "KUBECONFIG", "LAB_STORAGE_CLASS", "LAB_STORAGE_CLASS_UID"):
            with self.subTest(name=name), patch.dict(os.environ, {name: "other"}):
                self.assertIn("differs from", self.command("prepare"))
        with write_session(self.engine) as session:
            run = session.get(LiveLabRun, self.run_id)
            run.namespace_uid, run.next_stage = str(uuid4()), "cleanup"
        self.profile.unlink()
        self.assertIn("operator profile", self.command("cleanup"))
        with write_session(self.engine) as session:
            self.assertIsNone(session.get(LivePractical, self.run_id).result)

    def test_unknown_pin_is_rejected_for_every_entry_including_cleanup(self):
        with write_session(self.engine) as session:
            session.get(LivePractical, self.run_id).adapter_revision = 999
        for stage in ("prepare", "preflight", "setup", "inspect", "submit", "cleanup"):
            with self.subTest(stage=stage):
                self.assertIn("adapter", self.command(stage).lower())
        with write_session(self.engine) as session:
            self.assertFalse(live_lab.history(session, self.run_id))
            self.assertIsNone(session.get(LivePractical, self.run_id).result)

    def test_sequence_and_completed_stage_replay_both_precede_terminal_dispatch(self):
        self.assertIn("current lab stage", self.command("setup"))
        with write_session(self.engine) as session:
            run = session.get(LiveLabRun, self.run_id)
            live_lab.append(session, run, "preflight", "verified", {"namespace_uid": str(uuid4())})
            run.next_stage = "setup"
            session.flush()
            before = live_lab.view(session, run)
        self.assertIn("saved observation", self.command("preflight", success=True))
        with write_session(self.engine) as session:
            self.assertEqual(before, live_lab.view(session, session.get(LiveLabRun, self.run_id)))

    def test_unsupported_fixture_refuses_the_known_adapter_before_any_command(self):
        with write_session(self.engine) as session:
            session.get(LiveLabRun, self.run_id).fixture_revision = 999
        for stage in ("prepare", "submit", "cleanup"):
            with self.subTest(stage=stage):
                self.assertIn("adapter", self.command(stage).lower())
        with write_session(self.engine) as session:
            self.assertFalse(live_lab.history(session, self.run_id))

    def test_expiry_refuses_grading_then_allows_only_owned_cleanup_observation(self):
        # Model the ledger at deadline. Supply a synthetic cleanup measurement on the
        # same terminal path, without making any claim about a real Kubernetes cluster.
        namespace_uid = str(uuid4())
        with write_session(self.engine) as session:
            run = session.get(LiveLabRun, self.run_id)
            run.next_stage, run.namespace_uid = "submit", namespace_uid
            exam = session.get(LivePractical, self.run_id)
            exam.started_at, exam.deadline = 1, 1201
        self.assertIn("deadline passed", self.command("submit"))
        cleanup = dict(namespace_uid=namespace_uid, namespace_retained=True, owned_objects_remaining=0,
                       claim_removed=True, pv_disposition="never_bound", backing_disposition="never_bound")
        with patch.object(lab.PracticalTargetV1, "__init__", return_value=None), patch.object(
                lab.PracticalTargetV1, "stage", return_value=cleanup) as handler:
            self.command("cleanup", success=True)
            handler.assert_called_once()
            self.command("cleanup", success=True)
            handler.assert_called_once()
        with write_session(self.engine) as session:
            run = live_lab.view(session, session.get(LiveLabRun, self.run_id))
            self.assertEqual(run["status"], "expired")
            self.assertIsNone(run["practical"]["result"])
            self.assertEqual([(e["stage"], e["status"]) for e in run["events"]],
                             [("submit", "expired"), ("cleanup", "verified")])

    def test_terminal_selects_only_its_installed_handler_using_the_run_pin(self):
        with live_lab.operator_preparation(self.engine, self.run_id) as op:
            pin = op.run["practical"]
            self.assertEqual((pin["adapter_id"], pin["adapter_revision"]), lab_adapters.PRACTICAL_V1)
            with patch.object(lab.PracticalTargetV1, "__init__", return_value=None):
                self.assertIsInstance(lab.target_for(op), lab.PracticalTargetV1)
            pin["adapter_revision"] = True  # Python equates True with 1.
            with self.assertRaisesRegex(lab.Blocked, "saved adapter revision"):
                lab.target_for(op)
        self.invoke.assert_not_called()
