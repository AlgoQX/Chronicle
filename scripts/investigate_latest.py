import json, sys, datetime as dt
from pathlib import Path
from monitor.alert import check_batch
from investigator.graph import investigate
root = Path("runtime")
alert = check_batch(root, dt.date(2026,12,20))
rep = investigate(alert, root, label=sys.argv[1] if len(sys.argv)>1 else "hero")
print(rep["verdict"]); print(rep["summary"])
for c in rep["root_causes"]:
    print("CAUSE", c["id"], c["category"], c["confidence"], [ (k["check"],k["result"]) for k in c["critic"]], c["proof"].get("reproduced"), c["proof"].get("faulty_message"), c["limitations"])
for c in rep["rejected_hypotheses"]:
    print("REJ", c["id"], c["category"], c["reason"][:200])
print(rep["stats"])
