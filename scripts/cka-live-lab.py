#!/usr/bin/env python3
"""Run a bounded CloudForge CKA lab on the approved disposable cluster."""
import argparse
import ipaddress
import json
import os
import re
import subprocess
import sys
from hashlib import sha256
from pathlib import Path
from uuid import UUID

import yaml
from sqlalchemy.engine import make_url

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "services/api"))
sys.path.insert(0, str(ROOT / "scripts"))
from live_lab_profile import load_operator_profile, verify_practical_grant
from cka_lab_common import Blocked, contains, observe, ready, require, uid
from cka_storage_lab import CLAIM, StorageExercise
import cka_rollout_lab as rollout
import cka_pod_incidents as incidents
from cka_practical import PracticalExercise, SCRATCH, selector
from cloudforge.lab_adapters import PRACTICAL_V1
from cloudforge.config import database_url
from cloudforge.database import make_engine
from cloudforge.overlay import tool as local_kubectl
from cloudforge.live_lab import canonical_uid, managed_namespace, valid_endpoint

NS = "cloudforge-cka-demo"
IMAGE = "busybox:1.36.1"
OWNER = "cloudforge.ai/run"
APPROVED = "cloudforge.ai/approved-run"
PREPARATION = "cloudforge.ai/preparation-id"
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
    resource_types = ROOTS
    cleanup_roots = ROOTS

    def __init__(self, run_id, *, namespace=NS, preparation=None):
        self.managed = namespace != NS
        self.namespace = namespace
        self.preparation = preparation or {}
        self.op = None
        self.context = os.getenv("LAB_CONTEXT", "")
        self.server = os.getenv("LAB_API_ENDPOINT", "")
        self.witness = os.getenv("LAB_WITNESS_NAMESPACE", "")
        if self.managed:
            require(canonical_uid(run_id) and namespace == managed_namespace(run_id), "identity",
                    "The namespace does not match this saved run.")
            kubeconfig = os.getenv("KUBECONFIG", "")
            require(kubeconfig and os.pathsep not in kubeconfig and Path(kubeconfig).is_file(), "prerequisites",
                    "Select the dedicated kubeconfig file for the approved disposable cluster.")
            self.cluster_uid = os.getenv("LAB_CLUSTER_UID")
            require(canonical_uid(self.cluster_uid), "identity",
                    "Set LAB_CLUSTER_UID to the independently approved kube-system namespace UID.")
        else:
            require(os.getenv("LAB_APPROVED_RUN") == run_id, "prerequisites")
            self.cluster_uid = None
        require(self.context and len(self.context) <= 128 and re.fullmatch(r"[A-Za-z0-9_.:@-]+", self.context),
                "prerequisites", "Set LAB_CONTEXT to the approved context alias.")
        require(len(self.server) <= 260 and valid_endpoint(self.server), "identity")
        require(len(self.witness) <= 63 and re.fullmatch(r"[a-z0-9](?:[a-z0-9-]*[a-z0-9])?", self.witness)
                and self.witness not in {NS, self.namespace, "default"} and not self.witness.startswith("kube-"), "prerequisites")
        if self.managed and self.preparation.get("token"):
            require((self.context, self.server, self.cluster_uid) == (self.preparation["context"],
                    self.preparation["api_endpoint"], self.preparation["cluster_uid"]), "identity",
                    "The approved cluster target differs from the saved preparation.")
        try:
            self.binary = local_kubectl()
        except Exception as exc:
            raise Blocked("unavailable") from exc
        self.run_id = run_id
        self.fixture = self.read_fixture()
        self.namespace_uid = self.preparation.get("namespace_uid")
        self.witness_uid = self.preparation.get("witness_uid")

    def invoke(self, args, *, data=None, check=True, timeout=24, binary_output=False):
        try:
            out = subprocess.run([self.binary, *args], input=data, capture_output=True, text=not binary_output,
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

    def check_cluster(self):
        # Never request raw kubeconfig or user records.
        args = ["--context", self.context, "config", "view", "--minify", "-o",
                'jsonpath={.current-context}{"\\n"}{.clusters[0].cluster.server}{"\\n"}{.clusters[0].cluster.insecure-skip-tls-verify}{"\\n"}{.clusters[0].cluster.proxy-url}']
        parts = self.invoke(args).stdout.split("\n")
        require(len(parts) == 4 and parts[:2] == [self.context, self.server]
                and parts[2] in ("", "false") and not parts[3], "identity",
                "The context, HTTPS API endpoint, or TLS settings differ from the approved target.")
        system = self.get("namespace", "kube-system")
        require(system and self.cluster_uid in (None, uid(system)), "identity",
                "The kube-system UID differs from the approved cluster identity.")
        self.cluster_uid = uid(system)
        if self.managed:
            witness = self.get("namespace", self.witness)
            require(witness and witness.get("status", {}).get("phase") == "Active"
                    and not witness["metadata"].get("deletionTimestamp"), "identity",
                    "The designated witness namespace is missing or terminating.")
            require(self.witness_uid in (None, uid(witness)), "identity", "The witness namespace UID changed.")
            self.witness_uid = uid(witness)

    def check_namespace(self, ns):
        require(ns and ns["status"]["phase"] == "Active" and not ns["metadata"].get("deletionTimestamp"),
                "identity", "The saved run namespace is missing or terminating.")
        annotations = ns["metadata"].get("annotations", {})
        require(annotations.get(APPROVED) == self.run_id, "ownership",
                "This namespace does not carry the approval for this run. Nothing was adopted.")
        if self.managed:
            token = self.preparation.get("token")
            require(token and annotations.get(PREPARATION) == token, "ownership",
                    "The namespace has no matching private creation marker. Nothing was adopted.")
        require(self.namespace_uid in (None, uid(ns)), "identity", "The namespace UID differs from this run's saved UID.")
        self.namespace_uid = uid(ns)
        return ns

    def identity(self):
        self.check_cluster()
        return self.check_namespace(self.get("namespace", self.namespace))

    def listable_resources(self):
        resources = self.cli("api-resources", "--namespaced=true", "--verbs=list", "-o", "name").stdout.splitlines()
        require({"pods", "configmaps", "serviceaccounts"} <= set(resources)
                and all(DNS_NAME.fullmatch(resource) for resource in resources), "prerequisites",
                "Could not discover the namespace's listable resources; preparation is blocked.")
        return resources

    def names(self, resource):
        # Names only, including for Secrets. Incomplete discovery or a denied list blocks writes.
        return self.cli("get", resource, "-o", 'jsonpath={range .items[*]}{.metadata.name}{"\\n"}{end}',
                        ns=self.namespace).stdout.splitlines()

    def unfamiliar(self, resource, name):
        # Only validated object names reach the terminal; no object content enters evidence.
        label = name if DNS_NAME.fullmatch(name) else "(invalid name)"
        raise Blocked("ownership", message=f"Unfamiliar {resource}/{label} in {self.namespace}. "
                      "Inspect its ownership before retrying. The object was preserved.")

    def empty(self):
        for resource in self.listable_resources():
            for name in self.names(resource):
                if (resource, name) not in SYSTEM_OBJECTS:
                    self.unfamiliar(resource, name)

    def inventory(self, op):
        """Permit recorded roots, their verified descendants and Events about those exact UIDs."""
        resources = self.listable_resources()
        names = set()
        event_subjects = []
        for resource in resources:
            if resource in ("events", "events.events.k8s.io"):
                field = "involvedObject" if resource == "events" else "regarding"
                projection = 'jsonpath={range .items[*]}{.metadata.name}{" "}{.' + field + '.uid}{"\\n"}{end}'
                lines = self.cli("get", resource, "-o", projection, ns=self.namespace).stdout.splitlines()
                for line in lines:
                    name, _, subject = line.partition(" ")
                    event_subjects.append((resource, name, subject))
            else:
                names.update((resource, name) for name in self.names(resource))
        # Read live ownership after taking the name inventory. Controllers may create children during rollout.
        allowed = set(SYSTEM_OBJECTS)
        root_uids = dict(op.resource_uids)
        known = set(root_uids.values()) | set(self.preparation.get("descendant_uids", []))
        for key, (api, plural) in self.resource_types.items():
            kind, name = key.split("/")
            group = api.split("/")[2] if api.startswith("/apis/") else ""
            listed_name = (plural + ("." + group if group else ""), name)
            obj = self.get(kind, name, ns=self.namespace)
            if obj is None:
                # A recorded root can finish terminating between the inventory LIST and its GET.
                if key in root_uids and op.run.get("next_stage") == "cleanup":
                    names.discard(listed_name)
                continue
            token = op.create_tokens.get(key)
            annotations = obj["metadata"].get("annotations", {})
            if not token or annotations.get(OWNER) != self.run_id or annotations.get("cloudforge.ai/create-id") != token:
                self.unfamiliar(plural, name)
            if key in root_uids:
                if uid(obj) != root_uids[key]:
                    self.unfamiliar(plural, name)
            elif not contains(obj, self.desired(key, token)):
                self.unfamiliar(plural, name)
            root_uids[key] = uid(obj)
            known.add(uid(obj))
            allowed.add(listed_name)

        descendants = self.include_dependants(root_uids, allowed, resources)
        unknown = sorted(names - allowed)
        if unknown:
            self.unfamiliar(*unknown[0])
        for resource, name, subject in event_subjects:
            if subject not in known and subject not in descendants:
                self.unfamiliar(resource, name)
        return descendants

    def include_dependants(self, root_uids, allowed, resources):
        descendants = set()

        def include_children(resource, parent_kind, parent_uids, selector):
            ids = set()
            for obj in self.get(resource, ns=self.namespace, selector=selector)["items"]:
                if controller(obj, parent_kind, parent_uids):
                    ids.add(uid(obj))
                    allowed.add((resource, obj["metadata"]["name"]))
            descendants.update(ids)
            return ids

        deployment = root_uids.get("Deployment/report-api")
        service = root_uids.get("Service/report-api")
        label = OWNER + "=" + self.run_id
        replicasets = include_children("replicasets.apps", "Deployment", {deployment} if deployment else set(), label)
        include_children("pods", "ReplicaSet", replicasets, label)
        include_children("endpointslices.discovery.k8s.io", "Service", {service} if service else set(),
                         "kubernetes.io/service-name=report-api")
        if service and "endpoints" in resources:
            ep = self.get("endpoints", "report-api", ns=self.namespace)
            labels = ep["metadata"].get("labels", {}) if ep else {}
            if labels.get(OWNER) == self.run_id and labels.get("endpoints.kubernetes.io/managed-by") == "endpoint-controller":
                descendants.add(uid(ep))
                allowed.add(("endpoints", "report-api"))
        return descendants

    def prepare(self, op):
        self.check_cluster()
        self.prerequisites()
        self.check_cluster()
        ns = self.get("namespace", self.namespace)
        if ns is not None and not self.preparation.get("token"):
            raise Blocked("ownership", message="The run namespace name already exists without a saved creation "
                          "intent. Inspect its ownership. The namespace was preserved.")
        token = op.reserve(self.context, self.server, self.cluster_uid, self.witness_uid)
        self.preparation = op.preparation
        if ns is None:
            require(not op.namespace_uid and op.run["next_stage"] == "preflight", "identity",
                    "The namespace previously bound to this run is missing. A replacement cannot resume it.")
            meta = {"name": self.namespace, "annotations": {APPROVED: self.run_id, PREPARATION: token}}
            manifest = {"apiVersion": "v1", "kind": "Namespace", "metadata": meta}
            self.check_cluster()
            ns = json.loads(self.cli("create", "-f", "-", "-o", "json", data=json.dumps(manifest)).stdout)
        self.check_namespace(ns)
        if op.run["next_stage"] == "preflight":
            self.empty()
        else:
            self.inventory(op)
        self.identity()
        if not op.namespace_uid:
            op.bind(self.namespace_uid)
        return op.run["next_stage"]

    def image_nodes(self):
        candidates = [n for n in self.get("nodes")["items"] if not n["spec"].get("unschedulable")
                      and not any(t["effect"] in ("NoSchedule","NoExecute") for t in n["spec"].get("taints", []))]
        require(candidates and all(ready(n) and n["metadata"]["labels"].get("kubernetes.io/os") == "linux"
                and any(name in {IMAGE, "docker.io/library/"+IMAGE, "docker.io/"+IMAGE, "library/"+IMAGE}
                        for img in n["status"].get("images", []) for name in img.get("names", []))
                for n in candidates), "prerequisites")
        return len(candidates)

    def prerequisites(self):
        count = self.image_nodes()
        # The independent witness has exactly the reviewed ingress policy and no competing egress rule.
        witness_policies = self.get("networkpolicies", ns=self.witness)["items"]
        require([p["metadata"]["name"] for p in witness_policies] == ["reporting-ingress"], "prerequisites")
        try:
            self.network(self.witness)
        except Blocked as exc:
            raise Blocked("prerequisites") from exc
        return count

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

    def request(self, ns, pod, addr, allowed, *, record_failed_fetch=False):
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
            if (record_failed_fetch and fetch.returncode != 0 and not fetch.stdout.strip()
                    and re.search(r"wget:.*(?:timed out|connection refused|reset by peer|no route to host)", fetch.stderr, re.I)
                    and re.search(r"command terminated with exit code [1-9]", fetch.stderr)):
                raise Blocked("observation", {"client_response": "unreachable"})
            require(fetch.returncode == 0)
        else:
            if fetch.returncode == 0:
                facts = {"worker_dns_ok": True, "worker_transport_denied": False} if pod == "worker" else {"client_blocked": False}
                raise Blocked("observation", facts)
            require(not fetch.stdout.strip()
                    and re.search(r"wget:.*(?:timed out|connection refused|reset by peer|no route to host)", fetch.stderr, re.I)
                    and re.search(r"command terminated with exit code [1-9]", fetch.stderr))

    def network(self, ns, *, policy_spec=None):
        facts = {}
        try:
            policy = self.get("networkpolicy", "reporting-ingress", ns=ns)
            require(policy and policy["spec"] == (policy_spec or self.fixture["NetworkPolicy/reporting-ingress"]["spec"]))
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
        obj = self.get(*key.split("/"), ns=self.namespace)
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
        doc["metadata"]["namespace"] = self.namespace
        doc["metadata"]["annotations"] = {OWNER: self.run_id, "cloudforge.ai/create-id": token}
        doc["metadata"]["labels"] = {**doc["metadata"].get("labels", {}), OWNER: self.run_id}
        if key == "Deployment/report-api":
            doc["spec"]["template"]["metadata"]["labels"][OWNER] = self.run_id
        return doc

    def audit(self, op):
        self.identity()
        descendants = self.inventory(op)
        op.remember_descendants(descendants)
        self.preparation = op.preparation
        self.identity()

    def before_write(self):
        self.identity()
        self.prerequisites()
        if self.managed:
            self.audit(self.op)

    def ensure_created(self, op, key):
        found = self.owned(op, key, allow_missing=True)
        if found:
            return found
        require(key not in op.resource_uids, "ownership")
        self.before_write()
        if not op.resource_uids:
            self.empty()
        token = op.prepare_create(key)
        created = json.loads(self.cli("create", "-f", "-", "-o", "json", ns=self.namespace,
                                      data=json.dumps(self.desired(key, token))).stdout)
        require(contains(created, self.desired(key, token)), "ownership")
        op.bind_resource(key, uid(created))
        return created

    def deploy(self, op):
        for key in self.resource_types:
            self.ensure_created(op, key)

        def deployed():
            require(len(self.ready_api(self.namespace)) == 2)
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
        self.cli("patch", "service", "report-api", "--type=json", "-p", json.dumps(patch), ns=self.namespace)

    def fault(self, op):
        self.change_selector(op, "report-api", "report-old")
        def broken():
            svc = self.service(self.namespace, "report-old")
            facts = {"selector": "app=report-old"}
            try:
                facts["api_ready"] = len(self.ready_api(self.namespace))
                count = len(self.endpoints(self.namespace, svc))
                if count <= 100:
                    facts["ready_endpoints"] = count
                require(count == 0)
                self.request(self.namespace, "client", svc["spec"]["clusterIP"], False)
                return {**facts, "client_blocked": True}
            except Blocked as exc:
                raise Blocked(exc.code, {**facts, **exc.fields}) from exc
        return observe(broken)

    def delete_owned(self, key, found):
        prefix, plural = self.resource_types[key]
        name = key.split("/")[1]
        url = f"{prefix}/namespaces/{self.namespace}/{plural}/{name}"
        options = {"kind":"DeleteOptions","apiVersion":"v1","propagationPolicy":"Foreground",
                   "preconditions":{"uid":uid(found),"resourceVersion":found["metadata"]["resourceVersion"]}}
        self.cli("delete", "--raw", url, "-f", "-", data=json.dumps(options))

    def cleanup(self, op):
        # Check ownership before entering early cleanup. Once withdrawals begin, only cleanup may continue.
        for key in self.cleanup_roots:
            self.owned(op, key, allow_missing=True)
        self.before_write()
        op.begin_cleanup()
        for key in reversed(self.cleanup_roots):
            found = self.owned(op, key, allow_missing=True)
            if found is None or found["metadata"].get("deletionTimestamp"):
                continue
            self.before_write()
            self.delete_owned(key, found)

        def empty_of_lab_objects():
            self.identity()
            for key in self.cleanup_roots:
                current = self.get(*key.split("/"), ns=self.namespace)
                if current:
                    require(uid(current) == op.resource_uids.get(key), "ownership")
                    raise Blocked("observation")
            # The templated run label follows the Deployment to ReplicaSets and Pods.
            for resource in ("replicasets", "pods"):
                require(not self.get(resource, ns=self.namespace, selector=OWNER+"="+self.run_id)["items"])
            svcid = op.resource_uids.get("Service/report-api")
            if svcid:
                # Older clusters also reconcile the legacy Endpoints object for this Service.
                core = self.cli("api-resources", "--api-group=", "-o", "name").stdout.splitlines()
                if "endpoints" in core:
                    require(self.get("endpoints", "report-api", ns=self.namespace) is None)
            slices = self.get("endpointslices.discovery.k8s.io", ns=self.namespace)["items"]
            require(not any(controller(s, "Service", {svcid}) for s in slices))
            return dict(namespace_uid=self.namespace_uid, owned_objects_remaining=0, namespace_retained=True)
        return observe(empty_of_lab_objects, seconds=120)

    def stage(self, op, stage):
        self.op = op
        if self.managed:
            require(self.namespace_uid and self.preparation.get("token"), "prerequisites",
                    "Prepare this run's namespace with the displayed prepare command first.")
        if stage == "preflight":
            return self.preflight()
        fields = self.run_prepared_stage(op, stage)
        if self.managed:
            self.audit(op)
        return fields

    def run_prepared_stage(self, op, stage):
        proof = next(e["fields"] for e in op.run["events"] if e["stage"] == "preflight" and e["status"] == "verified")
        require(proof["context"] == self.context and proof["api_endpoint"] == self.server, "identity")
        if self.managed:
            require(self.namespace_uid == proof["namespace_uid"] and self.cluster_uid == proof["cluster_uid"], "identity",
                    "The saved preflight identities differ from the approved preparation.")
        else:
            self.namespace_uid, self.cluster_uid = proof["namespace_uid"], proof["cluster_uid"]
        self.identity()
        if stage == "deploy":
            return self.deploy(op)
        if stage == "cleanup":
            return self.cleanup(op)
        for key in ROOTS:
            self.owned(op, key)
        if stage in ("baseline", "recovery"):
            if self.managed:
                self.audit(op)
            fields = observe(lambda: self.network(self.namespace))
            self.identity()
            for key in ROOTS:
                self.owned(op, key)
            return fields
        if stage == "fault":
            return self.fault(op)
        require(stage == "repair", "prerequisites")
        self.change_selector(op, "report-old", "report-api")
        self.service(self.namespace, "report-api")
        return {"selector": "app=report-api"}


class RolloutTarget(rollout.RolloutExercise, Target):
    controlled = staticmethod(controller)


class IncidentTarget(incidents.IncidentExercise, Target):
    controlled = staticmethod(controller)


class StorageTarget(StorageExercise, Target):
    """The storage exercise uses the same private target, ownership, and preparation checks."""


class PracticalTargetV1(PracticalExercise, Target):
    resource_types = {**ROOTS, **StorageExercise.resource_types, SCRATCH: ("/api/v1", "pods")}
    network_roots = ROOTS
    original_service_fixture = Target.read_fixture
    controller_owned = staticmethod(controller)
    include_dependants = Target.include_dependants
    check_witness = Target.prerequisites
    cleanup_network = Target.cleanup

    def __init__(self, op):
        self.variant = op.run["practical"]["variant"]
        super().__init__(op.run["id"], namespace=op.run["namespace"], preparation=op.preparation)

    def network(self, ns):
        require(ns == self.witness, "identity")
        return Target.network(self, ns, policy_spec=self.witness_policy)

    def check_service_dns(self, service):
        config = self.cli("exec", "client", "-c", "shell", "--", "cat", "/etc/resolv.conf", ns=self.namespace)
        fqdn = service_fqdn(self.namespace, config.stdout)
        address = ipaddress.ip_address(service["spec"]["clusterIP"])
        kind = "-type=A" if address.version == 4 else "-type=AAAA"
        dns = self.cli("exec", "client", "-c", "shell", "--", "nslookup", kind, fqdn, ns=self.namespace)
        require(matches_dns_answer(dns.stdout, fqdn, address), message="Could not verify this Service's DNS answer.")


# Installed terminal handlers only. The stored run selects a key, never executable code.
PRACTICAL_TARGETS = {PRACTICAL_V1: PracticalTargetV1}


def target_for(op):
    kind = op.run.get("lab_type", "service")
    if kind == incidents.TYPE:
        return IncidentTarget(op, ROOT)
    if kind == rollout.TYPE:
        return RolloutTarget(op, ROOT)
    if kind == "practical":
        practical = op.run["practical"]
        adapter_id, revision = practical.get("adapter_id"), practical.get("adapter_revision")
        handler = PRACTICAL_TARGETS.get((adapter_id, revision)) if isinstance(adapter_id, str) and type(revision) is int else None
        require(handler is not None, "prerequisites", "This terminal has no handler for the timed practical’s saved adapter revision.")
        verify_practical_grant(ROOT)
        return handler(op)
    require(kind in ("service", "storage-03"), "prerequisites", "This terminal has no handler for the saved lab type.")
    cls = StorageTarget if kind == "storage-03" else Target
    return cls(op.run["id"], namespace=op.run["namespace"], preparation=op.preparation)


def main():
    from cloudforge.live_lab import operator_preparation, operator_stage, LiveLabError
    from sqlalchemy.exc import SQLAlchemyError
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("run", type=UUID, help="Run ID from your private course")
    stages = parser.add_subparsers(dest="stage", required=True)
    for name in ("plan", "prepare", *STAGES, "write", "replace", "setup", "inspect", "unready", "rejoin", "restart"):
        stages.add_parser(name)
    response = stages.add_parser("submit", description=(
        "Submit one timed practical response and record the live grade. Omitted selectors keep their current "
        "configuration. Omitting the replacement leaves the current consumer in place."))
    response.add_argument("--service-selector", type=selector, metavar="KEY=VALUE[,KEY=VALUE]",
                          help="Set the Service's destination labels.")
    response.add_argument("--allow-selector", type=selector, metavar="KEY=VALUE[,KEY=VALUE]",
                          help="Set the allowed Pod source labels for ingress.")
    response.add_argument("--replace-pod", metavar="POD", help="Identify the consumer to replace.")
    response.add_argument("--mount", metavar="CLAIM_OR_pod-local", help="Use with --replace-pod to select storage.")
    parser.set_defaults(service_selector=None, allow_selector=None, replace_pod=None, mount=None)
    args = parser.parse_args()
    if (args.replace_pod is None) != (args.mount is None):
        parser.error("Use --replace-pod and --mount together.")
    if args.replace_pod and (not DNS_NAME.fullmatch(args.replace_pod) or len(args.replace_pod) > 63
                             or not DNS_NAME.fullmatch(args.mount) or len(args.mount) > 63):
        parser.error("Pod and volume selections must be valid local object names.")
    try:
        load_operator_profile(ROOT)
    except ValueError as exc:
        print(str(exc), file=sys.stderr)
        return 1
    run_id = str(args.run)
    url = make_url(database_url())
    if url.get_backend_name() != "sqlite" or not url.database or not Path(url.database).is_file():
        print("Open the exercise in the local SQLite demo first.", file=sys.stderr)
        return 1
    engine = make_engine(str(url))
    try:
        if args.stage == "plan":
            with operator_preparation(engine, run_id) as op:
                handler = IncidentTarget if op.run.get("lab_type") == incidents.TYPE else RolloutTarget
                settings = rollout.pinned_target(ROOT, op.run, require_grant=False,
                                                 lab_type=handler.lab_type, grant_env=handler.grant_env)
                require(op.run["namespace"] == managed_namespace(run_id), "identity")
                print(f"Context {settings['LAB_CONTEXT']} at {settings['LAB_API_ENDPOINT']}")
                print(f"Cluster UID {settings['LAB_CLUSTER_UID']}; namespace {op.run['namespace']}; image {IMAGE} (Never)")
                if handler is IncidentTarget:
                    print("Three incidents affect one run-owned API Pod: change its readiness marker, trigger one "
                          "liveness restart, then delete that exact Pod with UID preconditions. Only this run's "
                          "objects hold the mutation receipts.")
                print("Prepare creates this run's namespace. Cleanup deletes only its run-owned Deployment/report-api, "
                      "Service/report-api and Pod/client, and verifies their controller-created children are gone. "
                      "The namespace is retained. The witness is read-only.")
                print(f"Only after approving this scope, run:\nexport {handler.grant_env}={run_id}\n"
                      f".venv/bin/python scripts/cka-live-lab.py {run_id} prepare")
                return 0
        if args.stage == "inspect":
            with operator_preparation(engine, run_id) as op:
                if op.run.get("lab_type") == rollout.TYPE:
                    require(op.run["next_stage"] == "diagnose", "prerequisites", "Complete the fault check first.")
                    target = target_for(op)
                    target.identity()
                    print(json.dumps(target.stalled(op), indent=2))
                    return 0
                require(op.run.get("lab_type") == "practical", "prerequisites",
                        "Use inspect for an active timed practical.")
                print(json.dumps(target_for(op).inspect(op), indent=2))
                return 0
        if args.stage == "prepare":
            with operator_preparation(engine, run_id) as op:
                if op.preparation is None:
                    print(f"Resume this earlier run at {op.run['next_stage']} with its original operator approval.")
                    return 0
                target = target_for(op)
                try:
                    stage = target.prepare(op)
                except Blocked as exc:
                    if op.run.get("lab_type") in ("storage-03", "practical") and exc.code == "storage_unavailable":
                        op.fail(exc.code, exc.fields)
                    raise
                print(f"Namespace {target.namespace} is prepared for this run. Resume at {stage}.")
                return 0
        with operator_stage(engine, run_id, args.stage) as op:
            if op.already_done:
                print("This stage already has a saved observation.")
                return 0
            try:
                target = target_for(op)
                if args.stage == "submit":
                    target.response = args
                fields = target.stage(op, args.stage)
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
                detail = exc.message if isinstance(exc, Blocked) and exc.message else "Open the saved run for prerequisites and retry."
                print(f"Stage blocked ({reason}). {detail}", file=sys.stderr)
                return 1
            print("Verified observation saved. Refresh the guided lab.")
            return 0
    except Blocked as exc:
        print(exc.message or f"Preparation blocked ({exc.code}). Check the approved target and retry.", file=sys.stderr)
        return 1
    except (OSError, ValueError, KeyError, IndexError, TypeError) as exc:
        print("The operator could not verify the local configuration or Kubernetes response. Retry the same run.",
              file=sys.stderr)
        return 1
    except (LiveLabError, SQLAlchemyError) as exc:
        print(str(exc) if isinstance(exc, LiveLabError) else "Could not access the local course database.", file=sys.stderr)
        return 1
    finally:
        engine.dispose()


if __name__ == "__main__":
    sys.exit(main())
