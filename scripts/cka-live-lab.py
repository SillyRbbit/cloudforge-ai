#!/usr/bin/env python3
"""Terminal-only verifier for one reviewed Service repair lab. No web execution endpoint."""
import argparse
import ipaddress
import json
import os
import re
import subprocess
import sys
import time
from hashlib import sha256
from pathlib import Path
from uuid import UUID

import yaml
from sqlalchemy.engine import make_url

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "services/api"))
from cloudforge.config import database_url
from cloudforge.database import make_engine
from cloudforge.overlay import tool as local_kubectl
from cloudforge.live_lab import valid_endpoint

NS = "cloudforge-cka-demo"
IMAGE = "busybox:1.36.1"
OWNER = "cloudforge.ai/run"
APPROVED = "cloudforge.ai/approved-run"
LAB = ROOT / "labs/cka-local/runtime"
PINS = {"resources.yaml": "0b53190068d5bed47767b7320c3c92ccd6c2fa5b30ba1b2bf6763767c815fe64",
        "kustomization.yaml": "dbd751ecfbbf1be7fb5be02eb0b335520ed8a267e667ae2d1229e365bd28ea3d"}
# Create the policy before the application. Clean up in reverse order.
ROOTS = {
    "NetworkPolicy/reporting-ingress": ("/apis/networking.k8s.io/v1", "networkpolicies"),
    "ConfigMap/report": ("/api/v1", "configmaps"),
    "Deployment/report-api": ("/apis/apps/v1", "deployments"),
    "Service/report-api": ("/api/v1", "services"),
    "Pod/client": ("/api/v1", "pods"), "Pod/worker": ("/api/v1", "pods"),
}
STAGES = ("preflight", "deploy", "baseline", "fault", "repair", "recovery", "cleanup")
DNS_NAME = re.compile(r"[a-z0-9](?:[a-z0-9.-]*[a-z0-9])?")
SYSTEM_OBJECTS = {("serviceaccounts", "default"), ("configmaps", "kube-root-ca.crt")}


class Blocked(Exception):
    """Only the reason code is stored or printed. Subprocess output stays private."""
    def __init__(self, code, fields=None):
        self.fields = fields or {}
        self.code = code
        super().__init__(code)


def require(condition, code="observation"):
    if not condition:
        raise Blocked(code)


def uid(obj):
    return str(UUID(obj["metadata"]["uid"]))


def ready(obj):
    return (not obj["metadata"].get("deletionTimestamp") and
            any(c["type"] == "Ready" and c["status"] == "True" for c in obj.get("status", {}).get("conditions", [])))


def controller(obj, kind, ids):
    return any(ref.get("kind") == kind and ref.get("uid") in ids and ref.get("controller") is True
               for ref in obj["metadata"].get("ownerReferences", []))


def service_fqdn(ns, resolv_conf):
    # The Pod's namespace search suffix carries its cluster domain, including custom domains.
    require(len(resolv_conf) <= 8192)
    names = set()
    for line in resolv_conf.splitlines():
        words = line.partition("#")[0].partition(";")[0].split()
        if words[:1] != ["search"]:
            continue
        for suffix in words[1:]:
            labels = suffix.removesuffix(".").lower().split(".")
            if labels[:2] != [ns, "svc"] or len(labels) < 3:
                continue
            name = "report-api." + ".".join(labels)
            require(len(name) <= 253 and all(re.fullmatch(r"[a-z0-9](?:[a-z0-9-]{0,61}[a-z0-9])?", label)
                                            for label in labels))
            names.add(name + ".")
    require(len(names) == 1)
    return names.pop()


def matches_dns_answer(output, fqdn, address):
    # BusyBox prints the resolver's own Address before any Name/Address answer pairs.
    for name, value in re.findall(r"^Name:[ \t]*(\S+)[ \t]*\r?\nAddress:[ \t]*(\S+)[ \t]*$", output, re.M):
        if name.lower().removesuffix(".") != fqdn[:-1]:
            continue
        try:
            if ipaddress.ip_address(value) == address:
                return True
        except ValueError:
            continue
    return False


