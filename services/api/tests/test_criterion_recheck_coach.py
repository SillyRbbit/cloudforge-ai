"""Course and anchored projections over actual release-3 assessments and the 46 graded variants."""
from cloudforge import criterion_practice, followups, main
from cloudforge.ai103_decisions import FORMS
from test_ai103_coach import command as coach_command
from test_ai103_decisions import grade
from test_criterion_practice import command, course_path, finding, submitted
from test_foundry_claim_practice import ledger, quiz
from test_foundry_lab import base


def client_hash(api_url):
    return "#" + api_url.removeprefix("/v1/")


def source(client, course, exam, question):
    path = finding(course, exam, question)
    bank = criterion_practice.fixtures()["criteria"][question["item_id"]]
    view = command(client, path, {"revision": 0}, "start")
    view = command(client, path, view, "check", answer=bank["immediate"]["answer"])
    scheduled = command(client, path, view, "accept", scheduled_date=followups.today(main.now()))
    path += "?phase=delayed"
    return path, command(client, path, scheduled, "start"), bank["delayed"]


def view(client, course, anchor=None, scope="course"):
    params = {"scope": scope}
    if anchor is not None:
        params["recheck"] = anchor
    return client.get(course + "/coach", params=params).raise_for_status().json()


def test_all_23_delayed_first_passes_choose_distinct_eligible_criteria_then_finish(app, client, base):
    course = course_path(base)
    rows = []
    for form in sorted(FORMS):
        exam = submitted(client, course, form)
        for question in exam["questions"]:
            path, assigned, item = source(client, course, exam, question)
            answer = command(client, path, assigned, "check", answer=item["answer"])
            assert answer["checks"][0]["outcome"] == "first_unassisted"
            exact = client_hash(path.split("?")[0]) + "/delayed/checks/1"
            scoped = view(client, course, exact, answer["objective_id"])["recommendation"]
            assert scoped["evidence_href"] == exact and "fresh first unassisted" in scoped["reason"]
            assert scoped["href"] != exact and exam["lesson_title"] in scoped["reason"]
            rows.append((exact, question["item_id"], course + "/attempts/" + exam["id"]))
    assert len(rows) == len({q for _, q, _ in rows}) == 23
    before = ledger(app.state.engine)
    for exact, key, original in rows:
        projection = view(client, course, exact)
        action = projection["recommendation"]
        assert action["kind"] == "finish_recheck" and action["evidence_href"] == exact
        assert projection["dates"] == {} and "finish" in projection["date_reason"]
        assert "completed the course" not in action["reason"]
        assert client.get(original).json()["score"] == 0
    assert ledger(app.state.engine) == before
    # A later repeat on a second source preserves the independently passed
    # evidence for this same released criterion when ranking other targets.
    repeat_source, repeat_questions = grade(app, client, course, "check-vision", (0,))
    path, started, item = source(client, course, repeat_source, repeat_questions[0])
    repeated = command(client, path, started, "check", answer=item["answer"])
    assert repeated["checks"][0]["outcome"] == "repeat"
    unrelated = next(exact for exact, key, _ in rows if key == "check-plan-q01")
    assert view(client, course, unrelated)["recommendation"]["kind"] == "finish_recheck"


