"""Tune an inclusive score cutoff using reviewed development cases."""
from dataclasses import dataclass
from fractions import Fraction


ERROR_LIMIT = Fraction(1, 5)


@dataclass(frozen=True)
class Counts:
    answered: int
    total: int
    wrong: int

    @property
    def qualifies(self):
        return self.answered > 0 and Fraction(self.wrong, self.answered) <= ERROR_LIMIT


def answers(case, cutoff):
    return case["score"] >= cutoff


def measure(cases, reviews, cutoff):
    answered = wrong = 0
    for case_id, case in cases.items():
        if answers(case, cutoff):
            answered += 1
            wrong += not reviews[case_id]["correct"]
    return Counts(answered, len(cases), wrong)


def tune(development, reviews):
    table = {t: measure(development, reviews, t) for t in range(101)}
    eligible = [t for t, counts in table.items() if counts.qualifies]
    # All rows use the same development denominator. For equal coverage prefer the lowest cutoff.
    chosen = max(eligible, key=lambda t: (table[t].answered, -t), default=None)
    return table, chosen
