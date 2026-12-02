# Time a CKA mock from the facilitator terminal

Keep the browser and learner terminal with the learner. Use a separate local terminal on macOS or Linux with Python 3.10+ and a clock synchronized to the app host. Choose a new anonymous log filename outside the repository for each session.

After the learner selects **Start 30-minute mock**, open the console from the repository root:

```sh
python3 labs/cka-local/mock-pilot/facilitator.py console ~/cka-observation.jsonl --form B
```

Use A or B to match the reserved form. At the first prompt enter **only the deadline** of the running attempt, in ISO 8601 with its timezone. The signed-in mock's response has a `deadline` field with the full timestamp. Use that value directly, including fractional seconds. The server sets this deadline at Start plus 1,800 seconds. The console derives Start from it and records offsets in whole elapsed seconds. Time before opening the console is unknown. Operator setup before Start is outside the timing window.

## Observe

Type a key and press Enter as the event happens. Each accepted event is flushed to the log immediately. The console has no connection to the app, browser, learner shell or cluster.

| Keys | Observation |
|---|---|
| 1–4 | Enter a ticket, or return to it. Changing ticket ends the previous visit and any confirmed work. |
| s | The learner deliberately skips the current ticket. |
| + / - | Begin / end work you can directly confirm on the current ticket. |
| a | Terminal access first observed ready. This records a milestone. Use w / e separately if access delayed work. |
| w / e | Begin / end an environment wait. Starting a wait closes confirmed work. Press + if work visibly resumes. A wait can span ticket changes. |
| h / H | Help requested / given. These are timestamped points. |
| g / o | Observation lost / regained. The gap clears the ticket, wait and work state. Select the ticket you actually see on return. |
| f | Submission observed before the deadline. |
| x | The app showed expiry. Records the end at the original deadline. |
| q / ? | Save a pause and quit / show keys. |

Reopen with the same console command and log path. Following an abrupt interruption, time since the last durable event becomes unknown. During a normal exit, q records the observation boundary, capped at 30:00. Use x to confirm expiry separately. After a gap, a second visit to a ticket means it was observed again. The learner's actions during the gap remain unknown.

After finishing, ask “Which instruction did you reread?” and “Where did you spend time deciding what to do?” Record a ticket and a category, for example `r1 wording` and `d2 approach`. Available categories are shown in the console. Unanswered fields remain unrecorded. The log accepts fixed codes and contains no free-text debrief, learner identifier, shell history or grading details. Close with q.

## Render the report

```sh
python3 labs/cka-local/mock-pilot/facilitator.py report ~/cka-observation.jsonl
```

The command writes Markdown to stdout. Redirect it to a local file to keep a copy. Close the console first. Elapsed time partitions into confirmed work, environment wait, other observed time, and unknown time. Each visit shows its portion of confirmed work and wait. Adding those columns to the visit duration would count the same time twice. A partial report marks the interval after the last recorded event unknown. A passed deadline without an observed submission is reported separately from facilitator-confirmed expiry.

## Try the five-minute example

Run the report command with `labs/cka-local/mock-pilot/synthetic-five-minutes.jsonl` as its input. This synthetic Form B session starts at 10:00:00 UTC. Access arrives at 10:00:28. Submission is observed at 10:05:00.

- Ticket 1 is visited from 0:00 to 1:30 and from 3:30 to 5:00. Its 3:00 total includes 1:02 + 1:20 of confirmed work and 0:28 waiting.
- Ticket 2 is visited from 1:30 to 3:00. Its 1:30 includes 0:20 + 0:30 of confirmed work and 0:20 waiting.
- The observation gap from 3:00 to 3:30 belongs to neither ticket. Across the session, 3:12 work + 0:48 wait + 0:30 other observed + 0:30 unknown = 5:00. The access delay is already included in the first wait.
