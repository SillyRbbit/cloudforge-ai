"""The private beta's single invitation and its enrolled account."""

import hashlib
import secrets
import uuid

from sqlalchemy import delete, select

from .database import SCHEMA_VERSION
from .models import AuthSession, BetaInvitation, BetaRecovery, LoginLimit, SchemaVersion, User

INVITE_TTL = 86400
RECOVERY_TTL = 30 * 60
BETA_SLOT = 2
INVITE_ID = 1
LIMIT_WINDOW = 60
MAX_FAILURES = 5


def _digest(value: str) -> str:
    return hashlib.sha256(value.encode()).hexdigest()


def learner_invitation(db, user_id: str, *, lock=False) -> BetaInvitation | None:
    query = select(BetaInvitation).where(BetaInvitation.id == INVITE_ID, BetaInvitation.redeemed_user_id == user_id)
    if lock:
        # The operator writes access state on this same row. Refresh after
        # acquiring the lock, including when this session already saw it.
        query = query.with_for_update().execution_options(populate_existing=True)
    return db.scalar(query)


def is_beta_learner(db, user_id: str) -> bool:
    return learner_invitation(db, user_id) is not None


def lock_invitation(db):
    # The schema row exists before an invitation does. Setup and sign-in use the
    # same lock on PostgreSQL. SQLite write_session already serializes writers.
    version = db.scalar(select(SchemaVersion.version).where(SchemaVersion.id == 1).with_for_update())
    if version != SCHEMA_VERSION:
        raise ValueError("Initialize the supported database schema before managing invitations.")
    return db.get(BetaInvitation, INVITE_ID, with_for_update=True, populate_existing=True)


def issue(db, email: str, timestamp: float) -> str:
    from .schemas import LoginInput

    email = LoginInput.email_format(email)
    if len(email) > 254:
        raise ValueError("Enter a valid email address.")
    invitation = lock_invitation(db)
    if not db.scalar(select(User.id).where(User.owner_slot == 1)):
        raise ValueError("Create the owner account before issuing an invitation.")
    if db.scalar(select(User.id).where(User.owner_slot == BETA_SLOT)) or (invitation and invitation.redeemed_user_id):
        raise ValueError("The beta seat already belongs to a learner.")
    if db.scalar(select(User.id).where(User.email == email)):
        raise ValueError("That email already belongs to an account.")
    code = secrets.token_urlsafe(32)
    if invitation is None:
        invitation = BetaInvitation(id=INVITE_ID)
        db.add(invitation)
    invitation.email = email
    invitation.code_hash = _digest(code)
    invitation.expires_at = timestamp + INVITE_TTL
    return code


def cancel(db) -> bool:
    invitation = lock_invitation(db)
    if not invitation or invitation.redeemed_user_id or not invitation.code_hash:
        return False
    invitation.code_hash = None
    return True


def _invited_learner(db, invitation, email):
    learner = db.get(User, invitation.redeemed_user_id) if invitation and invitation.redeemed_user_id else None
    if learner and learner.owner_slot == BETA_SLOT and learner.email == email:
        return learner
    return None


def revoke(db, email: str, *, clock) -> bool:
    from .schemas import LoginInput

    email = LoginInput.email_format(email)
    invitation = lock_invitation(db)
    learner = _invited_learner(db, invitation, email)
    if learner is None:
        raise ValueError("That email does not match the invited beta learner.")
    newly_revoked = invitation.revoked_at is None
    if newly_revoked:
        invitation.revoked_at = clock()
    invitation.code_hash = None
    db.execute(delete(BetaRecovery).where(BetaRecovery.user_id == learner.id))
    db.execute(delete(AuthSession).where(AuthSession.user_id == learner.id))
    return newly_revoked


def issue_recovery(db, email: str, *, clock) -> str:
    from .schemas import LoginInput

    email = LoginInput.email_format(email)
    invitation = lock_invitation(db)
    learner = _invited_learner(db, invitation, email)
    if learner is None or invitation.revoked_at is not None:
        raise ValueError("That email does not match an active beta learner.")
    code = secrets.token_urlsafe(32)
    recovery = db.get(BetaRecovery, learner.id)
    if recovery is None:
        recovery = BetaRecovery(user_id=learner.id)
        db.add(recovery)
    recovery.code_hash = _digest(code)
    recovery.expires_at = clock() + RECOVERY_TTL
    return code


def _limit(db, kind: str, value: str, timestamp: float, *, purpose="invite") -> LoginLimit:
    key = f"beta-{purpose}:{kind}:" + _digest(value)
    limit = db.get(LoginLimit, key)
    if limit is None:
        return LoginLimit(key=key, failures=0, window_started=timestamp, blocked_until=0)
    if timestamp >= limit.blocked_until and timestamp - limit.window_started >= LIMIT_WINDOW:
        limit.failures, limit.window_started, limit.blocked_until = 0, timestamp, 0
    return limit


def _record_failure(db, timestamp, *limits):
    for limit in limits:
        db.add(limit)
        limit.failures += 1
        if limit.failures >= MAX_FAILURES:
            limit.blocked_until = timestamp + LIMIT_WINDOW


def redeem_recovery(db, payload, client: str, *, clock, hash_password) -> str:
    invitation = lock_invitation(db)
    timestamp = clock()
    client_limit = _limit(db, "client", client, timestamp, purpose="recovery")
    if client_limit.blocked_until > timestamp:
        return "limited"
    email_limit = _limit(db, "email", payload.email, timestamp, purpose="recovery")
    if email_limit.blocked_until > timestamp:
        return "limited"
    learner = _invited_learner(db, invitation, payload.email)
    recovery = db.get(BetaRecovery, learner.id) if learner else None
    if (not recovery or invitation.revoked_at is not None or recovery.expires_at <= timestamp
            or not payload.code.isascii() or not secrets.compare_digest(recovery.code_hash, _digest(payload.code))):
        _record_failure(db, timestamp, client_limit, email_limit)
        return "invalid"

    learner.password_hash = hash_password(payload.password)
    db.delete(recovery)
    db.execute(delete(AuthSession).where(AuthSession.user_id == learner.id))
    return "redeemed"


def redeem(db, payload, client: str, *, clock, pack_revision: int, hash_password) -> str:
    invitation = lock_invitation(db)
    timestamp = clock()
    client_limit = _limit(db, "client", client, timestamp)
    if client_limit.blocked_until > timestamp:
        return "limited"
    email_limit = _limit(db, "email", payload.email, timestamp)
    if email_limit.blocked_until > timestamp:
        return "limited"
    if (invitation is None or invitation.redeemed_user_id or invitation.revoked_at is not None or not invitation.code_hash
            or invitation.expires_at <= timestamp or invitation.email != payload.email
            or not payload.code.isascii() or not secrets.compare_digest(invitation.code_hash, _digest(payload.code))
            or not db.scalar(select(User.id).where(User.owner_slot == 1))
            or db.scalar(select(User.id).where((User.owner_slot == BETA_SLOT) | (User.email == payload.email)))):
        _record_failure(db, timestamp, client_limit, email_limit)
        return "invalid"
    learner = User(id=str(uuid.uuid4()), owner_slot=BETA_SLOT, email=payload.email,
                   display_name=payload.display_name, password_hash=hash_password(payload.password))
    learner._cka_package_revision = pack_revision
    db.add(learner)
    # Creating the account also creates its native CKA enrollment.
    db.flush()
    invitation.redeemed_user_id = learner.id
    invitation.code_hash = None
    return "redeemed"
