"""Read synthetic ticket responses from an existing, local Ollama runtime."""
import json
from time import monotonic

from labs.ai_local.inference_benchmark.client import RequestFailure, open_response

from .ticket import Observation, SCHEMA


def extract(endpoint, model, note, constrained):
    prompt = (
        "Extract the affected recording booth, symptom category and assigned ticket "
        "from this note. Follow corrections. Use null for each unknown fact. "
        "Return exactly one JSON object matching this schema:\n"
        + json.dumps(SCHEMA) + "\nIncident note:\n" + note
    )
    payload = {
        "model": model, "stream": False, "prompt": prompt,
        "options": {"seed": 17, "temperature": 0, "num_predict": 128},
    }
    if constrained:
        payload["format"] = SCHEMA
    limit = 64 * 1024
    try:
        with open_response(endpoint, "POST", "/api/generate", payload, monotonic() + 30) as response:
            body = response.read(limit + 1)
        if len(body) > limit:
            return Observation(error="response exceeded 64 KiB")
        envelope = json.loads(body)
        if (not isinstance(envelope, dict) or "error" in envelope or envelope.get("done") is not True
                or not isinstance(envelope.get("response"), str)):
            return Observation(error="expected a completed Ollama response")
        return Observation(raw=envelope["response"])
    except RequestFailure as exc:
        return Observation(error=f"{exc.status}: {exc}")
    except (ValueError, RecursionError):
        return Observation(error="malformed Ollama response envelope")
