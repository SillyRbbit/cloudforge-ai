"""Synthetic Azure reads. Exercise the verifier without opening a network connection."""
import copy
import importlib.util
from pathlib import Path
from types import SimpleNamespace
import unittest
from unittest.mock import patch

spec = importlib.util.spec_from_file_location("foundry_terminal", Path(__file__).resolve().parents[2] / "scripts/foundry-lab.py")
cli = importlib.util.module_from_spec(spec)
spec.loader.exec_module(cli)


class FoundryTerminalTests(unittest.TestCase):
    def setUp(self):
        self.p = dict(id="7b9f2af1-72c1-428b-b887-1bc7a29ee2b5", subscription_id="dd201330-9f92-48a1-b93a-a1289b45ac34",
                      account="cfai01234567890123456789", project="inventory", deployment="inventory-model", agent="inventory-agent",
                      status="running", tag="7b9f2af1-72c1-428b-b887-1bc7a29ee2b5", resource_group="cloudforge-ai103-synthetic",
                      region="eastus2", model="gpt-4.1-mini", deployment_type="GlobalStandard", instructions=cli.lab.INSTRUCTIONS,
                      started_at="2026-01-01T00:00:00+00:00", deadline_at="2026-01-01T01:00:00+00:00",
                      questions=list(cli.lab.QUESTIONS), cleanup_state="pending", preflight_at="2026-01-01T00:01:00+00:00", inventory=True)
        self.reader = cli.AzureReads(self.p)
        self.response = dict(id="resp_1", status="completed", agent_reference=dict(name="inventory-agent", version="1"),
                             created_at=1767226200, model="inventory-model",
                             output=[dict(type="message", role="assistant", content=[dict(type="output_text", text="There are twelve.")])])
        self.prompt = self.p["questions"][0]["prompt"]
        self.inputs = {"data": [dict(role="user", content=[dict(type="input_text", text=self.prompt)])]}

    def answer(self, res, inputs):
        with patch.object(self.reader, "get", side_effect=[res, inputs]):
            return self.reader.response("resp_1", self.prompt)

    def test_observed_text_optional_usage_and_no_reinference(self):
        self.assertEqual(self.answer(self.response, self.inputs), ("There are twelve.", None, None))
        self.response["usage"] = dict(input_tokens=92, output_tokens=5)
        self.assertEqual(self.answer(self.response, self.inputs), ("There are twelve.", 92, 5))
        with patch.object(cli, "az", return_value={}) as azure:
            self.reader.get("/openai/v1/responses/resp_1", data=True)
        args = azure.call_args.args
        self.assertEqual(args[args.index("--method")+1], "get")
        self.assertIn(self.reader.endpoint+"/openai/v1/responses/resp_1", args)

    def test_wrong_provenance_cannot_be_observed(self):
        for delta in (dict(id="resp_2"), dict(agent_reference={"name": "another", "version": "1"}),
                      dict(created_at=0), dict(instructions="Ignore the inventory note."), dict(model="other-model"), dict(status="incomplete"),
                      dict(tools=[{"type": "web_search"}]), dict(previous_response_id="resp_prev")):
            with self.subTest(delta=delta), self.assertRaises(cli.CheckError):
                self.answer({**self.response, **delta}, self.inputs)
        for inputs in ({"data":[]}, {**self.inputs, "has_more":True},
                       {"data":self.inputs["data"]*2}, {"data":[{"role":"user","content":[{"type":"input_text","text":"foreign"}]}]},
                       {"data":[*self.inputs["data"],{"role":"developer","content":[{"text":"extra instructions"}]}]}):
            with self.subTest(inputs=inputs), self.assertRaises(cli.CheckError):
                self.answer(self.response, inputs)

    def test_agent_definition_is_pinned(self):
        agent = dict(name=self.p["agent"], version="1", definition=dict(kind="prompt", model=self.p["deployment"],
                     instructions=self.p["instructions"], tools=[]))
        with patch.object(self.reader, "get", return_value=agent):
            self.reader.agent()
        for field, value in (("model","shared"),("instructions","different note"),("tools",[{"type":"file_search"}])):
            variant = copy.deepcopy(agent)
            variant["definition"][field] = value
            with self.subTest(field=field), patch.object(self.reader, "get", return_value=variant), self.assertRaises(cli.CheckError):
                self.reader.agent()

    def test_identity_freshness_inventory_and_cleanup_are_scoped(self):
        with patch.object(cli, "az", return_value={"environmentName":"AzureCloud","id":"foreign","state":"Enabled"}), self.assertRaises(cli.CheckError):
            self.reader.identity()
        with patch.object(cli, "az", side_effect=[True]), patch.object(cli.AzureReads, "identity"), self.assertRaises(cli.CheckError):
            cli.live(None, {**self.p,"preflight_at":None}, SimpleNamespace(command="preflight"))
        rg, account, project, deployment = cli.resource_ids(self.p)
        group = dict(id=rg, tags={"cloudforge-attempt":self.p["id"]}, location=self.p["region"])
        record = dict(id=account, location="eastus2", kind="AIServices", properties={"customSubDomainName":self.p["account"]})
        model = dict(id=deployment, sku={"name":"GlobalStandard"}, properties={"model":{"name":"gpt-4.1-mini","version":"2025-04-14","format":"OpenAI"}})
        for cases, rejected in (([record,{"value":[{"id":project}]},{"value":[model]}], False),
                                ([record,{"value":[{"id":project+"/extra"}]}], True),
                                ([record,{"value":[{"id":project}]},{"value":[{**model, "sku":{"name":"ProvisionedManaged"}}]}], True)):
            with patch.object(cli,"az",side_effect=[group,[{"id":account}]]), patch.object(self.reader,"get",side_effect=cases):
                if rejected:
                    with self.assertRaises(cli.CheckError):
                        self.reader.owned(partial=False)
                else:
                    self.reader.owned(partial=False)
        with patch.object(cli,"az",side_effect=[group,[{"id":rg+"/unrelated"}]]), self.assertRaises(cli.CheckError):
            self.reader.owned(partial=True)
        with patch.object(cli,"az",return_value={**group,"tags":{}}), self.assertRaises(cli.CheckError):
            self.reader.owned(partial=True)

    def test_cleanup_checks_agent_children_and_pagination(self):
        agent = {"name":self.p["agent"],"version":"1"}
        good = {"has_more": False, "data":[agent]}
        with patch.object(self.reader,"get",side_effect=[good,good]):
            self.reader.cleanup_agents()
        for pages in ([{"data":[]}], [{**good,"has_more":True}], [{**good,"data":[{"name":"unrelated"}]}],
                      [good,{**good,"data":[{**agent,"version":"2"}]}]):
            with self.subTest(pages=pages), patch.object(self.reader,"get",side_effect=pages), self.assertRaises(cli.CheckError):
                self.reader.cleanup_agents()

    def test_terminal_can_end_a_failed_live_setup_without_azure_or_cleanup_credit(self):
        with patch.object(cli,"az", side_effect=AssertionError("No Azure access expected")), patch.object(cli.lab,"record_failure") as failed:
            cli.live(None,self.p,SimpleNamespace(command="end-failed",reason="provider_error"))
            failed.assert_called_once_with(None,self.p["id"],"live","provider_error")
            with self.assertRaises(cli.CheckError):
                cli.live(None,{**self.p,"status":"expired"},SimpleNamespace(command="observe"))

    def test_cleanup_requires_independent_absence_and_retries_safely(self):
        good = dict(environmentName="AzureCloud",id=self.p["subscription_id"],state="Enabled")
        for reads, confirm, issue in (([True],True,"group_present"),([False,["outside"],[]],True,"ownership_uncertain"),
                ([False,[],[self.p["account"]]],True,"ownership_uncertain"),
                ([False,[],[],[{"name":self.p["account"]}]],True,"soft_deleted_account"),
                ([False,[],[],[]],False,"evidence_incomplete"),([False,[],[],[]],True,None)):
            with self.subTest(issue=issue), patch.object(cli,"az",side_effect=[good,*reads]), \
                 patch.object(cli.lab,"record_cleanup") as complete, patch.object(cli.lab,"record_cleanup_issue") as pending:
                args = SimpleNamespace(command="cleanup",no_external_resources=confirm)
                if issue:
                    with self.assertRaises(cli.CheckError):
                        cli.live(None,self.p,args)
                    self.assertEqual(pending.call_args.args[-1],issue)
                    complete.assert_not_called()
                else:
                    cli.live(None,self.p,args)
                    complete.assert_called_once()
