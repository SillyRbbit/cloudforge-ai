"""Read-only installation overview. Access is checked before reading either source."""
from typing import Literal

from fastapi import Request
from pydantic import BaseModel
from sqlalchemy.orm import Session

from . import beta_access, enrolled_courses as courses, packages
from .models import BetaInvitation, User


class AdminAccess(BaseModel):
    owner_name: str
    owner_email: str
    beta_enabled: bool
    beta_email: str | None
    learner_status: Literal["none", "active", "paused", "revoked"]
    invitation: Literal["none", "pending", "expired", "canceled", "redeemed"]
    expires_at: str | None
    expires_soon: bool


class AdminRelease(BaseModel):
    vendor_id: str
    certification_id: str
    exam_version: str
    package_revision: int
    title: str
    enrollment: Literal["available", "inactive", "ineligible", "unknown"]
    reason: str | None


class AdminOverview(BaseModel):
    access: AdminAccess
    releases: list[AdminRelease] | None
    checked_at: str


def access_view(owner, invitation, enabled, timestamp, iso):
    state, learner = "none", "none"
    expires_at = None
    soon = False
    if invitation:
        if invitation.redeemed_user_id:
            state = "redeemed"
            learner = "revoked" if invitation.revoked_at is not None else "active" if enabled else "paused"
        elif invitation.code_hash is None:
            state = "canceled"
        else:
            remaining = invitation.expires_at - timestamp
            state = "pending" if remaining > 0 else "expired"
            expires_at = iso(invitation.expires_at)
            soon = 0 < remaining <= 3600
    return AdminAccess(owner_name=owner.display_name, owner_email=owner.email, beta_enabled=enabled,
                       beta_email=invitation.email if invitation else None, learner_status=learner,
                       invitation=state, expires_at=expires_at, expires_soon=soon)


def release_rows():
    try:
        with courses.registry_read():
            catalog = packages.catalog(packages.registry_path())
    except courses.CatalogUnavailable:
        return None
    defaults = {courses.identity(row): row["package_revision"] for row in catalog["active"]}
    rows = []
    for release in catalog["releases"]:
        edition = courses.identity(release)
        revision = release["package_revision"]
        status, reason = "inactive", None
        if defaults.get(edition) == revision:
            try:
                reason = courses.load(edition, revision)["unavailable_reason"]
                status = "ineligible" if reason else "available"
            except courses.CatalogUnavailable:
                status, reason = "unknown", "The active release could not be read."
        rows.append(AdminRelease(**release, enrollment=status, reason=reason))
    return sorted(rows, key=lambda row: (row.vendor_id, row.certification_id, row.exam_version,
                                         row.enrollment == "inactive", -row.package_revision))


def register(api, session_from_request, error, now, iso):
    @api.get("/v1/admin/overview", response_model=AdminOverview)
    def admin_overview(request: Request):
        with Session(api.state.engine) as db:
            session = session_from_request(db, request, required=True)
            owner = db.get(User, session.user_id)
            if owner is None or owner.owner_slot != 1:
                raise error(403, "owner_required", "Only the installation owner can access the Admin Center.")
            timestamp = now()
            access = access_view(owner, db.get(BetaInvitation, beta_access.INVITE_ID),
                                 api.state.beta_invites_enabled, timestamp, iso)
        return AdminOverview(access=access, releases=release_rows(), checked_at=iso(timestamp))
