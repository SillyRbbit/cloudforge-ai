"""Audit AI-103 release 3 against the pinned English outline and its installed assessment grouping rules."""
import argparse
from collections import defaultdict
import hashlib
from html import unescape
import json
from pathlib import Path
import re
import sys

ROOT = Path(__file__).resolve().parents[1]
EDITION = ROOT / "packages/certifications/microsoft/ai-103/2026-04-16"
REPORT = ROOT / "docs/AI103_COVERAGE.md"
sys.path.insert(0, str(ROOT / "services/api"))
from cloudforge.package_store import _read_bundle
from cloudforge.package_validation import validate_bundle

GUIDE = "https://learn.microsoft.com/en-us/credentials/certifications/resources/study-guides/ai-103"
REVISION = "f443a368528dc3b16b6496319af301ffd4b04bca"
OUTLINE_HASH = "ff4e277308bd852966a2a38ea147164bccc981e82041365a38c6b2fb7e79763a"
# Section anchors and ordinal counts independently extracted from the pinned English page.
DOMAINS = {
    "plan": ((25, 30), (
        ("choose-the-appropriate-foundry-services-for-generative-ai-and-agents", 4),
        ("set-up-ai-solutions-in-foundry", 4),
        ("manage-monitor-and-secure-ai-systems", 4),
        ("implement-responsible-ai-across-generative-ai-and-agentic-systems", 4),
    )),
    "gen": ((30, 35), (
        ("build-generative-applications-by-using-foundry", 6),
        ("build-agents-by-using-foundry", 6),
        ("optimize-and-operationalize-generative-ai-systems", 4),
    )),
    "vision": ((10, 15), (
        ("design-and-implement-image--and-video-generation-solutions", 5),
        ("design-and-implement-multimodal-understanding-workflows", 8),
        ("implement-responsible-ai-for-multimodal-content", 3),
    )),
    "text": ((10, 15), (
        ("apply-language-model-text-analysis", 4),
        ("implement-speech-solutions", 4),
    )),
    "extract": ((10, 15), (
        ("build-retrieval-and-grounding-pipelines", 5),
        ("extract-content-from-documents", 3),
    )),
}


def require(condition, message):
    if not condition:
        raise ValueError(message)


def verify_outline(path):
    html = path.read_text(encoding="utf-8")
    pin = re.search(r'<meta name="gitcommit" content="([^"]+)"', html)
    require(pin and f"/blob/{REVISION}/" in pin[1], "English outline source commit changed")
    start = html.index('<h3 id="plan-and-manage-an-azure-ai-solution-2530">')
    end = html.index('<h2 id="study-resources">', start)
    groups = []
    for anchor, body in re.findall(r'<h4 id="([^"]+)">[^<]+</h4>\s*<ul>(.*?)</ul>', html[start:end], re.S):
        bullets = [" ".join(unescape(re.sub(r"<[^>]+>", "", item)).split())
                   for item in re.findall(r"<li>(.*?)</li>", body, re.S)]
        groups.append([anchor, bullets])
    normalized = json.dumps(groups, ensure_ascii=False, separators=(",", ":")).encode()
    require(hashlib.sha256(normalized).hexdigest() == OUTLINE_HASH, "Official skills changed")
    require([(anchor, len(bullets)) for anchor, bullets in groups] ==
            [group for _, domain_groups in DOMAINS.values() for group in domain_groups], "Section layout changed")


def load_release(revision):
    descriptor, blobs = _read_bundle(EDITION / f"r{revision}")
    manifest, digest = validate_bundle(descriptor, blobs, {"microsoft": ["learn.microsoft.com"]})
    require((manifest["vendor_id"], manifest["certification_id"], manifest["exam_version"],
             manifest["package_revision"]) == ("microsoft", "ai-103", "2026-04-16", revision), "Wrong edition")
    return manifest, blobs, digest


