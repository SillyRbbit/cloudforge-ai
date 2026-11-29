"""Learner-facing portions of the reviewed local snapshot lab guides."""
import re
from pathlib import Path

LAB_ROOT = Path(__file__).resolve().parents[3] / "labs/cka-local"
# The expected next heading prevents a removed divider from publishing review notes.
REVIEW_HEADINGS = {
    "third-replica": "Fixture review",
    "pod-startup": "Fixture review",
    "nodeport-local": "Fixture review",
    "volume-reclaim": "Case review",
    "node-heartbeats": "Fixture review and verification",
    "cpu-samples": "Fixture review",
}


def read_walkthrough(lab_id: str) -> str | None:
    end_heading = REVIEW_HEADINGS[lab_id]
    try:
        lines = (LAB_ROOT / lab_id / "README.md").read_text(encoding="utf-8").splitlines()
    except FileNotFoundError:
        return None
    if not lines or not lines[0].startswith("# "):
        return None

    start = None
    fence = ""
    for index, line in enumerate(lines[1:], start=1):
        if fence:
            if re.fullmatch(rf" {{0,3}}{fence}{fence[0]}*[ \t]*", line):
                fence = ""
            continue
        delimiter = re.match(r" {0,3}(`{3,}|~{3,})", line)
        if delimiter:
            fence = delimiter[1]
            continue
        heading = re.fullmatch(r" {0,3}(#{1,2})[ \t]+(.+?)\s*", line)
        if not heading:
            continue
        name = re.sub(r"[ \t]+#+$", "", heading[2])
        if start is None:
            if heading[1] == "##" and name == "Walkthrough":
                start = index + 1
        else:
            if heading[1] == "##" and name == end_heading:
                body = "\n".join(lines[start:index]).strip()
                if body:
                    return f"{lines[0][2:]}\n\n{body}\n"
            break
    return None
