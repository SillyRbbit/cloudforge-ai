"""Account-owned live lab history. Only the trusted local operator can record cluster observations."""
from contextlib import contextmanager
from datetime import datetime, timezone
import ipaddress
import os
from pathlib import Path
import re
import time
from urllib.parse import urlsplit
from uuid import UUID, uuid4

from pydantic import ValidationError
from sqlalchemy import func, select

from . import lab_adapters, live_pod_incidents as incidents, live_practical as practical, live_rollout as rollout, live_storage as storage
from .database import lock_owner, write_session
from .enrollment_scope import cka_edition_filter
from .models import Enrollment, LiveLabBacking, LiveLabEvent, LiveLabPreparation, LiveLabRun, LivePractical, ServicePracticeLink, StoragePracticeLink, User
from .timed_reference import historical_reference
from .schemas import LiveLabFields


FIXTURE_REVISION = 1
NAMESPACE = "cloudforge-cka-demo"
STAGES = ("preflight", "deploy", "baseline", "fault", "diagnose", "repair", "recovery", "cleanup")
POD_RUBRICS = {incidents.TYPE: incidents, rollout.TYPE: rollout}
REASONS = {"prerequisites", "identity", "unavailable", "observation", "ownership"}
RESOURCE_KEYS = frozenset(("ConfigMap/report", "Deployment/report-api", "Service/report-api",
                           "Pod/client", "Pod/worker", "NetworkPolicy/reporting-ingress"))
TRAFFIC_FIELDS = {"ready_endpoints", "ready_targets", "api_targets_only", "endpoint_port", "client_response",
                  "worker_dns_ok", "worker_transport_denied"}
STAGE_FIELDS = {
    "preflight": {"context", "api_endpoint", "cluster_uid", "namespace_uid", "server_version", "nodes_ready",
                  "image_preloaded", "policy_enforcing", "dns_ready", "namespace_empty"},
    "deploy": {"namespace_uid", "resource_count", "api_ready", "client_ready", "worker_ready"},
    "baseline": TRAFFIC_FIELDS,
    "fault": {"selector", "api_ready", "ready_endpoints", "client_blocked"},
    "repair": {"selector"},
    "recovery": TRAFFIC_FIELDS,
    "cleanup": {"namespace_uid", "owned_objects_remaining", "namespace_retained"},
}
DNS_LABEL = re.compile(r"[a-z0-9](?:[-a-z0-9]{0,61}[a-z0-9])?")


class LiveLabError(Exception):
    def __init__(self, status, code, message):
        super().__init__(message)
        self.status, self.code, self.message, self.details = status, code, message, None


def invalid_fields():
    return LiveLabError(422, "live_lab_invalid_fields", "The observation did not match the reviewed stage fields.")


def canonical_uid(value):
    try:
        return isinstance(value, str) and str(UUID(value)) == value
    except ValueError:
        return False


def valid_endpoint(value):
    try:
        parts = urlsplit(value)
        if not (parts.scheme == "https" and parts.hostname and parts.username is None and parts.password is None
                and parts.path in ("", "/") and not parts.query and not parts.fragment
                and not any(ch.isspace() for ch in value) and "?" not in value and "#" not in value):
            return False
        if parts.port is not None and not 0 < parts.port <= 65535:
            return False
        host = parts.hostname
        if ":" in host:
            return "%" not in host and isinstance(ipaddress.ip_address(host), ipaddress.IPv6Address)
        return all(DNS_LABEL.fullmatch(label) for label in host.split("."))
    except ValueError:
        return False


def stage_fields(lab_type, adapter):
    if lab_type == practical.TYPE:
        return adapter.FIELDS
    if lab_type in POD_RUBRICS:
        return POD_RUBRICS[lab_type].STAGE_FIELDS
    return storage.STAGE_FIELDS if lab_type == storage.TYPE else STAGE_FIELDS


