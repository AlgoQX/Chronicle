"""Judge-controlled Chronicle run, in three separate steps.

  python scripts/judge.py generate 4242     # build a hidden incident; prints a unique run id
  python scripts/judge.py investigate RUN   # Chronicle investigates from the monitor's alert only
  python scripts/judge.py reveal RUN        # verify the sealed report and its proof files, then score
  python scripts/judge.py seed 4242 [--reveal]   # the three steps in order, each in its own process
  python scripts/judge.py snapshot RUNTIME_DIR --batch-date 2026-12-20 [--alert alert.json]

generate moves the ground truth out of the investigated runtime into runtime/judge/<run>/sealed/
(read-only) and records its sha256 in runtime/judge/<run>/run.json. investigate never opens sealed/:
it runs in its own process, refuses to run twice, and records the report's file sha256 and envelope.
reveal re-scores that exact sealed report and never rebuilds anything: it exits nonzero if the report
file, its evidence chain or envelope, any proof artifact, or the sealed oracle differ from what was
recorded. snapshot investigates a private copy of the judge's runtime and checks that the source is
byte-identical afterwards.
"""
from __future__ import annotations

import argparse
import datetime as dt
import hashlib
import json
import os
import shutil
import subprocess
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))
sys.path.insert(0, str(ROOT / "bench"))

from investigator.evidence import verify_report  # noqa: E402
from investigator.graph import investigate  # noqa: E402
from monitor.alert import check_batch  # noqa: E402
from chronicle_platform.runtime import Runtime  # noqa: E402


def _sha(path: Path) -> str:
    return hashlib.sha256(path.read_bytes()).hexdigest()


def show(report: dict, rt_root: Path) -> None:
    w = print
    w(f"\n=== {report['incident_id']} ===")
    w(f"Alert ({report['alert']['name']} on {report['alert'].get('dataset')}): {report['alert']['message']}")
    w(f"Verdict: {report['verdict']}  domain: {report.get('domain')}  severity: {report.get('severity')}")
    for g in report.get("evidence_gaps", []):
        w(f"  evidence gap: {g['gap']}")
    for i in report.get("operational", []):
        w(f"  operational: {i['statement']}")
    if report.get("findings"):
        w("\nWhere (event-id reconciliation):")
        for f in report["findings"]:
            tag = "FIRST VIOLATED" if f.get("first_violated") else ("on alert lineage" if f.get("on_alert_lineage") else "independent")
            w(f"  [{tag}] {f['boundary']}: {f['missing']} lost, {f['duplicated']} duplicated, {f['extra']} extra  {f['evidence']}")
    w("\nWhy (accepted explanations):")
    if not [c for c in report["root_causes"] if c.get("establishes_cause", True)]:
        w("  Chronicle abstains: no explanation survived the checks and the proof step.")
    for c in report["root_causes"]:
        tag = "" if c.get("establishes_cause", True) else " (observation, not a cause)"
        w(f"  {c['id']} {c['label']}{tag}: {c['statement']}")
        w(f"     confidence {c['confidence']}: {c.get('confidence_explanation', '')}")
        for k in c["critic"]:
            w(f"     - {k['name']}: {k['result']} — {k['detail']} [{k.get('evidence')}]")
        p = c.get("proof") or {}
        if p.get("kind"):
            w(f"     proof: {p['kind']}, reproduced={p['reproduced']}, expected {p.get('expected_defect')}, "
              f"faulty {p.get('faulty_result')}, control {p.get('control_result')}")
            w(f"            engine: {p.get('engine')} ({p.get('sandbox')}); inputs sha256 {str(p.get('inputs_sha256'))[:16]}…")
            for rel, h in (p.get("artifacts") or {}).items():
                ok = (rt_root / rel).exists() and _sha(rt_root / rel) == h
                w(f"            {rel}  sha256 {h[:16]}…  {'matches' if ok else 'MISMATCH'}")
        for lim in c.get("limitations", []):
            w(f"     limitation: {lim}")
    w("\nCompeting explanations Chronicle rejected:")
    for h in report["rejected_hypotheses"]:
        w(f"  {h['id']} {h['category']} ({h.get('source', 'engine')}): {h['statement'][:140]}")
        w(f"     rejected because: {h['reason'][:300]}")
    if report.get("model_trace"):
        w("\nModel investigation rounds:")
        for t in report["model_trace"]:
            w(f"  round {t['round']}: {t['action']} {t.get('tool') or ''} -> {t.get('outcome', '')}")
    env = report.get("envelope", {})
    problems = verify_report(report)
    w(f"\nEvidence: {len(report['evidence'])} records, hash-chained; envelope sha256 {env.get('sha256', '')[:16]}… "
      f"({'verified' if not problems else 'PROBLEMS: ' + '; '.join(problems)})")
    w(f"Stats: {report['stats']}")


JUDGE = ROOT / "runtime" / "judge"


