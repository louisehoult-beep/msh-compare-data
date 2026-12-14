#!/usr/bin/env python3
"""A scheduled writer must commit the data files its own script writes.

Why (07/12/2026): scripts/refresh_atamis.py writes data/atamis-opportunities.json
AND data/atamis-opportunities-live.json from the same single daily request, but
atamis-opportunities.yml only ever `git add`-ed the first. The live subset sat at
its 31/08/2026 copy for three months while refresh_digital_lane.py read it as the
list of Atamis notices "still open".

This test pins each known (workflow, file) pair: the file must appear on a
`git add` line in that workflow. Static, reads YAML only, no network.
"""
import os, re, sys

HERE = os.path.dirname(os.path.abspath(__file__))
PAIRS = [
    ("atamis-opportunities.yml", "data/atamis-opportunities.json"),
    ("atamis-opportunities.yml", "data/atamis-opportunities-live.json"),
]
fails = 0
for wf, data in PAIRS:
    text = open(os.path.join(HERE, ".github", "workflows", wf), encoding="utf-8").read()
    adds = [l.split("#", 1)[0] for l in text.splitlines() if re.search(r"\bgit\s+add\b", l.split("#", 1)[0])]
    hit = [a for a in adds if data in a.split()]
    ok = bool(adds) and len(hit) == len(adds)
    print("  %s  %s commits %s on every add line (%d/%d)" % ("PASS" if ok else "FAIL", wf, data, len(hit), len(adds)))
    fails += not ok
    script_ok = os.path.exists(os.path.join(HERE, data))
    if not script_ok:
        print("  FAIL  %s is not in the repo" % data); fails += 1
if fails:
    print("%d FAILED" % fails); sys.exit(1)
print("OK")
