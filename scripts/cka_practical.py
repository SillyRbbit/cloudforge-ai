"""Terminal operations for one timed assessment on an operator-approved local cluster."""
import argparse
import ipaddress
import json
import re

from cka_lab_common import Blocked, contains, observe, ready, require, uid
from cka_storage_lab import CLAIM, FILE, MOUNT, PVC, READER, WRITER, StorageExercise, consumer

SERVICE = "Service/report-api"
POLICY = "NetworkPolicy/reporting-ingress"
DEPLOYMENT = "Deployment/report-api"
SCRATCH = "Pod/marker-scratch"

SCENARIOS = {
    "harbor": {
        "api": {"component": "cargo-api", "pool": "berth"},
        "client": {"identity": "dispatch", "team": "shipping"},
        "worker": {"identity": "loader", "team": "handling"},
        "stale": {"component": "cargo-v1"},
    },
    "orchard": {
        "api": {"workload": "harvest-api", "tier": "canopy"},
        "client": {"caller": "packing-desk", "unit": "sales"},
        "worker": {"caller": "picker", "unit": "field"},
        "stale": {"caller": "picker"},
    },
}


def selector(value):
    """At most four local, unqualified equality labels; never a kubectl argument."""
    part = r"[A-Za-z0-9](?:[-A-Za-z0-9_.]{0,61}[A-Za-z0-9])?"
    items = value.split(",")
    if len(items) > 4 or not all(re.fullmatch(part + "=" + part, item) for item in items):
        raise argparse.ArgumentTypeError("Use one to four key=value pairs separated by commas.")
    pairs = dict(item.split("=") for item in items)
    if len(pairs) != len(items):
        raise argparse.ArgumentTypeError("Each selector key may appear once.")
    return pairs


def url(address, port):
    ip = ipaddress.ip_address(address)
    require(not ip.is_multicast and not ip.is_unspecified, "identity")
    host = "[" + str(ip) + "]" if ip.version == 6 else str(ip)
    return f"http://{host}:{port}/"


