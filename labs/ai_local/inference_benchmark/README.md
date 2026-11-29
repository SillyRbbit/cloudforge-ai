# Measure streaming inference on loopback

Predict what will happen to each request's latency and to total throughput when two requests overlap. Run the simulator from the repository root.

```sh
python3 -m labs.ai_local.inference_benchmark --demo
python3 -m labs.ai_local.inference_benchmark --demo --json
```

Compare the two batches. Divide successful requests by the batch wall time from JSON to check the throughput calculation. Pick a prompt and compare its first-text and end-to-end timings between batches. The simulator uses independent handler threads and fixed delays between scripted frames. Its measurements illustrate overlap in this script. They provide no hardware or answer-quality measurement.

## Use an installed model

If Ollama is already running on your machine, supply its numeric loopback URL and the exact installed model name, including its tag if listed.

```sh
python3 -m labs.ai_local.inference_benchmark --url http://127.0.0.1:11434 --model MODEL
```

The client checks the local model inventory before sending any bundled prompt. Remote-backed inventory entries and cloud model names are excluded. The client uses direct HTTP connections, accepts no redirects, and sends generation requests only to the supplied numeric loopback host. The benchmark has no install, pull, or runtime lifecycle commands. [Ollama model inventory](https://docs.ollama.com/api/tags) · [Generation and streaming](https://docs.ollama.com/api/streaming) · [Ollama API specification](https://github.com/ollama/ollama/blob/main/docs/openapi.yaml)

## Read the report

Both phases use the same model, four synthetic prompts, temperature 0, seed 42 and a requested output cap of 32 tokens. A separate warm-up request precedes the measured phases. The phases run in order, so warming and caching can carry over. Request time is measured from the start of the worker's HTTP request, and phase wall time includes scheduling those workers.

| Measurement | Meaning |
| --- | --- |
| First text | Time until the first NDJSON frame with a nonempty `response` string. Empty response strings and thinking-only content do not count. |
| End to end | Time until a valid `done: true` frame or a failure. A stream needs generated text and a final frame to count as successful. |
| Throughput | Successful requests divided by measured batch wall time, including time spent on failed requests. |
| Medians | Successful requests only, with the sample size shown as `n`. No successful requests gives N/A. |
| Output tokens | The final frame's `eval_count`, when the runtime supplies a valid count. JSON uses `null` when the count is unavailable. |

The deadline defaults to 30 seconds per request. Override it with `--timeout` between 0.1 and 120 seconds. A failed warm-up ends the comparison. Exit 0 means all requests succeeded, exit 1 means a warm-up or measured request failed, and exit 2 means the benchmark could not start. JSON includes per-request outcomes and timings. Repeated runs can produce different timings.

For your notes, record the evidence label, model, sample size, median first-text latency, median end-to-end latency and throughput for each phase. Explain one observed tradeoff. A real-model run measures the selected local runtime under that workload without identifying the device that executed it.
