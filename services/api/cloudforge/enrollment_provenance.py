"""Resolve only explicitly recorded CKA release identities in frozen assessment forms."""
from .content_registry import CKA_EDITION, PACK_ID


def _recorded_revision(record, revision_key, packs):
    curriculum = record.get("curriculum_revision")
    if curriculum is not None and curriculum != CKA_EDITION:
        raise ValueError("Assessment curriculum conflicts with the legacy CKA edition")
    revision = record.get(revision_key)
    if revision is not None:
        if packs is None:
            # Loading the content registry at module import would break first-time pack publication.
            from .catalog import PUBLISHED_PACKS
            packs = PUBLISHED_PACKS
        if type(revision) is not int or revision not in packs:
            raise ValueError("Assessment references an unknown CKA package revision")
        if curriculum is not None and packs[revision]["curriculum_revision"] != curriculum:
            raise ValueError("Assessment curriculum disagrees with its recorded package revision")
    return revision


def quiz_release(snapshot, packs=None):
    if not isinstance(snapshot, list):
        raise ValueError("Invalid frozen CKA quiz snapshot")
    releases = set()
    complete = bool(snapshot)
    for question in snapshot:
        if not isinstance(question, dict):
            raise ValueError("Invalid frozen CKA question")
        pack_id = question.get("pack_id")
        if pack_id is not None and pack_id != PACK_ID:
            raise ValueError("Quiz references a different certification package")
        revision = _recorded_revision(question, "pack_revision", packs)
        if revision is not None:
            releases.add(revision)
        if pack_id is None or revision is None or question.get("curriculum_revision") is None:
            complete = False
    if len(releases) > 1:
        raise ValueError("Quiz questions reference conflicting CKA package revisions")
    return releases.pop() if complete else None


def final_release(snapshot, packs=None):
    if not isinstance(snapshot, dict):
        raise ValueError("Invalid frozen CKA final snapshot")
    revision = _recorded_revision(snapshot, "course_pack_revision", packs)
    return revision if snapshot.get("curriculum_revision") is not None else None
