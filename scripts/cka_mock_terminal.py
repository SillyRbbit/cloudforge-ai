"""Terminal-only lifecycle for the CloudForge CKA mock pilot (local SQLite operator)."""
import argparse
import base64
import fcntl
import json
import ipaddress
import re
import os
from pathlib import Path
import runpy
import sys
import time
from uuid import uuid4

from sqlalchemy.engine import make_url
from sqlalchemy.orm import Session

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "services/api"))
sys.path.insert(0, str(ROOT / "scripts"))
from cka_lab_common import Blocked, contains, observe, ready, require, uid
from cka_mock_fixture import archive_mount, available, fixtures
from cka_storage_lab import StorageExercise
from cloudforge.config import database_url
from cloudforge.database import make_engine, write_session
from cloudforge.live_lab import canonical_uid, managed_namespace
from cloudforge.mock_exam import CURRENT, FORM_B_REVISION, finish, state
from cloudforge.models import MockExam
from live_lab_profile import load_operator_profile, verify_practical_grant

runtime = runpy.run_path(str(ROOT / "scripts/cka-live-lab.py"))
Target = runtime["Target"]
controller = runtime["controller"]
ACCOUNT = "ServiceAccount/desk-operator"
PLURAL = {"ResourceQuota": "resourcequotas", "Service": "services", "ConfigMap": "configmaps",
          "Pod": "pods", "Deployment": "deployments", "PersistentVolumeClaim": "persistentvolumeclaims",
          "NetworkPolicy": "networkpolicies", "Role": "roles", "RoleBinding": "rolebindings", "ServiceAccount": "serviceaccounts"}
MIN_TOKEN_TTL = 600
# K3s v1.34.13+k3s1 uses go-jose's expiry leeway and caches successful
# token authentications for a further ten seconds.
TOKEN_EXPIRY_LEEWAY = 60
TOKEN_SUCCESS_CACHE_TTL = 10
CLOCK_TOLERANCE = 2
AUTHENTICATION_CUTOFF_BUFFER = TOKEN_EXPIRY_LEEWAY + TOKEN_SUCCESS_CACHE_TTL + CLOCK_TOLERANCE
TOKEN_REQUEST_MARGIN = 10


def token_for_deadline(token, started, received, deadline):
    # The token comes directly from the TLS-verified API server. Read its actual
    # claims to bound validity on the reviewed local server.
    try:
        _, payload, signature = token.split(".")
        claims = json.loads(base64.urlsafe_b64decode(payload + "=" * (-len(payload) % 4)))
        issued = claims["iat"]
        expires = claims["exp"]
    except (AttributeError, KeyError, TypeError, ValueError):
        raise Blocked("unavailable", message="Could not verify the issued learner credential's lifetime.") from None
    require(signature and type(issued) is int and type(expires) is int
            and started - CLOCK_TOLERANCE <= issued <= received + CLOCK_TOLERANCE
            and received < expires and expires + AUTHENTICATION_CUTOFF_BUFFER < deadline,
            "unavailable", "The issued learner credential does not fit the mock deadline.")
    return token