def observation_fields(stage, fields, *, blocked, lab_type="service", adapter=None):
    storage_lab = lab_type in (storage.TYPE, practical.TYPE)
    required = stage_fields(lab_type, adapter)[stage]
    allowed = required | storage.BLOCKED_FIELDS if storage_lab and blocked else required
    if not isinstance(fields, dict) or set(fields) - allowed:
        raise invalid_fields()
    if not blocked:
        if storage_lab and stage == "cleanup" and fields.get("pv_disposition") == "never_bound":
            required = storage.CLEANUP
        if lab_type == practical.TYPE and stage == "submit":
            required = adapter.SUBMIT
            if fields.get("marker_recovered"):
                required |= storage.STAGE_FIELDS["replace"]
            elif set(fields) & adapter.SCRATCH_FIELDS:
                required |= adapter.SCRATCH_FIELDS
        if set(fields) != required:
            raise invalid_fields()
    try:
        clean = LiveLabFields.model_validate(fields).model_dump(exclude_none=True)
    except ValidationError:
        raise invalid_fields() from None
    if clean.keys() != fields.keys():
        raise invalid_fields()
    for key in ("namespace_uid", "cluster_uid", "storage_class_uid", "claim_uid", "pv_uid", "writer_uid", "reader_uid",
                "replacement_uid", "deployment_uid", "replicaset_uid", "original_replicaset_uid", "pod_uid", "peer_uid"):
        if key in clean and not canonical_uid(clean[key]):
            raise invalid_fields()
    if any(not DNS_LABEL.fullmatch(clean[key]) for key in ("pod_name", "peer_name") if key in clean):
        raise invalid_fields()
    if "api_endpoint" in clean and not valid_endpoint(clean["api_endpoint"]):
        raise invalid_fields()
    for key in ("pv_name", "storage_class"):
        if key in clean and not all(DNS_LABEL.fullmatch(part) for part in clean[key].split(".")):
            raise invalid_fields()
    if "provisioner" in clean and not re.fullmatch(r"[a-z0-9.-]+(?:/[a-z0-9.-]+)?", clean["provisioner"]):
        raise invalid_fields()
    for key in ("ready_targets", "old_ready_pods", "new_unready_pods"):
        names = clean.get(key, [])
        if any(not DNS_LABEL.fullmatch(name) for name in names) or len(set(names)) != len(names):
            raise invalid_fields()
    return clean


def stage_satisfied(stage, fields, row):
    if stage == "preflight":
        return fields["nodes_ready"] >= 1 and all(fields[key] for key in
            ("image_preloaded", "policy_enforcing", "dns_ready", "namespace_empty"))
    if stage == "deploy":
        return (fields["namespace_uid"] == row.namespace_uid and row.resource_uids.keys() == RESOURCE_KEYS
                and fields["resource_count"] == 6 and fields["api_ready"] == 2
                and fields["client_ready"] and fields["worker_ready"])
    if stage in ("baseline", "recovery"):
        return (fields["ready_endpoints"] == len(fields["ready_targets"]) == 2 and fields["api_targets_only"]
                and fields["endpoint_port"] == 8080 and fields["client_response"] == "summary"
                and fields["worker_dns_ok"] and fields["worker_transport_denied"])
    if stage == "fault":
        return (fields["selector"] == "app=report-old" and fields["api_ready"] == 2
                and fields["ready_endpoints"] == 0 and fields["client_blocked"])
    if stage == "repair":
        return fields["selector"] == "app=report-api"
    return (stage == "cleanup" and fields["namespace_uid"] == row.namespace_uid
            and fields["owned_objects_remaining"] == 0 and fields["namespace_retained"])


def managed_namespace(run_id):
    if not canonical_uid(run_id):
        raise ValueError("A managed lab namespace requires a canonical run UUID.")
    return "cloudforge-cka-" + run_id


def preparation_snapshot(prep):
    if prep is None:
        return None
    return {field: getattr(prep, field) for field in
            ("context", "api_endpoint", "cluster_uid", "witness_uid", "token", "namespace_uid", "descendant_uids")}


def timestamp(value):
    return datetime.fromtimestamp(value, timezone.utc).isoformat().replace("+00:00", "Z")


def history(db, run_id):
    return list(db.scalars(select(LiveLabEvent).where(LiveLabEvent.run_id == run_id).order_by(LiveLabEvent.ordinal)))


