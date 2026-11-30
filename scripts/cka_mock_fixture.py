"""Original recording-studio mock fixtures. All writable objects live in one attempt."""
import copy

IMAGE = "busybox:1.36.1"
RBAC = "rbac.authorization.k8s.io/v1"


def resource(kind, name, version="v1", **fields):
    return {"apiVersion": version, "kind": kind, "metadata": {"name": name}, **fields}


def pod_spec(name):
    return {"automountServiceAccountToken": False, "terminationGracePeriodSeconds": 1,
            "securityContext": {"runAsNonRoot": True, "runAsUser": 65534, "seccompProfile": {"type": "RuntimeDefault"}},
            "containers": [{"name": name, "image": IMAGE, "imagePullPolicy": "Never", "command": ["sleep", "86400"],
                            "securityContext": {"allowPrivilegeEscalation": False, "capabilities": {"drop": ["ALL"]}},
                            "resources": {"limits": {"cpu": "100m", "memory": "32Mi"}}}]}


def deployment(name, container):
    labels = {"desk": name}
    return resource("Deployment", name, "apps/v1", spec={"replicas": 1, "selector": {"matchLabels": labels},
                    "template": {"metadata": {"labels": labels}, "spec": pod_spec(container)}})


def form_a_tasks(storage_class, revision):
    capacity = deployment("mixing-desk", "mixer")
    receiver = resource("Pod", "cue-receiver", spec=pod_spec("receiver"))
    receiver["metadata"]["labels"] = {"cue": "receiver"}
    receiver["spec"]["containers"][0].update(command=["sh", "-c", "printf 'cue accepted\\n' > /tmp/index.html && exec httpd -f -p 8080 -h /tmp"],
                                             readinessProbe={"tcpSocket": {"port": 8080}})
    route = resource("Service", "cue", spec={"selector": {"cue": "on-air"}, "ports": [{"port": 80, "targetPort": 8080}]})
    claim = resource("PersistentVolumeClaim", "marker-claim", spec={"storageClassName": storage_class,
                     "accessModes": ["ReadWriteOnce"], "resources": {"requests": {"storage": "1Mi"}}})
    # A fixed consumer binds WaitForFirstConsumer classes before the timed work starts.
    binder = resource("Pod", "archive-binder", spec=pod_spec("binder"))
    binder["spec"]["volumes"] = [{"name": "archive", "persistentVolumeClaim": {"claimName": "marker-claim"}}]
    mount = [{"name": "archive", "mountPath": "/archive", "readOnly": True}]
    binder["spec"]["containers"][0]["volumeMounts"] = mount
    reader = deployment("take-reader", "reader")
    template = reader["spec"]["template"]["spec"]
    template["volumes"] = [{"name": "archive", "emptyDir": {}}]
    template["containers"][0]["volumeMounts"] = copy.deepcopy(mount)
    config = resource("ConfigMap", "meter-settings", data={"input": "line"})
    meter = resource("Pod", "level-meter", spec=pod_spec("meter"))
    meter["spec"]["volumes"] = [{"name": "settings", "configMap": {"name": "meter-settings"}}]
    meter["spec"]["containers"][0].update(volumeMounts=[{"name": "settings", "mountPath": "/settings", "readOnly": True}],
        readinessProbe={"periodSeconds": 2, "exec": {"command": ["sh", "-c", 'test "$(cat /settings/input)" = studio']}})
    tasks = [capacity, receiver, route, claim, binder, reader, config, meter]
    if revision == 2:
        tasks.append(resource("Pod", "cue-probe", spec=pod_spec("probe")))
    grants = [("apps", "deployments/scale", "mixing-desk"), ("apps", "deployments", "take-reader"),
              ("", "pods", "cue-receiver"), ("", "configmaps", "meter-settings")]
    return tasks, grants


