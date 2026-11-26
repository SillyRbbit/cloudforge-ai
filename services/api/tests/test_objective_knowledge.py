"""Frozen objective mappings and historical course forms, using disposable owners."""
import json
from time import time

from sqlalchemy import select
from sqlalchemy.orm import Session

from cloudforge.models import Attempt, User
from cloudforge.objective_knowledge import knowledge_items, knowledge_resume
from test_course_final import answers, saved, start, submit, valid_manifests


def test_quiz_counts_only_frozen_direct_items_and_resumes_without_settling(app, client):
    now = time()
    with Session(app.state.engine) as db:
        owner = db.scalar(select(User.id))
        questions = [
            {"id": "a", "objective_ids": ["storage-03"], "correct_option_id": "private",
             "item_revision": 2, "pack_revision": 2, "lesson_title": "Frozen title"},
            {"id": "b", "objective_ids": ["storage-03"], "correct_option_id": "private"},
            {"id": "c", "supporting_objective_ids": ["storage-03"], "correct_option_id": "private"},
            {"id": "d", "correct_option_id": "private"},
        ]
        for seq, name in enumerate(("legacy", "scored", "elapsed", "open")):
            closed = name in ("legacy", "scored")
            db.add(Attempt(id=name, owner_id=owner, lesson_id="historical", started_at=now - 60 + seq,
                           deadline_at=now + (300 if name == "open" else -10),
                           submitted_at=now - 40 if closed else None, status="submitted" if closed else "in_progress",
                           snapshot=questions[2:] if name == "legacy" else questions,
                           responses={i: "private" for i in "acd"}, score=3 if closed else None))
        db.commit()
        record, = knowledge_items(db, owner, "storage-03")
        assert record["outcome"].startswith("1/2 correct") and record["title"] == "Frozen title"
        assert record["href"] == "#history/scored/historical" and "Content pack 2" in record["versions"]
        assert "private" not in json.dumps(record)
        assert knowledge_resume(db, owner, "storage-03")["href"] == "#practice/historical/open"
        assert knowledge_resume(db, owner, "networking-02") is None
        assert db.get(Attempt, "elapsed").status == "in_progress"


def test_course_final_uses_scored_items_and_capstone_findings_independently(app, client):
    first = start(client)
    with Session(app.state.engine) as db:
        owner = db.scalar(select(User.id))
        assert knowledge_resume(db, owner, "networking-02")["href"].endswith(first["id"])
        assert knowledge_items(db, owner, "networking-02") == []
    done = submit(client, saved(client, first, responses=answers(app, first)))
    second = start(client, first["id"])
    submit(client, saved(client, second, manifests=valid_manifests(second["form_id"])))
    with Session(app.state.engine) as db:
        rows = knowledge_items(db, owner, "networking-02")
        entry = next(r for r in rows if r["id"] == "final-capstone:" + first["id"])
        assert entry["finding"] == "miss" and entry["at"] is None
        assert entry["resolved_by"]["href"] == "#course/final/" + second["id"]
        assert next(r for r in rows if r["id"] == "final-capstone:" + second["id"])["finding"] == "met"
        mapped = [q for q in done["review"] if q["objective_id"] == "networking-02"]
        if mapped:
            knowledge = next(r for r in rows if r["id"] == "final-knowledge:" + first["id"])
            assert knowledge["outcome"] == f"{len(mapped)}/{len(mapped)} correct"
        assert all(k not in json.dumps(rows) for k in ("correct_option_id", "manifests", "grader_binding"))
