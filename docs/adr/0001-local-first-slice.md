# ADR 0001 — Runnable personal slice before external services

Status: accepted for the first local implementation; November 24, 2026.

The earlier blueprint specifies Next.js, FastAPI, PostgreSQL and OIDC. The new workspace is empty and no identity provider/account settings were supplied. The first slice preserves Next.js/FastAPI and uses a real persistent SQLite database by default. A SQLAlchemy database boundary permits PostgreSQL; support is claimed only after a PostgreSQL integration run.

Sign-in uses a local owner account created on the first visit. Passwords are hashed with Argon2id. Sessions and CSRF tokens are server-managed; browser cookies contain opaque session credentials. There are no default passwords or later public registrations. This is a deliberate local-only authentication profile, not an OIDC implementation. Development services bind to 127.0.0.1, and mutation origins are explicitly allowed. Do not expose this profile on a public network.

OIDC migration, public account recovery/email verification, broad rate-limit infrastructure, database row-level security and multi-user deployment remain separate release work. An explicit init command applies the initial schema before starting services. Future schema evolution needs numbered migrations; create-if-absent is not an upgrade strategy.

There is no need for Redis, AI providers, object storage, a runner or paid cloud resources to finish one lesson and five practice questions. These capabilities remain absent from this slice. The UI shows only implemented learning features and real saved data.

All attempts are scored on the server using immutable private snapshots. Client inputs cannot choose the owner, score, deadline or answer keys. Lesson completion is self-reported and never implies practical CKA readiness. Repeated questions are practice, not fresh exam-readiness evidence.