def view(db, row):
    events = [{"id": ev.id, "stage": ev.stage, "status": ev.status, "reason": ev.reason,
               "fields": ev.fields, "at": timestamp(ev.created_at)} for ev in history(db, row.id)]
    result = {"id": row.id, "status": row.status, "next_stage": row.next_stage, "revision": row.revision,
              "fixture_revision": row.fixture_revision, "namespace": NAMESPACE, "created_at": timestamp(row.created_at),
              "events": events}
    if row.lab_type != "service":
        result["lab_type"] = row.lab_type
    if row.lab_type == practical.TYPE:
        exam = db.get(LivePractical, row.id)
        handler = lab_adapters.resolve(exam.adapter_id, exam.adapter_revision, row.fixture_revision)
        # Even an unavailable executor leaves saved events and the original score readable.
        result["practical"] = {**(handler or practical).view(row, exam), "adapter_id": exam.adapter_id,
                               "adapter_revision": exam.adapter_revision, "adapter_available": handler is not None}
    if row.lab_type in POD_RUBRICS:
        preflight = next((event for event in events if event["stage"] == "preflight" and event["status"] == "verified"), None)
        if preflight:
            result["evidence_origin"] = preflight["fields"]["evidence_origin"]
    if row.lab_type in ("service", storage.TYPE):
        if row.lab_type == "service":
            link, guided_id, field = ServicePracticeLink, ServicePracticeLink.service_run_id, "service_practice_sources"
        else:
            link, guided_id, field = StoragePracticeLink, StoragePracticeLink.storage_run_id, "storage_practice_sources"
        sources = db.scalars(select(LivePractical)
                             .join(LiveLabRun, LiveLabRun.id == LivePractical.run_id)
                             .join(LiveLabEvent, LiveLabEvent.run_id == LiveLabRun.id)
                             .join(link, link.source_event_id == LiveLabEvent.id)
                             .where(LiveLabRun.owner_id == row.owner_id, guided_id == row.id)
                             .order_by(LiveLabRun.number))
        reference = historical_reference if row.lab_type == "service" else practical.evidence_ref
        linked = [reference(source) for source in sources]
        if linked:
            result[field] = linked
    prep = db.get(LiveLabPreparation, row.id)
    if prep is not None:
        result["namespace"] = managed_namespace(row.id)
        result["preparation_status"] = "prepared" if prep.namespace_uid else "needed"
    return result


def owned(db, owner, run_id):
    row = db.scalar(select(LiveLabRun).where(LiveLabRun.owner_id == owner, LiveLabRun.id == run_id))
    if row is None:
        raise LiveLabError(404, "live_lab_not_found", "The live lab run was not found.")
    return row


def runs(db, owner, lab_type="service"):
    return db.scalars(select(LiveLabRun).where(LiveLabRun.owner_id == owner, LiveLabRun.lab_type == lab_type)
                      .order_by(LiveLabRun.number.desc()))


def start(db, owner, previous_id, lab_type="service"):
    lock_owner(db, owner)
    latest = db.scalar(select(LiveLabRun).where(LiveLabRun.owner_id == owner, LiveLabRun.lab_type == lab_type)
                       .order_by(LiveLabRun.number.desc()).limit(1))
    if latest is not None and latest.status == "active":
        return latest
    if previous_id != (latest.id if latest else None):
        raise LiveLabError(409, "live_lab_changed", "Reopen the latest run before starting another.")
    if lab_type == practical.TYPE:
        adapter_id, adapter_revision = lab_adapters.CURRENT_PRACTICAL
        if lab_adapters.resolve(adapter_id, adapter_revision, FIXTURE_REVISION) is None:
            raise LiveLabError(503, "live_lab_adapter", "The configured practical adapter is unavailable for a new attempt.")
    number = (db.scalar(select(func.max(LiveLabRun.number)).where(LiveLabRun.owner_id == owner)) or 0) + 1
    row = LiveLabRun(id=str(uuid4()), owner_id=owner, number=number, lab_type=lab_type, revision=0,
                     created_at=time.time(), fixture_revision=FIXTURE_REVISION, status="active", next_stage="preflight",
                     namespace_uid=None, resource_uids={}, create_tokens={})
    db.add(row)
    db.flush()
    db.add(LiveLabPreparation(run_id=row.id))
    if lab_type == practical.TYPE:
        index = db.scalar(select(func.count()).select_from(LiveLabRun).where(
            LiveLabRun.owner_id == owner, LiveLabRun.lab_type == practical.TYPE))
        exam = LivePractical(run_id=row.id, adapter_id=adapter_id, adapter_revision=adapter_revision,
                             variant="harbor" if index % 2 else "orchard", attempt_number=index)
        db.add(exam)
    return row


def append(db, row, stage, status, fields, reason=None, *, at=None):
    row.revision += 1
    event = LiveLabEvent(id=str(uuid4()), run_id=row.id, ordinal=row.revision, stage=stage, status=status,
                         fields=fields, reason=reason, created_at=time.time() if at is None else at)
    db.add(event)
    return event


def settle_expiry(db, row, at=None):
    if row.lab_type != practical.TYPE:
        return False
    exam = db.get(LivePractical, row.id)
    if lab_adapters.resolve(exam.adapter_id, exam.adapter_revision, row.fixture_revision) is None:
        return False
    if row.next_stage == "submit" and exam.deadline is not None and (practical.now() if at is None else at) >= exam.deadline:
        exam.expired_at = exam.deadline
        append(db, row, "submit", "expired", {}, at=exam.deadline)
        row.next_stage = "cleanup"
    return exam.expired_at is not None


def current_view(db, row):
    settle_expiry(db, row)
    return view(db, row)