def test_exact_miss_hinted_correction_newer_miss_and_same_objective_other_form(app, client, base):
    course = course_path(base)
    form = "integrated-capstone"
    exam, items = grade(app, client, course, form, (2,))
    question = items[2]
    assert question["objective_ids"] == ["vision-11"]
    path, assigned, item = source(client, course, exam, question)
    without_query = path.split("?")[0]
    result_base = client_hash(without_query) + "/delayed/checks/"
    wrong = next(o["id"] for o in item["options"] if o["id"] != item["answer"])
    miss = command(client, path, assigned, "check", answer=wrong)
    first = result_base + "1"
    action = view(client, course, first)["recommendation"]
    assert action["href"] == action["evidence_href"] == first
    hinted = command(client, path, miss, "hint")
    corrected = command(client, path, hinted, "check", answer=item["answer"])
    second = result_base + "2"
    correction = view(client, course, second)["recommendation"]
    assert correction["href"] == correction["evidence_href"] == second and "correction with a hint" in correction["reason"]
    historical = view(client, course, first)["recommendation"]
    assert historical["evidence_href"] == first and historical["href"] == second
    assert "a miss" in historical["reason"] and "correction with a hint" in historical["reason"]
    same_objective, distinct_items = grade(app, client, course, "cumulative-check", (4,))
    assert distinct_items[4]["objective_ids"] == question["objective_ids"] and distinct_items[4]["item_id"] != question["item_id"]
    assert view(client, course, second)["recommendation"] == correction
    newer, newer_items = grade(app, client, course, form, (2,))
    newer_finding = finding(course, newer, newer_items[2]).removesuffix("/criterion-practice")
    for anchor in (None, first, second):
        now = view(client, course, anchor)["recommendation"]
        assert now["href"] == client_hash(newer_finding) and "newer" in now["reason"]
        assert now["evidence_href"] == (anchor or second)
    assert client.get(path).json() == corrected
    assert client.get(course + "/attempts/" + exam["id"]).json()["score"] == exam["score"]


def test_deferral_scope_foreign_anchor_deadline_and_read_only_projection(app, client, base):
    course = course_path(base)
    exam, questions = grade(app, client, course, "check-plan", (0,))
    path, assigned, item = source(client, course, exam, questions[0])
    wrong = next(o["id"] for o in item["options"] if o["id"] != item["answer"])
    command(client, path, assigned, "check", answer=wrong)
    exact = client_hash(path.split("?")[0]) + "/delayed/checks/1"
    draft = quiz(client, course, "check-gen")
    accepted = client.get(course + "/study-plan").json()
    scoped = view(client, course, exact)
    before = ledger(app.state.engine)
    for anchor, scope in [(exact, "text"), (exact + "00", "course"), (exact.replace("delayed","immediate"), "course"),
                          (exact.replace(course.split("/")[-1], "foreign"), "course")]:
        assert client.get(course + "/coach", params={"recheck": anchor, "scope": scope}).status_code == 404
    command_path = course + "/coach"
    assert client.post(command_path, json=coach_command(scoped, "defer")).status_code == 409
    assert client.post(command_path, params={"recheck": exact}, json=coach_command(scoped, "start")).status_code == 409
    assert ledger(app.state.engine) == before
    deferred = client.post(command_path, params={"recheck": exact}, json=coach_command(scoped, "defer")).raise_for_status().json()
    assert deferred["has_deferrals"] and not deferred["can_defer"]
    assert "criterion-practice" not in deferred["recommendation"]["href"]
    assert deferred["unfinished"]["deadline_at"] == draft["deadline_at"]
    assert client.get(course + "/study-plan").json() == accepted


def test_overlapping_sources_use_check_time_and_conservative_legacy_order(app, client, base):
    from datetime import date, timedelta
    from sqlalchemy import select
    from cloudforge.database import write_session
    from cloudforge.models import CriterionAssignment, CriterionPractice

    course = course_path(base)
    early, a = grade(app, client, course, "check-vision", (0,))
    late, b = grade(app, client, course, "check-vision", (0,))
    # A began from an older source but B's delayed variant is actually seen first.
    b_path, b_started, item = source(client, course, late, b[0])
    command(client, b_path, b_started, "check", answer=item["answer"])
    b_check = client_hash(b_path.split("?")[0]) + "/delayed/checks/1"
    a_path, a_started, _ = source(client, course, early, a[0])
    wrong = next(o["id"] for o in item["options"] if o["id"] != item["answer"])
    failed = command(client, a_path, a_started, "check", answer=wrong)
    tomorrow = (date.fromisoformat(followups.today(main.now())) + timedelta(days=1)).isoformat()
    command(client, a_path, failed, "reschedule", scheduled_date=tomorrow)
    a_check = client_hash(a_path.split("?")[0]) + "/delayed/checks/1"
    for anchor in (None, b_check):
        choice = view(client, course, anchor)["recommendation"]
        assert choice["href"] == a_check and choice["evidence_href"] == (anchor or a_check)
        assert "a miss" in choice["reason"]
    # Simulate the previously shipped JSON shape, preserving the original checks.
    with write_session(app.state.engine) as db:
        for row in db.scalars(select(CriterionAssignment).join(CriterionPractice).where(
                              CriterionPractice.enrollment_id == course.split("/")[-1])):
            row.checks = [{k: v for k, v in c.items() if k != "checked_at"} for c in row.checks]
    choice = view(client, course, a_check)["recommendation"]
    assert choice["href"] == b_check and choice["evidence_href"] == a_check
    assert "fresh first unassisted" in choice["reason"]


