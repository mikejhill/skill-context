"""Summarize ``mutmut results --all true`` output and enforce the score floor.

Usage: ``python scripts/mutation_report.py RESULTS [--floor PERCENT]
[--summary FILE] [--json FILE]``

Exit codes:
    0  the run is complete and the score meets the floor (equality passes)
    1  the run is complete and the score is below the floor
    2  the run is incomplete or invalid (unchecked mutants, no mutants, crashes)

An incomplete run is never scored: a crashed run is an execution failure,
not a passing or failing score.
"""

from __future__ import annotations

import argparse
import json
import os
import re
import sys
from collections import Counter
from dataclasses import dataclass
from pathlib import Path

EXIT_PASS = 0
EXIT_BELOW_FLOOR = 1
EXIT_INVALID = 2
DEFAULT_FLOOR = 80.0
LINE = re.compile(r"^\s*(?P<name>\S+__mutmut_\d+):\s*(?P<status>.+?)\s*$")
DETECTED = {"killed", "timeout", "caught by type check"}
UNDETECTED = {"survived", "no tests", "suspicious"}
INCOMPLETE = {"not checked", "segfault", "check was interrupted by user"}


@dataclass(frozen=True, slots=True)
class MutationScore:
    """Counts by status and the resulting score."""

    counts: dict[str, int]
    survivors: list[str]

    @property
    def detected(self) -> int:
        """Mutants the tests caught."""
        return sum(self.counts.get(status, 0) for status in DETECTED)

    @property
    def scored(self) -> int:
        """Mutants that count toward the score."""
        return self.detected + sum(self.counts.get(s, 0) for s in UNDETECTED)

    @property
    def incomplete(self) -> int:
        """Mutants that were not evaluated, including any unrecognized status."""
        known = DETECTED | UNDETECTED
        return sum(n for status, n in self.counts.items() if status not in known)

    @property
    def percent(self) -> float:
        """Detected share of scored mutants, in percent."""
        return 100.0 * self.detected / self.scored if self.scored else 0.0

    @classmethod
    def parse(cls, text: str) -> MutationScore:
        """Read mutmut's per-mutant result lines."""
        counts: Counter[str] = Counter()
        survivors: list[str] = []
        for line in text.splitlines():
            match = LINE.match(line)
            if match is None:
                continue
            status = match["status"].casefold()
            counts[status] += 1
            if status in UNDETECTED:
                survivors.append(f"{match['name']} ({status})")
        return cls(dict(counts), survivors)


class Report:
    """Command-line front end."""

    @staticmethod
    def main(argv: list[str]) -> int:
        """Score the results file and write the summaries."""
        parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
        parser.add_argument("results", type=Path)
        parser.add_argument(
            "--floor",
            type=float,
            default=float(os.environ.get("MUTATION_FLOOR", DEFAULT_FLOOR)),
        )
        parser.add_argument("--summary", type=Path)
        parser.add_argument("--json", type=Path)
        args = parser.parse_args(argv)
        if not args.results.exists():
            sys.stderr.write(f"Results file not found: {args.results}\n")
            return EXIT_INVALID
        score = MutationScore.parse(args.results.read_text(encoding="utf-8"))
        if score.incomplete or not score.scored:
            verdict, code = "incomplete", EXIT_INVALID
        elif score.percent >= args.floor:
            verdict, code = "pass", EXIT_PASS
        else:
            verdict, code = "below floor", EXIT_BELOW_FLOOR
        lines = [
            "### Mutation testing",
            "",
            f"Score: **{score.percent:.1f}%** (floor {args.floor:g}%) - {verdict}",
            "",
            "| Status | Mutants |",
            "| --- | --- |",
            *(
                f"| {status} | {count} |"
                for status, count in sorted(score.counts.items())
            ),
        ]
        if score.survivors:
            lines += ["", "<details><summary>Surviving mutants</summary>", ""]
            lines += [f"- `{name}`" for name in score.survivors]
            lines += ["", "</details>"]
        text = "\n".join(lines) + "\n"
        sys.stdout.write(text)
        if args.summary:
            args.summary.write_text(text, encoding="utf-8")
        if args.json:
            payload = {
                "score": round(score.percent, 2),
                "floor": args.floor,
                "verdict": verdict,
                "counts": score.counts,
                "survivors": score.survivors,
            }
            args.json.write_text(json.dumps(payload, indent=2), encoding="utf-8")
        return code


if __name__ == "__main__":
    sys.exit(Report.main(sys.argv[1:]))
