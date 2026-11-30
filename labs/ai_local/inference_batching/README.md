# Who benefits from batching?

Four synthetic requests arrive at 0, 1, 2, and 3 ms. Each needs 4 ms of work. One worker can take one request immediately or wait up to 5 ms to collect four. Predict when the first and last requests finish in each policy. Which request would you rather be?

From the repository root:

```sh
python3 -m labs.ai_local.inference_batching --compare
python3 -m labs.ai_local.inference_batching --compare --scenario burst
```

Follow B1 and B4 through both schedules. Each batch takes **4 ms of setup plus the largest work value** among its members. Everyone in that batch finishes together. Count the setup periods each request waits through and check your predictions against the finish timestamps. Use the per-request table to distinguish the absolute finish time from latency measured since arrival.

Now replay the same sparse arrivals twice, changing only the window:

```sh
python3 -m labs.ai_local.inference_batching --compare --scenario sparse --window-ms 5
python3 -m labs.ai_local.inference_batching --compare --scenario sparse --window-ms 0
```

Write down S1's arrival, start and finish from each bounded-batching trace. Did a second request arrive in time to share its setup? Explain what the extra wait bought in this case. For a different tradeoff, inspect M1 in the mixed scenario: how much of its latency comes from waiting to dispatch, and how much from sharing service with a longer request?

## Reading the simulated clock

- The worker serves up to four waiting requests in arrival order. Simultaneous arrivals keep their fixture order. A batch becomes eligible at the earlier of the fourth arrival or the oldest request's arrival plus the window. When the two triggers coincide, the trace reports “four waiting.”
- A busy worker finishes its current batch before dispatching again. It counts arrivals at the exact dispatch time when filling the next batch. An expired deadline stays expired. A zero window still allows requests already waiting together to batch.
- Queue wait runs from arrival to start. End-to-end latency runs from arrival to finish. Elapsed time runs from the first arrival to the last finish and includes idle gaps. Throughput divides the completed request count by that elapsed time in seconds.
- This offline simulator uses integer milliseconds and one simplified service formula for both policies. It measures the consequences of the scheduling rule under that assumption. Real inference hardware, token streaming and Ollama performance are outside the model.