def test_hinted_pass_repeat_and_earlier_independent_evidence(app, client, base):
    course = course_path(base)
    first, questions = grade(app, client, course, "check-vision", (0,))
    path, started, item = source(client, course, first, questions[0])
    command(client, path, started, "check", answer=item["answer"])
    later, later_questions = grade(app, client, course, "check-vision", (0,))
    second, seen, _ = source(client, course, later, later_questions[0])
    hinted = command(client, second, seen, "hint")
    command(client, second, hinted, "check", answer=item["answer"])
    repeat = client_hash(second.split("?")[0]) + "/delayed/checks/1"
    assert "repeat pass with a hint" in view(client, course, repeat)["recommendation"]["reason"]
    same_scope = view(client, course, repeat, "vision-13")["recommendation"]
    assert same_scope["href"] == same_scope["evidence_href"] == repeat
    other, third_questions = grade(app, client, course, "check-plan", (0,))
    third, unexposed, third_item = source(client, course, other, third_questions[0])
    prompted = command(client, third, unexposed, "hint")
    command(client, third, prompted, "check", answer=third_item["answer"])
    assisted = client_hash(third.split("?")[0]) + "/delayed/checks/1"
    recommendation = view(client, course, assisted)["recommendation"]
    assert recommendation["href"] == recommendation["evidence_href"] == assisted
    assert "a hinted pass" in recommendation["reason"] and "unassisted" not in recommendation["reason"]


def test_all_23_exact_misses_hinted_corrections_and_newer_source_findings(client, base):
    course = course_path(base)
    verified = set()
    for form in sorted(FORMS):
        original = submitted(client, course, form)
        history = {}
        for question in original["questions"]:
            delayed, assigned, item = source(client, course, original, question)
            wrong = next(o["id"] for o in item["options"] if o["id"] != item["answer"])
            miss = command(client, delayed, assigned, "check", answer=wrong)
            root = client_hash(delayed.split("?")[0]) + "/delayed/checks/"
            first, second = root + "1", root + "2"
            exact = view(client, course, first)["recommendation"]
            assert exact["href"] == exact["evidence_href"] == first
            assert "miss" in exact["reason"] and miss["checks"][0]["explanation"] == item["explanation"]
            hinted = command(client, delayed, miss, "hint")
            fixed = command(client, delayed, hinted, "check", answer=item["answer"])
            feedback = view(client, course, second)["recommendation"]
            assert feedback["href"] == feedback["evidence_href"] == second
            assert "correction with a hint" in feedback["reason"]
            assert [(c["number"], c["outcome"], c["hint_used"]) for c in fixed["checks"]] == [
                (1, "incorrect", False), (2, "correction", True)]
            older = view(client, course, first)["recommendation"]
            assert older["evidence_href"] == first and older["href"] == second
            history[question["item_id"]] = first, second
        newer = submitted(client, course, form)
        for question in newer["questions"]:
            key = question["item_id"]
            target = client_hash(finding(course, newer, question).removesuffix("/criterion-practice"))
            for anchor in history[key]:
                action = view(client, course, anchor)["recommendation"]
                assert action["href"] == target and action["evidence_href"] == anchor
                assert "newer" in action["reason"] and action["kind"] == "review_finding"
            verified.add(key)
        assert client.get(course + "/attempts/" + original["id"]).raise_for_status().json()["score"] == 0
    assert verified == set(criterion_practice.fixtures()["criteria"]) and len(verified) == 23
