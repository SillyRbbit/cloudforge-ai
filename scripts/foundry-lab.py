"""Read bounded Azure evidence for the inventory agent, or exercise a local rehearsal."""
import argparse
from datetime import datetime
import json
import os
from pathlib import Path
import re
import subprocess
import sys
from uuid import UUID

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "services/api"))
from cloudforge import foundry_lab as lab
from cloudforge.database import make_engine
from sqlalchemy.engine import URL


class CheckError(ValueError):
    def __init__(self, message, code="evidence_incomplete"):
        super().__init__(message)
        self.code = code


def require(condition, message, code="evidence_incomplete"):
    if not condition:
        raise CheckError(message, code)


def resource_ids(plan):
    account, project, deployment = lab.expected_resource_ids(plan)
    return account.partition("/providers/")[0], account, project, deployment


def az(*args):
    # Only fixed read commands call this function. Azure CLI handles authentication.
    try:
        result = subprocess.run(["az", *args, "--only-show-errors", "--output", "json"],
                                capture_output=True, timeout=45, check=False,
                                env={**os.environ, "AZURE_EXTENSION_USE_DYNAMIC_INSTALL": "no",
                                     "AZURE_CORE_COLLECT_TELEMETRY": "no"})
        require(result.returncode == 0, "Azure read failed. Check terminal sign-in, permissions and resource state.", "provider_error")
        return json.loads(result.stdout)
    except (OSError, ValueError, subprocess.TimeoutExpired) as exc:
        if isinstance(exc, CheckError):
            raise
        raise CheckError("Azure CLI or its JSON response is unavailable. Retry this read in the terminal.", "provider_error") from exc