def hint(db, owner, run_id):
    lock_owner(db, owner)
    row = owned(db, owner, run_id)
    if row.lab_type in POD_RUBRICS:
        prior = db.scalar(select(LiveLabEvent.id).where(LiveLabEvent.run_id == row.id, LiveLabEvent.stage == "hint"))
        if not prior:
            fields = {}
            if row.lab_type == incidents.TYPE:
                if row.next_stage not in incidents.PREDICTIONS:
                    raise LiveLabError(409, "live_lab_sequence", "Open a prediction to request the lab hint.")
                fields["hint_for"] = row.next_stage
            elif row.next_stage != "diagnose":
                raise LiveLabError(409, "live_lab_sequence", "Inspect the verified stalled revision before requesting a recovery hint.")
            append(db, row, "hint", "assisted", fields)
        return view(db, row)
    resolve_operator_adapter(db, row)
    at = practical.now()
    if settle_expiry(db, row, at):
        return view(db, row)
    if row.lab_type != practical.TYPE or row.next_stage != "submit":
        raise LiveLabError(409, "live_lab_sequence", "A hint is available while the practical clock is running.")
    exam = db.get(LivePractical, row.id)
    if exam.hint_at is None:
        exam.hint_at = at
        append(db, row, "hint", "assisted", {}, at=exam.hint_at)
    return view(db, row)


def predict(db, owner, run_id, payload):
    lock_owner(db, owner)
    row = owned(db, owner, run_id)
    if row.lab_type != incidents.TYPE:
        raise LiveLabError(422, "live_lab_prediction", "Open the Pod incidents lab to save a prediction.")
    if row.revision != payload.revision:
        # An exact replay, including one that arrives after the next observation, cannot
        # accidentally apply to a different incident or advance the run a second time.
        prior = db.scalar(select(LiveLabEvent).where(LiveLabEvent.run_id == row.id,
                                                     LiveLabEvent.ordinal == payload.revision + 1))
        if (prior and prior.stage in incidents.PREDICTIONS and prior.status == "answered"
                and prior.fields["prediction"] == payload.choice):
            return view(db, row)
        raise LiveLabError(409, "live_lab_changed", "Reopen the current lab step before predicting.")
    stage = row.next_stage
    if row.status != "active" or stage not in incidents.PREDICTIONS:
        raise LiveLabError(409, "live_lab_sequence", "Complete the current lab step before predicting.")
    append(db, row, stage, "answered", {"prediction": payload.choice})
    row.next_stage = incidents.PREDICTIONS[stage]
    return view(db, row)


def expired_error():
    return LiveLabError(409, "live_lab_expired", "The practical deadline passed. Reopen the attempt to clean up.")


def diagnose(db, owner, run_id, payload):
    lock_owner(db, owner)
    row = owned(db, owner, run_id)
    last = db.scalar(select(LiveLabEvent).where(LiveLabEvent.run_id == row.id).order_by(LiveLabEvent.ordinal.desc()).limit(1))
    if (payload.choice in rollout.CHOICES) != (row.lab_type == rollout.TYPE):
        raise LiveLabError(422, "live_lab_choice", "Choose a recovery action for this lab.")
    if (last and last.stage == "diagnose" and payload.revision in (row.revision, row.revision-1)
            and last.fields["choice"] == payload.choice):
        return row
    if row.next_stage != "diagnose" or row.revision != payload.revision:
        raise LiveLabError(409, "live_lab_changed", "Reopen the current stage before answering.")
    correct = payload.choice == ("rollback_previous" if row.lab_type == rollout.TYPE else "selector_mismatch")
    append(db, row, "diagnose", "answered", {"choice": payload.choice, "correct": correct})
    if correct:
        row.next_stage = "repair"
    return row


def resolve_operator_adapter(db, row):
    if row.lab_type != practical.TYPE:
        return None
    exam = db.get(LivePractical, row.id)
    adapter = lab_adapters.resolve(exam.adapter_id, exam.adapter_revision, row.fixture_revision)
    if adapter is None:
        raise LiveLabError(409, "live_lab_adapter", "The trusted adapter for this saved practical is unavailable.")
    return adapter


def operator_row(db, run_id):
    row = db.scalar(select(LiveLabRun)
                    .join(Enrollment, Enrollment.id == LiveLabRun.enrollment_id)
                    .join(User, User.id == Enrollment.owner_id)
                    .where(LiveLabRun.id == run_id, User.owner_slot == 1, *cka_edition_filter()))
    if row is None:
        raise LiveLabError(404, "live_lab_not_found", "Start the run in the owner account first.")
    resolve_operator_adapter(db, row)
    if row.fixture_revision != FIXTURE_REVISION:
        raise LiveLabError(409, "live_lab_revision", "This operator requires its matching lab revision.")
    return row


