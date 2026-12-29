#!/usr/bin/env python3
"""Run a fresh synthetic Level 1 + 2 demo without a model or any automatic approval."""
from __future__ import annotations

import argparse
import os
from pathlib import Path
import sys
import subprocess
import tempfile

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))
sys.path.insert(0, str(ROOT / "bench"))

from blind_benchmark import inputs_fingerprint  # noqa: E402
from chronicle_platform.runtime import Runtime  # noqa: E402
from chronicle_platform.scenarios import SCENARIOS, run_scenario  # noqa: E402
from investigator.graph import investigate  # noqa: E402
from remediation import package  # noqa: E402
from scripts.judge import show  # noqa: E402
from scripts.level2_handoff import build_handoff, print_handoff  # noqa: E402


def offline_environment() -> None:
    """The demo uses the deterministic engine even if a caller has model credentials exported."""
    for key in ("CHRONICLE_LLM_BASE_URL", "CHRONICLE_LLM_API_KEY",
                "CHRONICLE_LLM_MODEL", "CHRONICLE_PYTHON_REPLAY"):
        os.environ.pop(key, None)
    os.environ["DO_NOT_TRACK"] = "1"


def run_demo(scenario: str, seed: int, output_parent: Path) -> int:
    # Resolve and validate before writing. Runtime.setup only receives a previously
    # nonexistent child of our newly allocated private run directory.
    parent = package.checked_path(output_parent)
    parent.mkdir(parents=True, exist_ok=True)
    work = Path(tempfile.mkdtemp(prefix=f"{scenario}-", dir=parent))
    rt = Runtime(work / "platform")
    print(f"Demo workspace: {work}", flush=True)
    print(f"Scenario: {scenario}, seed: {seed}; deterministic planner, retrieved Python disabled", flush=True)

    print("Generating synthetic fixture…", flush=True)
    built = run_scenario(scenario, seed=seed, runtime=rt, investigate=False)
    # Fixture generator writes a truth file for scoring. This demo isn't a blind score:
    # do not expose it to the investigation or use it in either report or proposal.
    (rt.root / "ground_truth.json").unlink()
    alert = built["alert"]
    del built
    if alert is None:
        print("No alert raised; no diagnosis or remediation package was created.")
        return 3

    before = inputs_fingerprint(rt)
    try:
        print("Investigating the monitor alert…", flush=True)
        report = investigate(alert, runtime_root=rt.root, label=scenario)
        report_path = rt.root / "reports" / (report["incident_id"] + ".json")
        print("Building and verifying the Level 2 proposal…", flush=True)
        review = build_handoff(report_path, rt.root, work / "review")
    finally:
        after = inputs_fingerprint(rt)
        if before != after:
            raise ValueError("The generated platform input inventory changed")
    stats = report["stats"]
    if stats.get("llm_calls") != 0 or any(stats["llm_tokens"].values()):
        raise ValueError("Unexpected model usage in a deterministic demo")
    summary = {
        "scenario": scenario, "seed": seed, "report": report_path.relative_to(work).as_posix(),
        "package": "review/package.json", "review": "review/review.md",
        "verdict": report["verdict"], "package_status": review["status"],
        "recommendations": [{"id": item["id"], "validation_status": item["validation"]["status"]}
                            for item in review["recommendations"]],
        "package_sha256": review["sha256"],
        "report_envelope_sha256": report["envelope"]["sha256"],
        "inputs_sha256_before": before, "inputs_sha256_after": after,
        "source_unchanged": before == after,
        "stats": stats, "gate": review["gate"], "decision_recorded": False,
    }
    package.write_new(work / "demo_summary.json", package.canonical(summary) + b"\n")
    show(report, rt.root)
    print(f"Source input inventory unchanged: {before}")
    print(f"Demo receipt: {work / 'demo_summary.json'}")
    print_handoff(review, work / "review")
    return 0


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--scenario", choices=sorted(SCENARIOS), default="hero")
    parser.add_argument("--seed", type=int, default=1)
    parser.add_argument("--output-parent", type=Path, default=ROOT / "runtime" / "level2-demos",
                        help="Parent for new unique demo directories; existing runs are not overwritten.")
    args = parser.parse_args(argv)
    offline_environment()
    try:
        return run_demo(args.scenario, args.seed, args.output_parent)
    except (OSError, ValueError, TypeError, KeyError, AttributeError, RuntimeError, RecursionError, subprocess.SubprocessError) as exc:
        print(f"Demo failed before the verified human handoff ({type(exc).__name__}); no remedy was applied.",
              file=sys.stderr)
        return 2


if __name__ == "__main__":
    sys.exit(main())
