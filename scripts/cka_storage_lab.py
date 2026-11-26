"""Fixed storage-03 exercise for the approved disposable K3s node and reviewed local-path driver."""
from hashlib import sha256
import json
import os

from cka_lab_common import Blocked, contains, observe, ready, require, uid

CLAIM = "marker-claim"
PVC = "PersistentVolumeClaim/" + CLAIM
WRITER = "Pod/marker-writer"
READER = "Pod/marker-reader"
DRIVER = "rancher.io/local-path"
BASE = "/var/lib/rancher/k3s/storage"
MOUNT = "/exercise"
FILE = MOUNT + "/marker.txt"
# K3s v1.34.13+k3s1 manifests/local-storage.yaml with its default local storage path and registry.
CONFIG_HASHES = {
    "setup": "8edf55f57c5040007475711de09c2615b2240a0d5968e9e44caba0b9b2aaf0f0",
    "teardown": "40c94235537b9cc1e51f23f46190dcd277de2e7563ac4d72fde9d47508bf96ee",
    "helperPod.yaml": "f85161e04c06589e44afea8ff0140be58da283b284f73f94a7868142121092dd",
}


def unavailable(issue, message, **fields):
    raise Blocked("storage_unavailable", {"storage_issue": issue, **fields}, message=message)


def required_check(value, message):
    require(value, "ownership", message)


def backing_path(pv_name, namespace):
    return f"{BASE}/{pv_name}_{namespace}_{CLAIM}"


def consumer(name, read_only):
    return {"kind": "Pod", "apiVersion": "v1", "metadata": {"name": name},
            "spec": {"restartPolicy": "Never", "automountServiceAccountToken": False,
                     "terminationGracePeriodSeconds": 1,
                     "containers": [{"name": "consumer", "image": "busybox:1.36.1", "imagePullPolicy": "Never",
                                     "command": ["sleep", "86400"],
                                     "volumeMounts": [{"name": "exercise", "mountPath": MOUNT, "readOnly": read_only}]}],
                     "volumes": [{"name": "exercise", "persistentVolumeClaim": {"claimName": CLAIM, "readOnly": read_only}}]}}