def backing_snapshot(db, run_id):
    record = db.get(LiveLabBacking, run_id)
    return record.identity.copy() if record else None


def record_block(db, row, stage, reason, fields):
    last = db.scalar(select(LiveLabEvent).where(LiveLabEvent.run_id == row.id).order_by(LiveLabEvent.ordinal.desc()).limit(1))
    if not last or (last.stage, last.status, last.reason, last.fields) != (stage, "blocked", reason, fields):
        append(db, row, stage, "blocked", fields, reason)


class OperatorStage:
    def __init__(self, engine, run, stage, namespace_uid, resource_uids, create_tokens, already_done, preparation, backing, adapter):
        self._engine = engine
        self._active = True
        self._recorded = False
        self.run, self.stage = run, stage
        self.namespace_uid, self.resource_uids = namespace_uid, dict(resource_uids)
        self.create_tokens = dict(create_tokens)
        self.already_done = already_done
        self.preparation = preparation_snapshot(preparation)
        self.backing = backing
        self.adapter = adapter

    def _check(self, db, *, allow_early_cleanup=False):
        if not self._active or self._recorded or self.already_done:
            raise LiveLabError(409, "live_lab_changed", "This stage has already been handled.")
        row = operator_row(db, self.run["id"])
        can_prepare_cleanup = allow_early_cleanup and self.stage == "cleanup" and row.namespace_uid is not None
        if row.status != "active" or (row.next_stage != self.stage and not can_prepare_cleanup):
            raise LiveLabError(409, "live_lab_changed", "Reopen the current lab stage.")
        return row

    def assert_open(self):
        if self.stage == "submit" and self.run.get("lab_type") == practical.TYPE:
            with write_session(self._engine) as db:
                row = operator_row(db, self.run["id"])
                expired = settle_expiry(db, row)
                if not expired:
                    self._check(db)
            if expired:
                raise expired_error()

    def _keys(self):
        lab_type = self.run.get("lab_type")
        if lab_type == practical.TYPE:
            return {"setup": self.adapter.SETUP_KEYS, "submit": self.adapter.REPLACEMENTS,
                    "cleanup": self.adapter.SETUP_KEYS | self.adapter.REPLACEMENTS}.get(self.stage, ())
        if lab_type == storage.TYPE:
            return storage.RESOURCE_KEYS if self.stage == "cleanup" else storage.CREATES.get(self.stage, ())
        keys = rollout.RESOURCE_KEYS if lab_type in POD_RUBRICS else RESOURCE_KEYS
        return keys if self.stage in ("deploy", "cleanup") else ()

    def begin_cleanup(self):
        """Called only after identity and ownership checks, immediately before the first removal."""
        if self.stage != "cleanup":
            raise LiveLabError(409, "live_lab_sequence", "Only a cleanup stage can start resource removal.")
        with write_session(self._engine) as db:
            row = self._check(db, allow_early_cleanup=True)
            settle_expiry(db, row)
            if row.next_stage != "cleanup":
                row.next_stage = "cleanup"
                row.revision += 1

    def prepare_create(self, key):
        """Persist an unpredictable, private intent marker before a resource create is sent."""
        if self.stage == "cleanup" or key not in self._keys():
            raise invalid_fields()
        with write_session(self._engine) as db:
            row = self._check(db)
            if key not in row.create_tokens:
                row.create_tokens = {**row.create_tokens, key: str(uuid4())}
            self.create_tokens = dict(row.create_tokens)
            return self.create_tokens[key]

    def bind_resource(self, key, uid):
        if key not in self._keys() or not canonical_uid(uid):
            raise invalid_fields()
        with write_session(self._engine) as db:
            row = self._check(db, allow_early_cleanup=True)
            if key not in row.create_tokens:
                raise LiveLabError(409, "live_lab_ownership", "This run has no recorded creation intent for that object.")
            known = row.resource_uids
            if (key in known and known[key] != uid) or any(k != key and v == uid for k, v in known.items()):
                raise LiveLabError(409, "live_lab_ownership", "The object UID differs from this run's recorded identity.")
            row.resource_uids = {**known, key: uid}
            self.resource_uids = dict(row.resource_uids)

    def bind_backing(self, info):
        """Write ahead of cleanup so a retry can check the exact PV, node and backing after PVC deletion."""
        if (self.run.get("lab_type") not in (storage.TYPE, practical.TYPE) or self.stage not in ("setup", "write", "cleanup")
                or not isinstance(info, dict) or set(info) != storage.BACKING_FIELDS
                or not all(canonical_uid(info[key]) for key in ("claim_uid", "pv_uid", "node_uid"))
                or len({info["claim_uid"], info["pv_uid"], info["node_uid"]}) != 3
                or info["pv_name"] != "pvc-" + info["claim_uid"] or info["reclaim_policy"] not in ("Delete", "Retain")
                or not isinstance(info["backing_id"], str) or not re.fullmatch(r"[0-9a-f]{64}", info["backing_id"])
                or not isinstance(info["node"], str) or len(info["node"]) > 253
                or not all(DNS_LABEL.fullmatch(part) for part in info["node"].split("."))):
            raise invalid_fields()
        with write_session(self._engine) as db:
            row = self._check(db, allow_early_cleanup=True)
            preflight = db.scalar(select(LiveLabEvent).where(LiveLabEvent.run_id == row.id,
                                  LiveLabEvent.stage == "preflight", LiveLabEvent.status == "verified"))
            if (not preflight or info["claim_uid"] != row.resource_uids.get(storage.CLAIM)
                    or info["reclaim_policy"] != preflight.fields["reclaim_policy"]):
                raise LiveLabError(409, "live_lab_ownership", "The observed PV binding differs from the approved claim or policy.")
            existing = backing_snapshot(db, row.id)
            if existing is None:
                db.add(LiveLabBacking(run_id=row.id, identity=dict(info)))
            elif existing != info:
                raise LiveLabError(409, "live_lab_ownership", "The observed PV or node identity differs from the recorded binding.")
            self.backing = dict(info)

    def remember_descendants(self, uids):
        """Keep observed child UIDs to recognize lab events after interrupted cleanup."""
        observed = set(uids)
        if len(observed) > 1024 or not all(canonical_uid(uid) for uid in observed):
            raise invalid_fields()
        with write_session(self._engine) as db:
            row = self._check(db, allow_early_cleanup=True)
            prep = db.get(LiveLabPreparation, row.id)
            if not prep or not prep.namespace_uid or row.namespace_uid != prep.namespace_uid:
                raise LiveLabError(409, "live_lab_preparation", "Verify the managed namespace before recording its descendants.")
            known = set(prep.descendant_uids)
            if not observed.issubset(known):
                known.update(observed)
                if len(known) > 1024:
                    raise LiveLabError(409, "live_lab_ownership", "The lab descendant inventory exceeds its limit.")
                prep.descendant_uids = sorted(known)
            self.preparation = preparation_snapshot(prep)

    def fail(self, reason, fields=None):
        lab_type = self.run.get("lab_type", "service")
        if reason not in REASONS and not (lab_type in (storage.TYPE, practical.TYPE) and reason == "storage_unavailable"):
            raise invalid_fields()
        clean = observation_fields(self.stage, fields if fields is not None else {}, blocked=True, lab_type=lab_type, adapter=self.adapter)
        with write_session(self._engine) as db:
            row = operator_row(db, self.run["id"])
            expired = self.stage == "submit" and settle_expiry(db, row)
            if not expired:
                self._check(db, allow_early_cleanup=True)
                record_block(db, row, self.stage, reason, clean)
        self._recorded = True
        if expired:
            raise expired_error()

    def finish(self, fields):
        lab_type = self.run.get("lab_type", "service")
        if self.adapter:
            stages = self.adapter.STAGES
        elif lab_type == incidents.TYPE:
            stages = incidents.STAGES
        else:
            stages = storage.STAGES if lab_type == storage.TYPE else STAGES
        clean = observation_fields(self.stage, fields, blocked=False, lab_type=lab_type, adapter=self.adapter)
        if lab_type == practical.TYPE and self.stage == "submit":
            with write_session(self._engine) as db:
                row = operator_row(db, self.run["id"])
                at = practical.now()
                expired = settle_expiry(db, row, at)
                if not expired:
                    self._check(db)
                    if not self.adapter.satisfied("submit", clean, row, backing_snapshot(db, row.id)):
                        raise LiveLabError(422, "live_lab_unverified", "The submitted observations do not establish their recorded identities.")
                    exam = db.get(LivePractical, row.id)
                    ev = append(db, row, "submit", "checked", clean, at=at)
                    exam.result = self.adapter.result(exam, clean, ev.id, at)
                    row.next_stage = "cleanup"
            self._recorded = True
            if expired:
                raise expired_error()
            return
        with write_session(self._engine) as db:
            row = self._check(db)
            if lab_type in (practical.TYPE, storage.TYPE):
                rubric = self.adapter or storage
                satisfied = rubric.satisfied(self.stage, clean, row, backing_snapshot(db, row.id))
            elif lab_type in POD_RUBRICS and self.stage not in ("preflight", "cleanup"):
                verified = {ev.stage: ev.fields for ev in history(db, row.id) if ev.status == "verified"}
                satisfied = POD_RUBRICS[lab_type].satisfied(self.stage, clean, row, verified)
            else:
                satisfied = stage_satisfied(self.stage, clean, row)
            if not satisfied:
                raise LiveLabError(422, "live_lab_unverified", "The observations do not establish the required stage outcome.")
            if self.stage == "preflight":
                prep = db.get(LiveLabPreparation, row.id)
                if prep is not None and (not prep.namespace_uid or any(
                    clean[key] != getattr(prep, key) for key in ("context", "api_endpoint", "cluster_uid", "namespace_uid")
                )):
                    raise LiveLabError(409, "live_lab_preparation", "Prepare the exact namespace and target for this run first.")
                ensure_available(db, row.id, clean["cluster_uid"], clean["namespace_uid"])
                row.namespace_uid = clean["namespace_uid"]
            if self.stage == "setup":
                exam = db.get(LivePractical, row.id)
                exam.started_at = practical.now()
                exam.deadline = exam.started_at + self.adapter.DURATION
            if self.stage == "cleanup" and lab_type == practical.TYPE:
                exam = db.get(LivePractical, row.id)
                if exam.result:
                    row.status = "passed" if exam.result["score"] == 3 else "failed"
                else:
                    row.status = "expired" if exam.expired_at is not None else "abandoned"
                row.next_stage = None
            elif self.stage == "cleanup":
                recovered = db.scalar(select(LiveLabEvent.id).where(LiveLabEvent.run_id == row.id,
                                      LiveLabEvent.stage == stages[-2], LiveLabEvent.status == "verified").limit(1))
                row.status = "passed" if recovered else "abandoned"
                if recovered and lab_type in POD_RUBRICS and self.run.get("evidence_origin") == "synthetic":
                    row.status = "rehearsed"
                row.next_stage = None
            else:
                row.next_stage = stages[stages.index(self.stage) + 1]
            append(db, row, self.stage, "verified", clean)
        self._recorded = True


