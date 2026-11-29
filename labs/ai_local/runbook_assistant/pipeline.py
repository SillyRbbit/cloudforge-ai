"""Deterministic retrieval and extraction using only question and passage text."""
from labs.ai_local.retrieval_eval.evaluation import rank, tokens

STOP_WORDS = frozenset(
    "a an and are at be can could do does for from how i in is it many me must of on "
    "or should the to was what when where which who will with you".split()
)
MIN_EVIDENCE_TERMS = 2


def extracts(passage_id, passage):
    """Give every source sentence a stable ID within the fixture."""
    for ordinal, text in enumerate(passage["sentences"], start=1):
        yield {"id": f"{passage_id}.{ordinal}", "passage_id": passage_id, "text": text}


def answer(question, passages, k, title_weight):
    if k < 1:
        raise ValueError("k must be positive")
    query_terms = tokens(question) - STOP_WORDS
    ranked = []
    selected = []
    hits = rank(" ".join(sorted(query_terms)), passages, title_weight)[:k]
    for hit in hits:
        passage = passages[hit.id]
        candidates = [
            {**extract, "matched_terms": sorted(tokens(extract["text"]) & query_terms)}
            for extract in extracts(hit.id, passage)
        ]
        ranked.append({
            "id": hit.id,
            "title": passage["title"],
            "score": hit.score,
            "body_matches": hit.body_terms,
            "title_matches": hit.title_terms,
            "best_sentence_match_count": max(len(item["matched_terms"]) for item in candidates),
        })
        if not selected:
            selected = [item for item in candidates if len(item["matched_terms"]) >= MIN_EVIDENCE_TERMS]

    if selected:
        decision = "answer"
        reason = f"{selected[0]['passage_id']} was the highest-ranked passage with qualifying sentences."
    elif not ranked:
        decision = "abstain"
        reason = "No passage matched the ranking terms."
    else:
        decision = "abstain"
        reason = f"No sentence in the top {k} matched at least {MIN_EVIDENCE_TERMS} distinct query terms."
    return {
        "query_terms": sorted(query_terms),
        "ranked": ranked,
        "answer": {"decision": decision, "reason": reason, "extracts": selected},
    }