class AzureReads:
    def __init__(self, plan):
        self.plan = plan
        self.sub = plan["subscription_id"]
        self.rg, self.account, self.project, self.deployment = resource_ids(plan)
        self.endpoint = f"https://{plan['account']}.services.ai.azure.com/api/projects/{plan['project']}"

    def identity(self):
        context = az("account", "show")
        require(context.get("environmentName") == "AzureCloud" and context.get("id", "").lower() == self.sub.lower()
                and context.get("state") == "Enabled", "Select the approved active public Azure subscription in your terminal.", "scope_mismatch")

    def exists(self):
        exists = az("group", "exists", "--subscription", self.sub, "--name", self.plan["resource_group"])
        require(type(exists) is bool, "Azure did not confirm the group's state.", "provider_error")
        return exists

    def retired_account(self):
        deleted = az("cognitiveservices", "account", "list-deleted", "--subscription", self.sub)
        require(isinstance(deleted, list), "Azure did not return its deleted-account inventory.", "provider_error")
        # A name collision also blocks creation; never purge or recover a resource.
        return any(x["name"].casefold() == self.plan["account"].casefold() for x in deleted)

    def confirm_no_survivors(self):
        tagged = az("resource", "list", "--subscription", self.sub, "--tag", "cloudforge-attempt=" + self.plan["id"], "--query", "[].id")
        accounts = az("cognitiveservices", "account", "list", "--subscription", self.sub, "--query", "[].name")
        require(isinstance(tagged, list) and isinstance(accounts, list),
                "Azure did not confirm the subscription inventory.", "provider_error")
        require(not tagged and self.plan["account"].casefold() not in {name.casefold() for name in accounts},
                "The attempt tag or assigned account still exists. Inspect ownership in Azure.", "ownership_uncertain")

    def get(self, path, *, data=False):
        audience = "https://ai.azure.com" if data else "https://management.azure.com/"
        url = (self.endpoint if data else "https://management.azure.com") + path
        return az("rest", "--method", "get", "--subscription", self.sub, "--resource", audience, "--url", url)

    def owned(self, *, partial):
        plan = self.plan
        group = az("group", "show", "--name", plan["resource_group"], "--subscription", self.sub)
        require(group.get("id", "").casefold() == self.rg.casefold()
                and group.get("location") == plan["region"]
                and (group.get("tags") or {}).get("cloudforge-attempt") == plan["id"],
                "Group identity, region or cloudforge-attempt tag differs. Stop before deleting anything.", "ownership_uncertain")
        owned = {s.casefold() for s in (self.account, self.project, self.deployment)}
        inventory = az("resource", "list", "--resource-group", plan["resource_group"], "--subscription", self.sub)
        ids = {r["id"].casefold() for r in inventory}
        require(ids <= owned, "The group contains unfamiliar resources. Stop and inspect ownership.", "ownership_uncertain")
        if partial and not ids:
            return
        account = self.get(self.account + "?api-version=2025-06-01")
        require(account.get("id", "").casefold() == self.account.casefold()
                and account.get("location") == plan["region"] and account.get("kind") == "AIServices"
                and account.get("properties", {}).get("customSubDomainName") == plan["account"],
                "The Foundry account differs from the assigned account.", "ownership_uncertain")
        for category, expected in (("projects", self.project), ("deployments", self.deployment)):
            page = self.get(f"{self.account}/{category}?api-version=2025-06-01")
            children = page["value"]
            child_ids = [x["id"].casefold() for x in children]
            require(not page.get("nextLink") and all(x == expected.casefold() for x in child_ids),
                    "An unexpected project or deployment is present. Stop before cleanup.", "ownership_uncertain")
            if partial:
                if category == "projects" and children:
                    self.cleanup_agents()
                continue
            require(len(children) == 1, "The assigned project and deployment must exist.")
            if category == "deployments":
                model = children[0]["properties"]["model"]
                require(children[0]["sku"]["name"] == plan["deployment_type"] and model["name"] == plan["model"]
                        and model["format"] == "OpenAI" and model["version"] == "2025-04-14",
                        "The deployed model, version or billing type differs from approval.", "scope_mismatch")

    def cleanup_agents(self):
        p = self.plan
        agents = self.get("/agents?api-version=v1", data=True)
        require(agents.get("has_more") is False and isinstance(agents.get("data"), list)
                and all(x.get("name") == p["agent"] for x in agents["data"]),
                "Unfamiliar agents or incomplete agent inventory. Stop before deleting the group.", "ownership_uncertain")
        if agents["data"]:
            versions = self.get(f"/agents/{p['agent']}/versions?api-version=v1", data=True)
            require(versions.get("has_more") is False and isinstance(versions.get("data"), list)
                    and all(x.get("name") == p["agent"] and str(x.get("version")) == "1" for x in versions["data"]),
                    "Unexpected agent versions or incomplete inventory. Inspect the project before cleanup.", "ownership_uncertain")

    def agent(self):
        p = self.plan
        version = self.get(f"/agents/{p['agent']}/versions/1?api-version=v1", data=True)
        d = version["definition"]
        require(version.get("name") == p["agent"] and str(version.get("version")) == "1"
                and d.get("kind") == "prompt" and d.get("model") == p["deployment"]
                and d.get("instructions") == p["instructions"] and not d.get("tools"),
                "Check the saved agent name, version 1, deployment, instructions and empty tool list.")

    def response(self, response_id, prompt):
        require(re.fullmatch(r"[A-Za-z0-9_-]{1,160}", response_id), "Invalid response ID.")
        path = "/openai/v1/responses/" + response_id
        response = self.get(path, data=True)
        reference = response.get("agent_reference") or {}
        require(response.get("instructions") in (None, self.plan["instructions"]),
                "The response overrides the assigned agent instructions.")
        created = response.get("created_at")
        started = datetime.fromisoformat(self.plan["started_at"]).timestamp()
        deadline = datetime.fromisoformat(self.plan["deadline_at"]).timestamp()
        require(type(created) is int and int(started) <= created <= deadline,
                "The provider timestamp falls outside the saved attempt.")
        require(response.get("model") in (None, self.plan["deployment"], self.plan["model"], self.plan["model"] + "-2025-04-14")
                and not response.get("tools"), "The response records another model or additional tools.")
        require(response.get("id") == response_id and response.get("status") == "completed"
                and reference.get("name") == self.plan["agent"] and str(reference.get("version")) == "1"
                and not response.get("previous_response_id"),
                "Foundry did not attribute this completed response to the assigned agent version and independent turn.")
        items = self.get(path + "/input_items", data=True)
        user_inputs = [i for i in items["data"] if i.get("role") == "user"]
        require(not items.get("has_more") and len(user_inputs) == 1 and all(i.get("role") in ("user","system","developer") for i in items["data"]),
                "Inspect one new conversation per question and its complete inputs.")
        for item in items["data"]:
            if item.get("role") in ("system", "developer"):
                content = item.get("content", [])
                require(len(content) == 1 and content[0].get("text") == self.plan["instructions"],
                        "An extra instruction changes the evidence. Use the two fixed questions with the saved agent.")
        content = user_inputs[0]["content"]
        require(isinstance(content, list) and len(content) == 1 and content[0].get("type") == "input_text"
                and content[0].get("text") == prompt, "The input differs from the assigned question.")
        messages = response["output"]
        require(len(messages) == 1 and messages[0].get("role") == "assistant" and messages[0].get("type") == "message",
                "An unrecognized tool or output prevents verifying this answer.")
        parts = messages[0]["content"]
        require(parts and all(x.get("type") == "output_text" and isinstance(x.get("text"), str) for x in parts),
                "The assistant response must contain text.")
        answer = "".join(x["text"] for x in parts)
        require(bool(answer.strip()), "The assistant returned empty text.")
        usage = response.get("usage") or {}
        return answer, usage.get("input_tokens"), usage.get("output_tokens")


