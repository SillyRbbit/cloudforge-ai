"""Real operator leases and the fixed storage CLI against a simulated Kubernetes API and node disk."""
from copy import deepcopy
import json
import os
import subprocess
from pathlib import Path
import tempfile
from types import SimpleNamespace
import unittest
from unittest.mock import patch
from uuid import uuid4

from test_terminal import lab
from cloudforge import live_lab
from cloudforge.database import initialize, make_engine, write_session
from cloudforge.models import User
import cka_storage_lab as storage


def uuid():
    return str(uuid4())


def reply(stdout="", returncode=0):
    return SimpleNamespace(stdout=stdout, stderr="", returncode=returncode)


NODE = "k3d-cloudforge-cka-server-0"
READY = {"conditions": [{"type": "Ready", "status": "True"}]}


class FakeStorageAPI:
    def __init__(self):
        fixtures = json.loads((Path(__file__).parent / "fixtures/k3s-local-storage.json").read_text())
        self.sc = fixtures["StorageClass"]
        self.sc["metadata"]["uid"] = uuid()
        self.deployment = fixtures["Deployment"]
        self.deployment["metadata"]["generation"] = 1
        self.deployment["status"] = {"availableReplicas": 1, "updatedReplicas": 1, "observedGeneration": 1}
        self.config = fixtures["ConfigMap"]
        self.nodes = [{"metadata": {"name": NODE, "uid": uuid(), "labels": {"kubernetes.io/os": "linux",
                       "kubernetes.io/hostname": NODE}}, "spec": {}, "status": {**READY, "images": [{"names": [lab.IMAGE]}]}}]
        self.namespaces = {n: {"metadata": {"name": n, "uid": uuid()}, "status": {"phase": "Active"}}
                           for n in ("kube-system", "witness")}
        self.objects = {}
        self.pvs = {}
        self.disk = {}
        self.writes = []
        self.interrupt_after = None
        self.fake_mount = None
        self.foreign = False
        self.repulsive_delete = False

    def get(self, kind, name=None, ns=None, **unused):
        if kind == "namespace":
            value = self.namespaces.get(name)
        elif kind == "node":
            value = self.nodes[0] if name == NODE else None
        elif kind == "nodes":
            value = {"items": self.nodes}
        elif kind == "storageclasses.storage.k8s.io":
            value = {"items": [self.sc] if self.sc else []}
        elif kind == "persistentvolumes":
            value = {"items": list(self.pvs.values())}
        elif kind == "persistentvolume":
            value = self.pvs.get(name)
        elif ns == "kube-system":
            value = {("deployment","local-path-provisioner"): self.deployment,
                     ("configmap","local-path-config"): self.config}[(kind,name)]
        else:
            value = self.objects.get(kind + "/" + name)
        return deepcopy(value)

    def create(self, doc):
        key = doc["kind"] + "/" + doc["metadata"]["name"]
        meta = doc["metadata"]
        meta.update(uid=uuid(), resourceVersion="1")
        if doc["kind"] == "Namespace":
            assert meta["name"] == self.ns and self.ns not in self.namespaces
            doc["status"] = {"phase": "Active"}
            self.namespaces[self.ns] = doc
        else:
            assert key not in self.objects and meta["namespace"] == self.ns
            self.objects[key] = doc
            if key == storage.PVC:
                doc["status"] = {"phase":"Pending"}
                if self.sc["volumeBindingMode"] == "Immediate":
                    self.bind()
            else:
                if key == storage.WRITER and not self.objects[storage.PVC]["spec"].get("volumeName"):
                    self.bind()
                doc["spec"]["nodeName"] = NODE
                doc["status"] = deepcopy(READY)
        self.writes.append(("create",key))
        self.interrupt(("create",key))
        return reply(json.dumps(doc))

    def bind(self):
        claim = self.objects[storage.PVC]
        claim_uid = lab.uid(claim)
        name = "pvc-" + claim_uid
        pv = {"metadata": {"name":name,"uid":uuid(),"annotations":{"pv.kubernetes.io/provisioned-by":storage.DRIVER}},
              "spec":{"storageClassName":self.sc["metadata"]["name"],"accessModes":["ReadWriteOnce"],"volumeMode":"Filesystem",
                      "local":{"path":storage.backing_path(name,self.ns)}, "persistentVolumeReclaimPolicy":self.sc["reclaimPolicy"],
                      "claimRef":{"name":storage.CLAIM,"uid":claim_uid,"kind":"PersistentVolumeClaim","namespace":self.ns},
                      "nodeAffinity":{"required":{"nodeSelectorTerms":[{"matchExpressions":[
                          {"key":"kubernetes.io/hostname","operator":"In","values":[NODE]}]}]}}},
              "status":{"phase":"Bound"}}
        self.pvs[name]=pv
        self.disk[name]=None
        claim["spec"]["volumeName"]=name
        claim["status"]={"phase":"Bound"}

    def delete(self, url, opts):
        key=next(key for key, (_,plural) in storage.StorageExercise.resource_types.items()
                 if url == f"/api/v1/namespaces/{self.ns}/{plural}/{key.split('/')[1]}")
        obj=self.objects[key]
        assert opts["preconditions"] == {"uid":lab.uid(obj),"resourceVersion":obj["metadata"]["resourceVersion"]}
        del self.objects[key]
        if key == storage.PVC:
            assert not any(k.startswith("Pod/") for k in self.objects)
            name=obj["spec"]["volumeName"]
            if self.sc["reclaimPolicy"]=="Retain":
                self.pvs[name]["status"]["phase"]="Released"
            else:
                del self.pvs[name]
                if not self.repulsive_delete:
                    del self.disk[name]
        self.writes.append(("delete",key))
        self.interrupt(("delete",key))
        return reply()

    def interrupt(self, operation):
        if self.interrupt_after == operation:
            self.interrupt_after=None
            raise lab.Blocked("unavailable",message="Response lost after commit")

    def cli(self, *args, ns=None, data=None, **kw):
        if args[:3] == ("get","--raw","/version"):
            return reply(json.dumps({"gitVersion":"v1.34.13+k3s1"}))
        if args[0]=="create":
            return self.create(json.loads(data))
        if args[0]=="delete":
            return self.delete(args[2],json.loads(data))
        if args[0]=="exec":
            key="Pod/"+args[1]
            assert ns==self.ns and key in self.objects
            name=self.objects[storage.PVC]["spec"]["volumeName"]
            if args[-1]=="/proc/self/mountinfo":
                path=self.fake_mount or self.pvs[name]["spec"]["local"]["path"]
                mode="ro" if key==storage.READER else "rw"
                return reply(f"23 21 8:1 {path} /exercise {mode},relatime - ext4 /dev/vda rw\n")
            if args[-3]=="write-marker":
                assert key==storage.WRITER
                if self.disk[name] is None:
                    self.disk[name]=args[-1]+'\n'
                self.writes.append(("write",key))
                return reply()
            assert args[-3]=="read-marker" and args[-2]==storage.FILE
            value=self.disk.get(name)
            if value is None:
                return reply(returncode=1)
            # Exercise the exact bounded, byte-preserving pod command using a disposable file.
            with tempfile.TemporaryDirectory() as directory:
                payload = Path(directory) / "marker.txt"
                payload.write_bytes(value.encode("ascii") if isinstance(value, str) else value)
                return subprocess.run(["/bin/sh", "-c", args[-4], "read-marker", str(payload), args[-1]],
                                      capture_output=True, text=True, check=False)
        raise AssertionError(args)

    def physical(self, info):
        return "present" if info["pv_name"] in self.disk else "absent"

    def prepare_target(self, op):
        target = lab.target_for(op)
        target.invoke = lambda args, **kw: reply(target.context+"\n"+target.server+"\n\n")
        target.get=self.get
        target.cli=self.cli
        target.physical=self.physical
        target.listable_resources=lambda: ["serviceaccounts","configmaps","persistentvolumeclaims","pods"]
        def names(kind):
            values=[k.split("/")[1] for k in self.objects if storage.StorageExercise.resource_types[k][1]==kind]
            return values + (["foreign"] if self.foreign and kind=="configmaps" else [])
        target.names=names
        return target


