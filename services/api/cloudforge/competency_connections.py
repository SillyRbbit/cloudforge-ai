"""Reviewed cross-course practice suggestions. Reads never award or transfer credit."""
import hashlib
import json
from pathlib import Path

from sqlalchemy import select

from . import enrolled_courses, outage, packages
from .evidence_item import route
from .live_practical import timestamp
from .models import Enrollment, OutageCheckedResult, OutageRun
from .package_store import PackageStore

EDGE_DIRECTORY = Path(__file__).resolve().parents[3] / "packages" / "competencies"
# Each authorized destination release has its own reviewed mapping and exact digest.
EDGES = {
    ("microsoft", "ai-103", "2026-04-16", 2): (
        "cka-outage-observation-to-ai103-claims-v1.json",
        "3f018f840cc00b6992c755aaf723b8ef78f54be1396340f4772ea7ef76e65b9b",
    ),
    ("microsoft", "ai-103", "2026-04-16", 3): (
        "cka-outage-observation-to-ai103-claims-v2.json",
        "62a32337fb4872ed96b9392f2a614df416fdc705c5bd02139140aa8f448f27de",
    ),
}


def _pinned_json(path, digest):
    try:
        raw = path.read_bytes()
    except FileNotFoundError:
        return None
    return json.loads(raw) if hashlib.sha256(raw).hexdigest() == digest else None


def _latest_evidence(db, owner_id, source):
    # Original standalone checkpoints must close before a subsequent one can be
    # assigned. Run sequence and draft revision survive missing legacy timestamps.
    query = (select(OutageRun, OutageCheckedResult)
             .join(OutageCheckedResult, OutageCheckedResult.run_id == OutageRun.id)
             .join(Enrollment, Enrollment.id == OutageRun.enrollment_id)
             .where(Enrollment.owner_id == owner_id,
                    Enrollment.vendor_id == source["vendor_id"],
                    Enrollment.certification_id == source["certification_id"],
                    Enrollment.exam_version == source["exam_version"],
                    Enrollment.package_revision == source["package_revision"],
                    OutageRun.case_id == source["case_id"],
                    OutageRun.case_revision == source["case_revision"],
                    outage.standalone_run())
             .order_by(OutageRun.sequence.desc(), OutageCheckedResult.draft_revision.desc(), OutageCheckedResult.id)
             .limit(1))
    row = db.execute(query).first()
    if row is None:
        return None
    run, result = row
    fixture = _pinned_json(outage.CATALOG / f"{run.case_id}-v{run.case_revision}.json", source["fixture_sha256"])
    if not fixture or fixture != run.content:
        return None
    saved = result.snapshot
    identity = (result.id, run.id, run.case_id, run.case_revision, source["grader_revision"])
    if not isinstance(saved, dict) or tuple(saved.get(k) for k in ("id", "run_id", "case_id", "case_revision", "grader_revision")) != identity:
        return None
    feedback = saved.get("feedback")
    if not isinstance(feedback, list) or not isinstance(saved.get("hints"), list) or saved.get("total") != outage.TOTAL:
        return None
    findings = [f.get("passed") for f in feedback if isinstance(f, dict) and f.get("id") == source["finding_id"]]
    if len(findings) != 1 or type(findings[0]) is not bool:
        return None
    return dict(result_id=result.id, run_id=run.id, href=route("checkpoint", run.id, "result", result.id),
                title=fixture["title"], checked_at=timestamp(saved.get("checked_at")),
                case_id=run.case_id, case_revision=run.case_revision, grader_revision=saved["grader_revision"],
                observation_passed=findings[0], assistance="Hint used" if saved["hints"] else "No hint used",
                score=result.score, total=saved["total"], outcome=result.outcome)


def for_enrollment(db, enrollment):
    edition = enrolled_courses.enrollment_identity(enrollment)
    pin = EDGES.get((*edition, enrollment.package_revision))
    if not pin:
        return []
    filename, digest = pin
    edge = _pinned_json(EDGE_DIRECTORY / filename, digest)
    if not edge:
        return []
    source, dest = edge["source"], edge["destination"]
    if edition != enrolled_courses.identity(dest) or enrollment.package_revision != dest["package_revision"]:
        return []
    evidence = _latest_evidence(db, enrollment.owner_id, source)
    if evidence is None:
        return []
    with enrolled_courses.registry_read():
        archive = packages.CkaArchive().exact(source["exam_version"], source["package_revision"])
        course = PackageStore(packages.registry_path(), {}).read_course(*edition, dest["package_revision"])
    if archive["digest"] != source["manifest_sha256"] or course["metadata"]["digest"] != dest["manifest_sha256"]:
        return []
    lesson_id = dest["activity_id"]
    lesson = course["activities"][lesson_id]
    return [dict(id=edge["id"], revision=edge["revision"], relationship=edge["relationship"],
                 rationale=edge["rationale"], source_course_title=archive["title"],
                 source_objective_id=source["objective_id"], source_curriculum_revision=source["curriculum_revision"],
                 destination_objective_id=dest["objective_id"], destination_curriculum_revision=dest["curriculum_revision"],
                 destination_package_revision=dest["package_revision"], evidence=evidence,
                 practice=dict(lesson_id=lesson_id, title=lesson["content"]["title"],
                               href=route("enrollments", enrollment.id, "lessons", lesson_id)))]
