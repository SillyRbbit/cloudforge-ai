"""Server-owned dispatch for reviewed timed lab implementations.

The package, HTTP client and terminal profile cannot supply executable code.
The fixture revision is part of the lookup so a known handler never interprets
an unfamiliar set of lab resources.
"""
from . import live_practical

PRACTICAL_V1 = ("cka-kubernetes-practical", 1)
CURRENT_PRACTICAL = PRACTICAL_V1
_HANDLERS = {(*PRACTICAL_V1, 1): live_practical}


def resolve(adapter_id, adapter_revision, fixture_revision):
    return _HANDLERS.get((adapter_id, adapter_revision, fixture_revision))
