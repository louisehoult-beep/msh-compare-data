#!/usr/bin/env python3
"""14/12/2026. verify.py [compare] warnings: resolve dates that have passed.
Each notice re-read today. Closed -> kind 'resolved'; new anticipated date ->
moved; neither -> left as the notice still states it. Run once with the page
cache {url: text} as argv[1]."""
import json, re, sys, datetime
F = "data/compare-issues.json"
TODAY = datetime.date(2026, 12, 14)
STAMP = r"\d{1,2} (?:January|February|March|April|May|June|July|August|September|October|November|December) 202\d, [\d.]+[ap]m"
pages = json.load(open(sys.argv[1]))
day = lambda s: datetime.datetime.strptime(s, "%d %B %Y").date()
d = json.load(open(F))
for k, b in d["specialities"].items():
    for i in b["issues"]:
        dates = i.get("dates") or []
        past = [x for x in dates if x["kind"] == "resolve" and x["on"] < str(TODAY)]
        if not past:
            continue
        t = pages.get(i.get("url", "").rstrip("/") + "/", "")
        m = list(re.finditer(STAMP, t))
        if not m:
            print("UNREAD", k, i["p"][:50]); continue
        block = t[m[0].end(): m[1].start() if len(m) > 1 else m[0].end() + 1500]
        block = block.split("Downloads ▼ Useful")[0].strip()
        updated = day(m[0].group().split(",")[0])
        first = re.split(r"(?<=\.)\s+(?=[A-Z])", block)
        lead = " ".join(first[:2]).replace(" .", ".")[:420]
        new = re.findall(r"anticipated (?:to be )?(?:resolved|resolution)[^.]*?(\d{1,2} \w+ 202\d)", block)
        rest = [x for x in dates if x not in past]
        if re.search(r"(supply issue[^.]*is now resolved|temporary ordering closure[^.]*now ended|This ICN is now closed)", " ".join(first[:4])):
            i["dates"] = rest + [{"kind": "resolved", "on": str(updated), "what": "Notice closed by NHS Supply Chain"}]
            i["use"] = "Resolved: NHS Supply Chain has closed this notice, so it is no longer a live opening. Ask whether the account has moved back to its usual line."
            state = "resolved"
        elif new and day(new[-1]) >= TODAY:
            i["dates"] = rest + [dict(past[0], on=str(day(new[-1])))]
            state = "moved to %s" % day(new[-1])
        elif re.search(r"no anticipated reso|ICN 3544|not currently have a resolution date|no resolution date", block):
            i["dates"] = rest
            state = "no date given now"
        else:
            print("LEFT", k, i["p"][:50]); continue
        i["s"] = "UPDATE %s (NHS Supply Chain, read 14/12/2026): %s Earlier position: %s" % (
            updated.strftime("%d/%m/%Y"), lead, i["s"])
        print(state, "|", k, i["p"][:45], "|", lead[:110])
open(F, "w").write(json.dumps(d, indent=1, ensure_ascii=False))
