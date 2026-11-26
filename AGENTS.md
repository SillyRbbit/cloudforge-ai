# CloudForge AI implementation

- CloudForge is a standalone, personal-first cloud and AI learning project. CKA is the implemented initial track. See `docs/CKA_COURSE.md` and `IMPLEMENTATION_STATUS.md` for the current course, labs and verification history. The first two ADRs describe earlier delivery stages.
- The Next.js/TypeScript frontend and FastAPI/SQLAlchemy backend run on loopback. SQLite is the local default. Test the supported PostgreSQL configuration when storage behavior changes. Authentication uses local owner credentials and account-scoped sessions.
- The server owns assessment scores, deadlines and private snapshots. Keep grading keys and unreleased explanations out of public responses and browser code. Preserve original evidence, assistance, exposure, versions and exact links. Distinguish self-reported study, knowledge checks, static checks, supplied snapshots, actual renders, guided live observations, timed findings and cleanup.
- The learner explicitly starts, accepts or switches work. A read-only projection must preserve active sessions, deadlines, dates and assessment state.
- Existing live labs use a bounded terminal verifier for an explicitly approved disposable environment. Keep credentials in the terminal. Approval is specific to its context and scope. New infrastructure, external providers, paid cloud services and public deployment require separate authorization.
- Preserve user work. Coordinate additive contracts first. Backend owns `services/api`, frontend owns `apps/web`, independent browser verification owns `tests/e2e`, and the coordinator owns shared contracts, root scripts, docs, dependencies and integration. Follow `apps/web/AGENTS.md` for frontend work.
- Record actual checks and limitations in `IMPLEMENTATION_STATUS.md`. Identify synthetic fixtures, retained live evidence and future proposals explicitly.
- Put each copy-ready next prompt in its own fenced code block with its label outside.
