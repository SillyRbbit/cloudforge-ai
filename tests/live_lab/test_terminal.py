"""Local command/transport checks. These do not exercise Kubernetes or establish a live pass."""
from http.server import BaseHTTPRequestHandler, HTTPServer
from importlib.util import module_from_spec, spec_from_file_location
import json
from pathlib import Path
import subprocess
from threading import Thread
from types import SimpleNamespace
import unittest
from unittest.mock import patch

loader = spec_from_file_location("operator_cli", Path(__file__).resolve().parents[2]/"scripts/cka-live-lab.py")
lab = module_from_spec(loader)
loader.loader.exec_module(lab)

RUN = "0c5afaf6-d861-4085-a4b9-a7d13f11231c"
NS_UID = "4d2d844d-3930-4a6b-8b09-75511bd53a17"


class WireHandler(BaseHTTPRequestHandler):
    protocol_version = "HTTP/1.1"
    def do_DELETE(self):
        if self.headers.get("Transfer-Encoding") == "chunked":
            chunks = []
            while True:
                size = int(self.rfile.readline().split(b";")[0].strip(), 16)
                if size == 0:
                    self.rfile.readline()
                    break
                chunks.append(self.rfile.read(size))
                self.rfile.readline()
            data = b"".join(chunks)
        else:
            data = self.rfile.read(int(self.headers.get("Content-Length", 0)))
        self.server.observed = (self.path, json.loads(data))
        self.send_response(200)
        self.send_header("Content-Length", "2")
        self.send_header("Connection", "close")
        self.end_headers()
        self.wfile.write(b"{}")

    def log_message(self, *args):
        pass


class TerminalTests(unittest.TestCase):
    def target(self):
        env = {"LAB_CONTEXT": "local-lab", "LAB_API_ENDPOINT": "https://127.0.0.1:6443",
               "LAB_APPROVED_RUN": RUN, "LAB_WITNESS_NAMESPACE": "policy-witness"}
        with patch.dict("os.environ", env):
            return lab.Target(RUN)

    def test_unapproved_run_cannot_invoke_any_subprocess(self):
        with patch.dict("os.environ", {}, clear=True), patch.object(subprocess, "run") as command:
            with self.assertRaises(lab.Blocked):
                lab.Target(RUN)
            command.assert_not_called()

    def test_pinned_render_and_tagged_resources(self):
        target = self.target()
        for key in lab.ROOTS:
            resource = target.desired(key,RUN)
            self.assertEqual(resource["metadata"]["namespace"],lab.NS)
            self.assertEqual(resource["metadata"]["annotations"][lab.OWNER],RUN)
        labels = target.desired("Deployment/report-api",RUN)["spec"]["template"]["metadata"]["labels"]
        self.assertEqual(labels[lab.OWNER],RUN)

    def test_bounded_uid_delete_reaches_wire(self):
        target = self.target()
        captured = []
        def delete(*args, data=None, **ignored):
            captured.append((args,json.loads(data)))
        # All other fixed names are absent. The verifier must send exactly one guarded delete.
        found = {"metadata":{"uid":RUN, "resourceVersion":"32"}}
        target.namespace_uid = NS_UID
        op = SimpleNamespace(resource_uids={"Pod/worker":RUN}, begin_cleanup=lambda:None)
        target.owned = lambda op,key,**kw: found if key=="Pod/worker" else None
        target.before_write = lambda: None
        target.identity = lambda: None
        target.get = lambda resource, name=None, **kw: None if name else {"items":[]}
        target.cli = delete
        result = target.cleanup(op)
        self.assertEqual(result["owned_objects_remaining"],0)
        self.assertEqual(len(captured),1)
        args, opts=captured[0]
        endpoint="/api/v1/namespaces/cloudforge-cka-demo/pods/worker"
        self.assertEqual(args,("delete","--raw",endpoint,"-f","-"))
        self.assertEqual(opts["preconditions"],{"uid":RUN,"resourceVersion":"32"})
        with HTTPServer(("127.0.0.1",0),WireHandler) as receiver:
            thread=Thread(target=receiver.serve_forever,daemon=True)
            thread.start()
            try:
                proc=subprocess.run([target.binary,"--server",f"http://127.0.0.1:{receiver.server_port}",
                                     "--kubeconfig=/dev/null",*args],input=json.dumps(opts),text=True,
                                    capture_output=True,timeout=8)
                self.assertEqual(proc.returncode,0,proc.stderr)
                self.assertEqual(receiver.observed,(endpoint,opts))
            finally:
                receiver.shutdown()
                thread.join()