class StorageExercise:
    resource_types = {PVC: ("/api/v1", "persistentvolumeclaims"), WRITER: ("/api/v1", "pods"), READER: ("/api/v1", "pods")}

    def read_fixture(self):
        self.class_name = os.getenv("LAB_STORAGE_CLASS", "")
        self.class_uid = os.getenv("LAB_STORAGE_CLASS_UID", "")
        self.marker = "cloudforge-" + self.run_id
        claim = {"kind": "PersistentVolumeClaim", "apiVersion": "v1", "metadata": {"name": CLAIM},
                 "spec": {"storageClassName": self.class_name, "volumeMode": "Filesystem",
                          "accessModes": ["ReadWriteOnce"], "resources": {"requests": {"storage": "1Mi"}}}}
        writer = consumer("marker-writer", False)
        # Kubernetes omits false for optional volume/mount booleans on API round-trip.
        del writer["spec"]["containers"][0]["volumeMounts"][0]["readOnly"]
        del writer["spec"]["volumes"][0]["persistentVolumeClaim"]["readOnly"]
        return {PVC: claim, WRITER: writer, READER: consumer("marker-reader", True)}

    def include_dependants(self, root_uids, allowed, resources):
        # Standalone consumers and their PVC have no namespaced controller descendants.
        return set()

    def storage_class(self):
        classes = self.get("storageclasses.storage.k8s.io")["items"]
        if not classes:
            unavailable("no_classes", "The approved cluster has zero StorageClasses. Supply an approved local-path class before retrying.",
                        storage_class_count=0)
        sc = next((x for x in classes if x["metadata"]["name"] == self.class_name), None)
        if not self.class_uid or sc is None:
            unavailable("class_missing", "The terminal needs the name and UID of an existing approved disposable StorageClass.",
                        storage_class_count=len(classes))
        if uid(sc) != self.class_uid or sc["metadata"].get("deletionTimestamp"):
            unavailable("class_changed", "The approved StorageClass identity changed or is terminating.")
        if sc.get("provisioner") != DRIVER:
            unavailable("unsupported_provisioner", "The class uses a provisioner outside this local-path fixture.")
        if (sc.get("parameters") or sc.get("mountOptions") or sc.get("allowedTopologies")
                or sc.get("reclaimPolicy", "Delete") not in {"Delete", "Retain"}
                or sc.get("volumeBindingMode", "Immediate") not in {"Immediate", "WaitForFirstConsumer"}
                or sc["metadata"].get("annotations", {}).get("defaultVolumeType", "hostPath") not in {"hostPath", "local"}):
            unavailable("no_usable_class", "The class uses unreviewed parameters, topology, volume type, or reclaim settings.")
        deploy = self.get("deployment", "local-path-provisioner", ns="kube-system")
        config = self.get("configmap", "local-path-config", ns="kube-system")
        status = (deploy or {}).get("status", {})
        if (not deploy or not config or deploy["metadata"].get("deletionTimestamp") or status.get("availableReplicas", 0) < 1
                or status.get("updatedReplicas", 0) < 1 or status.get("observedGeneration") != deploy["metadata"].get("generation")):
            unavailable("provisioner_unready", "The bundled local-path controller or its configuration is unavailable.")
        spec = deploy["spec"]["template"]["spec"]
        containers = spec.get("containers", [])
        if (len(containers) != 1 or containers[0].get("image", "").removeprefix("docker.io/") != "rancher/local-path-provisioner:v0.0.37"
                or containers[0].get("command") != ["local-path-provisioner", "start", "--config", "/etc/config/config.json"]
                or containers[0].get("args") or not any(v.get("name") == "config-volume" and
                    v.get("configMap", {}).get("name") == "local-path-config" for v in spec.get("volumes", []))
                or not any(v.get("name") == "config-volume" and v.get("mountPath") == "/etc/config/" for v in containers[0].get("volumeMounts", []))):
            unavailable("no_usable_class", "The installed controller differs from the reviewed K3s local-path controller.")
        data = config.get("data", {})
        try:
            paths = json.loads(data.get("config.json", "null"))
        except (TypeError, ValueError):
            paths = None
        if (paths != {"nodePathMap": [{"node": "DEFAULT_PATH_FOR_NON_LISTED_NODES", "paths": [BASE]}]}
                or set(data) != {"config.json", *CONFIG_HASHES}
                or any(sha256(data[k].encode()).hexdigest() != digest for k, digest in CONFIG_HASHES.items())):
            unavailable("no_usable_class", "The provisioner's storage root or helper configuration differs from the reviewed local default.")
        return {"storage_class": self.class_name, "storage_class_uid": uid(sc), "provisioner": DRIVER,
                "volume_binding_mode": sc.get("volumeBindingMode", "Immediate"), "reclaim_policy": sc.get("reclaimPolicy", "Delete")}

    def prerequisites(self):
        # This gate also runs before preparing a namespace, so a missing class causes no cluster writes.
        fields = self.storage_class()
        if self.op:
            preflight = next((ev["fields"] for ev in self.op.run["events"] if ev["stage"] == "preflight" and ev["status"] == "verified"), None)
            if preflight and any(preflight.get(k) != v for k, v in fields.items()):
                unavailable("class_changed", "The class settings differ from this run's saved preflight.")
        self.check_provisioning_candidates()
        return self.image_nodes()

    def check_provisioning_candidates(self):
        # Even a dynamically provisioned class may bind a previously existing static PV.
        for pv in self.get("persistentvolumes")["items"]:
            spec = pv["spec"]
            if spec.get("storageClassName") != self.class_name:
                continue
            ref = spec.get("claimRef") or {}
            prebound = ref.get("namespace") == self.namespace and ref.get("name") == CLAIM and not ref.get("uid")
            if not ref or pv.get("status", {}).get("phase") == "Available" or prebound:
                unavailable("no_usable_class", "An available or prebound volume could be selected instead of a new lab volume.")

    def preflight(self):
        self.identity()
        self.empty()
        nodes = self.prerequisites()
        version = json.loads(self.cli("get", "--raw", "/version").stdout)["gitVersion"]
        return {"context": self.context, "api_endpoint": self.server, "cluster_uid": self.cluster_uid,
                "namespace_uid": self.namespace_uid, "server_version": version, "nodes_ready": nodes,
                "image_preloaded": True, "namespace_empty": True, **self.storage_class()}

    def verify_source(self, pv, claim_uid, policy):
        spec = pv["spec"]
        name = pv["metadata"]["name"]
        annotations = pv["metadata"].get("annotations", {})
        ref = spec.get("claimRef") or {}
        required_check(name == "pvc-" + claim_uid and ref.get("kind") == "PersistentVolumeClaim"
                       and ref.get("namespace") == self.namespace and ref.get("name") == CLAIM and ref.get("uid") == claim_uid
                       and spec.get("storageClassName") == self.class_name and spec.get("persistentVolumeReclaimPolicy") == policy
                       and annotations.get("pv.kubernetes.io/provisioned-by") == DRIVER and spec.get("volumeMode", "Filesystem") == "Filesystem"
                       and spec.get("accessModes") == ["ReadWriteOnce"],
                       "The bound volume is not the dynamically provisioned volume belonging to this exact claim.")
        sources = set(spec) - {"capacity", "accessModes", "claimRef", "persistentVolumeReclaimPolicy", "storageClassName",
                               "mountOptions", "volumeMode", "nodeAffinity"}
        required_check(sources in ({"local"}, {"hostPath"}), "The PV backing source is ambiguous.")
        source_key = next(iter(sources))
        path = backing_path(name, self.namespace)
        required_check(spec.get(source_key, {}).get("path") == path
                       and spec.get(source_key, {}).get("type") in (None, "", "DirectoryOrCreate", "Directory")
                       and not spec.get("mountOptions"), "The PV backing source does not match the reviewed claim-specific local path.")
        terms = spec.get("nodeAffinity", {}).get("required", {}).get("nodeSelectorTerms", [])
        expr = terms[0].get("matchExpressions", []) if len(terms) == 1 and not terms[0].get("matchFields") else []
        required_check(len(expr) == 1 and expr[0].get("operator") == "In" and expr[0].get("key") == "kubernetes.io/hostname"
                       and len(expr[0].get("values", [])) == 1, "The backing node is ambiguous.")
        node_name = expr[0]["values"][0]
        node = self.get("node", node_name)
        required_check(node and node["metadata"]["labels"].get("kubernetes.io/hostname") == node_name,
                       "The PV's exact backing node could not be identified.")
        # Disallow another volume advertising the same local path, even under a different StorageClass.
        for other in self.get("persistentvolumes")["items"]:
            if uid(other) != uid(pv):
                required_check(all(other["spec"].get(k, {}).get("path") != path for k in ("hostPath", "local")),
                               "Another persistent volume references this backing path.")
        identity = [self.cluster_uid, uid(node), source_key, path]
        return {"claim_uid": claim_uid, "pv_name": name, "pv_uid": uid(pv), "reclaim_policy": policy, "node": node_name,
                "node_uid": uid(node), "backing_id": sha256(json.dumps(identity, separators=(",", ":")).encode()).hexdigest()}

    def physical(self, info):
        from cka_local_backing import BackingUnavailable, observe_backing
        node = self.get("node", info["node"])
        required_check(node and uid(node) == info["node_uid"], "The backing node UID has changed.")
        path = backing_path(info["pv_name"], self.namespace)
        try:
            result = observe_backing(info["node"], self.cluster_uid, path, run_namespace=self.namespace,
                                     claim_name=CLAIM, pv_name=info["pv_name"])
        except BackingUnavailable:
            raise Blocked("unavailable", message="The backing directory could not be observed on the approved local node.") from None
        required_check(result in ("present", "absent"), "The physical backing observation was ambiguous.")
        return result

    def binding(self, op):
        claim = self.owned(op, PVC)
        spec = claim["spec"]
        required_check(spec.get("storageClassName") == self.class_name and spec.get("accessModes") == ["ReadWriteOnce"]
                       and spec.get("volumeMode", "Filesystem") == "Filesystem" and not spec.get("selector")
                       and not any(spec.get(k) for k in ("dataSource", "dataSourceRef", "volumeAttributesClassName")),
                       "The PVC is outside this run's storage fixture.")
        require(claim.get("status", {}).get("phase") == "Bound", message="The run-owned PVC has not reached Bound.")
        name = spec.get("volumeName")
        required_check(name == "pvc-" + uid(claim), "The claim selected a PV outside the run's dynamic provisioner.")
        pv = self.get("persistentvolume", name)
        require(pv and pv.get("status", {}).get("phase") == "Bound", message="The matching PV has not reached Bound.")
        info = self.verify_source(pv, uid(claim), self.storage_class()["reclaim_policy"])
        required_check(not op.backing or op.backing == info, "The PVC, PV or backing identity changed after its original binding.")
        if self.physical(info) != "present":
            fields = {"backing_present": False} if op.stage in ("write", "replace") else {}
            raise Blocked("observation", fields, message="The bound volume's physical backing directory is missing.")
        if not op.backing:
            required_check(op.stage in ("write", "setup", "cleanup"), "This stage needs the binding recorded during the original write.")
            op.bind_backing(info)
        return info

    def inspect_mount(self, op, key, info):
        pod = self.owned(op, key)
        require(ready(pod), message="The owned consumer Pod is not Ready.")
        spec = pod["spec"]
        name = key.split("/")[1]
        template = self.desired(key, op.create_tokens[key])["spec"]
        required_check(contains(spec, template) and spec.get("nodeName") == info["node"] and not spec.get("initContainers")
                       and not spec.get("ephemeralContainers") and len(spec.get("containers", [])) == len(spec.get("volumes", [])) == 1,
                       "The consumer's volumes, image, or scheduled node differ from this run's manifest.")
        mounts = spec["containers"][0]["volumeMounts"]
        required_check(len(mounts) == 1 and not mounts[0].get("subPath") and not mounts[0].get("subPathExpr")
                       and not mounts[0].get("mountPropagation") and bool(mounts[0].get("readOnly")) == (key == READER)
                       and not spec["containers"][0].get("volumeDevices"), "The target container's mount is ambiguous.")
        args = ["exec", name, "-c", "consumer", "--"]
        rows = self.cli(*args, "cat", "/proc/self/mountinfo", ns=self.namespace).stdout.splitlines()
        mounted = [row.split() for row in rows if len(row.split()) > 6 and row.split()[4] == MOUNT]
        expected = "/storage/" + backing_path(info["pv_name"], self.namespace).rsplit("/", 1)[1]
        required_check(len(mounted) == 1 and mounted[0][3].endswith(expected)
                       and ("ro" if key == READER else "rw") in mounted[0][5].split(","),
                       "The observed container mount does not resolve to this claim's backing directory.")
        return args

    def read_marker(self, op, key, info):
        args = self.inspect_mount(op, key, info)
        # Read one byte beyond the expected payload to distinguish a matching prefix from an exact file.
        # Unexpected bytes never enter the public ledger or terminal output.
        command = 'test -f "$1" && test ! -L "$1" && head -c "$2" "$1" | od -An -v -tx1'
        found = self.cli(*args, "sh", "-c", command, "read-marker", FILE, str(len(self.marker) + 2),
                         ns=self.namespace, check=False)
        encoded = "".join(found.stdout.split())
        require(found.returncode == 0 and encoded == (self.marker + "\n").encode("ascii").hex(),
                message="The mounted file did not contain the exact marker written for this run.")
        required_check(uid(self.owned(op, key)) == op.resource_uids[key], "The consumer identity changed during the check.")
        return bytes.fromhex(encoded).decode("ascii").removesuffix("\n")

    def record(self, op, info, observed_marker):
        return {"claim_name": CLAIM, "claim_uid": info["claim_uid"], "pv_name": info["pv_name"], "pv_uid": info["pv_uid"],
                "backing_id": info["backing_id"], "claim_phase": "Bound", "writer_uid": op.resource_uids[WRITER],
                "backing_present": True, "marker": observed_marker}

    def write(self, op):
        claim = self.ensure_created(op, PVC)
        # Immediate classes bind first. WFFC requires a schedulable sleeping consumer before binding.
        if claim.get("status", {}).get("phase") == "Bound" or self.storage_class()["volume_binding_mode"] == "Immediate":
            observe(lambda: self.binding(op), seconds=90)
        self.ensure_created(op, WRITER)
        info = observe(lambda: self.binding(op), seconds=90)
        args = observe(lambda: self.inspect_mount(op, WRITER, info), seconds=90)
        self.before_write()
        # Refuse symlinks or any existing different payload. A retry may only verify this run's exact marker.
        command = 'set -eu; if [ ! -e "$1" ] && [ ! -L "$1" ]; then (set -C; printf "%s\\n" "$2" > "$1"); fi'
        self.cli(*args, "sh", "-c", command, "write-marker", FILE, self.marker, ns=self.namespace)
        info = self.binding(op)
        marker = self.read_marker(op, WRITER, info)
        return self.record(op, info, marker)

    def withdraw(self, op, key):
        obj = self.owned(op, key, allow_missing=True)
        if obj is None:
            return
        if not obj["metadata"].get("deletionTimestamp"):
            self.before_write()
            self.delete_owned(key, obj)
        observe(lambda: require(self.owned(op, key, allow_missing=True) is None), seconds=90)

    def replace(self, op):
        info = self.binding(op)
        if self.owned(op, WRITER, allow_missing=True):
            self.read_marker(op, WRITER, info)
        self.withdraw(op, WRITER)
        self.ensure_created(op, READER)
        info = self.binding(op)
        marker = observe(lambda: self.read_marker(op, READER, info), seconds=90)
        required_check(op.resource_uids[WRITER] != op.resource_uids[READER], "The two consumer Pod UIDs match.")
        require(self.owned(op, WRITER, allow_missing=True) is None)
        return {**self.record(op, info, marker), "reader_uid": op.resource_uids[READER], "writer_removed": True}

    def cleanup_other_resources(self, op):
        pass

    def cleanup(self, op):
        self.before_write()
        claim = self.owned(op, PVC, allow_missing=True)
        info = op.backing
        if claim:
            if claim["metadata"].get("deletionTimestamp"):
                required_check(info and info["claim_uid"] == uid(claim),
                               "A terminating claim has no prior verified backing identity.")
            else:
                require(claim.get("status", {}).get("phase") == "Bound",
                        message="The claim is still pending. Resume the write stage to bind it before cleanup.")
                info = self.binding(op)
        elif not info:
            required_check(PVC not in op.resource_uids and PVC not in op.create_tokens,
                           "The original PVC is missing and its backing disposition was never verified.")
        op.begin_cleanup()
        for key in (READER, WRITER):
            self.withdraw(op, key)
        self.cleanup_other_resources(op)
        remaining_claim = self.owned(op, PVC, allow_missing=True)
        if remaining_claim:
            if not remaining_claim["metadata"].get("deletionTimestamp"):
                self.binding(op)
            self.withdraw(op, PVC)
        self.identity()
        for key in self.resource_types:
            require(self.get(*key.split("/"), ns=self.namespace) is None, message="A lab object still exists after cleanup.")
        self.audit(op)
        base = {"namespace_uid": self.namespace_uid, "namespace_retained": True, "owned_objects_remaining": 0, "claim_removed": True}
        if not info:
            return {**base, "pv_disposition": "never_bound", "backing_disposition": "never_bound"}
        required_check(op.resource_uids.get(PVC) == info["claim_uid"], "The saved PVC UID differs from the backing journal.")
        def disposition():
            pv = self.get("persistentvolume", info["pv_name"])
            if pv:
                required_check(uid(pv) == info["pv_uid"], "A different PV now occupies the original name.")
                required_check(self.verify_source(pv, info["claim_uid"], info["reclaim_policy"]) == info,
                               "The surviving volume has a different backing identity.")
            if info["reclaim_policy"] == "Retain":
                required_check(pv is not None, "The expected retained PV disappeared.")
                require(pv.get("status", {}).get("phase") == "Released" and self.physical(info) == "present")
                return "released", "retained"
            require(pv is None and self.physical(info) == "absent")
            return "deleted", "removed"
        try:
            pv_state, disk_state = observe(disposition, seconds=90)
        except Blocked as exc:
            if exc.code == "observation":
                unavailable("disposition_pending", "The PV and physical backing have not reached the declared reclaim disposition.")
            raise
        return {**base, **{k: info[k] for k in ("claim_uid", "pv_name", "pv_uid", "backing_id", "reclaim_policy")},
                "pv_disposition": pv_state, "backing_disposition": disk_state}

    def run_prepared_stage(self, op, stage):
        proof = next(e["fields"] for e in op.run["events"] if e["stage"] == "preflight" and e["status"] == "verified")
        required_check(self.namespace_uid == proof["namespace_uid"] and self.cluster_uid == proof["cluster_uid"]
                       and self.server == proof["api_endpoint"] and self.context == proof["context"],
                       "The current storage target differs from the run's verified preflight.")
        self.before_write()
        return {"write": self.write, "replace": self.replace, "cleanup": self.cleanup}[stage](op)
