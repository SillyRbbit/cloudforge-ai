# Extract a recording-booth ticket

A runner needs the affected booth, the symptom, and the assigned ticket number. The dispatch form can check the shape of a booth ID. What would it take to check that the runner goes to the right door?

## Replay the six incidents

From the repository root, predict which of these a schema can prevent: a trailing comma, a numeric booth ID, a fabricated ticket number, and an earlier booth ID that the reporter corrected. Then run the offline comparison.

```sh
python3 -m labs.ai_local.structured_output --demo
python3 -m labs.ai_local.structured_output --demo --case corrected-booth
```

Read the original note aloud and point to the words that establish the affected booth. Compare the raw responses and the three field comparisons. Which score changed on this case? Which two scores stayed the same? Inspect `--case no-ticket` next. Explain why an explicit null, an omitted key and an invented ticket number receive different judgments.

Both demo columns replay scripted responses from `replay.json`. The names “prompt only” and “schema format” identify two teaching conditions. Their scores describe these synthetic examples. You can audit the notes in `notes.json` and their separately reviewed tickets in `expected.json`.

## Read the scores

Each column uses all attempted notes as its denominator, including attempts with runtime errors. Selecting one case changes the denominator to one.

- **JSON parsed** requires one complete JSON value. Markdown fences, trailing text, NaN and Infinity fail.
- **Schema compliant** requires an object with exactly three unique keys. Each may be null. Otherwise `booth_id` is B- plus two digits, `ticket_id` is T- plus three digits, and `symptom` is hum, clicks or silence. Duplicate names can parse as JSON, but the evaluator rejects the ambiguous object before comparing fields.
- **Exact ticket** requires a compliant ticket whose three values all match the reviewed note. A single wrong booth or invented ticket loses whole-ticket credit.

For a portfolio note, cite one case that improved and one that regressed. Give the before-and-after whole-ticket counts and explain what you would check before sending an operator.

## Try an installed local model

With Ollama already serving the installed model on the specified numeric loopback address, run:

```sh
python3 -m labs.ai_local.structured_output --url http://127.0.0.1:11435 --model qwen2.5:0.5b
```

Use `--case corrected-booth` to send just that note twice. The client reads the installed-model inventory, then sends each selected note to the generation endpoint twice. Both requests contain the same extraction instructions and schema in the prompt, and use the same model, seed (17), temperature (0) and output cap (128 tokens). The second request also supplies the schema object in the API's `format` field. Each generation has a 30-second deadline and a 64 KiB response limit. [Ollama structured outputs](https://docs.ollama.com/capabilities/structured-outputs) · [Generate API](https://docs.ollama.com/api/generate)

The real run scores whatever text the runtime returns, including malformed text. A failed preflight ends the run before scoring. A failed generation appears under runtime failures, earns zero credit and makes the command exit nonzero. Completed comparisons exit zero even when tickets contain errors.
