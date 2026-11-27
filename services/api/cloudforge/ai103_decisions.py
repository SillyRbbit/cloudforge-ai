"""Read-only coaching for the reviewed AI-103 course and its frozen learner evidence."""
from collections import Counter

from sqlalchemy import select

from . import criterion_practice, criterion_recheck_coach, enrolled_courses, followups, foundry_lab
from .catalog import answer_is_correct
from .models import (Attempt, Completion, CoursePosition, FoundryDelayedClaimCheck, FoundryDelayedClaimReview,
                     FoundryFreshClaimPractice, FoundryLabRun)


CLAIM_OBJECTIVE = "assess-response-grounding-and-relevance"
FORMS = {"check-plan", "check-gen", "check-vision", "check-text", "check-extract",
         "cumulative-check", "integrated-capstone"}
DELAYED_OUTCOMES = {"first_unassisted": "Your delayed claim recheck earned a fresh first unassisted pass",
                    "repeat": "Your delayed claim recheck earned a repeat practice pass",
                    "correction": "You corrected your delayed claim recheck after a miss"}


def _action(kind, title, reason, href, evidence=None, deadline=None):
    return dict(kind=kind, title=title, reason=reason, href=href, evidence_href=evidence, deadline_at=deadline)


def _scopes(domains, scope):
    from .main import APIError
    options = [dict(id="course", title="All five domains")]
    eligible = set()
    for key, domain in domains.items():
        options.append(dict(id=key, title=domain["title"]))
        for obj, title in domain["objectives"].items():
            options.append(dict(id=obj, title=title))
            if scope in ("course", key, obj):
                eligible.add(obj)
    if not eligible:
        raise APIError(404, "coach_scope", "This coaching area is unavailable in the enrolled course.")
    return options, eligible


def _reviews(db, enrollment_id, root, day):
    practice, review, check = FoundryFreshClaimPractice, FoundryDelayedClaimReview, FoundryDelayedClaimCheck
    # Review-local check numbers keep a later correction from closing another assignment.
    pairs = db.execute(select(practice, review).join(review, review.id == practice.id)
                       .where(practice.enrollment_id == enrollment_id, review.status.in_(("scheduled", "needs_repair", "completed")))
                       .order_by(review.scheduled_date, review.id)).all()
    checks = db.scalars(select(check).join(review, review.practice_id == check.practice_id)
                        .join(practice, practice.id == review.id).where(practice.enrollment_id == enrollment_id)
                        .order_by(check.number)).all()
    latest = {row.practice_id: row for row in checks}
    success = None
    independent = set()
    due = []
    rescheduled_miss = None
    for source, row in pairs:
        fresh = (f"{root}/attempts/{source.source_attempt_id}/coach/claims/{source.question_id}/{source.option_id}"
                 "/fresh-practice")
        href = fresh + "/delayed-review"
        last = latest.get(row.practice_id)
        exact = f"{href}/checks/{last.number}" if last else None
        if followups.available(row, day):
            if last and not last.correct:
                claim = row.snapshot["claim"].rstrip(".!?")
                reason = f'Your {row.scheduled_date} recheck is due and check {last.number} missed “{claim}”, so revisit its feedback.'
                action = _action("delayed_miss", "Review your delayed claim miss", reason, exact + "/coach", exact)
                due.append((row.scheduled_date, row.id, action))
                continue
            reason = f'Your claim review is due from {row.scheduled_date} after immediate correction {row.source_check_number}.'
            action = _action("due_review", "Open your due claim review", reason, href,
                             f"{fresh}/checks/{row.source_check_number}")
            due.append((row.scheduled_date, row.id, action))
            continue
        if row.status == "needs_repair" and last and not last.correct and rescheduled_miss is None:
            claim = row.snapshot["claim"].rstrip(".!?")
            reason = f'Check {last.number} missed “{claim}”, so you can read its feedback before the next check opens on {row.scheduled_date}.'
            rescheduled_miss = _action("delayed_miss", "Read your saved claim feedback", reason, exact, exact)
        if row.status == "completed" and last and last.correct:
            if last.outcome == "first_unassisted":
                independent.add(row.item_id)
            record = (last.checked_at, row.id, last.outcome, exact)
            if success is None or record[:2] > success[:2]:
                success = record
    return due, rescheduled_miss, success, independent


