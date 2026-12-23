"""Verify a sealed CHRONICLE report offline.

    python scripts/verify_report.py runtime/reports/INC-20261220-hero.json [--log PATH | --no-log]

Recomputes every evidence record hash and the hash chain, the envelope over the report body, and
checks that every cited evidence id exists. If the report's sibling evidence log
(<incident>.evidence.jsonl) is present it is cross-checked too. Prints OK, or one line per problem,
and exits 0 (valid) or 1 (problems found or unreadable report).
"""
from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path

REPO_ROOT = Path(__file__).resolve().parent.parent
if str(REPO_ROOT) not in sys.path:
    sys.path.insert(0, str(REPO_ROOT))

from investigator.evidence import verify_artifacts, verify_report  # noqa: E402


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(description="Verify a sealed CHRONICLE incident report.")
    ap.add_argument("report", type=Path, help="path to reports/INC-....json")
    g = ap.add_mutually_exclusive_group()
    g.add_argument("--log", type=Path, help="evidence log to cross-check (default: the report's sibling .evidence.jsonl, if any)")
    g.add_argument("--no-log", action="store_true", help="don't cross-check an evidence log")
    ap.add_argument("--full", action="store_true",
                    help="also verify every proof artifact against the report's recorded sha256 (full-bundle check)")
    ap.add_argument("--root", type=Path, help="directory proof artifact paths are relative to "
                                              "(default: the report's runtime directory, two levels up)")
    a = ap.parse_args(argv)

    try:
        report = json.loads(a.report.read_text())
    except (OSError, json.JSONDecodeError) as e:
        print(f"cannot read {a.report}: {e}")
        return 1

    log = None
    if not a.no_log:
        log = a.log or a.report.with_name(a.report.name.removesuffix(".json") + ".evidence.jsonl")
        if a.log is None and not log.exists():
            log = None

    problems = verify_report(report, evidence_log=log)
    if a.full:
        problems += verify_artifacts(report, a.root or a.report.resolve().parent.parent)
    if problems:
        for p in problems:
            print(p)
        print(f"FAILED: {len(problems)} problem(s) in {a.report}")
        return 1
    n = len(report.get("evidence") or [])
    n_art = sum(len((rc.get("proof") or {}).get("artifacts") or {}) for rc in report.get("root_causes") or []
                if isinstance(rc, dict))
    print(f"OK: {a.report.name}: {n} evidence records, chain and envelope verified"
          + (f", matches {log.name}" if log else "")
          + (f"; full bundle: {n_art} proof artifact(s) match their recorded sha256" if a.full
             else "; report only (proof files not checked; use --full)"))
    return 0


if __name__ == "__main__":
    sys.exit(main())