class Pilot(StorageExercise, Target):
    def read_fixture(self):
        self.class_name = os.getenv("LAB_STORAGE_CLASS", "")
        self.class_uid = os.getenv("LAB_STORAGE_CLASS_UID", "")
        docs = fixtures(self.namespace, self.class_name, self.revision)
        self.resource_types = {d["kind"] + "/" + d["metadata"]["name"]:
                               (("/api/" if d["apiVersion"] == "v1" else "/apis/") + d["apiVersion"], PLURAL[d["kind"]]) for d in docs}
        return {d["kind"] + "/" + d["metadata"]["name"]: d for d in docs}

    def __init__(self, engine, row):
        self.engine = engine
        self.revision = row.fixture_revision
        self.log = dict(row.journal)
        super().__init__(row.id, namespace=managed_namespace(row.id), preparation=self.log)

    def save(self, **entries):
        self.log = {**self.log, **entries}
        self.preparation = self.log
        with write_session(self.engine) as db:
            db.get(MockExam, self.run_id).journal = self.log

    def bound(self, key):
        obj = self.get(*key.split("/"), ns=self.namespace)
        if obj:
            expected = self.log.get("roots", {}).get(key)
            mark = obj["metadata"].get("annotations", {}).get("cloudforge.ai/mock-create")
            if expected:
                require(expected == uid(obj), "identity")
            else:
                require(mark == self.log.get("intents", {}).get(key) and mark, "ownership")
                require(contains(obj, self.fixture[key]), "ownership", f"{key} differs from the authorized create intent.")
                self.save(roots={**self.log.get("roots", {}), key: uid(obj)})
        return obj

    def install(self, key):
        self.identity()
        obj = self.bound(key)
        if obj:
            return
        require(key not in self.log.get("roots", {}), "identity", "A previously installed resource is missing.")
        intents = self.log.get("intents", {})
        if key not in intents:
            self.save(intents={**intents, key: str(uuid4())})
        doc = self.fixture[key]
        doc["metadata"].update(namespace=self.namespace, annotations={"cloudforge.ai/mock-create": self.log["intents"][key]})
        self.cli("create", "-f", "-", data=json.dumps(doc), ns=self.namespace)
        require(self.bound(key), "identity")

    def backing(self):
        claim = self.bound("PersistentVolumeClaim/marker-claim")
        require(claim and claim.get("status", {}).get("phase") == "Bound")
        pv = self.get("pv", "pvc-" + uid(claim))
        require(pv and claim["spec"].get("volumeName") == pv["metadata"]["name"], "ownership")
        info = self.verify_source(pv, uid(claim), "Delete")
        require(not self.log.get("backing") or info == self.log["backing"], "identity")
        require(self.physical(info) == "present")
        return info

    def setup(self):
        self.check_cluster()
        witness = Target(self.run_id, namespace=self.namespace, preparation=self.log)
        witness.check_cluster()
        witness.prerequisites()
        if "PersistentVolumeClaim/marker-claim" in self.fixture:
            require(self.storage_class()["reclaim_policy"] == "Delete", "prerequisites")
            self.check_provisioning_candidates()
        ns = self.get("namespace", self.namespace)
        if not self.log.get("token"):
            require(ns is None, "ownership")
            self.save(token=str(uuid4()), context=self.context, api_endpoint=self.server,
                      cluster_uid=self.cluster_uid, witness_uid=self.witness_uid)
        if not ns:
            require(not self.log.get("namespace_uid"), "identity")
            self.check_cluster()
            self.cli("create", "-f", "-", data=json.dumps({"apiVersion": "v1", "kind": "Namespace",
                "metadata": {"name": self.namespace, "labels": {"pod-security.kubernetes.io/enforce": "restricted"},
                             "annotations": {runtime["APPROVED"]: self.run_id, runtime["PREPARATION"]: self.log["token"]}}}))
        ns = self.identity()
        require(ns["metadata"]["labels"].get("pod-security.kubernetes.io/enforce") == "restricted", "identity")
        if not self.log.get("namespace_uid"):
            self.empty()
            self.save(namespace_uid=self.namespace_uid)
        for key in self.fixture:
            self.install(key)
        if "PersistentVolumeClaim/marker-claim" in self.fixture:
            self.save(backing=observe(self.backing, seconds=90))
        observe(self.baseline, seconds=90)
        with write_session(self.engine) as db:
            db.get(MockExam, self.run_id).prepared_at = time.time()

    def baseline(self):
        require(available(self.bound("Deployment/mixing-desk"), 1) and available(self.bound("Deployment/take-reader"), 1))
        meter = self.bound("Pod/level-meter")
        require(meter and meter.get("status", {}).get("phase") == "Running" and not ready(meter))
        for key in ("Pod/cue-receiver", "Pod/archive-binder", "Pod/cue-probe"):
            pod = self.bound(key)
            require(pod and ready(pod))

    def access(self, output, deadline):
        self.identity()
        require(not self.log.get("sealed"), "ownership")
        for key in (ACCOUNT, "Role/desk-operator", "RoleBinding/desk-operator"):
            require(contains(self.bound(key), self.fixture[key]), "ownership")
        # Extract only the approved cluster CA. Never serialize an operator user or context.
        ca = self.invoke(["--context", self.context, "config", "view", "--minify", "--flatten", "--raw",
                          "-o", "jsonpath={.clusters[0].cluster.certificate-authority-data}"]).stdout
        require(ca, "prerequisites")
        started = time.time()
        duration = int(deadline - started) - AUTHENTICATION_CUTOFF_BUFFER - TOKEN_REQUEST_MARGIN
        require(duration >= MIN_TOKEN_TTL, "prerequisites",
                "Too little time remains to issue a new credential that expires within the mock.")
        token = self.cli("create", "token", "desk-operator", "--duration", f"{duration}s",
                         ns=self.namespace).stdout.strip()
        token = token_for_deadline(token, started, time.time(), deadline)
        config = {"apiVersion": "v1", "kind": "Config", "current-context": "mock",
                  "clusters": [{"name": "mock", "cluster": {"server": self.server, "certificate-authority-data": ca}}],
                  "contexts": [{"name": "mock", "context": {"cluster": "mock", "user": "learner", "namespace": self.namespace}}],
                  "users": [{"name": "learner", "user": {"token": token}}]}
        with os.fdopen(os.open(output, os.O_WRONLY | os.O_CREAT | os.O_EXCL, 0o600), "w") as stream:
            json.dump(config, stream)

    def remove(self, key):
        self.identity()
        found = self.bound(key)
        if found:
            self.delete_owned(key, found)
            def absent():
                require(not self.bound(key))
            observe(absent, seconds=60)

    def capacity_observation(self):
        mix = self.bound("Deployment/mixing-desk")
        desired = mix["spec"].get("replicas") if mix else "absent"
        replicas = (mix or {}).get("status", {}).get("availableReplicas", 0)
        return available(mix, 2), f"Desired {desired}, available {replicas}."

    def route_observation(self):
        receiver = self.bound("Pod/cue-receiver")
        service = self.bound("Service/cue")
        spec = service["spec"] if service else {}
        targets = []
        for item in self.get("endpointslices.discovery.k8s.io", ns=self.namespace, selector="kubernetes.io/service-name=cue")["items"]:
            require(service and controller(item, "Service", {uid(service)}), "ownership")
            for endpoint in item.get("endpoints") or []:
                if endpoint.get("conditions", {}).get("ready") is True:
                    targets.append((endpoint.get("targetRef", {}).get("uid"), any(p.get("port") == 8080 and p.get("protocol") == "TCP"
                                                                                for p in item.get("ports") or [])))
        route = (spec.get("type") == "ClusterIP" and not spec.get("externalIPs") and spec.get("clusterIP") not in (None, "None")
                 and any(p.get("port") == 80 and p.get("protocol") == "TCP" and p.get("targetPort") == 8080 for p in spec["ports"])
                 and receiver is not None and bool(spec.get("selector")) and contains(receiver["metadata"].get("labels", {}), spec["selector"])
                 and ready(receiver) and targets == [(uid(receiver), True)])
        if route:
            address = ipaddress.ip_address(spec["clusterIP"])
            host = f"[{address}]" if address.version == 6 else str(address)
            probe = self.bound("Pod/cue-probe")
            require(probe and ready(probe), "unavailable")
            response = self.cli("exec", "cue-probe", "-c", "probe", "--", "wget", "-T", "3", "-t", "1",
                                "-O", "-", f"http://{host}/", ns=self.namespace, check=False, binary_output=True)
            if response.returncode:
                require(re.search(rb"command terminated with exit code [1-9]", response.stderr) and b"wget:" in response.stderr,
                        "unavailable", "Could not establish the outcome of the in-namespace HTTP check.")
            route = response.returncode == 0 and response.stdout == b"cue accepted\n"
        return route, f"Ready endpoint entries: {len(targets)}. Intended Service routing and HTTP response confirmed: {route}."

    def archive_observation(self):
        self.backing()
        reader = self.bound("Deployment/take-reader")
        sets = {uid(rs) for rs in self.get("replicasets", ns=self.namespace)["items"] if reader and controller(rs, "Deployment", {uid(reader)})}
        readers = [p for p in self.get("pods", ns=self.namespace)["items"] if ready(p) and controller(p, "ReplicaSet", sets)]
        archive = (available(reader, 1) and archive_mount(reader["spec"]["template"]["spec"])
                   and len(readers) == 1 and archive_mount(readers[0]["spec"]))
        return archive, f"Original claim and backing bound. Ready reader with requested mount: {archive}."

    def meter_observation(self):
        config = self.bound("ConfigMap/meter-settings")
        meter = self.bound("Pod/level-meter")
        mode = (config or {}).get("data", {}).get("input") == "studio"
        meter_ready = bool(meter and ready(meter))
        return mode and meter_ready, f"Original Pod Ready: {meter_ready}. Projected input setting matched: {mode}."

    def checks(self):
        return (("capacity", self.capacity_observation), ("route", self.route_observation),
                ("archive", self.archive_observation), ("meter", self.meter_observation))

    def observations(self):
        self.identity()
        observations = {}
        for task, check in self.checks():
            try:
                observations[task] = check()
            except Blocked:
                observations[task] = (None, "Could not verify this ticket's required evidence.")
        return observations

    def submit(self):
        self.identity()
        self.save(sealed=True)
        # Withdraw the learner's grant before sampling. These are access teardown operations.
        self.remove("RoleBinding/desk-operator")
        self.remove(ACCOUNT)
        observations = self.observations()
        self.identity()
        with write_session(self.engine) as db:
            result = finish(db.get(MockExam, self.run_id), observations, time.time())
        print(f"Saved {result['points']}/{result['total']}.")

    def cleanup(self):
        # Interrupted setup is recoverable with the same private create intents.
        self.check_cluster()
        ns = self.get("namespace", self.namespace)
        if ns:
            self.identity()
            for key in reversed(self.fixture):
                if key not in self.log.get("intents", {}):
                    continue
                if key == "PersistentVolumeClaim/marker-claim":
                    claim = self.bound(key)
                    if claim and claim["spec"].get("volumeName"):
                        info = self.backing()
                        self.save(backing=info)
                self.remove(key)
            if self.log.get("backing"):
                info = self.log["backing"]
                def reclaimed():
                    pv = self.get("pv", info["pv_name"])
                    require(not pv or uid(pv) == info["pv_uid"], "identity")
                    require(not pv and self.physical(info) == "absent")
                observe(reclaimed, seconds=90)
        else:
            require(not self.log.get("namespace_uid"), "identity")
        with write_session(self.engine) as db:
            db.get(MockExam, self.run_id).cleaned_at = time.time()