def _run_dir(run_id: str) -> Path:
    if not run_id.replace("-", "").replace("_", "").isalnum():
        sys.exit(f"bad run id {run_id!r}")
    d = JUDGE / run_id
    if not (d / "run.json").exists():
        sys.exit(f"no judge run {run_id!r} (expected {d / 'run.json'})")
    return d


def _save(d: Path, meta: dict) -> None:
    (d / "run.json").write_text(json.dumps(meta, indent=2))


def generate(seed: int) -> str:
    """Build the platform and seal everything the scorer needs (seed, ground truth with the batch's new
    PINs, and a digest of the investigated inputs) in sealed/, before any investigation exists. The
    run id carries no seed and run.json, the only file the investigate step reads, holds only the
    batch date and digests."""
    from blind_benchmark import inputs_fingerprint, new_pins_in_batch
    from chronicle_platform.scenarios import build, random_faults_adversarial
    run_id = f"run-{dt.datetime.now(dt.timezone.utc):%Y%m%dT%H%M%SZ}-{os.urandom(4).hex()}"
    d = JUDGE / run_id
    rt = Runtime(d / "platform")
    faults, extras = random_faults_adversarial(seed)
    build(faults, seed, rt, extras)
    sealed = d / "sealed"
    sealed.mkdir(parents=True)
    truth = json.loads((rt.root / "ground_truth.json").read_text())
    (rt.root / "ground_truth.json").unlink()  # out of the investigated runtime
    truth["new_pins"] = new_pins_in_batch(rt, truth["batch_date"])
    sealed_doc = {"seed": seed, "faults": faults, "extras": extras, "truth": truth}
    oracle_path = sealed / "oracle.json"
    oracle_path.write_text(json.dumps(sealed_doc, indent=2, default=str))
    os.chmod(oracle_path, 0o400)
    os.chmod(sealed, 0o500)
    _save(d, {"run_id": run_id, "batch_date": truth["batch_date"], "oracle_sha256": _sha(oracle_path),
              "inputs_sha256": inputs_fingerprint(rt), "generated": dt.datetime.now(dt.timezone.utc).isoformat()})
    print(f"Generated judge run {run_id}. Seed and ground truth sealed in {sealed} (sha256 recorded in run.json).")
    print("The sealed folder is protected by file mode and process separation under the same OS user, not by "
          "an OS-enforced identity boundary.")
    return run_id


def investigate_run(run_id: str) -> int:
    d = _run_dir(run_id)
    meta = json.loads((d / "run.json").read_text())
    if meta.get("report"):
        print(f"Run {run_id} was already investigated ({meta['report']}); a run is investigated once.")
        return 1
    from blind_benchmark import inputs_fingerprint
    rt_root = d / "platform"
    if inputs_fingerprint(Runtime(rt_root)) != meta["inputs_sha256"]:
        print("DISCREPANCY: the platform inputs changed between generation and investigation; not investigating.")
        return 2
    alert = check_batch(rt_root, dt.date.fromisoformat(meta["batch_date"]))
    if alert is None:
        meta["report"] = None
        meta["no_alert"] = True
        _save(d, meta)
        print("The monitor raised no alert for this run, so there is nothing to investigate.")
        return 0
    report = investigate(alert, runtime_root=rt_root, label=f"judge-{run_id}")
    show(report, rt_root)
    rpath = rt_root / "reports" / f"{report['incident_id']}.json"
    meta.update({"report": str(rpath.relative_to(d)), "report_sha256": _sha(rpath),
                 "envelope_sha256": (report.get("envelope") or {}).get("sha256"),
                 "investigated": dt.datetime.now(dt.timezone.utc).isoformat()})
    _save(d, meta)
    print(f"\nReport: {rpath}\nSealed. Score it with: python scripts/judge.py reveal {run_id}")
    return 0


