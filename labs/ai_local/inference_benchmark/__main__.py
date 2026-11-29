"""Compare local streaming inference at concurrency one and two."""
import argparse
from concurrent.futures import ThreadPoolExecutor
from functools import partial
import json
import math
from pathlib import Path
from statistics import median
import sys
from time import monotonic

from .client import RequestFailure, generate, loopback_endpoint, require_installed_model
from .demo import DEMO_MODEL, serve

PROMPTS = Path(__file__).with_name("prompts.json")
OPTIONS = {"num_predict": 32, "temperature": 0, "seed": 42}


def phase(request, prompts, concurrency):
    started = monotonic()
    with ThreadPoolExecutor(max_workers=concurrency) as pool:
        results = list(pool.map(request, prompts))
    wall = monotonic() - started
    successful = [result for result in results if result["status"] == "success"]
    count = len(successful)
    return {
        "concurrency": concurrency,
        "wall_ms": round(wall * 1000, 3),
        "requests": len(results),
        "successes": count,
        "failures": len(results) - count,
        "successful_requests_per_second": round(count / wall, 3),
        "median_first_text_ms": round(median(row["first_text_ms"] for row in successful), 3) if count else None,
        "median_elapsed_ms": round(median(row["elapsed_ms"] for row in successful), 3) if count else None,
        "median_sample_size": count,
        "results": results,
    }


def benchmark(endpoint, model, timeout, simulated):
    prompts = json.loads(PROMPTS.read_text(encoding="utf-8"))
    request = partial(generate, endpoint, model, options=OPTIONS, timeout=timeout)
    warmup = request(prompts["warmup"])
    phases = [phase(request, prompts["measured"], concurrency) for concurrency in (1, 2)] if warmup["status"] == "success" else []
    return {
        "evidence": "simulator measurements" if simulated else "local Ollama measurements",
        "configuration": {
            "endpoint": endpoint.url,
            "model": model,
            "options": OPTIONS,
            "timeout_seconds": timeout,
            "warmup_requests": 1,
            "measured_prompt_ids": [prompt["id"] for prompt in prompts["measured"]],
            "phase_order": [1, 2],
        },
        "warmup": warmup,
        "phases": phases,
    }


def measurement(value):
    return f"{value:.1f} ms" if value is not None else "N/A"


def display(data):
    config = data["configuration"]
    warmup = data["warmup"]
    print(f"Streaming inference benchmark | {data['evidence']}")
    print(f"Model {config['model']} | output cap {config['options']['num_predict']} tokens | "
          f"request deadline {config['timeout_seconds']:g}s")
    print(f"Warm-up | {warmup['status']} | first text {measurement(warmup['first_text_ms'])} | "
          f"elapsed {measurement(warmup['elapsed_ms'])}")
    if warmup["generated_tokens"] is not None:
        print(f"  Reported output tokens {warmup['generated_tokens']}")
    if warmup["error"]:
        print(f"  {warmup['error']} Measured phases were skipped.")
    for entry in data["phases"]:
        print(f"\nConcurrency {entry['concurrency']} | {entry['successes']}/{entry['requests']} successful | "
              f"{entry['failures']} failed | {entry['successful_requests_per_second']:.2f} successful requests/s")
        print(f"  Median first text {measurement(entry['median_first_text_ms'])} | "
              f"median end to end {measurement(entry['median_elapsed_ms'])} | n={entry['median_sample_size']}")
        for result in entry["results"]:
            line = (f"  {result['prompt_id']} | {result['status']} | first text {measurement(result['first_text_ms'])}"
                    f" | elapsed {measurement(result['elapsed_ms'])}")
            if result["generated_tokens"] is not None:
                line += f" | reported output tokens {result['generated_tokens']}"
            print(line)
            if result["error"]:
                print(f"    {result['error']}")


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__)
    mode = parser.add_mutually_exclusive_group(required=True)
    mode.add_argument("--demo", action="store_true", help="use a disposable loopback simulator")
    mode.add_argument("--url", help="use an already-running Ollama server at a numeric loopback URL")
    parser.add_argument("--model", help="exact installed local model name for Ollama mode")
    parser.add_argument("--timeout", type=float, default=30, metavar="SECONDS", help="request deadline, 0.1–120s")
    parser.add_argument("--json", action="store_true", help="emit measurements and configuration as JSON")
    args = parser.parse_args(argv)
    if (args.url is not None) != (args.model is not None):
        parser.error("--url and --model must be supplied together")
    if not math.isfinite(args.timeout) or not 0.1 <= args.timeout <= 120:
        parser.error("--timeout must be between 0.1 and 120 seconds")
    try:
        if args.demo:
            with serve() as endpoint:
                result = benchmark(endpoint, DEMO_MODEL, args.timeout, simulated=True)
        else:
            endpoint = loopback_endpoint(args.url)
            require_installed_model(endpoint, args.model, args.timeout)
            result = benchmark(endpoint, args.model, args.timeout, simulated=False)
    except (RequestFailure, ValueError, OSError) as exc:
        print(f"Benchmark unavailable — {exc}", file=sys.stderr)
        return 2
    if args.json:
        print(json.dumps(result, indent=2, sort_keys=True))
    else:
        display(result)
    return int(result["warmup"]["status"] != "success" or any(entry["failures"] for entry in result["phases"]))


if __name__ == "__main__":
    sys.exit(main())
