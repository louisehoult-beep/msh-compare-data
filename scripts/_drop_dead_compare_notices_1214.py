#!/usr/bin/env python3
"""14/12/2026. README 'Dead source links' rule: 20 NHSSC notices return 404
(checked twice against a live control URL), are absent from all 244 notices in
the live ICN index, and no notice carries their ICN number (NGPOD excepted: its
MHRA DSI and field safety notice ICN 3458 are already in the feed). Drop them,
log under `removed`, re-point positional supplier chips. Run once."""
import json
F, S = "data/compare-issues.json", "data/compare-suppliers.json"
d, s = json.load(open(F)), json.load(open(S))
seed = json.load(open("data/compare-dead-1214.tmp"))
dead = set(seed)
for k, b in d["specialities"].items():
    old = b.get("issues", [])
    if not any(i.get("url") in dead for i in old):
        continue
    keep = [i for i in old if i.get("url") not in dead]
    new_ix = {id(i): n for n, i in enumerate(keep)}
    moved = {o: new_ix[id(i)] for o, i in enumerate(old) if id(i) in new_ix}
    ng = [n for n, i in enumerate(keep) if "field-safety-notice-ngpod" in i.get("url", "")]
    for sup in s["specialities"].get(k, {}).get("suppliers", []):
        if not sup.get("iss"):
            continue
        out = []
        for o in sup["iss"]:
            if o in moved:
                out.append(moved[o])
            elif "ngpod" in old[o].get("url", "") and ng:
                out.append(ng[0])
        sup["iss"] = sorted(set(out))
    for i in old:
        if i.get("url") in dead:
            d["removed"].append({"id": i.get("id"), "was": "%s, %s (%s)" % (i.get("co"), i.get("p"), i.get("d")),
                "url": i["url"], "removedOn": "2026-12-14",
                "reason": "Source page returns 404, checked twice. All 244 notices in the live NHS Supply Chain ICN index were read on 14/12/2026 and none is this notice."})
            print(k, i.get("co"), "|", i.get("p")[:60])
    b["issues"] = keep
open(F, "w").write(json.dumps(d, indent=1, ensure_ascii=False))
open(S, "w").write(json.dumps(s, indent=1, ensure_ascii=False))
