"""
Accuracy evaluation script.

Usage:
    python evaluate.py                              # compare output.json vs ground_truth.json
    python evaluate.py --output my_output.json     # use a custom output file
    python evaluate.py --verbose                   # show per-email breakdown for wrong fields
"""

import json
import argparse
from pathlib import Path
from typing import Optional


EVALUATED_FIELDS = [
    "product_line",
    "origin_port_code",
    "origin_port_name",
    "destination_port_code",
    "destination_port_name",
    "incoterm",
    "cargo_weight_kg",
    "cargo_cbm",
    "is_dangerous",
]


def normalize_value(v) -> str | None:
    """Normalize a value for comparison."""
    if v is None:
        return None
    if isinstance(v, float):
        return str(round(v, 2))
    if isinstance(v, bool):
        return str(v).lower()
    return str(v).strip().lower()


def fields_match(predicted, expected) -> bool:
    """Compare two field values."""
    # Both None
    if predicted is None and expected is None:
        return True
    # One None
    if predicted is None or expected is None:
        return False
    # Both floats — compare after rounding to 2 decimal places
    if isinstance(expected, (int, float)) and isinstance(predicted, (int, float)):
        return round(float(predicted), 2) == round(float(expected), 2)
    # Booleans
    if isinstance(expected, bool) and isinstance(predicted, bool):
        return predicted == expected
    # Strings: case-insensitive, stripped
    return str(predicted).strip().lower() == str(expected).strip().lower()


def evaluate(
    output_path: Path,
    truth_path: Path,
    verbose: bool = False,
) -> dict:
    with open(output_path) as f:
        predictions = {r["id"]: r for r in json.load(f)}
    with open(truth_path) as f:
        ground_truth = {r["id"]: r for r in json.load(f)}

    total_fields = 0
    correct_fields = 0
    field_stats: dict[str, dict] = {f: {"correct": 0, "total": 0} for f in EVALUATED_FIELDS}
    wrong_emails: list[dict] = []

    all_ids = sorted(set(predictions) | set(ground_truth))

    for eid in all_ids:
        pred = predictions.get(eid)
        truth = ground_truth.get(eid)

        if pred is None:
            print(f"  ⚠ {eid}: missing from output.json")
            continue
        if truth is None:
            print(f"  ⚠ {eid}: missing from ground_truth.json")
            continue

        email_wrong: list[str] = []
        for field in EVALUATED_FIELDS:
            p_val = pred.get(field)
            t_val = truth.get(field)
            match = fields_match(p_val, t_val)
            field_stats[field]["total"] += 1
            total_fields += 1
            if match:
                field_stats[field]["correct"] += 1
                correct_fields += 1
            else:
                email_wrong.append(
                    f"    {field}: predicted={repr(p_val)!s:40s} expected={repr(t_val)}"
                )

        if email_wrong:
            wrong_emails.append({"id": eid, "errors": email_wrong})

    overall_pct = correct_fields / total_fields * 100 if total_fields > 0 else 0.0

    # ─── Print report ─────────────────────────────────────────────────────
    print("\n" + "=" * 65)
    print("  FREIGHT EMAIL EXTRACTION — ACCURACY REPORT")
    print("=" * 65)

    print(f"\n  Emails evaluated : {len(all_ids)}")
    print(f"  Total fields     : {total_fields}")
    print(f"  Correct fields   : {correct_fields}")
    print(f"  Overall accuracy : {overall_pct:.1f}%\n")

    print("  Per-field accuracy:")
    print("  " + "-" * 50)
    for field in EVALUATED_FIELDS:
        s = field_stats[field]
        pct = s["correct"] / s["total"] * 100 if s["total"] > 0 else 0
        bar = "█" * int(pct / 5) + "░" * (20 - int(pct / 5))
        print(f"  {field:<25s} {bar}  {pct:5.1f}%  ({s['correct']}/{s['total']})")

    print()

    if verbose and wrong_emails:
        print(f"\n  Wrong predictions ({len(wrong_emails)} emails):")
        print("  " + "-" * 50)
        for we in wrong_emails:
            print(f"\n  {we['id']}:")
            for err in we["errors"]:
                print(err)

    if not verbose and wrong_emails:
        print(f"  Run with --verbose to see details for {len(wrong_emails)} emails with errors.")

    print()

    return {
        "overall_accuracy": overall_pct,
        "correct": correct_fields,
        "total": total_fields,
        "per_field": {
            f: round(field_stats[f]["correct"] / field_stats[f]["total"] * 100, 1)
            for f in EVALUATED_FIELDS
            if field_stats[f]["total"] > 0
        },
    }


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description="Evaluate extraction accuracy.")
    parser.add_argument("--output", default="output.json", help="Path to predictions file")
    parser.add_argument("--truth", default="ground_truth.json", help="Path to ground truth file")
    parser.add_argument("--verbose", action="store_true", help="Show per-email error details")
    args = parser.parse_args()

    evaluate(Path(args.output), Path(args.truth), verbose=args.verbose)
