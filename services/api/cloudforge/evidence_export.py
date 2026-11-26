"""Portable, read-only export of one exact pair of timed CKA observations."""
import hashlib
import hmac
import json
import math

from sqlalchemy import case, select

from .catalog import CURRICULUM
from .lab_adapters import PRACTICAL_V1
from .live_lab import canonical_uid
from .live_practical import timestamp
from .models import LiveLabRun, LiveLabEvent, LivePractical
from .objective_live import REQUIREMENTS, bounded_int, original_resolutions, requirement_observation, requirement_status
from .schemas import ObjectiveExportDocument

FILENAME = "cloudforge-cka-evidence-v1.json"
TITLES = {obj["id"]: obj["title"] for domain in CURRICULUM["domains"] for obj in domain["objectives"] if obj["id"] in REQUIREMENTS}
OUTCOMES = ("miss", "first_unassisted", "assisted_pass", "retry_pass", "repeat_pass")


class PairUnavailable(ValueError):
    """Uniform failure for unknown, foreign, ungraded or unrelated selections."""


def _event_id(item_id, requirement):
    parts = item_id.split(":")
    if len(parts) != 3 or parts[0] != "timed" or parts[2] != requirement or not canonical_uid(parts[1]):
        raise PairUnavailable
    return parts[1]


def _enum(value, allowed):
    return value if isinstance(value, str) and value in allowed else None


def _time(value):
    if type(value) in (float, int) and math.isfinite(value) and 0 <= value < 253402300799:
        return timestamp(value)
    return None


def _finding(row, passed, requirement):
    # Private event fields and the wider grading snapshot never enter the artifact.
    observation = requirement_observation(requirement, row.fields)
    # In this ledger a NULL hint timestamp means no hint requested. The timed
    # schema records neither prior exposure nor the course pack at submission.
    assistance = "no_hint_requested"
    if row.hint_at is not None:
        assistance = "hint_requested" if _time(row.hint_at) is not None else None
    return dict(finding="met" if passed else "miss", observation=observation, provenance=dict(
        event_id=row.event_id, attempt_number=bounded_int(row.attempt_number, 1, 2**31-1),
        variant=_enum(row.variant, ("harbor", "orchard")), checked_at=_time(row.created_at),
        fixture_revision=bounded_int(row.fixture_revision, 1, 2**31-1),
        adapter_id=_enum(row.adapter_id, (PRACTICAL_V1[0],)),
        adapter_revision=bounded_int(row.adapter_revision, 1, 2**31-1),
        package_revision=None, assistance=assistance, prior_exposure=None,
        attempt_outcome=_enum(row.result.get("outcome"), OUTCOMES),
    ))


def selected_text(db, enrollment, objective_id, selection):
    requirement = REQUIREMENTS.get(objective_id)
    if not requirement:
        raise PairUnavailable
    miss, resolution = (_event_id(value, requirement) for value in (selection.miss_id, selection.resolution_id))
    if miss == resolution or {miss, resolution}.intersection((enrollment.id, enrollment.owner_id)):
        raise PairUnavailable
    # One ordered ledger snapshot. Only submit events from this enrollment that
    # are the exact checked event cited by the same run's grade can resolve a miss.
    def run_number(event_id):
        return (select(LiveLabRun.number).join(LiveLabEvent, LiveLabEvent.run_id == LiveLabRun.id)
                .where(LiveLabEvent.id == event_id, LiveLabRun.enrollment_id == enrollment.id,
                       LiveLabRun.lab_type == "practical").correlate(None).scalar_subquery())

    pair_fields = case((LiveLabEvent.id.in_((miss, resolution)), LiveLabEvent.fields)).label("fields")
    rows = db.execute(select(LiveLabEvent.id.label("event_id"), LiveLabEvent.created_at, pair_fields,
                       LivePractical.result, LivePractical.hint_at, LivePractical.variant, LivePractical.attempt_number,
                       LiveLabRun.fixture_revision, LivePractical.adapter_id, LivePractical.adapter_revision)
                      .select_from(LiveLabRun).join(LivePractical, LivePractical.run_id == LiveLabRun.id)
                      .join(LiveLabEvent, LiveLabEvent.run_id == LiveLabRun.id)
                      .where(LiveLabRun.enrollment_id == enrollment.id, LiveLabRun.lab_type == "practical",
                             LiveLabRun.number.between(run_number(miss), run_number(resolution)),
                             LivePractical.expired_at.is_(None), LiveLabEvent.stage == "submit",
                             LiveLabEvent.status == "checked")
                      .order_by(LiveLabRun.number, LiveLabEvent.ordinal))
    findings = []
    selected = {}
    for row in rows:
        if not isinstance(row.result, dict) or row.result.get("event_id") != row.event_id:
            continue
        passed = requirement_status(row.result, requirement)
        findings.append((row.event_id, passed))
        if row.event_id in (miss, resolution) and passed is not None:
            selected[row.event_id] = _finding(row, passed, requirement)
    if original_resolutions(findings).get(miss) != resolution:
        raise PairUnavailable
    document = ObjectiveExportDocument(
        schema_version=1, course=dict(vendor_id="cncf", certification_id="cka", exam_version=enrollment.exam_version,
                                      enrollment_package_revision=enrollment.package_revision),
        objective=dict(id=objective_id, title=TITLES[objective_id]), evidence_type="timed_live",
        requirement=requirement, miss=selected[miss], resolution=selected[resolution],
    )
    return json.dumps(document.model_dump(), ensure_ascii=False, indent=2) + "\n"


def token(secret, enrollment, objective_id, selection, text):
    identity = [enrollment.owner_id, enrollment.id, objective_id, selection.miss_id, selection.resolution_id]
    binding = json.dumps(identity, separators=(",", ":")).encode() + b"\x00" + text.encode()
    return hmac.new(secret, binding, hashlib.sha256).hexdigest()