def _drafts(db, enrollment_id, attempts, root, eligible, at, scope):
    from .main import iso
    candidates = []
    for a in attempts:
        if a.status != "in_progress" or a.deadline_at <= at:
            continue
        href = f"{root}/attempts/{a.id}"
        title = a.snapshot[0].get("lesson_title", a.lesson_id) if a.snapshot else a.lesson_id
        deadline = iso(a.deadline_at)
        reason = f'Your unfinished assessment “{title}” has {len(a.responses)} saved responses and a deadline of {deadline}.'
        action = _action("resume_assessment", "Resume " + title, reason, href, href, deadline)
        objectives = {obj for item in a.snapshot for obj in item.get("objective_ids", [])}
        scoped = bool(objectives & eligible) and (
            scope == "course" or a.lesson_id not in ("cumulative-check", "integrated-capstone"))
        candidates.append((a.deadline_at, a.id, scoped, action))
    labs = db.scalars(select(FoundryLabRun).where(FoundryLabRun.enrollment_id == enrollment_id,
                      FoundryLabRun.status.in_(foundry_lab.ACTIVE), FoundryLabRun.deadline > at))
    for lab in labs:
        href = f"{root}/foundry-lab/{lab.id}"
        deadline = iso(lab.deadline)
        label = "local Foundry rehearsal" if lab.mode == "rehearsal" else "live Foundry lab"
        reason = f'Your unfinished {label} has {len(lab.answers)} of 2 recorded replies and a deadline of {deadline}.'
        action = _action("resume_lab", "Resume your " + label, reason, href, href, deadline)
        candidates.append((lab.deadline, lab.id, CLAIM_OBJECTIVE in eligible, action))
    candidates.sort(key=lambda c: c[:2])
    scoped = next((action for _, _, relevant, action in candidates if relevant), None)
    return scoped, scoped or (candidates[0][3] if candidates else None)


def _reading(db, enrollment_id, data, root, eligible, studied, scope):
    position = db.get(CoursePosition, enrollment_id)
    if not position or position.kind != "lesson" or position.target_id in studied:
        return None, None
    key = position.target_id
    if key not in data["lessons"]:
        return None, None
    title = data["lessons"][key]["title"]
    reading = _action("study_lesson", "Resume " + title, f'“{title}” is your saved, unfinished lesson.',
                      f"{root}/lessons/{key}")
    relevant = eligible.intersection(data["lesson_objectives"].get(key, []))
    if scope != "course" and key in ("cumulative-check", "integrated-capstone"):
        return None, reading
    return reading if relevant else None, reading


def _graded(attempts, eligible, data, root, studied, scope, deferred_findings=()):
    seen, submitted_forms = set(), set()
    counts = Counter()
    source = None
    miss = None
    title_by_objective = {k: text for domain in data["domains"].values() for k, text in domain["objectives"].items()}
    # The newest submitted observation for the same released criterion wins. Equal timestamps
    # use the attempt ID; ties within a submission use the original snapshot order.
    for a in attempts:
        if a.status != "submitted" or a.score is None:
            continue
        if a.lesson_id in FORMS:
            submitted_forms.add(a.lesson_id)
        for item in a.snapshot:
            objectives = [obj for obj in item.get("objective_ids", []) if obj in eligible]
            identity = (item["item_id"], item["item_revision"])
            if not objectives or identity in seen:
                continue
            seen.add(identity)
            if (a.id, item["id"]) in deferred_findings:
                continue
            evidence = f'{root}/attempts/{a.id}/findings/{item["id"]}'
            score = f"{a.score}/{len(a.snapshot)}"
            if answer_is_correct(a.responses, item):
                counts.update(objectives)
                if source is None:
                    source = (a.submitted_at, f'Your {item["lesson_title"]} result scored {score}', evidence)
                continue
            if miss is None:
                # Prefer the remediation lesson frozen with the submitted question.
                choices = [l["id"] for l in item.get("review_lessons", [])] + [a.lesson_id]
                target = next((k for k in choices if set(objectives).intersection(data["lesson_objectives"].get(k, []))), None)
                if target:
                    title = data["lessons"][target]["title"]
                    obj = title_by_objective[objectives[0]].rstrip(".!?")
                    if target in studied and studied[target] > a.submitted_at:
                        if scope != "course" and a.lesson_id in ("cumulative-check", "integrated-capstone"):
                            reason = f'You studied “{title}” after missing “{obj}” on your {score} check, so try the module’s scored practice.'
                            miss = _action("practice", "Practice " + title, reason, f"{root}/lessons/{target}", evidence)
                        else:
                            reason = f'You studied “{title}” after missing “{obj}” on your {score} check, so you can retry “{item["lesson_title"]}”.'
                            miss = _action("practice", "Retry " + item["lesson_title"], reason,
                                           f"{root}/lessons/{a.lesson_id}", evidence)
                    else:
                        reason = f'Your {score} result in “{item["lesson_title"]}” missed the criterion “{obj}”, so revisit “{title}”.'
                        miss = _action("review_lesson", "Review " + title, reason, f"{root}/lessons/{target}", evidence)
                    if a.lesson_id in FORMS:
                        miss["criterion_practice_href"] = evidence + "/criterion-practice/immediate"
    return miss, counts, submitted_forms, source