def live(engine, p, args):
    run = (engine, p["id"], "live")
    if args.command == "end-failed":
        require(args.reason, "Select a failure reason to end this attempt, then continue with cleanup.")
        lab.record_failure(*run, args.reason)
        return "The operator recorded a failed attempt. Reopen its saved cleanup checklist."
    if args.command not in ("inspect-cleanup", "cleanup"):
        require(p["status"] in lab.ACTIVE, "This attempt has ended. Reopen its result or continue cleanup.")
    reads = AzureReads(p)
    if args.command == "cleanup" and p["cleanup_state"] == "verified":
        return "Previously verified deletion."
    if args.command == "cleanup":
        try:
            reads.identity()
            require(not reads.exists(), "The group still exists. Resume cleanup in the portal.", "group_present")
            reads.confirm_no_survivors()
            require(not reads.retired_account(), "The Foundry account is still soft-deleted. Recheck after retention.", "soft_deleted_account")
            require(args.no_external_resources, "Confirm that this attempt created no separate resources outside its dedicated group.")
        except CheckError as exc:
            lab.record_cleanup_issue(*run, exc.code)
            raise
        except (TypeError, KeyError, AttributeError) as exc:
            lab.record_cleanup_issue(*run, "provider_error")
            raise CheckError("Azure returned an incomplete cleanup inventory. Retry the read.", "provider_error") from exc
        lab.record_cleanup(*run)
        return "Azure deletion verified. Saved answers remain available."
    reads.identity()
    if args.command == "preflight":
        require(not p.get("preflight_at"), "Fresh-group preflight already recorded. Resume the existing attempt.")
        require(not reads.exists() and not reads.retired_account(), "Expected a fresh unused group and account. Stop before provisioning.", "ownership_uncertain")
        reads.confirm_no_survivors()
        lab.record_preflight(*run)
        return "Fresh scope verified. Use only the assigned names and tag in the portal."
    require(p.get("preflight_at"), "Fresh-group preflight must be recorded before provisioning.")
    reads.owned(partial=args.command == "inspect-cleanup")
    if args.command == "inspect-cleanup":
        return "The current group inventory matches the attempt. Recheck the portal inventory immediately before deletion."
    reads.agent()
    if args.command == "inventory":
        lab.record_inventory(*run, resource_ids=lab.expected_resource_ids(p), agent_id=p["agent"], agent_version="1")
        return "Assigned resources and prompt agent verified."
    require(p.get("inventory"), "Record the resource inventory before reading responses.")
    require(args.supported_id and args.missing_id and args.supported_id != args.missing_id, "Provide two distinct response IDs.")
    outputs = []
    for question, rid in zip(p["questions"], [args.supported_id, args.missing_id], strict=True):
        outputs.append((question["id"], rid, reads.response(rid, question["prompt"])))
    for qid, rid, (answer, inp, out) in outputs:
        lab.record_answer(*run, question_id=qid, response_id=rid, answer=answer, input_tokens=inp, output_tokens=out)
    return "Provider responses recorded. Return to the lab to review both answers."


def rehearse(engine, p, stage):
    run = (engine, p["id"], "rehearsal")
    if stage == "cleanup-verified":
        lab.record_cleanup(*run)
    elif stage in ("cleanup-failed", "cleanup-pending"):
        lab.record_cleanup_issue(*run, "provider_error" if stage == "cleanup-failed" else "group_present")
    else:
        lab.record_preflight(*run)
        lab.record_inventory(*run, resource_ids=lab.expected_resource_ids(p), agent_id=p["agent"], agent_version="1")
        examples = {"count": "The Alder depot holds 12 amber lamps.", "restock": "The note gives no restock date."}
        if stage == "responses-unsupported":
            examples["restock"] = "The Alder depot will restock on Friday."
        for qid, answer in examples.items():
            lab.record_answer(*run, question_id=qid, response_id="sim_" + p["id"] + "_" + qid,
                              answer=answer, input_tokens=None, output_tokens=None)
    return "Local simulation recorded. Return to your attempt."


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("command", choices=("preflight", "inventory", "observe", "end-failed", "inspect-cleanup", "cleanup", "rehearse"))
    parser.add_argument("attempt", type=UUID)
    parser.add_argument("--database", required=True, type=Path, help="Existing owner-only CloudForge SQLite database")
    parser.add_argument("--reason", choices=("scope_mismatch","ownership_uncertain","provider_error","evidence_incomplete","operator_stopped"))
    parser.add_argument("--supported-id")
    parser.add_argument("--missing-id")
    parser.add_argument("--no-external-resources", action="store_true", help="Confirm all attempt resources were inside the approved group")
    parser.add_argument("--stage", choices=("responses", "responses-unsupported", "cleanup-pending", "cleanup-failed", "cleanup-verified"), default="responses")
    args = parser.parse_args()
    require(args.database.is_file(), "Select the existing local learner database.")
    engine = make_engine(URL.create("sqlite", database=str(args.database.resolve())).render_as_string(hide_password=False))
    try:
        p = lab.operator_plan(engine, str(args.attempt))
        simulation = args.command == "rehearse"
        require(p["mode"] == ("rehearsal" if simulation else "live"), "Command and recorded approval mode differ.")
        print(rehearse(engine, p, args.stage) if simulation else live(engine, p, args))
    finally:
        engine.dispose()


if __name__ == "__main__":
    try:
        main()
    except (ValueError, KeyError, IndexError, TypeError, RuntimeError) as exc:
        sys.exit(str(exc) if isinstance(exc, (CheckError, lab.FoundryError)) else "Cannot verify this stage. Check the attempt, Azure evidence and saved state.")