def form_b_tasks():
    continuity = deployment("continuity", "relay")
    continuity["spec"]["strategy"] = {"type": "Recreate"}
    talkback = deployment("talkback-server", "server")
    server = talkback["spec"]["template"]["spec"]["containers"][0]
    server.update(command=["httpd", "-f", "-p", "8080", "-h", "/tmp"],
                  ports=[{"name": "legacy", "containerPort": 8080}],
                  readinessProbe={"tcpSocket": {"port": 8080}})
    route = resource("Service", "talkback", spec={"selector": {"desk": "talkback-server"},
                     "ports": [{"port": 80, "targetPort": "talkback"}]})
    handoff = deployment("handoff", "writer")
    spec = handoff["spec"]["template"]["spec"]
    spec["containers"].extend(pod_spec("reader")["containers"])
    for container in spec["containers"]:
        name = container["name"] + "-scratch"
        spec.setdefault("volumes", []).append({"name": name, "emptyDir": {}})
        mount = {"name": name, "mountPath": "/handoff"}
        if container["name"] == "reader":
            mount["readOnly"] = True
        container["volumeMounts"] = [mount]
    dispatch = deployment("dispatch-worker", "worker")
    dispatch["spec"]["template"]["spec"]["nodeSelector"] = {"cloudforge.ai/booth": "retired"}
    grants = [("apps", "deployments", d["metadata"]["name"]) for d in (continuity, talkback, handoff, dispatch)]
    return [continuity, talkback, route, handoff, dispatch], grants


def fixtures(namespace, storage_class, revision):
    if revision in (1, 2):
        tasks, grants = form_a_tasks(storage_class, revision)
    elif revision == 3:
        tasks, grants = form_b_tasks()
    else:
        raise ValueError("Unknown mock fixture revision.")
    rules = [{"apiGroups": [group], "resources": resources, "verbs": ["get", "list", "watch"]}
             for group, resources in [("", ["pods", "services", "configmaps", "persistentvolumeclaims", "events"]),
                                      ("apps", ["deployments", "replicasets"]), ("discovery.k8s.io", ["endpointslices"])]]
    for group, kind, name in grants:
        rules.append({"apiGroups": [group], "resources": [kind], "resourceNames": [name], "verbs": ["get", "patch", "update"]})
    role = resource("Role", "desk-operator", RBAC, rules=rules)
    binding = resource("RoleBinding", "desk-operator", RBAC, subjects=[{"kind": "ServiceAccount", "name": "desk-operator",
                       "namespace": namespace}], roleRef={"apiGroup": "rbac.authorization.k8s.io", "kind": "Role", "name": "desk-operator"})
    account = resource("ServiceAccount", "desk-operator", automountServiceAccountToken=False)
    quota = resource("ResourceQuota", "desk-limits", spec={"hard": {"pods": "12", "persistentvolumeclaims": "1",
                     "services.nodeports": "0", "services.loadbalancers": "0", "limits.cpu": "2", "limits.memory": "512Mi"}})
    policy = resource("NetworkPolicy", "local-only", "networking.k8s.io/v1", spec={"podSelector": {},
                      "policyTypes": ["Ingress", "Egress"], "ingress": [{"from": [{"podSelector": {}}]}],
                      "egress": [{"to": [{"podSelector": {}}], "ports": [{"protocol": "TCP", "port": 8080}]}]})
    if revision == 3:
        quota["spec"]["hard"]["persistentvolumeclaims"] = "0"
    return [quota, policy, *tasks, role, account, binding]


def available(deploy, replicas):
    if not deploy:
        return False
    status = deploy.get("status", {})
    return (deploy["spec"].get("replicas") == replicas and status.get("observedGeneration") == deploy["metadata"]["generation"]
            and all(status.get(key, 0) == replicas for key in ("updatedReplicas", "availableReplicas", "replicas")))


def archive_mount(pod_spec):
    volumes = {v["name"] for v in pod_spec.get("volumes", []) if v.get("persistentVolumeClaim", {}).get("claimName") == "marker-claim"}
    return any(m["name"] in volumes and m["mountPath"] == "/archive" and m.get("readOnly") is True
               and not m.get("subPath") and not m.get("subPathExpr")
               for c in pod_spec["containers"] if c["name"] == "reader" for m in c.get("volumeMounts", []))
