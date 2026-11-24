# CloudForge AI implementation

- Product: standalone, personal-first cloud/AI learning; current slice is owner sign-in, one CKA lesson, server-scored concept practice and saved progress.
- Runtime: Next.js/TypeScript frontend; FastAPI/SQLAlchemy backend. SQLite is the local-first default. PostgreSQL configuration is supported if verified. Local owner credentials are an explicit first-slice alternative to future OIDC; do not imply OIDC is implemented.
- Never put scoring keys or unreleased rationales into browser source/API projections. Server owns scores and deadlines. Self-reported completion is not practical competency.
- Bind development services to loopback. No AI provider, lab, paid cloud or Cortexa integration in this slice.
- User requests parallel workstreams. Backend owns services/api; frontend owns apps/web; verifier owns tests/e2e. Root owns shared contracts, root scripts, docs, dependencies and integration. Coordinate shared contract changes before editing.
- Preserve user work. Report real tests and remaining limitations in IMPLEMENTATION_STATUS.md. Do not claim mocked behavior is implemented.
- Put each copy-ready next prompt in its own fenced code block with its label outside.