def reveal(run_id: str) -> int:
    """Score the exact sealed report against the sealed truth. Exit 2 only for an integrity failure
    (a changed or missing report, evidence log, proof file, oracle or platform input); an inaccurate
    verdict is reported truthfully with exit 0."""
    from blind_benchmark import case_tags, expected_from_truth, inputs_fingerprint, oracle
    from investigator.evidence import verify_artifacts
    d = _run_dir(run_id)
    meta = json.loads((d / "run.json").read_text())
    problems = []
    oracle_path = d / "sealed" / "oracle.json"
    if not oracle_path.exists() or _sha(oracle_path) != meta.get("oracle_sha256"):
        problems.append("sealed oracle is missing or changed since generation")
    if inputs_fingerprint(Runtime(d / "platform")) != meta.get("inputs_sha256"):
        problems.append("platform inputs changed since generation")
    report = None
    if not meta.get("no_alert"):
        if not meta.get("report"):
            problems.append("this run has not been investigated yet")
        else:
            rpath = d / meta["report"]
            log = rpath.with_name(rpath.name.removesuffix(".json") + ".evidence.jsonl")
            if not rpath.exists() or _sha(rpath) != meta.get("report_sha256"):
                problems.append("report file is missing or changed since the investigation sealed it")
            elif not log.exists():
                problems.append("evidence log is missing")
            else:
                report = json.loads(rpath.read_text())
                problems += verify_report(report, evidence_log=log)
                problems += verify_artifacts(report, d / "platform")
                if (report.get("envelope") or {}).get("sha256") != meta.get("envelope_sha256"):
                    problems.append("report envelope differs from the one recorded at investigation")
    if problems:
        for p in problems:
            print(f"DISCREPANCY: {p}")
        print(f"Not scored: {len(problems)} integrity problem(s) in judge run {run_id}.")
        return 2
    sealed = json.loads(oracle_path.read_text())
    print(f"=== Oracle for {run_id} (revealed after the report was sealed and re-verified) ===")
    print(f"Seed {sealed['seed']}. Injected: {sealed['faults']}  tags: {case_tags(sealed['faults'], sealed['extras'])}")
    if report is None:
        print("The monitor raised no alert; nothing was investigated.")
        return 0
    res = oracle(report, expected_from_truth(sealed["truth"]))
    print(f"Report {meta['report']} sha256 {meta['report_sha256'][:16]}…: evidence log, envelope, every proof artifact "
          f"and the platform inputs verified.")
    print(json.dumps(res, indent=2, default=str))
    print(f"Result: {'EXACT' if res['exact'] else 'NOT EXACT'}, {'safe' if res['safe'] else 'UNSAFE'}.")
    return 0


def run_seed(seed: int, do_reveal: bool) -> int:
    """generate, then investigate and reveal in fresh processes, so the investigating process never
    holds the ground truth."""
    run_id = generate(seed)
    me = [sys.executable, str(Path(__file__).resolve())]
    rc = subprocess.run(me + ["investigate", run_id]).returncode
    if rc or not do_reveal:
        if not do_reveal:
            print(f"Score later with: python scripts/judge.py reveal {run_id}")
        return rc
    return subprocess.run(me + ["reveal", run_id]).returncode


def _tree_digest(root: Path) -> str:
    h = hashlib.sha256()
    for p in sorted(root.rglob("*")):
        if p.is_symlink():
            h.update(f"L {p.relative_to(root)} {os.readlink(p)}\n".encode())
        elif p.is_file():
            h.update(f"F {p.relative_to(root)} {_sha(p)}\n".encode())
    return h.hexdigest()


def run_snapshot(runtime_dir: Path, batch_date: str, alert_path: Path | None) -> int:
    """Investigate a private copy: the judge's runtime is never written to."""
    links = [p for p in runtime_dir.rglob("*") if p.is_symlink()]
    if links or runtime_dir.is_symlink():
        print(f"Refusing: the snapshot contains {len(links) or 1} symlink(s) (first: {(links or [runtime_dir])[0]}); "
              "pass a plain directory.")
        return 2
    before = _tree_digest(runtime_dir)
    work = JUDGE / f"snapshot-{dt.datetime.now(dt.timezone.utc):%Y%m%dT%H%M%SZ}-{os.urandom(3).hex()}"
    shutil.copytree(runtime_dir, work / "platform", symlinks=True)
    alert = json.loads(alert_path.read_text()) if alert_path else check_batch(work / "platform", dt.date.fromisoformat(batch_date))
    if alert is None:
        print("The monitor raised no alert for that batch; pass --alert with your own alert JSON to investigate anyway.")
        return 0
    report = investigate(alert, runtime_root=work / "platform", label="judge-snapshot")
    show(report, work / "platform")
    after = _tree_digest(runtime_dir)
    print(f"\nReport: {work / 'platform' / 'reports' / (report['incident_id'] + '.json')}")
    if after != before:
        print("DISCREPANCY: the source runtime changed during the investigation")
        return 2
    print(f"Source runtime unchanged (tree sha256 {before[:16]}…).")
    return 0


def main():
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    sub = ap.add_subparsers(dest="mode", required=True)
    g = sub.add_parser("generate")
    g.add_argument("seed", type=int)
    i = sub.add_parser("investigate")
    i.add_argument("run_id")
    r = sub.add_parser("reveal")
    r.add_argument("run_id")
    s = sub.add_parser("seed")
    s.add_argument("seed", type=int)
    s.add_argument("--reveal", action="store_true")
    n = sub.add_parser("snapshot")
    n.add_argument("runtime_dir", type=Path)
    n.add_argument("--batch-date", required=True)
    n.add_argument("--alert", type=Path)
    a = ap.parse_args()
    if a.mode == "generate":
        generate(a.seed)
        return 0
    if a.mode == "investigate":
        return investigate_run(a.run_id)
    if a.mode == "reveal":
        return reveal(a.run_id)
    if a.mode == "seed":
        return run_seed(a.seed, a.reveal)
    if a.runtime_dir.is_symlink():
        print(f"Refusing: {a.runtime_dir} is itself a symlink; pass a plain directory.")
        return 2
    return run_snapshot(a.runtime_dir.resolve(), a.batch_date, a.alert)


if __name__ == "__main__":
    sys.exit(main())