@contextmanager
def operator_lock(engine, run_id):
    """Serialize trusted preparations and stage commands without holding a SQLite transaction."""
    if (engine.dialect.name != "sqlite" or not engine.url.database or engine.url.database == ":memory:"
            or not Path(engine.url.database).is_file()):
        raise LiveLabError(409, "live_lab_database", "Select the local SQLite database of the owner-started run.")
    if not canonical_uid(run_id):
        raise LiveLabError(422, "live_lab_invalid_stage", "Use a run ID and a supported operator stage.")
    import fcntl
    path = str(Path(engine.url.database).resolve()) + ".live-lab.lock"
    with os.fdopen(os.open(path, os.O_RDWR | os.O_CREAT | os.O_NOFOLLOW, 0o600), "r+") as lock:
        try:
            fcntl.flock(lock, fcntl.LOCK_EX | fcntl.LOCK_NB)
        except BlockingIOError:
            raise LiveLabError(409, "live_lab_busy", "Another local lab stage is running. Wait for it to finish.") from None
        yield


@contextmanager
def operator_stage(engine, run_id, stage):
    with operator_lock(engine, run_id):
        with write_session(engine) as db:
            row = operator_row(db, run_id)
            expired = settle_expiry(db, row)
        if stage == "submit" and expired:
            raise expired_error()
        with write_session(engine) as db:
            row = operator_row(db, run_id)
            adapter = resolve_operator_adapter(db, row)
            if stage not in stage_fields(row.lab_type, adapter):
                raise LiveLabError(422, "live_lab_invalid_stage", "Use a supported operator stage for this lab.")
            already_done = any(ev.stage == stage and ev.status in ("verified", "checked") for ev in history(db, row.id))
            if not already_done and stage != row.next_stage:
                if stage != "cleanup" or row.status != "active" or row.namespace_uid is None:
                    raise LiveLabError(409, "live_lab_sequence", "Complete the current lab stage first.")
            op = OperatorStage(engine, view(db, row), stage, row.namespace_uid, row.resource_uids, row.create_tokens,
                               already_done, db.get(LiveLabPreparation, row.id),
                               backing_snapshot(db, row.id) if row.lab_type in (storage.TYPE, practical.TYPE) else None, adapter)
        try:
            yield op
            if not op.already_done and not op._recorded:
                raise LiveLabError(409, "live_lab_unrecorded", "The stage ended without a verified or blocked observation.")
        finally:
            op._active = False


