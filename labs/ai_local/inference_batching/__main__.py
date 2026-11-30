"""Explore which requests gain or lose time under bounded inference batching."""
import argparse
import json
from pathlib import Path

from .simulation import Request, simulate


def print_schedule(label, batches):
    print(f"\n{label} batches (ms)")
    print("Start  Finish  Members            Dispatch trigger")
    for batch in batches:
        ids = ", ".join(r.id for r in batch.members)
        print(f"{batch.start:>5}  {batch.finish:>6}  {ids:<17}  {batch.reason}")


def timings(batches):
    return {r.id: (batch.start - r.arrival, batch.finish - r.arrival)
            for batch in batches for r in batch.members}


def summary(label, batches, times):
    elapsed = batches[-1].finish - batches[0].members[0].arrival
    count = len(times)
    worst = max(latency for wait, latency in times.values())
    print(f"{label:<15} {count:>9} {elapsed:>11} {1000 * count / elapsed:>13.2f} {worst:>17}")


def compare(name, requests, window_ms):
    single = simulate(requests)
    batched = simulate(requests, window_ms)
    print(f"\n{name} | batching window {window_ms} ms")
    print_schedule("Single", single)
    print_schedule("Bounded", batched)
    single_times, batch_times = timings(single), timings(batched)
    print("\nAll times in ms. Wait = start - arrival. Latency = finish - arrival.")
    print("ID   Arrival  Work  Single wait/latency  Batched wait/latency  Batching effect")
    for request in requests:
        wait, latency = single_times[request.id]
        batch_wait, batch_latency = batch_times[request.id]
        delta = batch_latency - latency
        effect = "same finish"
        if delta:
            effect = f"{abs(delta)} ms {'later' if delta > 0 else 'earlier'}"
        print(f"{request.id:<4} {request.arrival:>7} {request.work:>5} {wait:>10}/{latency:<8} "
              f"{batch_wait:>11}/{batch_latency:<8} {effect}")
    print("\nPolicy          Completed  Elapsed ms    Requests/s  Worst latency ms")
    summary("Single", single, single_times)
    summary("Bounded", batched, batch_times)


def main(argv=None):
    scenarios = json.loads(Path(__file__).with_name("scenarios.json").read_text(encoding="utf-8"))
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--compare", action="store_true", required=True, help="run both dispatch policies")
    parser.add_argument("--scenario", choices=scenarios, help="default: run all scenarios")
    parser.add_argument("--window-ms", type=int, default=5, help="oldest request's batching window (default 5)")
    args = parser.parse_args(argv)
    if args.window_ms < 0:
        parser.error("--window-ms must be nonnegative")
    print("Deterministic simulator | one worker | service = 4 ms setup + largest work in batch")
    for name in ([args.scenario] if args.scenario else scenarios):
        compare(name, [Request(**r) for r in scenarios[name]], args.window_ms)


if __name__ == "__main__":
    main()
