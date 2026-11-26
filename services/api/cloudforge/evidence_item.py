"""Public display fields shared by read-only objective evidence sources."""
from urllib.parse import quote

from .live_practical import timestamp


def route(page, *ids):
    return "#" + "/".join([page, *(quote(str(value), safe="") for value in ids)])


def link(label, href):
    return {"label": label, "href": href}


def item(identity, kind, title, outcome, detail, *, at=None, href=None, assistance=None,
         exposure=None, versions=(), related=(), finding=None, resolved_by=None):
    return dict(id=identity, kind=kind, title=title, outcome=outcome, detail=detail,
                at=timestamp(at) if isinstance(at, (float, int)) else at, href=href,
                assistance=assistance, exposure=exposure, versions=list(versions),
                related=list(related), finding=finding, resolved_by=resolved_by)


OUTCOMES = {
    "first_unassisted": ("First unassisted pass", "No hint used", "First check"),
    "fresh_first": ("First correct prediction", None, "Previously unseen fixture"),
    "assisted_repair": ("Assisted repair", "Assistance used", "Repair after a miss"),
    "hinted_repair": ("Hinted repair", "Hint used", "Repair after a miss"),
    "unassisted_repair": ("Unassisted repair", "No hint used", "Repair after a miss"),
    "after_repair": ("Pass after repair", None, "Repair after a miss"),
    "practice_pass": ("Repeat practice pass", None, "Repeated exposure"),
    "repeat": ("Correct repeat prediction", None, "Repeated exposure"),
    "retry": ("Correct retry", None, "Retry after a miss"),
    "incorrect": ("Incorrect prediction", None, None),
    "miss": ("Miss", None, None),
}


def labels(outcome):
    return OUTCOMES.get(outcome, ("Passed" if outcome == "pass" else "Checked", None, None))
