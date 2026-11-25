"""Scripted Kubernetes responses for the terminal verifier, never learner evidence."""
from copy import deepcopy
import json
from types import SimpleNamespace
from unittest.mock import patch
from uuid import uuid4
import unittest

from test_terminal import lab, RUN, NS_UID

META = {"name":"report-api", "uid":str(uuid4()),"resourceVersion":"1"}
READY = {"conditions":[{"type":"Ready","status":"True"}]}


class SimulatedCluster(lab.Target):
    def __init__(self):
        env={"LAB_CONTEXT":"trainer@demo","LAB_API_ENDPOINT":"https://127.0.0.1:6443",
             "LAB_APPROVED_RUN":RUN,"LAB_WITNESS_NAMESPACE":"witness"}
        with patch.dict("os.environ",env):
            super().__init__(RUN)
        self.ns_identity=NS_UID
        self.cluster_identity=str(uuid4())
        self.nodes_have_image=True
        self.witness_blocks=True
        self.worker_dns=True
        self.exec_error=False
        self.foreign=False
        self.writes=[]
        self.roots={lab.NS:{},self.witness:{}}
        for key in lab.ROOTS:
            self.install(self.witness,key,self.desired(key,RUN))
        self.pod_ids={name:str(uuid4()) for name in ("report-api-aa","report-api-bb")}
        self.rs_uid=str(uuid4())

    def invoke(self, args, **kw):
        if "config" in args:
            return SimpleNamespace(stdout=self.context+"\n"+self.server+"\n\n")
        return super().invoke(args,**kw)

    def install(self,ns,key,item):
        item=deepcopy(item)
        item["metadata"].update(uid=str(uuid4()),resourceVersion="1",namespace=ns)
        if key.startswith("Pod/"):
            item["status"]=deepcopy(READY)
        if key.startswith("Service/"):
            item["spec"]["type"]="ClusterIP"
            item["spec"]["clusterIP"]="10.3.0.42"
        if key.startswith("Deployment/"):
            item["status"]={"readyReplicas":2}
        self.roots[ns][key]=item
        return item

    def get(self,resource,name=None,ns=None,selector=None):
        if resource=="namespace":
            return {"metadata":{"uid":self.cluster_identity if name=="kube-system" else self.ns_identity,
                                "annotations":{lab.APPROVED:RUN},"creationTimestamp":"2026-11-25T10:00:00Z"},
                    "status":{"phase":"Active"}}
        if resource=="nodes":
            return {"items":[{"metadata":{"labels":{"kubernetes.io/os":"linux"}},"spec":{},
                    "status":{**deepcopy(READY),"images":[{"names":[lab.IMAGE] if self.nodes_have_image else []}]}}]}
        roots=self.roots[ns]
        if name:
            return next((o for key,o in roots.items() if key.lower()==(resource+"/"+name).lower()),None)
        if resource=="networkpolicies":
            return {"items":[v for k,v in roots.items() if k.startswith("NetworkPolicy/")]}
        if (resource in ("replicasets","pods") and not roots.get("Deployment/report-api")) or (resource.startswith("endpointslices") and "Service/report-api" not in roots):
            return {"items":[]}
        if resource=="replicasets":
            dep=roots["Deployment/report-api"]
            return {"items":[{"metadata":{"uid":self.rs_uid,"ownerReferences":[{"kind":"Deployment","uid":lab.uid(dep),"controller":True}]}}]}
        if resource=="pods":
            return {"items":[{"metadata":{"name":n,"uid":u,"ownerReferences":[{"kind":"ReplicaSet","uid":self.rs_uid,"controller":True}]},"status":deepcopy(READY)} for n,u in self.pod_ids.items()]}
        if resource.startswith("endpointslices"):
            svc=roots["Service/report-api"]
            endpoints=[{"conditions":{"ready":True},"targetRef":{"namespace":ns,"kind":"Pod","name":n,"uid":u}} for n,u in self.pod_ids.items()] if svc["spec"]["selector"]=={"app":"report-api"} else None
            return {"items":[{"metadata":{"ownerReferences":[{"kind":"Service","uid":lab.uid(svc),"controller":True}]},
                              "ports":[{"protocol":"TCP","port":8080}],"endpoints":endpoints}]}
        raise AssertionError(resource)

    def cli(self,*args,ns=None,data=None,check=True):
        output=""
        error=""
        code=0
        if args[0]=="api-resources":
            output="pods\nconfigmaps\nserviceaccounts\n"
        elif args[:3]==("get","--raw","/version"):
            output=json.dumps({"gitVersion":"v1.34.1"})
        elif args[0]=="get":
            output="somebody-elses-pod" if self.foreign and args[1]=="pods" else ""
        elif args[0]=="exec":
            if args[-2:] == ("cat", "/etc/resolv.conf"):
                output = f"search {ns}.svc.cluster.local svc.cluster.local cluster.local\nnameserver 10.3.0.10"
            elif "nslookup" in args:
                assert args[-2:] == ("-type=A", f"report-api.{ns}.svc.cluster.local.")
                name = args[-1].removesuffix(".")
                answer = "10.3.0.42" if args[1] == "client" or self.worker_dns else "10.3.0.99"
                output = f"Server:\t10.3.0.10\nAddress: 10.3.0.10:53\n\nName:\t{name}\nAddress: {answer}"
            else:
                svc=self.roots[ns]["Service/report-api"]
                if self.exec_error:
                    code,error=1,"forbidden: pods/exec"
                elif svc["spec"]["selector"]=={"app":"report-api"} and (args[1]=="client" or not self.witness_blocks):
                    output="summary\n"
                else:
                    code,error=1,"wget: download timed out\ncommand terminated with exit code 1"
        elif args[0]=="create":
            doc=json.loads(data)
            key=doc["kind"]+"/"+doc["metadata"]["name"]
            self.assert_ns(ns)
            assert key not in self.roots[ns]
            output=json.dumps(self.install(ns,key,doc))
            self.writes.append(("create",key))
        elif args[0]=="patch":
            self.assert_ns(ns)
            patch=json.loads(args[-1])
            service=self.roots[ns]["Service/report-api"]
            assert [p["value"] for p in patch[:3]]==[lab.uid(service),service["metadata"]["resourceVersion"],service["spec"]["selector"]]
            service["spec"]["selector"]=patch[3]["value"]
            self.writes.append(("patch","Service/report-api"))
        elif args[0]=="delete":
            options=json.loads(data)
            key=next(k for k,(api,resource) in lab.ROOTS.items()
                     if args[2]==f"{api}/namespaces/{lab.NS}/{resource}/{k.split('/')[1]}")
            assert options["preconditions"]["uid"]==lab.uid(self.roots[lab.NS][key])
            del self.roots[lab.NS][key]
            self.writes.append(("delete",key))
        else:
            raise AssertionError(args)
        return SimpleNamespace(stdout=output,stderr=error,returncode=code)

    def assert_ns(self,ns):
        assert ns==lab.NS


