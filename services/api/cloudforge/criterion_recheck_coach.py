"""Recommendations from enrolled assessment findings and numbered delayed checks."""
from dataclasses import dataclass

from .catalog import answer_is_correct
from .models import Attempt


@dataclass(frozen=True)
class Finding:
    attempt: Attempt
    item: dict
    root: str
    skill: str

    @property
    def identity(self):
        return self.item["item_id"], self.item["item_revision"]

    @property
    def href(self):
        return f'{self.root}/attempts/{self.attempt.id}/findings/{self.item["id"]}'

    @property
    def order(self):
        return self.attempt.submitted_at, self.attempt.submitted_at, self.attempt.id, 0

    def check_order(self, check):
        # Historical checks without a timestamp use the source submission as a lower bound.
        _, submitted, attempt_id, _ = self.order
        timestamp = check.get("checked_at")
        return timestamp if timestamp is not None else submitted, submitted, attempt_id, check["number"]

    @property
    def missed(self):
        return not answer_is_correct(self.attempt.responses, self.item)


@dataclass(frozen=True)
class Recheck:
    finding: Finding
    check: dict
    deferred: bool

    @property
    def href(self):
        return f'{self.finding.href}/criterion-practice/delayed/checks/{self.check["number"]}'

    @property
    def order(self):
        return self.finding.check_order(self.check)

    @property
    def missed(self):
        return self.check["outcome"] == "incorrect"

    @property
    def description(self):
        outcome = {"incorrect": "a miss", "first_unassisted": "a fresh first unassisted pass",
                   "correction": "a correction", "assisted": "a hinted pass", "repeat": "a repeat pass"}[self.check["outcome"]]
        if self.check["hint_used"] and self.check["outcome"] != "assisted":
            outcome += " with a hint"
        return f'Check {self.check["number"]} on “{self.finding.skill}” in {self.finding.item["lesson_title"]} recorded {outcome}'


def _evidence(attempts, reviews, root, eligible, forms, deferred, skills):
    rows = {(r["source_attempt_id"], r["question_id"]): r for r in reviews}
    latest = {}
    checks = {}
    independent = set()
    deferred_sources = set()
    practiced = set()
    for attempt in attempts:
        if attempt.status != "submitted" or attempt.score is None or attempt.lesson_id not in forms:
            continue
        for item in attempt.snapshot:
            if not eligible.intersection(item["objective_ids"]):
                continue
            finding = Finding(attempt, item, root, skills[item["objective_ids"][0]])
            row = rows.get((attempt.id, item["id"]))
            current = finding
            if row:
                practiced.add(finding.href)  # Every projected row has a successful immediate check.
                pending_deferral = row["id"] in deferred and row["status"] in ("scheduled", "needs_repair")
                if pending_deferral:
                    deferred_sources.add(finding.href)
                for check in row["checks"]:
                    current = Recheck(finding, check, pending_deferral)
                    checks[current.href] = current
                    if check["outcome"] == "first_unassisted":
                        independent.add(finding.identity)
            previous = latest.get(finding.identity)
            if previous is None or current.order > previous.order:
                latest[finding.identity] = current
    return latest, checks, independent, deferred_sources, practiced


def _another(data, root, forms, eligible, skills, basis, latest, independent, deferred_sources, practiced):
    from .ai103_decisions import _action
    choices = []
    for form in data["study_path"]:
        if form not in forms:
            continue
        for key in data["groups"][form]:
            item = data["questions"][key]
            identity = key, item["revision"]
            if identity == basis.finding.identity or not eligible.intersection(item["direct_objective_ids"]):
                continue
            observation = latest.get(identity)
            finding = observation.finding if isinstance(observation, Recheck) else observation
            if finding and finding.href in deferred_sources:
                continue
            missing = observation and observation.missed
            if identity in independent and not missing:
                continue
            # Unresolved feedback, an unresolved original finding, an unassessed
            # criterion, then other assessed criteria without an independent pass.
            priority = (0 if isinstance(observation, Recheck) else 1) if missing else (3 if observation else 2)
            choices.append((priority, item, form, observation))
    basis_text = basis.description
    if not choices:
        return _action("finish_recheck", "Finish this recheck",
                       f'{basis_text}, and you can finish this recheck here.', root, basis.href)
    priority, item, form, observation = min(choices, key=lambda choice: choice[0])
    skill = skills[item["direct_objective_ids"][0]]
    if priority == 0:
        return _action("review_recheck", "Open the missed recheck feedback",
                       f'{basis_text}, and “{skill}” has a delayed miss to revisit.', observation.href, basis.href)
    if priority == 1 and observation.href not in practiced:
        return _action("practice", "Practice " + skill,
                       f'{basis_text}, and “{skill}” has an unresolved miss in {observation.item["lesson_title"]}.',
                       observation.href + "/criterion-practice/immediate", basis.href)
    lesson = next((p for p in item["prerequisite_ids"] if p in data["lessons"] and p != form), form)
    return _action("study_lesson", "Review " + data["lessons"][lesson]["title"],
                   f'{basis_text}, and the {data["lessons"][form]["title"]} criterion “{skill}” has no fresh unassisted recheck on record.',
                   f"{root}/lessons/{lesson}", basis.href)


def recommend(attempts, reviews, data, root, eligible, forms, deferred, anchor):
    from .ai103_decisions import _action
    from .main import APIError
    if anchor is None and not any(r["checks"] and r["objective_id"] in eligible for r in reviews):
        return None
    skills = {k: title.rstrip(".") for d in data["domains"].values() for k, title in d["objectives"].items()}
    latest, checks, independent, deferred_sources, practiced = _evidence(attempts, reviews, root, eligible, forms, deferred, skills)
    if anchor is not None:
        basis = checks.get(anchor)
        if basis is None:
            raise APIError(404, "recheck_not_found", "This numbered recheck is unavailable in the selected coaching scope.")
    else:
        available = [c for c in checks.values() if not c.deferred]
        if not available:
            return None
        unresolved = [c for c in available if c.missed and latest[c.finding.identity] is c]
        basis = max(unresolved or available, key=lambda c: c.order)

    current = latest[basis.finding.identity]
    if anchor is None:
        # On the course overview, also consider newer original misses from another
        # eligible criterion. A due review was considered before this recommendation.
        newer = [e for e in latest.values() if isinstance(e, Finding) and e.missed and
                 e.order > basis.order and e.href not in deferred_sources]
        if newer:
            current = max(newer, key=lambda e: e.order)
    if isinstance(current, Finding):
        if current.missed and current.href not in deferred_sources:
            return _action("review_finding", "Open the newer missed finding",
                           f'{basis.description}, and your newer {current.attempt.score}/{len(current.attempt.snapshot)} assessment missed “{current.skill}”.',
                           current.href, basis.href)
    elif not current.deferred:
        if current.href != basis.href:
            return _action("review_recheck", "Open the later recheck feedback",
                           f'{basis.description}, and the later {current.description[0].lower() + current.description[1:]}.',
                           current.href, basis.href)
        if current.check["outcome"] != "first_unassisted":
            return _action("review_recheck", "Review your saved recheck feedback",
                           f'{basis.description}, so revisit the feedback on that exact answer.', current.href, basis.href)
    return _another(data, root, forms, eligible, skills, basis, latest, independent, deferred_sources, practiced)
