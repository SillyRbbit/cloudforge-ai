# Train a booth ticket router

Audio handled six of the twelve historical tickets. Booth hardware and Session software handled three each. Now a technician writes: “Latch sticks. Reseating latch helps briefly.” Which team would the busiest-team rule choose? Which word would you expect to change a trained model’s decision?

From the repository root, train in memory and evaluate the six held-out incidents:

```sh
python3 -m labs.ai_local.ticket_router --compare
python3 -m labs.ai_local.ticket_router --compare --case Q203
python3 -m labs.ai_local.ticket_router --compare --case Q258
```

1. Inspect Q203. Write down the winner, the runner-up and their starting log-prior difference. Identify the word that most favored the winner and explain how its second occurrence affected the margin.
2. Before reading the review for Q258, decide how you would route a note about a playback meter showing signal drops when the saved waveform is intact. Compare the words the model recognized with those it ignored. What information did the technician use that the model missed?
3. Read the two confusion matrices. In each row, recall is the diagonal count over all held-out incidents reviewed for that team. Which team still loses a ticket to Audio after training?

## Reproduce the scores

Incident IDs are the keys in the frozen training and held-out fixtures. The human-reviewed held-out dispositions are in a separate file. The router receives only note text at prediction time. Both policies use the same six incidents.

Lowercase the text and extract runs matching `[a-z0-9]+`. Count every occurrence. The training text defines the vocabulary. Ignore unseen words at prediction time. For each team, start with the natural log of its fraction of training documents. For each known word, add its occurrence count in the incoming note times the natural log of:

```text
(training occurrences of the word for this team + 1)
 / (all training word occurrences for this team + training vocabulary size)
```

The largest score wins. Equal computed scores go to the alphabetically first team, as do equal document counts for the majority baseline. An all-unseen note leaves only the prior scores.

The case trace subtracts the runner-up’s contributions from the winner’s. Each word line already includes repetitions. Add the prior difference and the word lines to recover the final margin. Each displayed value is rounded to six decimals, so the sum can differ from the displayed margin by at most 0.0000005 times the number of rounded values involved, including the margin.

All tickets and review outcomes are synthetic. These six decisions demonstrate the arithmetic and an error mode of a word-count model.