class ObservationTests(unittest.TestCase):
    def setUp(self):
        self.target=SimulatedCluster()
        known={}
        self.op=SimpleNamespace(run={"created_at":"2026-11-25T09:59:59Z","events":[]},
                                resource_uids=known,bind_resource=known.__setitem__, begin_cleanup=lambda:None, create_tokens={})
        self.op.prepare_create=lambda key: self.op.create_tokens.setdefault(key,str(uuid4()))
        self.preflight=self.target.stage(self.op,"preflight")
        self.op.run["events"].append({"stage":"preflight","status":"verified","fields":self.preflight})

    def test_full_synthetic_sequence_and_cleanup(self):
        self.assertEqual(self.target.writes,[])
        self.assertEqual(self.target.stage(self.op,"deploy")["api_ready"],2)
        before=self.target.stage(self.op,"baseline")
        self.assertTrue(before["worker_transport_denied"])
        self.assertEqual(before["ready_targets"],sorted(self.target.pod_ids))
        self.assertEqual(self.target.stage(self.op,"fault")["ready_endpoints"],0)
        self.assertEqual(self.target.stage(self.op,"repair")["selector"],"app=report-api")
        self.assertEqual(self.target.stage(self.op,"recovery"),before)
        # An unrelated addition is never passed to a delete command.
        self.target.roots[lab.NS]["ConfigMap/unrelated"]={"metadata":{"name":"unrelated","uid":str(uuid4())}}
        self.assertTrue(self.target.stage(self.op,"cleanup")["namespace_retained"])
        self.assertEqual(set(self.target.roots[lab.NS]),{"ConfigMap/unrelated"})
        self.assertEqual(len(self.target.roots["witness"]),6)
        self.assertEqual(len(self.target.writes),14)

    def test_unreported_rollout_status_is_retryable(self):
        del self.target.roots["witness"]["Deployment/report-api"]["status"]
        with self.assertRaisesRegex(lab.Blocked, "observation"):
            self.target.ready_api("witness")

    def test_fault_retains_measured_fields_if_client_still_connects(self):
        self.target.stage(self.op, "deploy")
        unexpected_access = lab.Blocked("observation", {"client_blocked": False})
        probe = self.target.request
        def request(ns, *args):
            if ns == lab.NS:
                raise unexpected_access
            return probe(ns, *args)
        with patch.object(self.target, "request", side_effect=request), patch.object(lab, "observe", lambda check: check()):
            with self.assertRaises(lab.Blocked) as failure:
                self.target.stage(self.op, "fault")
        self.assertEqual(failure.exception.fields, {
            "selector": "app=report-old", "api_ready": 2, "ready_endpoints": 0, "client_blocked": False
        })

    def test_namespace_replacement_prevents_write(self):
        self.target.ns_identity=str(uuid4())
        with self.assertRaisesRegex(lab.Blocked,"identity"):
            self.target.stage(self.op,"deploy")
        self.assertEqual(self.target.writes,[])

    def test_witness_image_and_foreign_objects_gate_writes(self):
        for prop,value in [("nodes_have_image",False),("witness_blocks",False),("worker_dns",False),("exec_error",True),("foreign",True)]:
            with self.subTest(prop=prop),patch.object(self.target,prop,value),self.assertRaises(lab.Blocked):
                self.target.stage(self.op,"deploy")
            self.assertEqual(self.target.writes,[])

    def test_replaced_same_named_pod_blocks_cleanup_before_deletion(self):
        self.target.stage(self.op,"deploy")
        self.target.roots[lab.NS]["Pod/client"]["metadata"]["uid"]=str(uuid4())
        with self.assertRaisesRegex(lab.Blocked,"ownership"):
            self.target.stage(self.op,"cleanup")
        self.assertFalse(any(action=="delete" for action,key in self.target.writes))

    def test_failed_transport_tool_or_dns_is_never_evidence_of_denial(self):
        for prop,value in [("worker_dns",False),("exec_error",True),("witness_blocks",False)]:
            with self.subTest(prop=prop),patch.object(self.target,prop,value),self.assertRaises(lab.Blocked) as failure:
                self.target.network(self.target.witness)
            self.assertIsNot(failure.exception.fields.get("worker_transport_denied"),True)

    def test_interrupted_create_recovers_only_original_intent(self):
        key="ConfigMap/report"
        token=self.op.prepare_create(key)
        existing=self.target.install(lab.NS,key,self.target.desired(key,token))
        self.assertFalse(self.op.resource_uids)
        self.target.stage(self.op,"cleanup")
        self.assertEqual(self.op.resource_uids[key],lab.uid(existing))
        self.assertEqual(self.target.writes,[("delete",key)])

    def test_wrong_create_intent_is_preserved(self):
        key="ConfigMap/report"
        self.op.prepare_create(key)
        self.target.install(lab.NS,key,self.target.desired(key,str(uuid4())))
        with self.assertRaisesRegex(lab.Blocked,"ownership"):
            self.target.stage(self.op,"cleanup")
        self.assertFalse(self.target.writes)
        self.assertIn(key,self.target.roots[lab.NS])
