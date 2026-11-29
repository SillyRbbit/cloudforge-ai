"""One-nearest-neighbor routing using only words, reference IDs, and reference teams."""
from dataclasses import dataclass
from fractions import Fraction
import re


def words(text):
    return set(re.findall(r"[a-z0-9]+", text.lower()))


@dataclass(frozen=True)
class Match:
    note_id: str
    team: str
    shared: tuple
    union_size: int


def predict(text, references):
    """Break positive-similarity ties by ascending note ID. Abstain on zero overlap."""
    query = words(text)
    best_score = Fraction(0)
    winner = None
    for note_id in sorted(references):
        reference_text, team = references[note_id]
        other = words(reference_text)
        shared = query & other
        if not shared:
            continue
        union_size = len(query | other)
        score = Fraction(len(shared), union_size)
        if score > best_score:
            best_score = score
            winner = Match(note_id, team, tuple(sorted(shared)), union_size)
    return winner