class PracticalExercise(StorageExercise):
    def read_fixture(self):
        storage = super().read_fixture()
        networking = self.original_service_fixture()
        self.witness_policy = networking[POLICY]["spec"]
        scenario = SCENARIOS[self.variant]
        networking[SERVICE]["spec"]["selector"] = scenario["stale"]
        deployment = networking[DEPLOYMENT]["spec"]
        deployment["selector"]["matchLabels"] = scenario["api"]
        deployment["template"]["metadata"]["labels"] = scenario["api"]
        networking[POLICY]["spec"] = {
            "podSelector": {"matchLabels": scenario["api"]}, "policyTypes": ["Ingress"],
            "ingress": [{"from": [{"podSelector": {"matchLabels": scenario["worker"]} if self.variant == "harbor" else {}}],
                         "ports": [{"protocol": "TCP", "port": 8080}]}],
        }
        for name in ("client", "worker"):
            networking["Pod/" + name]["metadata"]["labels"] = scenario[name]
        scratch = consumer("marker-scratch", True)
        scratch["spec"]["volumes"] = [{"name": "exercise", "emptyDir": {}}]
        return {**networking, **storage, SCRATCH: scratch}

    def prerequisites(self):
        count = super().prerequisites()
        self.check_witness()
        return count

    def preflight(self):
        return {**super().preflight(), "policy_enforcing": True, "dns_ready": True}

    def before_write(self):
        super().before_write()
        if self.op.stage == "submit":
            self.op.assert_open()

    def api_pods(self):
        deployment = self.owned(self.op, DEPLOYMENT)
        require(deployment.get("status", {}).get("readyReplicas") == 2)
        sets = {uid(rs) for rs in self.get("replicasets", ns=self.namespace)["items"]
                if self.controller_owned(rs, "Deployment", {uid(deployment)})}
        pods = [pod for pod in self.get("pods", ns=self.namespace)["items"]
                if ready(pod) and self.controller_owned(pod, "ReplicaSet", sets)]
        require(len(pods) == 2, message="Both owned API replicas must be Ready.")
        return sorted(pods, key=lambda p: p["metadata"]["name"])

    def setup(self, op):
        for key in self.network_roots:
            self.ensure_created(op, key)

        def ready_clients():
            self.api_pods()
            require(all(ready(self.owned(op, "Pod/" + name)) for name in ("client", "worker")))

        observe(ready_clients, seconds=120)

        def incident_ready():
            service = self.owned(op, SERVICE)
            policy = self.owned(op, POLICY)
            require(service["spec"]["selector"] == self.fixture[SERVICE]["spec"]["selector"]
                    and policy["spec"] == self.fixture[POLICY]["spec"], "ownership",
                    "The installed Service or ingress policy differs from the starting scenario.")
            expected = {} if self.variant == "harbor" else {"worker": uid(self.owned(op, "Pod/worker"))}
            require(self.endpoints(self.namespace, service) == expected,
                    message="The initial incident's EndpointSlice has not converged.")
        observe(incident_ready)
        write = self.write(op)
        return {**write, "namespace_uid": self.namespace_uid, "api_ready": 2,
                "client_ready": True, "worker_ready": True}

    def inspect(self, op):
        require(op.run["next_stage"] == "submit", "prerequisites",
                "Complete setup first. Reopen the evidence in the course after submitting.")
        self.op = op
        self.identity()
        self.inventory(op)
        pods = self.api_pods() + [self.owned(op, "Pod/" + name) for name in ("client", "worker")]
        service = self.owned(op, SERVICE)
        policy = self.owned(op, POLICY)
        claim = self.owned(op, PVC)
        # Preparation leases are read-only here. An interrupted create must be recovered by submit.
        names = {}
        for key in (WRITER, READER, SCRATCH):
            pod = self.get(*key.split("/"), ns=self.namespace)
            if pod:
                require(op.resource_uids.get(key) == uid(pod), "ownership",
                        "Resume the interrupted submission to bind its replacement Pod before inspecting it.")
                names[key] = pod
        sources = policy["spec"]["ingress"][0]["from"][0]["podSelector"].get("matchLabels", {})
        return {
            "namespace": self.namespace,
            "pods": [{"name": p["metadata"]["name"], "labels": {
                k: v for k, v in p["metadata"]["labels"].items() if k not in ("cloudforge.ai/run", "pod-template-hash")
            }, "ready": ready(p)} for p in pods],
            "service_selector": service["spec"]["selector"],
            "ready_endpoint_targets": sorted(self.endpoints(self.namespace, service)),
            "ingress_source_selector": sources,
            "claim": {"name": CLAIM, "phase": claim["status"]["phase"], "pv": claim["spec"].get("volumeName")},
            "consumers": [{"name": pod["metadata"]["name"], "volumes": pod["spec"]["volumes"]}
                          for pod in names.values() if pod],
        }

    def patch_selector(self, op, key, choice):
        if choice is None:
            return
        self.before_write()
        obj = self.owned(op, key)
        spec = obj["spec"]
        if key == SERVICE:
            path, old = "/spec/selector", spec["selector"]
        else:
            path = "/spec/ingress/0/from/0/podSelector"
            old = spec["ingress"][0]["from"][0]["podSelector"]
            choice = {"matchLabels": choice}
        if old == choice:
            return
        changes = [{"op": "test", "path": "/metadata/uid", "value": uid(obj)},
                   {"op": "test", "path": "/metadata/resourceVersion", "value": obj["metadata"]["resourceVersion"]},
                   {"op": "test", "path": path, "value": old}, {"op": "replace", "path": path, "value": choice}]
        self.cli("patch", *key.split("/"), "--type=json", "-p", json.dumps(changes), ns=self.namespace)

    def replacement(self, op, pod, mount):
        info = self.binding(op)
        writer = self.owned(op, WRITER, allow_missing=True)
        if pod == "marker-writer" and mount in (CLAIM, "pod-local"):
            if writer:
                self.read_marker(op, WRITER, info)
                self.withdraw(op, WRITER)
            key = READER if mount == CLAIM else SCRATCH
            other = SCRATCH if key == READER else READER
            require(not self.owned(op, other, allow_missing=True), "ownership",
                    "A replacement already exists. Resume the same response.")
            self.ensure_created(op, key)
        reader = self.owned(op, READER, allow_missing=True)
        scratch = self.owned(op, SCRATCH, allow_missing=True)
        if scratch:
            def check_scratch():
                item = self.owned(op, SCRATCH)
                require(ready(item))
                require(contains(item["spec"], self.fixture[SCRATCH]["spec"]) and len(item["spec"]["volumes"]) == 1
                        and len(item["spec"]["containers"]) == 1 and not item["spec"].get("initContainers")
                        and len(item["spec"]["containers"][0]["volumeMounts"]) == 1, "ownership")
                rows = self.cli("exec", "marker-scratch", "-c", "consumer", "--", "cat", "/proc/self/mountinfo",
                                ns=self.namespace).stdout.splitlines()
                mounts = [row.split() for row in rows if len(row.split()) > 6 and row.split()[4] == MOUNT]
                suffix = "/pods/" + uid(item) + "/volumes/kubernetes.io~empty-dir/exercise"
                require(len(mounts) == 1 and mounts[0][3].endswith(suffix) and "ro" in mounts[0][5].split(","),
                        "ownership", "The replacement mount does not resolve to this Pod's own emptyDir.")
                inspected = self.cli("exec", "marker-scratch", "-c", "consumer", "--", "sh", "-c",
                                     'test -d "$1" && test ! -e "$2" && test ! -L "$2"', "check-volume", MOUNT, FILE,
                                     ns=self.namespace, check=False)
                require(inspected.returncode == 0, message="The emptyDir's missing marker could not be verified.")
            observe(check_scratch, seconds=90)
            require(reader is None and self.owned(op, WRITER, allow_missing=True) is None, "ownership")
            return {"marker_recovered": False, "replacement_uid": uid(scratch), "replacement_mount": "emptyDir",
                    "marker_present": False, "writer_removed": True}
        if not reader:
            require(scratch or self.owned(op, WRITER, allow_missing=True), "ownership",
                    "The storage response was interrupted. Resume the same replacement before submitting.")
            return {"marker_recovered": False}
        require(not scratch and self.owned(op, WRITER, allow_missing=True) is None, "ownership")
        require(op.resource_uids[WRITER] != uid(reader), "ownership")
        info = self.binding(op)
        marker = observe(lambda: self.read_marker(op, READER, info), seconds=90)
        return {**self.record(op, info, marker), "reader_uid": uid(reader), "writer_removed": True, "marker_recovered": True}

    def fetch(self, pod, container, destination):
        result = self.cli("exec", pod, "-c", container, "--", "wget", "-T", "3", "-t", "1", "-O", "-", destination,
                          ns=self.namespace, check=False, binary_output=True)
        if result.returncode == 0:
            require(result.stdout == b"summary\n", message="The HTTP response differs from the owned fixture.")
            return True
        require(not result.stdout.strip() and re.search(rb"wget:.*(?:timed out|connection refused|reset by peer|no route to host)",
                result.stderr, re.I) and re.search(rb"command terminated with exit code [1-9]", result.stderr),
                "unavailable", "The HTTP probe could not establish a transport outcome.")
        return False

    def connectivity(self, op):
        pods = self.api_pods()
        owned_apis = {p["metadata"]["name"]: uid(p) for p in pods}
        service = self.owned(op, SERVICE)
        selected = service["spec"]["selector"]
        def observed_endpoints():
            candidates = {p["metadata"]["name"]: uid(p) for p in self.get("pods", ns=self.namespace)["items"]
                          if ready(p) and contains(p["metadata"].get("labels", {}), selected)}
            targets = self.endpoints(self.namespace, service)
            require(targets == candidates, message="The Service's ready EndpointSlice has not converged.")
            return targets
        endpoints = observe(observed_endpoints)
        for name in ("client", "worker"):
            require(ready(self.owned(op, "Pod/" + name)))
        # Verify the Service name resolves to its bound address before measuring client access through it.
        self.check_service_dns(service)
        client_access = self.fetch("client", "shell", "http://report-api/")
        permitted = self.owned(op, POLICY)["spec"]["ingress"][0]["from"][0]["podSelector"].get("matchLabels", {})
        worker_selected = contains(self.owned(op, "Pod/worker")["metadata"]["labels"], permitted)
        client_selected = contains(self.owned(op, "Pod/client")["metadata"]["labels"], permitted)

        def direct_probes():
            allowed = []
            clients = []
            for pod in pods:
                name = pod["metadata"]["name"]
                require(self.fetch(name, "api", "http://127.0.0.1:8080/"),
                        message="The owned API listener did not pass its local control check.")
                destination = url(pod["status"]["podIP"], 8080)
                clients.append(self.fetch("client", "shell", destination))
                allowed.append(self.fetch("worker", "shell", destination))
            # A transient policy update must not produce either a false pass or a false miss.
            require(all(found == worker_selected for found in allowed) and all(found == client_selected for found in clients), message="The policy dataplane has not converged.")
            return (sum(clients), len(allowed) - sum(allowed))
        client_count, worker_denied_count = observe(direct_probes)
        if endpoints == owned_apis:
            if client_access != client_selected:
                def converged_client():
                    actual = self.fetch("client", "shell", "http://report-api/")
                    require(actual == client_selected, message="Service traffic has not converged.")
                    return actual
                client_access = observe(converged_client)
        require({p["metadata"]["name"]: uid(p) for p in self.api_pods()} == owned_apis, "identity",
                "The API Pod identities changed during measurement. Retry this submission.")
        return {"ready_endpoints": len(endpoints), "api_targets_only": endpoints == owned_apis,
                "client_access": client_access and client_count == 2, "worker_denied": worker_denied_count == 2,
                "api_listeners_verified": len(pods), "worker_denied_count": worker_denied_count}

    def submit(self, op):
        args = self.response
        self.patch_selector(op, SERVICE, args.service_selector)
        self.patch_selector(op, POLICY, args.allow_selector)
        storage = self.replacement(op, args.replace_pod, args.mount)
        op.assert_open()
        return {**self.connectivity(op), **storage}

    def cleanup_other_resources(self, op):
        self.withdraw(op, SCRATCH)
        self.cleanup_network(op)

    def run_prepared_stage(self, op, stage):
        self.before_write()
        return {"setup": self.setup, "submit": self.submit, "cleanup": self.cleanup}[stage](op)