class Target:
    def __init__(self, run_id):
        self.context = os.getenv("LAB_CONTEXT", "")
        self.server = os.getenv("LAB_API_ENDPOINT", "")
        self.witness = os.getenv("LAB_WITNESS_NAMESPACE", "")
        require(os.getenv("LAB_APPROVED_RUN") == run_id and self.context and len(self.context) <= 128
                and re.fullmatch(r"[A-Za-z0-9_.:@-]+", self.context), "prerequisites")
        require(len(self.server) <= 260 and valid_endpoint(self.server), "identity")
        require(len(self.witness) <= 63 and re.fullmatch(r"[a-z0-9](?:[a-z0-9-]*[a-z0-9])?", self.witness)
                and self.witness not in {NS, "default"} and not self.witness.startswith("kube-"), "prerequisites")
        try:
            self.binary = local_kubectl()
        except Exception as exc:
            raise Blocked("unavailable") from exc
        self.run_id = run_id
        self.fixture = self.read_fixture()
        self.namespace_uid = None
        self.cluster_uid = None

    def invoke(self, args, *, data=None, check=True, timeout=24):
        try:
            out = subprocess.run([self.binary, *args], input=data, capture_output=True, text=True,
                                 timeout=timeout, check=False, stdin=subprocess.DEVNULL if data is None else None)
        except (OSError, subprocess.TimeoutExpired) as exc:
            raise Blocked("unavailable") from exc
        require(not check or out.returncode == 0, "unavailable")
        return out

    def read_fixture(self):
        require(all(sha256((LAB / name).read_bytes()).hexdigest() == digest for name, digest in PINS.items()), "prerequisites")
        docs = list(yaml.safe_load_all(self.invoke(["kustomize", str(LAB)]).stdout))
        by_key = {d["kind"] + "/" + d["metadata"]["name"]: d for d in docs}
        require(len(docs) == len(ROOTS) and set(by_key) == set(ROOTS)
                and all(d["metadata"]["namespace"] == NS for d in docs), "prerequisites")
        return by_key

    def cli(self, *args, ns=None, **kw):
        flags = ["--context", self.context, "--server", self.server, "--insecure-skip-tls-verify=false", "--request-timeout=15s"]
        if ns:
            flags.extend(["--namespace", ns])
        return self.invoke([*flags, *args], **kw)

    def get(self, resource, name=None, *, ns=None, selector=None):
        args = ["get", resource]
        if name is not None:
            args.extend([name, "--ignore-not-found=true"])
        if selector:
            args.extend(["-l", selector])
        body = self.cli(*args, "-o", "json", ns=ns).stdout.strip()
        return json.loads(body) if body else None

    def identity(self):
        # Read only context/cluster fields. Never request raw kubeconfig or user records.
        args = ["--context", self.context, "config", "view", "--minify", "-o",
                'jsonpath={.current-context}{"\\n"}{.clusters[0].cluster.server}{"\\n"}{.clusters[0].cluster.insecure-skip-tls-verify}{"\\n"}{.clusters[0].cluster.proxy-url}']
        parts = self.invoke(args).stdout.split("\n")
        require(len(parts) == 4 and parts[:2] == [self.context, self.server]
                and parts[2] in ("", "false") and not parts[3], "identity")
        system = self.get("namespace", "kube-system")
        ns = self.get("namespace", NS)
        require(system and ns and ns["status"]["phase"] == "Active" and not ns["metadata"].get("deletionTimestamp")
                and ns["metadata"].get("annotations", {}).get(APPROVED) == self.run_id, "identity")
        actual_cluster, actual_ns = uid(system), uid(ns)
        require(self.cluster_uid in (None, actual_cluster) and self.namespace_uid in (None, actual_ns), "identity")
        self.cluster_uid, self.namespace_uid = actual_cluster, actual_ns
        return ns

    def empty(self):
        resources = self.cli("api-resources", "--namespaced=true", "--verbs=list", "-o", "name").stdout.splitlines()
        require({"pods", "configmaps", "serviceaccounts"} <= set(resources), "prerequisites")
        for resource in resources:
            require(DNS_NAME.fullmatch(resource), "prerequisites")
            # Names only, including for Secrets. Incomplete discovery or a denied list blocks writes.
            listing = self.cli("get", resource, "-o", 'jsonpath={range .items[*]}{.metadata.name}{"\\n"}{end}', ns=NS).stdout.splitlines()
            require(all((resource, name) in SYSTEM_OBJECTS for name in listing), "ownership")

    def prerequisites(self):
        candidates = [n for n in self.get("nodes")["items"] if not n["spec"].get("unschedulable")
                      and not any(t["effect"] in ("NoSchedule","NoExecute") for t in n["spec"].get("taints", []))]
        require(candidates and all(ready(n) and n["metadata"]["labels"].get("kubernetes.io/os") == "linux"
                and any(name in {IMAGE, "docker.io/library/"+IMAGE, "docker.io/"+IMAGE, "library/"+IMAGE}
                        for img in n["status"].get("images", []) for name in img.get("names", []))
                for n in candidates), "prerequisites")
        # The independent witness has exactly the reviewed ingress policy and no competing egress rule.
        witness_policies = self.get("networkpolicies", ns=self.witness)["items"]
        require([p["metadata"]["name"] for p in witness_policies] == ["reporting-ingress"], "prerequisites")
        try:
            self.network(self.witness)
        except Blocked as exc:
            raise Blocked("prerequisites") from exc
        return len(candidates)

    def ready_api(self, ns):
        deployment = self.get("deployment", "report-api", ns=ns)
        require(deployment and deployment["spec"]["replicas"] == 2 and deployment.get("status", {}).get("readyReplicas") == 2)
        rs = {uid(r) for r in self.get("replicasets", ns=ns, selector="app=report-api")["items"]
              if controller(r, "Deployment", {uid(deployment)})}
        pods = {p["metadata"]["name"]: uid(p) for p in self.get("pods", ns=ns, selector="app=report-api")["items"]
                if ready(p) and controller(p, "ReplicaSet", rs)}
        require(len(pods) == 2)
        return pods

    def service(self, ns, selector):
        svc = self.get("service", "report-api", ns=ns)
        require(svc and svc["spec"]["selector"] == {"app": selector} and svc["spec"]["type"] == "ClusterIP"
                and any(p.get("protocol", "TCP") == "TCP" and p["port"] == 80 and p["targetPort"] == 8080 for p in svc["spec"]["ports"]))
        ipaddress.ip_address(svc["spec"]["clusterIP"])
        return svc

    def endpoints(self, ns, svc):
        selected = {}
        for sl in self.get("endpointslices.discovery.k8s.io", ns=ns, selector="kubernetes.io/service-name=report-api")["items"]:
            require(controller(sl, "Service", {uid(svc)}))
            require("endpoints" in sl and (sl["endpoints"] is None or isinstance(sl["endpoints"], list)))
            for ep in sl["endpoints"] or []:
                if ep.get("conditions", {}).get("ready") is not True:
                    continue
                require(any(p.get("protocol") == "TCP" and p.get("port") == 8080 for p in sl.get("ports", [])))
                ref = ep.get("targetRef", {})
                require(ref.get("kind") == "Pod" and ref.get("namespace") == ns and DNS_NAME.fullmatch(ref.get("name", "")))
                selected[ref["name"]] = ref["uid"]
        return selected

    def request(self, ns, pod, addr, allowed):
        item = self.get("pod", pod, ns=ns)
        require(item and ready(item) and item["metadata"]["labels"].get("role") == pod)
        config = self.cli("exec", pod, "-c", "shell", "--", "cat", "/etc/resolv.conf", ns=ns)
        fqdn = service_fqdn(ns, config.stdout)
        address = ipaddress.ip_address(addr)
        kind = "-type=A" if address.version == 4 else "-type=AAAA"
        dns = self.cli("exec", pod, "-c", "shell", "--", "nslookup", kind, fqdn, ns=ns)
        require(matches_dns_answer(dns.stdout, fqdn, address))
        fetch = self.cli("exec", pod, "-c", "shell", "--", "wget", "-T", "3", "-t", "1", "-O", "-", "http://report-api/", ns=ns, check=False)
        if allowed:
            if fetch.returncode == 0 and fetch.stdout.strip() != "summary":
                raise Blocked("observation", {"client_response": "unexpected"})
            require(fetch.returncode == 0)
        else:
            if fetch.returncode == 0:
                facts = {"worker_dns_ok": True, "worker_transport_denied": False} if pod == "worker" else {"client_blocked": False}
                raise Blocked("observation", facts)
            require(not fetch.stdout.strip()
                    and re.search(r"wget:.*(?:timed out|connection refused|reset by peer|no route to host)", fetch.stderr, re.I)
                    and re.search(r"command terminated with exit code [1-9]", fetch.stderr))

    def network(self, ns):
        facts = {}
        try:
            policy = self.get("networkpolicy", "reporting-ingress", ns=ns)
            require(policy and policy["spec"] == self.fixture["NetworkPolicy/reporting-ingress"]["spec"])
            svc = self.service(ns, "report-api")
            pods = self.ready_api(ns)
            targets = self.endpoints(ns, svc)
            if len(targets) <= 100 and all(len(n) <= 63 for n in targets):
                facts.update(ready_endpoints=len(targets), ready_targets=sorted(targets), api_targets_only=targets == pods)
            require(targets == pods)
            facts["endpoint_port"] = 8080
            self.request(ns, "client", svc["spec"]["clusterIP"], True)
            facts["client_response"] = "summary"
            self.request(ns, "worker", svc["spec"]["clusterIP"], False)
            facts.update(worker_dns_ok=True, worker_transport_denied=True)
            return facts
        except Blocked as exc:
            raise Blocked(exc.code, {**facts, **exc.fields}) from exc

    def preflight(self):
        self.identity()
        self.empty()
        count = self.prerequisites()
        version = json.loads(self.cli("get", "--raw", "/version").stdout)["gitVersion"]
        return dict(context=self.context, api_endpoint=self.server, cluster_uid=self.cluster_uid, namespace_uid=self.namespace_uid,
                    server_version=version, nodes_ready=count, image_preloaded=True, policy_enforcing=True, dns_ready=True, namespace_empty=True)

    def owned(self, op, key, *, allow_missing=False):
        obj = self.get(*key.split("/"), ns=NS)
        if obj is None:
            require(allow_missing, "ownership")
            return None
        require(obj["metadata"].get("annotations", {}).get(OWNER) == self.run_id, "ownership")
        token = op.create_tokens.get(key)
        require(token and obj["metadata"].get("annotations", {}).get("cloudforge.ai/create-id") == token, "ownership")
        bound = op.resource_uids.get(key)
        require(not bound or uid(obj) == bound, "ownership")
        if not bound:
            # Recover the narrow window between a successful create and journaling its UID.
            # Only our exact intended resource, contents and run marker qualify.
            require(contains(obj, self.desired(key, token)), "ownership")
            op.bind_resource(key, uid(obj))
        return obj

    def desired(self, key, token):
        doc = json.loads(json.dumps(self.fixture[key]))
        doc["metadata"]["annotations"] = {OWNER: self.run_id, "cloudforge.ai/create-id": token}
        doc["metadata"]["labels"] = {**doc["metadata"].get("labels", {}), OWNER: self.run_id}
        if key == "Deployment/report-api":
            doc["spec"]["template"]["metadata"]["labels"][OWNER] = self.run_id
        return doc

    def before_write(self):
        self.identity()
        self.prerequisites()

    def deploy(self, op):
        for key in ROOTS:
            found = self.owned(op, key, allow_missing=True)
            if found:
                continue
            require(key not in op.resource_uids, "ownership")
            self.before_write()
            if not op.resource_uids:
                self.empty()
            token = op.prepare_create(key)
            created = json.loads(self.cli("create", "-f", "-", "-o", "json", ns=NS,
                                          data=json.dumps(self.desired(key, token))).stdout)
            require(contains(created, self.desired(key, token)), "ownership")
            op.bind_resource(key, uid(created))

        def deployed():
            require(len(self.ready_api(NS)) == 2)
            for pod in ("client", "worker"):
                require(ready(self.owned(op, "Pod/"+pod)))
            return dict(namespace_uid=self.namespace_uid, resource_count=len(ROOTS), api_ready=2,
                        client_ready=True, worker_ready=True)
        return observe(deployed, seconds=120)

    def change_selector(self, op, old, new):
        service = self.owned(op, "Service/report-api")
        if service["spec"]["selector"] == {"app": new}:
            return  # The write may already have succeeded before the terminal stopped.
        require(service["spec"]["selector"] == {"app": old}, "ownership")
        self.before_write()
        patch = [
            {"op": "test", "path": "/metadata/uid", "value": op.resource_uids["Service/report-api"]},
            {"op": "test", "path": "/metadata/resourceVersion", "value": service["metadata"]["resourceVersion"]},
            {"op": "test", "path": "/spec/selector", "value": {"app": old}},
            {"op": "replace", "path": "/spec/selector", "value": {"app": new}},
        ]
        self.cli("patch", "service", "report-api", "--type=json", "-p", json.dumps(patch), ns=NS)

    def fault(self, op):
        self.change_selector(op, "report-api", "report-old")
        def broken():
            svc = self.service(NS, "report-old")
            facts = {"selector": "app=report-old"}
            try:
                facts["api_ready"] = len(self.ready_api(NS))
                count = len(self.endpoints(NS, svc))
                if count <= 100:
                    facts["ready_endpoints"] = count
                require(count == 0)
                self.request(NS, "client", svc["spec"]["clusterIP"], False)
                return {**facts, "client_blocked": True}
            except Blocked as exc:
                raise Blocked(exc.code, {**facts, **exc.fields}) from exc
        return observe(broken)

    def cleanup(self, op):
        # Check ownership before entering early cleanup. Once withdrawals begin, only cleanup may continue.
        for key in ROOTS:
            self.owned(op, key, allow_missing=True)
        self.before_write()
        op.begin_cleanup()
        for key in reversed(ROOTS):
            found = self.owned(op, key, allow_missing=True)
            if found is None or found["metadata"].get("deletionTimestamp"):
                continue
            self.before_write()
            prefix, plural = ROOTS[key]
            name = key.split("/")[1]
            url = f"{prefix}/namespaces/{NS}/{plural}/{name}"
            options = {"kind":"DeleteOptions","apiVersion":"v1","propagationPolicy":"Foreground",
                       "preconditions":{"uid":uid(found),"resourceVersion":found["metadata"]["resourceVersion"]}}
            self.cli("delete", "--raw", url, "-f", "-", data=json.dumps(options))

        def empty_of_lab_objects():
            self.identity()
            for key in ROOTS:
                current = self.get(*key.split("/"), ns=NS)
                if current:
                    require(uid(current) == op.resource_uids.get(key), "ownership")
                    raise Blocked("observation")
            # The templated run label follows the Deployment to ReplicaSets and Pods.
            for resource in ("replicasets", "pods"):
                require(not self.get(resource, ns=NS, selector=OWNER+"="+self.run_id)["items"])
            svcid = op.resource_uids.get("Service/report-api")
            if svcid:
                # Older clusters also reconcile the legacy Endpoints object for this Service.
                core = self.cli("api-resources", "--api-group=", "-o", "name").stdout.splitlines()
                if "endpoints" in core:
                    require(self.get("endpoints", "report-api", ns=NS) is None)
            slices = self.get("endpointslices.discovery.k8s.io", ns=NS)["items"]
            require(not any(controller(s, "Service", {svcid}) for s in slices))
            return dict(namespace_uid=self.namespace_uid, owned_objects_remaining=0, namespace_retained=True)
        return observe(empty_of_lab_objects, seconds=120)

    def stage(self, op, stage):
        if stage == "preflight":
            return self.preflight()
        proof = next(e["fields"] for e in op.run["events"] if e["stage"] == "preflight" and e["status"] == "verified")
        require(proof["context"] == self.context and proof["api_endpoint"] == self.server, "identity")
        self.namespace_uid, self.cluster_uid = proof["namespace_uid"], proof["cluster_uid"]
        self.identity()
        if stage == "deploy":
            return self.deploy(op)
        if stage == "cleanup":
            return self.cleanup(op)
        for key in ROOTS:
            self.owned(op, key)
        if stage in ("baseline", "recovery"):
            fields = observe(lambda: self.network(NS))
            self.identity()
            for key in ROOTS:
                self.owned(op, key)
            return fields
        if stage == "fault":
            return self.fault(op)
        require(stage == "repair", "prerequisites")
        self.change_selector(op, "report-old", "report-api")
        self.service(NS, "report-api")
        return {"selector": "app=report-api"}