def audit():
    manifest, blobs, digest = load_release(3)
    prior, _, _ = load_release(2)
    activities = manifest["activities"]
    for name, old in prior["activities"].items():
        require(activities.get(name) == old, f"Historical activity {name} changed")
    for source_id, old in prior["sources"].items():
        require(manifest["sources"].get(source_id) == old, f"Historical source {source_id} changed")
    require(any(s["url"] == GUIDE and s["revision"] == REVISION for s in manifest["sources"].values()),
            "Edition has no matching English outline")
    curriculum = manifest["curriculum"]["domains"]
    require(len(curriculum) == 5, "Expected five domains")
    by_objective = {obj: domain for domain in curriculum.values() for obj in domain["objectives"]}
    evidence = defaultdict(list)
    for key, activity in activities.items():
        if activity["kind"] == "question":
            # Portable attempts belong to the first prerequisite that is a lesson.
            lesson = next((p for p in activity["prerequisite_ids"] if activities[p]["kind"] == "lesson"), None)
            require(lesson, f"Unreachable assessment item {key}")
            evidence[lesson].append(key)

    study_path = manifest.get("study_path", [])
    source_groups = 0
    sections = []
    expected_set = {"assess-response-grounding-and-relevance"}
    domain_summary = []
    content = {k: json.loads(blobs[v["content_sha256"]]) for k, v in activities.items()}
    def link(key, label):
        blob = activities[key]["content_sha256"]
        safe_label = label.replace("|", "\\|")
        return f"[{safe_label}](../packages/certifications/microsoft/ai-103/2026-04-16/r3/blobs/{blob})"

    domains_by_prefix = {}
    for prefix, (weight, groups) in DOMAINS.items():
        domain = by_objective[f"{prefix}-01"]
        domains_by_prefix[prefix] = domain["title"]
        weight_range = domain["weight_percent_range"]
        require((weight_range["min"], weight_range["max"]) == weight, f"Wrong weight for {prefix}")
        sections.extend([f"## {domain['title']}", "",
                         "| Official source | Local objective | Lesson and worked example | Practice | Evidence after submission |",
                         "| --- | --- | --- | --- | --- |"])
        ordinal = 0
        for anchor, count in groups:
            source_groups += 1
            lesson = f"group-{source_groups:02d}"
            require(lesson in study_path and activities[lesson]["kind"] == "lesson" and content[lesson]["worked_example"].strip(),
                    f"Missing instruction or worked example in {lesson}")
            for bullet in range(1, count + 1):
                ordinal += 1
                obj = f"{prefix}-{ordinal:02d}"
                expected_set.add(obj)
                require(obj in domain["objectives"], f"Missing objective {obj}")
                question = f"apply-{obj}"
                require(obj in activities[lesson]["direct_objective_ids"], f"Missing lesson mapping for {obj}")
                require(question in evidence[lesson] and obj in activities[question]["direct_objective_ids"],
                        f"Missing local scored check for {obj}")
                sections.append(" | ".join(["", f"[Group {source_groups}, bullet {bullet}]({GUIDE}#{anchor})",
                    f"`{obj}` {domain['objectives'][obj]}", link(lesson, content[lesson]["title"]), link(question, question), "Server-scored scenario decision", ""]).strip())
        domain_summary.append((prefix, ordinal))
        sections.append("")
    require(set(by_objective) == expected_set, "Unaccounted objective or missing retained pilot mapping")

    forms = []
    for form in [f"check-{p}" for p in DOMAINS] + ["cumulative-check", "integrated-capstone"]:
        require(form in study_path and activities[form]["kind"] == "lesson" and evidence[form], f"Missing form {form}")
        for key in evidence[form]:
            question = activities[key]
            lessons = [p for p in question["prerequisite_ids"] if p.startswith("group-")]
            require(any(set(activities[lesson]["direct_objective_ids"]) & set(question["direct_objective_ids"])
                        for lesson in lessons), f"Missing linked remediation for {key}")
        tested = {obj.split("-", 1)[0] for key in evidence[form] for obj in activities[key]["direct_objective_ids"]}
        target = {form.removeprefix("check-")} if form.startswith("check-") else set(DOMAINS)
        require(target <= tested, f"Incomplete domain representation in {form}")
        forms.append(f"| {link(form, content[form]['title'])} | {len(evidence[form])} |")

    report = ["# AI-103 objective coverage", "",
              f"Release 3, canonical manifest SHA-256 `{digest}`. The English outline effective April 16, 2026 "
              f"contains 64 bullet-level objectives across 14 groups. Microsoft Learn identifies source commit `{REVISION}`. "
              f"[Official skills outline]({GUIDE}#skills-measured-as-of-april-16-2026)", "",
              "Each row links to original instruction, a worked example and a separately scored decision in a supplied scenario. "
              "A submitted practice result records the learner’s selected answer and server score. "
              "The retained grounded-answers pilot also addresses part of the generative domain. Its local objective is counted separately.", "",
              "| Domain | Objectives with instruction and scored practice |",
              "| --- | --- |", *[f"| {domains_by_prefix[p]} | {n}/{n} |" for p, n in domain_summary], "",
              "## Assessment forms", "", "| Form | Scored questions |", "| --- | ---: |", *forms, "",
              "These checks assess reasoning over deterministic local fixtures. Live proficiency requires separate evidence "
              "from an authorized Azure deployment and the resulting service observations.", "", *sections]
    return "\n".join(report), digest


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--source-html", type=Path, help="Optional downloaded English Microsoft Learn HTML to recheck")
    parser.add_argument("--write", action="store_true", help="Regenerate docs/AI103_COVERAGE.md from the reviewed bundle")
    args = parser.parse_args()
    if args.source_html:
        verify_outline(args.source_html)
    report, digest = audit()
    if args.write:
        REPORT.write_text(report, encoding="utf-8")
    else:
        require(REPORT.read_text(encoding="utf-8") == report, "Coverage report differs from the bundle")
    print(f"AI-103 R3 {digest}: 64 objectives, 14 groups, five domain checks, cumulative practice and capstone")


if __name__ == "__main__":
    try:
        main()
    except (ValueError, KeyError, OSError) as exc:
        sys.exit(f"AI-103 audit failed: {exc}")