def _next(data, root, scope, eligible, studied, submitted_forms, counts, source, delayed):
    objectives = data["lesson_objectives"]
    domains = data["domains"]
    lessons = data["lessons"]
    study_order = [key for key in data["study_path"] if eligible.intersection(objectives.get(key, []))]
    if not study_order:
        # The retained grounding objective is taught outside the core fourteen lesson groups.
        study_order = [key for key in lessons if eligible.intersection(objectives.get(key, []))]
    candidates = []
    for order, key in enumerate(study_order):
        mapped = set(objectives.get(key, []))
        if key in ("cumulative-check", "integrated-capstone") and scope != "course":
            continue
        if (key in submitted_forms if key in FORMS else key in studied):
            continue
        practice = key in FORMS
        candidates.append((key, order, practice, mapped))
    if not candidates:
        if scope in eligible and not counts[scope]:
            # Some individual objectives appear on a module quiz only. Studying that
            # module is self-reported; offer its existing assessment before finishing.
            for key in study_order:
                if any(scope in data["questions"][q]["direct_objective_ids"] for q in data["groups"][key]):
                    title = lessons[key]["title"]
                    reason = f'You studied “{title}” and have no submitted finding for this objective, so try its scored practice.'
                    return _action("practice", "Practice " + title, reason, f"{root}/lessons/{key}")
        reason = ("You have studied the course lessons and submitted its domain checks, cumulative assessment and capstone."
                  if scope == "course" else "You have completed the mapped study activities for this area.")
        return _action("complete", "Review your course progress", reason, root + "/completion")

    def rank(candidate):
        key, order, _, mapped = candidate
        # The integrated forms follow the five domains. Respect the published order within each domain.
        relevant = [d for d in domains.values() if mapped.intersection(d["objectives"]) and eligible.intersection(d["objectives"])]
        coverage = min(sum(counts[obj] for obj in domain["objectives"]) for domain in relevant)
        return (key in ("cumulative-check", "integrated-capstone"), coverage, order)

    key, _, practice, _ = min(candidates, key=rank)
    title = lessons[key]["title"]
    basis, evidence = None, None
    if source:
        _, basis, evidence = source
    if delayed and (not source or delayed[0] >= source[0]):
        basis = DELAYED_OUTCOMES[delayed[2]]
        evidence = delayed[3]
    if basis:
        reason = f'{basis}, and “{title}” is the next remaining activity in the study order for the least-practised eligible area.'
    else:
        reason = f'“{title}” is your first remaining {"assessment" if practice else "lesson"} in the published study order for this area.'
    return _action("practice" if practice else "study_lesson", title, reason, f"{root}/lessons/{key}", evidence)


def decide(db, enrollment, scope, at, deferred=(), recheck=None):
    from .main import APIError
    if enrolled_courses.enrollment_identity(enrollment) != foundry_lab.EDITION or enrollment.package_revision != 3:
        raise APIError(404, "coach_unavailable", "This course coach requires AI-103 release 3.")
    foundry_lab.require_reviewed_release()
    data = enrolled_courses.load(foundry_lab.EDITION, enrollment.package_revision)
    scopes, eligible = _scopes(data["domains"], scope)
    root = f"#enrollments/{enrollment.id}"
    attempts = list(db.scalars(select(Attempt).where(Attempt.enrollment_id == enrollment.id)
                               .order_by(Attempt.submitted_at.desc().nulls_last(), Attempt.id.desc())))
    draft, unfinished = _drafts(db, enrollment.id, attempts, root, eligible, at, scope)
    studied = dict(db.execute(select(Completion.lesson_id, Completion.completed_at)
                              .where(Completion.enrollment_id == enrollment.id)).all())
    scoped_reading, reading = _reading(db, enrollment.id, data, root, eligible, studied, scope)
    review, delayed, independent = None, None, set()
    day = followups.today(at)
    due = []
    if CLAIM_OBJECTIVE in eligible:
        due, review, delayed, independent = _reviews(db, enrollment.id, root, day)
    criterion_reviews = criterion_practice.enrolled_reviews(db, enrollment.id, day, for_coach=True)
    after_recheck = criterion_recheck_coach.recommend(attempts, criterion_reviews, data, root, eligible, FORMS, deferred, recheck)
    for row in criterion_reviews:
        if row["objective_id"] in eligible and row["available"] and row["status"] in ("scheduled", "needs_repair"):
            action = _action("due_review", row["title"], row["reason"], row["href"], row["evidence_href"])
            due.append((row["scheduled_date"], row["id"], action))
    candidate = min((r for r in due if r[1] not in deferred), key=lambda r: r[:2], default=None)
    if candidate:
        review = candidate[2]
    chosen = review or (after_recheck if recheck else None) or draft or after_recheck
    if chosen is draft and draft and delayed:
        chosen = {**draft, "reason": f'{DELAYED_OUTCOMES[delayed[2]]}, and your unfinished activity is due by {draft["deadline_at"]}.',
                  "evidence_href": delayed[3]}
    if not chosen:
        deferred_findings = {(r["source_attempt_id"], r["question_id"]) for r in criterion_reviews
                             if r["id"] in deferred and r["available"]}
        miss, counts, submitted_forms, source = _graded(attempts, eligible, data, root, studied, scope, deferred_findings)
        counts[CLAIM_OBJECTIVE] += len(independent)
        chosen = miss or scoped_reading or _next(data, root, scope, eligible, studied, submitted_forms, counts, source, delayed)
    return dict(recommendation=chosen, unfinished=unfinished or reading, scopes=scopes,
                due_id=candidate[1] if candidate else None)
