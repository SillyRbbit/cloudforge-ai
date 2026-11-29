"""Validate a runbook comparison report and evaluate its release rules."""
from fractions import Fraction
import json


METRICS = ("grounded_coverage", "abstention_accuracy", "citation_precision", "recall")


class InvalidReport(ValueError):
    pass


def require(condition, message):
    if not condition:
        raise InvalidReport(message)


def unique_object(pairs):
    result = {}
    for key, value in pairs:
        require(key not in result, f"Duplicate JSON key {key!r}.")
        result[key] = value
    return result


def invalid_constant(value):
    raise InvalidReport(f"{value} is not a JSON number.")


def load(path):
    return json.loads(path.read_text(encoding="utf-8"), object_pairs_hook=unique_object,
                      parse_constant=invalid_constant)


def nonempty_text(value):
    return isinstance(value, str) and bool(value.strip())


def read_counts(raw, label):
    require(isinstance(raw, dict) and raw.keys() == {"numerator", "denominator"},
            f"{label} needs numerator and denominator.")
    numerator, denominator = raw["numerator"], raw["denominator"]
    require(type(numerator) is int and type(denominator) is int and 0 <= numerator <= denominator,
            f"{label} needs integer counts with 0 ≤ numerator ≤ denominator.")
    return numerator, denominator


def metrics(record, label):
    require(isinstance(record, dict), f"{label} needs a metrics object.")
    return {metric: read_counts(record.get(metric), f"{label} {metric}") for metric in METRICS}


def read_judgment(case, label):
    judgment = case.get("judgment")
    require(isinstance(judgment, dict), f"{label} needs a shared reference judgment.")
    required, support, relevant = (judgment.get(key) for key in ("required", "support", "relevant"))
    require(isinstance(required, list) and all(nonempty_text(item) for item in required)
            and len(set(required)) == len(required), f"{label} needs unique required claim IDs.")
    require(isinstance(support, dict) and isinstance(relevant, dict) and set(required) <= support.keys(),
            f"{label} needs support labels and relevant passages for its reference.")
    require(all(nonempty_text(key) and nonempty_text(reason) for key, reason in relevant.items()),
            f"{label} has an invalid relevant passage judgment.")
    for claim, passages in support.items():
        require(nonempty_text(claim) and isinstance(passages, dict) and bool(passages)
                and passages.keys() <= relevant.keys() and all(nonempty_text(reason) for reason in passages.values()),
                f"{label} has an invalid support label for {claim!r}.")
    return judgment


def read_run(run, judgment, label):
    require(isinstance(run, dict), f"Missing result for {label}.")
    require(run.get("judgment", judgment) == judgment, f"{label} uses a different reference judgment.")
    values = metrics(run.get("metrics"), label)
    answer = run.get("answer")
    require(isinstance(answer, dict) and answer.get("decision") in ("answer", "abstain")
            and nonempty_text(answer.get("reason")) and isinstance(answer.get("extracts"), list),
            f"{label} needs an answer decision, reason, and extracts.")

    abstained = answer["decision"] == "abstain"
    extracts = answer["extracts"]
    require(bool(extracts) != abstained, f"{label} answer decision disagrees with its extracts.")
    grounded = set()
    evidence = []
    required = set(judgment["required"])
    for item in extracts:
        require(isinstance(item, dict) and all(nonempty_text(item.get(field)) for field in ("id", "passage_id", "text")),
                f"{label} has an invalid extract.")
        claim, passage = item["id"], item["passage_id"]
        if claim in required and passage in judgment["support"][claim]:
            grounded.add(claim)
        evidence.append({field: item[field] for field in ("id", "passage_id", "text")})

    require(values["grounded_coverage"] == (len(grounded), len(required)),
            f"{label} grounded coverage disagrees with its extracts and reference.")
    require(values["abstention_accuracy"] == (int(abstained == (not required)), 1),
            f"{label} abstention accuracy disagrees with its decision and reference.")
    return values, {"grounded_coverage": count_record(values["grounded_coverage"]),
                    "decision": answer["decision"], "reason": answer["reason"], "extracts": evidence}


def count_record(pair):
    return {"numerator": pair[0], "denominator": pair[1]}


def decreased(before, after):
    return before[1] > 0 and after[1] > 0 and Fraction(*after) < Fraction(*before)


def compare(data, baseline, candidate):
    names = (baseline, candidate)
    require(nonempty_text(baseline) and nonempty_text(candidate) and baseline != candidate,
            "Choose two distinct configurations.")
    require(isinstance(data, dict), "Expected a comparison report object.")
    configs, cases, reported = (data.get(key) for key in ("configurations", "cases", "totals"))
    require(isinstance(configs, dict) and all(isinstance(configs.get(name), dict) for name in names),
            "Report is missing a selected configuration.")
    require(isinstance(cases, list) and bool(cases), "Report needs at least one case.")
    require(isinstance(reported, dict), "Report is missing its reported totals.")

    totals = {name: {metric: (0, 0) for metric in METRICS} for name in names}
    findings = []
    ids = set()
    unanswerable = 0
    for case in cases:
        require(isinstance(case, dict) and nonempty_text(case.get("id")), "Each case needs a nonempty ID.")
        case_id = case["id"]
        require(case_id not in ids, f"Duplicate case ID {case_id!r}.")
        ids.add(case_id)
        label = f"Case {case_id!r}"
        require(nonempty_text(case.get("question")), f"{label} needs a question.")
        judgment = read_judgment(case, label)
        required = judgment["required"]
        unanswerable += not required
        runs = case.get("runs")
        require(isinstance(runs, dict), f"{label} needs a result for each selected configuration.")
        traces, coverage = {}, {}
        for name in names:
            values, traces[name] = read_run(runs.get(name), judgment, f"{label}, {name}")
            coverage[name] = values["grounded_coverage"]
            for metric, (numerator, denominator) in values.items():
                previous_n, previous_d = totals[name][metric]
                totals[name][metric] = (previous_n + numerator, previous_d + denominator)

        rule = None
        if decreased(coverage[baseline], coverage[candidate]):
            rule = "case_coverage_decreased"
        elif not required and traces[baseline]["decision"] == "abstain" and traces[candidate]["decision"] == "answer":
            rule = "lost_abstention"
        if rule:
            findings.append({"rule": rule, "case_id": case_id, "question": case["question"],
                             "required": required, "baseline": traces[baseline], "candidate": traces[candidate]})

    for name in names:
        published = metrics(reported.get(name), f"Reported totals for {name}")
        for metric, actual in totals[name].items():
            require(published[metric] == actual,
                    f"Reported {metric} total for {name} disagrees with the sum of its case counts.")

    pooled = {name: totals[name]["grounded_coverage"] for name in names}
    findings.sort(key=lambda finding: finding["case_id"])
    if decreased(pooled[baseline], pooled[candidate]):
        findings.insert(0, {"rule": "pooled_coverage_decreased"})
    return {
        "status": "blocked" if findings else "pass",
        "baseline": baseline,
        "candidate": candidate,
        "pooled_grounded_coverage": {name: count_record(pooled[name]) for name in names},
        "case_count": len(ids),
        "unanswerable_cases": unanswerable,
        "findings": findings,
    }
