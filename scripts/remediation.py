#!/usr/bin/env python3
"""Build, verify, or record a decision on a Chronicle review package."""
import argparse
from pathlib import Path
import sys

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from remediation import approval, package


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--root", type=Path, required=True, help="Verified report and proof bundle root")
    commands = parser.add_subparsers(dest="command", required=True)
    build = commands.add_parser("build")
    build.add_argument("report", type=Path)
    build.add_argument("--output", type=Path, required=True)
    check = commands.add_parser("verify")
    check.add_argument("package", type=Path)
    decision = commands.add_parser("decide")
    decision.add_argument("package", type=Path)
    decision.add_argument("decision", choices=approval.DECISIONS)
    decision.add_argument("--actor", required=True)
    decision.add_argument("--reason", required=True)
    decision.add_argument("--sha256", required=True)
    decision.add_argument("--output", type=Path, required=True)
    args = parser.parse_args()
    try:
        if args.command in {"build", "decide"} and package.checked_path(args.output).is_relative_to(package.checked_path(args.root)):
            raise ValueError("Output must be outside the source proof root")
        if args.command == "build":
            review = package.build(args.report, args.root)
            output = package.output_directory(args.output)
            package.write_new(output / "review.md", package.markdown(review).encode())
            package.write_new(output / "package.json", package.canonical(review) + b"\n")
            print(review["sha256"])
        else:
            review = package.parse(package.read_file(args.package))
            if args.command == "verify":
                print(package.verify(review, args.root)["sha256"])
            else:
                record = approval.decide(review, args.root, args.sha256, args.decision,
                                         args.actor, args.reason)
                directory = package.output_directory(args.output)
                package.write_new(directory / "decision.json", package.canonical(record) + b"\n")
                print(record["sha256"])
    except (OSError, ValueError, TypeError, KeyError, AttributeError, RecursionError):
        print("Remediation review blocked: input, source evidence, policy or output was invalid.", file=sys.stderr)
        return 1
    return 0


if __name__ == "__main__":
    sys.exit(main())
