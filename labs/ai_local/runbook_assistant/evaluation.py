"""Load the synthetic fixtures and score the text selected by the pipeline."""
from pathlib import Path

from labs.ai_local.citation_eval.evaluation import read, score
from labs.ai_local.retrieval_eval.evaluation import records

from .pipeline import MIN_EVIDENCE_TERMS, answer, extracts

DATA = Path(__file__).resolve().parent
METRICS = {
    "recall": "Recall@k",
    "citation_precision": "Citation precision",
    "grounded_coverage": "Grounded coverage",
    "abstention_accuracy": "Answer decision",
}


def load(directory=DATA):
    passages = records(directory / "passages.json", ("title",))
    for key, passage in passages.items():
        sentences = passage.get("sentences")
        if not isinstance(sentences, list) or not sentences or not all(
            isinstance(sentence, str) and sentence.strip() for sentence in sentences
        ):
            raise ValueError(f"Passage {key} needs at least one sentence")
        passage["body"] = " ".join(sentences)
    questions = records(directory / "questions.json", ("text",))
    judgments = read(directory / "judgments.json")
    if not passages or not questions or not isinstance(judgments, dict) or questions.keys() != judgments.keys():
        raise ValueError("Expected a corpus and a judgment for each question")

    source = {item["id"]: key for key, passage in passages.items() for item in extracts(key, passage)}
    for key, judgment in judgments.items():
        required = judgment["required"]
        relevance = judgment["relevant"]
        support = judgment["support"]
        if (not isinstance(required, list) or len(required) != len(set(required))
                or not set(required) <= support.keys() or not relevance.keys() <= passages.keys()):
            raise ValueError(f"Invalid required claims or relevant passages for {key}")
        for claim, cited in support.items():
            if claim not in source or set(cited) != {source[claim]} or not cited.keys() <= relevance.keys():
                raise ValueError(f"Invalid source judgment for {key} and {claim}")
    return passages, questions, judgments


def counts(numerator, denominator):
    return {"numerator": numerator, "denominator": denominator}


def evaluate(result, judgment):
    answer_data = result["answer"]
    chosen = answer_data["extracts"]
    # Each exact sentence is a claim. An emitted but unlabeled sentence still
    # contributes a citation pair, with an empty set of supporting passages.
    if answer_data["decision"] == "abstain":
        response = {"abstain": True}
    else:
        response = {"claims": {item["id"]: [item["passage_id"]] for item in chosen}}
    support = {**{item["id"]: {} for item in chosen}, **judgment["support"]}
    citation, coverage, abstention = score(response, {**judgment, "support": support})
    relevant = judgment["relevant"]
    retrieved = {hit["id"] for hit in result["ranked"]}
    return {
        "recall": counts(len(retrieved & relevant.keys()), len(relevant)),
        "citation_precision": counts(*citation),
        "grounded_coverage": counts(*coverage),
        "abstention_accuracy": counts(*abstention),
    }


def regressions(baseline, comparison):
    worse = []
    for key in METRICS:
        before, after = baseline[key], comparison[key]
        left, right = before["denominator"], after["denominator"]
        if left and right and after["numerator"] * left < before["numerator"] * right:
            worse.append(key)
    return worse


def report(passages, questions, judgments, k, weights):
    cases = []
    totals = {name: {key: counts(0, 0) for key in METRICS} for name in weights}
    for key, query in questions.items():
        question = query["text"]
        judgment = judgments[key]
        runs = {}
        for name, weight in weights.items():
            result = answer(question, passages, k, weight)
            result["metrics"] = evaluate(result, judgment)
            runs[name] = result
            for metric, value in result["metrics"].items():
                for field, amount in value.items():
                    totals[name][metric][field] += amount
        declines = []
        if len(runs) == 2:
            declines = regressions(runs["body-only"]["metrics"], runs["title-weighted"]["metrics"])
        cases.append({"id": key, "question": question, "judgment": judgment, "runs": runs,
                      "regressions": declines})

    configs = {name: {"k": k, "title_weight": weight, "minimum_evidence_terms": MIN_EVIDENCE_TERMS}
               for name, weight in weights.items()}
    return {
        "label": "Deterministic extractive QA over synthetic data",
        "configurations": configs,
        "cases": cases,
        "totals": totals,
    }