class FormBPilot(Pilot):
    def pods_for(self, deploy):
        if not deploy:
            return []
        sets = {uid(rs) for rs in self.get("replicasets", ns=self.namespace)["items"]
                if controller(rs, "Deployment", {uid(deploy)})}
        return [pod for pod in self.get("pods", ns=self.namespace)["items"]
                if controller(pod, "ReplicaSet", sets) and not pod["metadata"].get("deletionTimestamp")]

    def baseline(self):
        for name in ("continuity", "talkback-server", "handoff"):
            require(available(self.bound("Deployment/" + name), 1))
        pending = self.pods_for(self.bound("Deployment/dispatch-worker"))
        require(len(pending) == 1 and any(c.get("type") == "PodScheduled" and c.get("status") == "False"
                and c.get("reason") == "Unschedulable" for c in pending[0].get("status", {}).get("conditions", [])))
        # Start only once each ticket is demonstrably unmet on this target.
        for _, check in self.checks():
            passed, _ = check()
            require(not passed)

    def changeover(self):
        deploy = self.bound("Deployment/continuity")
        strategy = (deploy or {}).get("spec", {}).get("strategy", {})
        rolling = strategy.get("rollingUpdate", {})
        match = (strategy.get("type") == "RollingUpdate" and rolling.get("maxUnavailable") == 0
                 and rolling.get("maxSurge") == 1)
        current = available(deploy, 1)
        return match and current, f"Requested rolling-update limits: {match}. One current available replica: {current}."

    def talkback(self):
        def advertises_target(spec):
            return any(port.get("name") == "talkback" and port.get("containerPort") == 8080
                       and port.get("protocol", "TCP") == "TCP"
                       for container in spec["containers"] if container["name"] == "server"
                       for port in container.get("ports", []))

        deploy = self.bound("Deployment/talkback-server")
        svc = self.bound("Service/talkback")
        pods = self.pods_for(deploy)
        targets = []
        for item in self.get("endpointslices.discovery.k8s.io", ns=self.namespace, selector="kubernetes.io/service-name=talkback")["items"]:
            require(svc and controller(item, "Service", {uid(svc)}), "ownership")
            tcp = any(p.get("port") == 8080 and p.get("protocol") == "TCP" for p in item.get("ports") or [])
            targets.extend((ep.get("targetRef", {}).get("uid"), tcp) for ep in item.get("endpoints") or []
                           if ep.get("conditions", {}).get("ready") is True)
        named = any(p.get("targetPort") == "talkback" and p.get("port") == 80 and p.get("protocol", "TCP") == "TCP"
                    for p in (svc or {}).get("spec", {}).get("ports", []))
        match = (named and available(deploy, 1) and advertises_target(deploy["spec"]["template"]["spec"])
                 and len(pods) == 1 and ready(pods[0]) and advertises_target(pods[0]["spec"])
                 and targets == [(uid(pods[0]), True)])
        return match, f"Deployment template, ready server Pod and intended TCP endpoint matched: {match}. Ready endpoints: {len(targets)}."

    def handoff(self):
        def shared(spec):
            scratch = {v["name"] for v in spec.get("volumes", []) if "emptyDir" in v and not v["emptyDir"].get("medium")}
            mounts = {c["name"]: m["name"] for c in spec["containers"] for m in c.get("volumeMounts", [])
                      if m["mountPath"] == "/handoff" and m["name"] in scratch and not m.get("subPath") and not m.get("subPathExpr")
                      and m.get("readOnly", False) == (c["name"] == "reader")}
            return "writer" in mounts and mounts["writer"] == mounts.get("reader")
        deploy = self.bound("Deployment/handoff")
        pods = self.pods_for(deploy)
        match = (available(deploy, 1) and shared(deploy["spec"]["template"]["spec"]) and len(pods) == 1
                 and ready(pods[0]) and shared(pods[0]["spec"]))
        return match, f"Current ready writer and reader share a whole disk-backed scratch volume with the requested access: {match}."

    def dispatch(self):
        deploy = self.bound("Deployment/dispatch-worker")
        spec = (deploy or {}).get("spec", {}).get("template", {}).get("spec", {})
        pods = self.pods_for(deploy)
        match = (available(deploy, 1) and "cloudforge.ai/booth" not in spec.get("nodeSelector", {})
                 and not spec.get("nodeName") and spec.get("schedulerName", "default-scheduler") == "default-scheduler"
                 and len(pods) == 1 and ready(pods[0]) and bool(pods[0]["spec"].get("nodeName"))
                 and any(c.get("type") == "PodScheduled" and c.get("status") == "True"
                         for c in pods[0].get("status", {}).get("conditions", [])))
        return match, f"Obsolete placement removed and one current worker scheduled and Ready: {match}."

    def checks(self):
        return (("changeover", self.changeover), ("talkback", self.talkback), ("handoff", self.handoff), ("dispatch", self.dispatch))


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("action", choices=("setup", "access", "submit", "cleanup"))
    parser.add_argument("attempt")
    parser.add_argument("--output", type=Path, help="New private learner kubeconfig for access only")
    args = parser.parse_args()
    require(canonical_uid(args.attempt) and (args.action == "access") == bool(args.output), "prerequisites")
    load_operator_profile(ROOT)
    verify_practical_grant(ROOT)
    url = make_url(database_url())
    require(url.get_backend_name() == "sqlite" and url.database and Path(url.database).is_absolute() and Path(url.database).is_file(), "prerequisites")
    engine = make_engine(url.render_as_string(hide_password=False))
    with Session(engine) as db:
        require(db.get(MockExam, args.attempt), "identity", "Attempt missing from the selected learner database.")
    # The inode remains after release so racing terminal processes always lock the same file.
    lock = Path(url.database).parent / (".cloudforge-mock-" + args.attempt + ".lock")
    with os.fdopen(os.open(lock, os.O_CREAT | os.O_NOFOLLOW | os.O_RDWR, 0o600), "r+") as guard:
        fcntl.flock(guard, fcntl.LOCK_EX | fcntl.LOCK_NB)
        with Session(engine) as db:
            row = db.get(MockExam, args.attempt)
            phase = state(row, time.time())
            if args.action == "submit" and row.result is not None:
                print(f"Saved {row.result['points']}/{row.result['total']}.")
                return
            if args.action == "cleanup" and row.cleaned_at:
                print("Already cleaned.")
                return
            require(row.fixture_revision in CURRENT.values() or (args.action == "cleanup" and row.fixture_revision == 1),
                    "prerequisites", "This fixture revision is retired. Clean it up when eligible to start a new attempt.")
            allowed = {"setup": {"preparing"}, "access": {"running"}, "submit": {"running", "grading"},
                       "cleanup": {"preparing", "prepared", "expired", "submitted", "closed"}}
            require(phase in allowed[args.action], "prerequisites", f"{args.action} is unavailable while {phase}.")
            pilot_type = FormBPilot if row.fixture_revision == FORM_B_REVISION else Pilot
            pilot = pilot_type(engine, row)
            deadline = row.deadline_at
        if args.action == "access":
            pilot.access(args.output, deadline)
        elif args.action == "cleanup":
            with write_session(engine) as db:
                record = db.get(MockExam, args.attempt)
                require(state(record, time.time()) != "running", "prerequisites")
                record.journal = {**record.journal, "closing": True}
            pilot.log["closing"] = True
            pilot.cleanup()
        elif args.action == "setup":
            pilot.setup()
        else:
            pilot.submit()
        print(f"{args.action} complete.")


if __name__ == "__main__":
    try:
        main()
    except (Blocked, OSError, ValueError) as exc:
        sys.exit(f"Mock operation stopped: {exc}")
