"""Compare a planned level schedule with measured Revit elevations in millimetres."""
import argparse
import json
import math
from pathlib import Path


def index_rows(rows, observed, findings):
    if not isinstance(rows, list) or (not rows and not observed):
        raise ValueError("Expected a nonempty plan and a list of measured levels")
    named, seen_ids = {}, set()
    for row in rows:
        name = row["name"]
        value = row["elevation_mm"]
        if not isinstance(name, str) or not name.strip() or type(value) not in (float, int) or not math.isfinite(value):
            raise ValueError("Each level needs a nonblank name and finite elevation_mm")
        name = name.strip()
        if name in named:
            findings.append({"duplicate_name": name, "table": "observed" if observed else "expected"})
        named[name] = value
        if observed:
            ident = row["element_id"]
            if type(ident) is int and ident > 0:
                ident = str(ident)
            elif isinstance(ident, str) and ident.isascii() and ident.isdecimal() and int(ident)>0:
                ident = str(int(ident))
            else:
                raise ValueError("Expected a positive Revit element_id")
            if ident in seen_ids:
                findings.append({"duplicate_element_id": ident})
            seen_ids.add(ident)
    return named


def compare(data, tolerance):
    if not math.isfinite(tolerance) or tolerance < 0:
        raise ValueError("Tolerance must be finite and nonnegative")
    findings = []
    plan = index_rows(data["expected"], False, findings)
    measured = index_rows(data["observed"], True, findings)
    for name in sorted(plan.keys() - measured.keys()):
        findings.append({"missing": name})
    for name in sorted(measured.keys() - plan.keys()):
        findings.append({"unexpected": name})
    levels = sorted(plan, key=plan.get)
    for i, name in enumerate(levels):
        if name not in measured:
            continue
        delta = measured[name]-plan[name]
        if abs(delta) > tolerance:
            findings.append({"name": name, "elevation_delta_mm": delta})
        if i and levels[i-1] in measured:
            previous = levels[i-1]
            gap_delta = (measured[name]-measured[previous]) - (plan[name]-plan[previous])
            if abs(gap_delta) > tolerance:
                findings.append({"interval": [previous, name], "spacing_delta_mm": gap_delta})
    return {"ok": not findings, "planned": len(plan), "observed": len(measured), "findings": findings}


if __name__ == "__main__":
    p = argparse.ArgumentParser()
    p.add_argument("input", type=Path)
    p.add_argument("--tolerance-mm", type=float, required=True)
    args = p.parse_args()
    try:
        report = compare(json.loads(args.input.read_text(encoding="utf-8-sig")), args.tolerance_mm)
    except (OSError, ValueError, KeyError, TypeError, OverflowError) as exc:
        p.exit(2, str(exc) + "\n")
    print(json.dumps(report, ensure_ascii=True, indent=2))
    raise SystemExit(0 if report["ok"] else 1)
