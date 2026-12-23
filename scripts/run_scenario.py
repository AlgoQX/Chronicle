"""Run one scenario end to end and print the verdict. Usage: python scripts/run_scenario.py hero [seed]"""
import json
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
from chronicle_platform.runtime import Runtime  # noqa: E402
from chronicle_platform.scenarios import run_scenario  # noqa: E402

name = sys.argv[1] if len(sys.argv) > 1 else "hero"
seed = int(sys.argv[2]) if len(sys.argv) > 2 else None
rt = Runtime()
inc = run_scenario(name, seed=seed, runtime=rt)
if isinstance(inc, dict):
    print("no alert raised", json.dumps(inc["truth"]))
    sys.exit(0)
rep = json.loads((rt.root / "reports" / f"{inc}.json").read_text())
print(f"{inc}: {rep['verdict']}")
print(rep["summary"])
for c in rep["root_causes"]:
    checks = " ".join(f"{k['check']}={k['result']}" for k in c["critic"])
    print(f"  CAUSE {c['id']} {c['category']} conf={c['confidence']} reproduced={c['proof'].get('reproduced')} | {checks}")
    for lim in c["limitations"]:
        print(f"    limitation: {lim}")
for c in rep["rejected_hypotheses"]:
    print(f"  REJECTED {c['id']} {c['category']}: {c['reason'][:160]}")
print("  stats:", rep["stats"])
print("  truth:", (rt.root / "ground_truth.json").read_text().replace("\n", " ")[:300])
