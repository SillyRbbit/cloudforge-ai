# When rounding changes the winning output

A two-input classifier has weight rows `[100, -100]` and `[0.25, 0.25]`, with biases `[0.25, 0]`. For input `[1, 1]`, the large weights cancel. Calculate both original scores on paper. If the largest magnitude in the entire matrix determines the size of one rounding step, which weights do you predict will disappear?

From the repository root with Python 3.10 or later:

```sh
python3 -m labs.ai_local.weight_quantization --compare
python3 -m labs.ai_local.weight_quantization --compare --case balanced
```

1. In the shared-scale trace, divide a small weight by the displayed scale. Round to the nearest integer and multiply back by the scale. Use those reconstructed weights to calculate the two scores again. Which output wins now?
2. Repeat for the small row using its own scale. Both encodings allow exactly the same integer codes per weight. Explain why the second row can recover its contribution when its scale changes. Count the scales stored in each encoding.
3. Try `--case right-only`. Can an output score change while the winner stays the same? Use that case to explain why the report includes both agreement and score error.

## Arithmetic

- Treat either the entire matrix or each output row as one group. The scale is the largest absolute weight in the group divided by 127. An all-zero group uses scale 1 and encodes all weights as zero.
- Divide each weight by its scale, round to the nearest integer (exact halves go to the even integer), then clamp to the inclusive range from -127 to 127. The zero point is 0. Reconstruct each weight by multiplying its integer code by its group scale.
- For each output row, take the dot product with the original input and add the original bias. The highest score wins. Outputs are numbered from 1, and the lowest-numbered output wins an exact tie.
- Agreement counts inputs where the quantized and original winners match, divided by all seven inputs. Maximum absolute score error takes the largest absolute difference across every input and output, including losing outputs.

These are synthetic inputs without ground-truth labels. The program represents the codes using Python integers and computes scores using reconstructed floating-point weights. The trace shows one stored scale for the shared encoding and two for the per-row encoding. Runtime memory, packed model size and hardware speed are outside this experiment.
