"""Weight-only symmetric INT8 quantization for a small linear layer."""
from dataclasses import dataclass
from math import fsum


LIMIT = 127


def scale_for(magnitudes):
    peak = max(magnitudes)
    return peak / LIMIT if peak else 1.0


@dataclass
class QuantizedWeights:
    scales: list
    codes: list

    def reconstruct(self):
        rows = []
        for i, row in enumerate(self.codes):
            scale = self.scales[0] if len(self.scales) == 1 else self.scales[i]
            rows.append([code * scale for code in row])
        return rows


def quantize(weights, *, per_row):
    if per_row:
        scales = [scale_for(abs(w) for w in row) for row in weights]
    else:
        scales = [scale_for(abs(w) for row in weights for w in row)]
    codes = []
    for i, row in enumerate(weights):
        scale = scales[i] if per_row else scales[0]
        codes.append([max(-LIMIT, min(LIMIT, round(w / scale))) for w in row])
    return QuantizedWeights(scales, codes)


def scores(weights, bias, inputs):
    return [
        b + fsum(w * x for w, x in zip(row, inputs, strict=True))
        for row, b in zip(weights, bias, strict=True)
    ]


def winner(values):
    """Return the 1-based output number. The first row wins an exact tie."""
    return 1 + max(range(len(values)), key=values.__getitem__)
