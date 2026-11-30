"""Compare original and reconstructed linear classifier weights on fixed synthetic inputs."""
import argparse
import json
from pathlib import Path

from .quantization import quantize, scores, winner


def main(argv=None):
    fixture = json.loads(Path(__file__).with_name("classifier.json").read_text(encoding="utf-8"))
    inputs = fixture["inputs"]
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--compare", action="store_true", required=True, help="compare all three methods")
    parser.add_argument("--case", choices=inputs, help="also inspect the arithmetic for one input")
    args = parser.parse_args(argv)

    original, bias = fixture["weights"], fixture["bias"]
    encoded = {
        "Shared INT8": quantize(original, per_row=False),
        "Per-row INT8": quantize(original, per_row=True),
    }
    weights = {"Original": original}
    weights.update({name: matrix.reconstruct() for name, matrix in encoded.items()})
    outputs = {
        name: {case: scores(matrix, bias, x) for case, x in inputs.items()}
        for name, matrix in weights.items()
    }

    print("Synthetic linear classifier | winning output (1-based)")
    print(f"{'Input':<16}" + "".join(f"{name:>16}" for name in weights))
    for case in inputs:
        print(f"{case:<16}" + "".join(f"{winner(outputs[name][case]):>16}" for name in weights))

    print("\nAgreement with original classifier | all inputs, no ground-truth labels")
    print("Method          Same winner    Max absolute output-score error")
    for name in encoded:
        matches = sum(winner(outputs[name][case]) == winner(outputs["Original"][case]) for case in inputs)
        error = max(abs(value - reference) for case in inputs
                    for value, reference in zip(outputs[name][case], outputs["Original"][case], strict=True))
        print(f"{name:<15} {matches}/{len(inputs):<12} {error:g}")

    if args.case:
        case = args.case
        print(f"\n{case} | input {inputs[case]} | bias {bias}")
        print(f"Original weights: {original}")
        for name, matrix in weights.items():
            print(name)
            if name in encoded:
                print(f"  Scales: {encoded[name].scales}")
                print(f"  Integer codes: {encoded[name].codes}")
                print(f"  Reconstructed weights: {matrix}")
            values = outputs[name][case]
            print(f"  Output scores: {values} | winner: output {winner(values)}")


if __name__ == "__main__":
    main()