def ensure_available(db, run_id, cluster_uid, namespace_uid):
    # Both v15 preflights and v16 preparations bind namespace identities.
    historic = db.scalar(select(LiveLabEvent.id).where(
        LiveLabEvent.stage == "preflight", LiveLabEvent.status == "verified", LiveLabEvent.run_id != run_id,
        LiveLabEvent.fields["cluster_uid"].as_string() == cluster_uid,
        LiveLabEvent.fields["namespace_uid"].as_string() == namespace_uid).limit(1))
    reserved = db.scalar(select(LiveLabPreparation.run_id).where(
        LiveLabPreparation.cluster_uid == cluster_uid, LiveLabPreparation.namespace_uid == namespace_uid,
        LiveLabPreparation.run_id != run_id).limit(1))
    if historic or reserved:
        raise LiveLabError(409, "live_lab_namespace_reused", "Use a fresh designated namespace for this run.")


class OperatorPreparation:
    def __init__(self, engine, run, row, preparation):
        self._engine = engine
        self._active = True
        self.run = run
        self.resource_uids = dict(row.resource_uids)
        self.create_tokens = dict(row.create_tokens)
        self._sync(preparation)

    def _sync(self, prep):
        self.preparation = preparation_snapshot(prep)
        self.token = prep.token if prep else None
        self.namespace_uid = prep.namespace_uid if prep else None

    def _current(self, db):
        if not self._active:
            raise LiveLabError(409, "live_lab_busy", "Reopen the terminal preparation command.")
        run = operator_row(db, self.run["id"])
        prep = db.get(LiveLabPreparation, run.id)
        if run.status != "active" or prep is None:
            raise LiveLabError(409, "live_lab_preparation", "Only an active managed run can prepare a namespace.")
        return run, prep

    def fail(self, reason, fields):
        """Save a real storage prerequisite miss before any namespace is created."""
        if self.run.get("lab_type") not in (storage.TYPE, practical.TYPE) or reason != "storage_unavailable":
            raise invalid_fields()
        with write_session(self._engine) as db:
            row, _ = self._current(db)
            clean = observation_fields(row.next_stage, fields, blocked=True, lab_type=row.lab_type,
                                       adapter=resolve_operator_adapter(db, row))
            record_block(db, row, row.next_stage, reason, clean)

    def reserve(self, context, api_endpoint, cluster_uid, witness_uid):
        """Persist immutable target identity and private creation intent before a cluster write."""
        if not (isinstance(context, str) and re.fullmatch(r"[A-Za-z0-9._:@-]{1,128}", context)
                and isinstance(api_endpoint, str) and len(api_endpoint) <= 260 and valid_endpoint(api_endpoint)
                and canonical_uid(cluster_uid) and canonical_uid(witness_uid) and cluster_uid != witness_uid):
            raise invalid_fields()
        with write_session(self._engine) as db:
            run, prep = self._current(db)
            if prep.token is None:
                if run.next_stage != "preflight":
                    raise LiveLabError(409, "live_lab_preparation", "Cannot create a new reservation after preflight.")
                prep.context, prep.api_endpoint = context, api_endpoint
                prep.cluster_uid, prep.witness_uid = cluster_uid, witness_uid
                prep.token = str(uuid4())
            elif (context, api_endpoint, cluster_uid, witness_uid) != (
                prep.context, prep.api_endpoint, prep.cluster_uid, prep.witness_uid
            ):
                raise LiveLabError(409, "live_lab_identity", "The approved target or witness differs from this run’s reservation.")
            self._sync(prep)
        return self.token

    def bind(self, namespace_uid):
        """Bind the observed namespace once. A recreated object cannot acquire an old run."""
        if not canonical_uid(namespace_uid):
            raise invalid_fields()
        with write_session(self._engine) as db:
            run, prep = self._current(db)
            if not prep.token:
                raise LiveLabError(409, "live_lab_preparation", "Reserve the approved target before binding a namespace.")
            if prep.namespace_uid == namespace_uid:
                return
            if prep.namespace_uid or run.next_stage != "preflight" or namespace_uid in (prep.cluster_uid, prep.witness_uid):
                raise LiveLabError(409, "live_lab_ownership", "The observed namespace UID differs from this run’s reservation.")
            ensure_available(db, run.id, prep.cluster_uid, namespace_uid)
            prep.namespace_uid = namespace_uid
            self._sync(prep)


@contextmanager
def operator_preparation(engine, run_id):
    with operator_lock(engine, run_id):
        with write_session(engine) as db:
            row = operator_row(db, run_id)
            settle_expiry(db, row)
            if row.status != "active":
                raise LiveLabError(409, "live_lab_preparation", "This run has ended. Reopen its evidence or start another run.")
            prep = OperatorPreparation(engine, view(db, row), row, db.get(LiveLabPreparation, row.id))
            prep.backing = backing_snapshot(db, row.id) if row.lab_type in (storage.TYPE, practical.TYPE) else None
        try:
            yield prep
        finally:
            prep._active = False