def contains(actual, desired):
    """Accept API defaults while checking every reviewed field on create/recovery."""
    if isinstance(desired, dict):
        return isinstance(actual, dict) and all(k in actual and contains(actual[k], v) for k, v in desired.items())
    if isinstance(desired, list):
        if not isinstance(actual, list):
            return False
        # Admission adds a service account projection to Pod volumes and mounts.
        # No extra containers, arguments, peers, or policy ports are interchangeable.
        normalized = [item for item in actual if not (
            isinstance(item, dict) and str(item.get("name", "")).startswith("kube-api-access-")
            and ("projected" in item or item.get("mountPath") == "/var/run/secrets/kubernetes.io/serviceaccount"))]
        return len(normalized) == len(desired) and all(contains(a, d) for a, d in zip(normalized, desired))
    return desired == actual


def observe(check, seconds=40):
    deadline = time.monotonic() + seconds
    while True:
        try:
            return check()
        except Blocked as exc:
            if exc.code != "observation" or time.monotonic() >= deadline:
                raise
            time.sleep(2)


def main():
    from cloudforge.live_lab import operator_stage, LiveLabError
    from sqlalchemy.exc import SQLAlchemyError
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("run", type=UUID, help="Run ID from your private course")
    parser.add_argument("stage", choices=STAGES)
    args = parser.parse_args()
    run_id = str(args.run)
    url = make_url(database_url())
    if url.get_backend_name() != "sqlite" or not url.database or not Path(url.database).is_file():
        print("Open the exercise in the local SQLite demo first.", file=sys.stderr)
        return 1
    engine = make_engine(str(url))
    try:
        with operator_stage(engine, run_id, args.stage) as op:
            if op.already_done:
                print("This stage already has a saved observation.")
                return 0
            try:
                fields = Target(run_id).stage(op, args.stage)
                try:
                    op.finish(fields)
                except LiveLabError as exc:
                    if exc.code not in {"live_lab_namespace_reused", "live_lab_unverified", "live_lab_invalid_fields"}:
                        raise
                    reason = "identity" if exc.code == "live_lab_namespace_reused" else "observation"
                    raise Blocked(reason) from exc
            except (Blocked, OSError, ValueError, KeyError, IndexError, TypeError, StopIteration) as exc:
                reason = exc.code if isinstance(exc, Blocked) else "unavailable"
                # Only observed, stage-specific public fields enter the private ledger.
                op.fail(reason, exc.fields if isinstance(exc, Blocked) else {})
                print(f"Stage blocked ({reason}). Open the saved run for prerequisites and retry.", file=sys.stderr)
                return 1
            print("Verified observation saved. Refresh the guided lab.")
            return 0
    except (LiveLabError, SQLAlchemyError) as exc:
        print(str(exc) if isinstance(exc, LiveLabError) else "Could not access the local course database.", file=sys.stderr)
        return 1
    finally:
        engine.dispose()


if __name__ == "__main__":
    sys.exit(main())
