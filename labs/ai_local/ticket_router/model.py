"""Multinomial Naive Bayes with empirical priors and add-one word smoothing."""
from collections import Counter
from dataclasses import dataclass
from math import fsum, log
import re


def tokens(text):
    return re.findall(r"[a-z0-9]+", text.lower())


@dataclass
class TeamScore:
    team: str
    log_prior: float
    contributions: dict

    @property
    def total(self):
        return fsum([self.log_prior, *self.contributions.values()])


@dataclass
class Router:
    documents: Counter
    words: dict
    vocabulary: set

    @classmethod
    def fit(cls, training):
        documents = Counter()
        words = {}
        vocabulary = set()
        for note in training.values():
            team = note["team"]
            terms = tokens(note["text"])
            documents[team] += 1
            words.setdefault(team, Counter()).update(terms)
            vocabulary.update(terms)
        return cls(documents, words, vocabulary)

    @property
    def majority(self):
        return min(self.documents, key=lambda team: (-self.documents[team], team))

    def rank(self, text):
        known = Counter(word for word in tokens(text) if word in self.vocabulary)
        scores = []
        for team, count in self.documents.items():
            prior = log(count / sum(self.documents.values()))
            frequency = self.words[team]
            denominator = sum(frequency.values()) + len(self.vocabulary)
            contributions = {
                word: occurrences * log((frequency[word] + 1) / denominator)
                for word, occurrences in known.items()
            }
            scores.append(TeamScore(team, prior, contributions))
        return sorted(scores, key=lambda score: (-score.total, score.team))