class StorageLifecycleTests(unittest.TestCase):
    def setUp(self):
        self.k=FakeStorageAPI()
        temp=self.enterContext(tempfile.TemporaryDirectory())
        path=Path(temp)/"kubeconfig"
        path.touch()
        self.enterContext(patch.dict(os.environ, {"CLOUDFORGE_KUBECTL": lab.local_kubectl(),
                                            "LAB_CONTEXT":"disposable","LAB_API_ENDPOINT":"https://127.0.0.1:16443",
            "LAB_WITNESS_NAMESPACE":"witness","LAB_CLUSTER_UID":lab.uid(self.k.namespaces["kube-system"]),
            "LAB_STORAGE_CLASS":"local-path","LAB_STORAGE_CLASS_UID":lab.uid(self.k.sc),"KUBECONFIG":str(path)},clear=True))
        self.engine=make_engine("sqlite:///"+str(Path(temp)/"private.db"))
        self.addCleanup(self.engine.dispose)
        initialize(self.engine)
        with write_session(self.engine) as db:
            self.owner=uuid()
            db.add(User(id=self.owner, email="fake@example.test", display_name="Simulated learner", password_hash="unused-test"))
            db.flush()
            row=live_lab.start(db,self.owner,None,"storage-03")
            self.run=row.id
            self.k.ns=live_lab.managed_namespace(self.run)
        self.enterContext(patch.object(storage, "observe", lambda check,seconds=40:check()))

    def prepare(self):
        with live_lab.operator_preparation(self.engine,self.run) as op:
            try:
                return self.k.prepare_target(op).prepare(op)
            except lab.Blocked as exc:
                if exc.code=="storage_unavailable":
                    op.fail(exc.code,exc.fields)
                raise

    def stage(self, name):
        with live_lab.operator_stage(self.engine,self.run,name) as op:
            target=self.k.prepare_target(op)
            try:
                fields=target.stage(op,name)
            except lab.Blocked as exc:
                op.fail(exc.code,exc.fields)
                raise
            op.finish(fields)
            return fields

    def view(self):
        with write_session(self.engine) as db:
            row=live_lab.owned(db,self.owner,self.run)
            return live_lab.view(db,row)

    def ready(self):
        self.prepare()
        self.stage("preflight")

    def lifecycle(self, policy, mode):
        self.k.sc.update(reclaimPolicy=policy,volumeBindingMode=mode)
        self.ready()
        write=self.stage("write")
        replace=self.stage("replace")
        self.assertEqual(write["marker"],"cloudforge-"+self.run)
        self.assertEqual(replace["marker"],write["marker"])
        for key in ("claim_uid","pv_uid","backing_id","writer_uid"):
            self.assertEqual(replace[key],write[key])
        self.assertNotEqual(replace["reader_uid"],write["writer_uid"])
        cleanup=self.stage("cleanup")
        expected=("deleted","removed") if policy=="Delete" else ("released","retained")
        self.assertEqual((cleanup["pv_disposition"],cleanup["backing_disposition"]),expected)
        self.assertEqual(self.view()["status"],"passed")
        self.assertFalse(self.k.objects)
        self.assertEqual(len(self.k.disk),1 if policy=="Retain" else 0)

    def test_delete_and_wait_for_first_consumer(self):
        self.lifecycle("Delete","WaitForFirstConsumer")

    def test_retain_and_immediate_binding(self):
        self.lifecycle("Retain","Immediate")

    def test_missing_storage_does_not_mutate_or_duplicate(self):
        self.k.sc=None
        for _ in range(2):
            with self.assertRaisesRegex(lab.Blocked,"zero StorageClasses"):
                self.prepare()
        run=self.view()
        self.assertEqual(len(run["events"]),1)
        self.assertEqual(run["events"][0]["fields"]["storage_class_count"],0)
        self.assertEqual(run["next_stage"],"preflight")
        self.assertEqual(self.k.writes,[])

    def test_unfamiliar_or_static_volume_blocks_creation(self):
        self.k.pvs["static"]={"metadata":{"uid":uuid()},"spec":{"storageClassName":"local-path"},"status":{"phase":"Available"}}
        with self.assertRaisesRegex(lab.Blocked,"instead of a new"):
            self.prepare()
        self.assertEqual(self.k.writes,[])

    def test_foreign_namespace_and_changed_class_are_preserved(self):
        self.ready()
        self.k.foreign=True
        with self.assertRaisesRegex(lab.Blocked,"Unfamiliar configmaps/foreign"):
            self.stage("write")
        self.k.foreign=False
        self.k.sc["metadata"]["uid"]=uuid()
        with self.assertRaisesRegex(lab.Blocked,"StorageClass identity"):
            self.stage("write")
        self.assertEqual(len(self.k.writes),1)

    def test_lost_claim_create_and_early_cleanup_preserve_route_to_binding(self):
        self.ready()
        self.k.interrupt_after=("create",storage.PVC)
        with self.assertRaises(lab.Blocked):
            self.stage("write")
        with self.assertRaisesRegex(lab.Blocked,"claim is still pending"):
            self.stage("cleanup")
        self.assertEqual(self.view()["next_stage"],"write")
        self.stage("write")
        self.stage("cleanup")
        self.assertEqual(self.view()["status"],"abandoned")

    def test_replace_and_cleanup_resume_after_lost_delete(self):
        self.ready()
        self.stage("write")
        self.k.interrupt_after=("delete",storage.WRITER)
        with self.assertRaises(lab.Blocked):
            self.stage("replace")
        self.stage("replace")
        self.k.interrupt_after=("delete",storage.PVC)
        with self.assertRaises(lab.Blocked):
            self.stage("cleanup")
        self.assertEqual(self.view()["next_stage"],"cleanup")
        self.assertEqual(self.stage("cleanup")["backing_disposition"],"removed")
        self.assertEqual(self.k.writes.count(("delete",storage.PVC)),1)

    def test_unexpected_mount_prevents_write_and_wrong_marker_prevents_transfer(self):
        self.ready()
        self.k.fake_mount="/var/lib/kubelet/pods/somebody/volumes/empty-dir"
        with self.assertRaisesRegex(lab.Blocked,"observed container mount"):
            self.stage("write")
        self.assertNotIn(("write",storage.WRITER),self.k.writes)
        self.k.fake_mount=None
        write=self.stage("write")
        self.k.disk[write["pv_name"]]="different marker\n"
        with self.assertRaisesRegex(lab.Blocked,"exact marker"):
            self.stage("replace")
        self.assertIn(storage.WRITER,self.k.objects)

    def test_unknown_backing_path_or_rebound_claim_never_deleted(self):
        self.ready()
        write=self.stage("write")
        pv=self.k.pvs[write["pv_name"]]
        path=pv["spec"]["local"]["path"]
        pv["spec"]["local"]["path"]="/var/lib/someone-else"
        with self.assertRaisesRegex(lab.Blocked,"backing source"):
            self.stage("cleanup")
        self.assertEqual(self.view()["next_stage"],"replace")
        pv["spec"]["local"]["path"]=path
        pv["spec"]["claimRef"]["uid"]=uuid()
        with self.assertRaisesRegex(lab.Blocked,"belonging to this exact claim"):
            self.stage("cleanup")
        self.assertNotIn(("delete",storage.PVC),self.k.writes)

    def test_pv_deletion_without_physical_removal_stays_pending(self):
        self.ready()
        self.stage("write")
        self.stage("replace")
        self.k.repulsive_delete=True
        with self.assertRaisesRegex(lab.Blocked,"reclaim disposition"):
            self.stage("cleanup")
        self.assertEqual(self.view()["status"],"active")
        self.assertEqual(self.view()["next_stage"],"cleanup")
        self.k.disk.clear()
        self.assertEqual(self.stage("cleanup")["backing_disposition"],"removed")

    def test_missing_physical_backing_records_observed_false_without_removing_writer(self):
        self.ready()
        write=self.stage("write")
        del self.k.disk[write["pv_name"]]
        with self.assertRaisesRegex(lab.Blocked,"backing directory is missing"):
            self.stage("replace")
        run=self.view()
        self.assertEqual(run["next_stage"],"replace")
        self.assertEqual(run["events"][-1]["fields"],{"backing_present":False})
        self.assertIn(storage.WRITER,self.k.objects)

    def test_readback_rejects_crlf_and_extra_bytes_without_replacing_writer(self):
        self.ready()
        write = self.stage("write")
        name = write["pv_name"]
        marker = write["marker"].encode("ascii")
        for value in (marker + b"\r\n", marker + b"\r", marker + b"\nextra", marker + b"\n\xff"):
            with self.subTest(ending=value[len(marker):]):
                self.k.disk[name] = value
                with self.assertRaisesRegex(lab.Blocked, "exact marker"):
                    self.stage("replace")
                self.assertIn(storage.WRITER, self.k.objects)
        self.k.disk[name] = marker + b"\n"
        self.assertEqual(self.stage("replace")["marker"], write["marker"])
