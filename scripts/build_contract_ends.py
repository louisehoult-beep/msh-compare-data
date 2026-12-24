#!/usr/bin/env python3
"""Contracts ending soon: one list of awards by the end date stated on the notice.

Reads data/framework-awards.json and data/tender-history.json (never writes them),
reads each Find a Tender notice once through the official OCDS API, and writes
data/contract-ends.json.

Rules
  Dates and extension wording come from the notice. Nothing is worked out.
  A UK5 transparency notice is published BEFORE a direct award, so it is left out.
  A notice published since the Procurement Act started (24/02/2025) with no
  notice type and no signed contract is left out too, and counted.
  The API limits requests. A 429 is obeyed (Retry-After).

  python3 scripts/build_contract_ends.py --cache <folder outside the repo> [--fetch-only]
"""
import argparse
import datetime
import json
import os
import re
import sys
import time
import urllib.error
import urllib.request

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, os.path.join(ROOT, "scripts"))
import award_speciality  # noqa: E402
import stamp_notice  # noqa: E402

OUT = os.path.join(ROOT, "data", "contract-ends.json")
API = "https://www.find-tender.service.gov.uk/api/1.0/ocdsReleasePackages/"
NOTICE = "https://www.find-tender.service.gov.uk/Notice/"
ACT_START = "2025-02-24"
MONTHS = 19  # the page filters to 18; one spare month covers the gap between runs
EMAIL = re.compile(r"[\w.+-]+@[\w-]+(\.[\w-]+)+")
PHONE = re.compile(r"(?<!\d)(\+44|0)[\d ()-]{9,}\d")


def load(name):
    with open(os.path.join(ROOT, "data", name), encoding="utf-8") as f:
        return json.load(f)


def add_months(d, n):
    y, m = divmod(d.month - 1 + n, 12)
    return datetime.date(d.year + y, m + 1, min(d.day, 28))


def notice_id(url):
    m = re.match(re.escape(NOTICE) + r"(\d{6}-\d{4})$", url or "")
    return m.group(1) if m else None


def relevant(a):
    """Medical equipment or medicines by CPV, or a title that matches a speciality rule."""
    return any(c.startswith("33") for c in a.get("cpv") or []) or \
        award_speciality.tag(a.get("title") or "") != "unclassified"


def candidates(today):
    lo, hi = today.isoformat(), add_months(today, MONTHS).isoformat()
    fa, th = {}, []
    for a in load("framework-awards.json")["awards"]:
        if not any(t.startswith(("award", "contract")) for t in a.get("tag") or []):
            continue
        ends = [c.get("end") for c in a.get("contracts") or [] if c.get("end")]
        if any(lo <= e <= hi for e in ends) and relevant(a):
            fa[a["notice_id"]] = a
    hist = load("tender-history.json")
    col = {n: i for i, n in enumerate(hist["schema"])}
    for r in hist["rows"]:
        row = {n: r[i] for n, i in col.items()}
        if row.get("pe") and lo <= row["pe"][:10] <= hi:
            th.append(row)
    return fa, th, hist


def fetch(nid, cache):
    """The notice's release package, from the cache or the API. None if it cannot be read."""
    path = os.path.join(cache, nid + ".json")
    if os.path.exists(path):
        with open(path, encoding="utf-8") as f:
            return json.load(f)
    for _ in range(6):
        try:
            with urllib.request.urlopen(API + nid, timeout=40) as r:
                doc = json.load(r)
            doc["_read"] = datetime.date.today().isoformat()
            with open(path, "w", encoding="utf-8") as f:
                json.dump(doc, f)
            return doc
        except urllib.error.HTTPError as e:
            if e.code != 429:
                print(nid, "HTTP", e.code, flush=True)
                return None
            wait = int(e.headers.get("Retry-After") or 120)
            print("429, waiting", wait, flush=True)
            time.sleep(wait + 2)
        except (urllib.error.URLError, TimeoutError, ValueError) as e:
            print(nid, e, flush=True)
            time.sleep(5)
    return None


def norm(s):
    return re.sub(r"[^a-z0-9]+", " ", (s or "").lower()).strip()


def clean(s, limit=600):
    s = EMAIL.sub("[email removed]", s or "")
    s = PHONE.sub("[number removed]", s)
    s = re.sub(r"\s+", " ", s).strip()
    return s if len(s) <= limit else s[:limit].rsplit(" ", 1)[0] + " [cut, see notice]"


def day(v):
    return v[:10] if isinstance(v, str) and v else None


def release_of(doc, nid):
    rel = (doc or {}).get("releases") or []
    for r in rel:
        if r.get("id") == nid:
            return r
    return rel[0] if rel else None


def notice_types(rel):
    found = set()
    nodes = [rel.get("tender") or {}, rel.get("planning") or {}]
    nodes += (rel.get("awards") or []) + (rel.get("contracts") or [])
    for n in nodes:
        for d in n.get("documents") or []:
            if d.get("noticeType"):
                found.add(d["noticeType"])
    return found


def option_text(c):
    out = []
    for flag, key, label in (("hasRenewal", "renewal", "Renewal"), ("hasOptions", "options", "Options")):
        text = clean((c.get(key) or {}).get("description"))
        if text:
            out.append("%s: %s" % (label, text))
        elif c.get(flag):
            out.append("%s: the notice says there is one. No wording given." % label)
    return " ".join(out)


def from_release(rel):
    """One entry per contract on the notice, with that contract's own suppliers."""
    awards = {a.get("id"): a for a in rel.get("awards") or []}
    out = []
    for c in rel.get("contracts") or []:
        if str(c.get("status") or "").lower() in ("cancelled", "terminated"):
            continue
        period = c.get("period") or {}
        award = awards.get(c.get("awardID")) or (next(iter(awards.values())) if len(awards) == 1 else {})
        out.append({"start": day(period.get("startDate")), "end": day(period.get("endDate")),
                    "max": day(period.get("maxExtentDate")), "opt": option_text(c),
                    "sup": [x.get("name") for x in award.get("suppliers") or [] if x.get("name")]})
    return out


def from_file(a):
    sup = [x.get("name") for x in a.get("suppliers") or [] if x.get("name")]
    return [{"start": c.get("start"), "end": c.get("end"), "max": c.get("max_extent"), "opt": "", "sup": sup}
            for c in a.get("contracts") or []]


def group(base, contracts, lo, hi):
    """Contracts on one notice that share an end date and latest date become one item."""
    groups = {}
    for c in contracts:
        if not c["end"] or not lo <= c["end"] <= hi:
            continue
        g = groups.setdefault((c["end"], c["max"] or ""), {"start": set(), "opt": [], "sup": []})
        if c["start"]:
            g["start"].add(c["start"])
        if c["opt"] and c["opt"] not in g["opt"]:
            g["opt"].append(c["opt"])
        g["sup"] += [clean(x, 160) for x in c["sup"] if clean(x, 160) not in g["sup"]]
    for (end, mx), g in groups.items():
        item = dict(base, end=end, sup=list(dict.fromkeys(g["sup"])))
        if mx and mx > end:
            item["max"] = mx
        if len(g["start"]) == 1:
            item["start"] = g["start"].pop()
        if g["opt"]:
            item["opt"] = " ".join(g["opt"][:3])
        yield item


def build(today, cache, fa, th, hist):
    lo, hi = today.isoformat(), add_months(today, MONTHS).isoformat()
    fafile = load("framework-awards.json")
    rows = {}
    for r in th:
        rows.setdefault((r["u"], r["pe"][:10]), []).append(r)
    specs = {r["u"]: r["spec"] for r in th if r.get("spec") and r["spec"] != "unclassified"}

    items, uk5, unchecked = [], [], []
    ids = set(fa) | {n for n in (notice_id(r["u"]) for r in th) if n}
    for nid in sorted(ids, reverse=True):
        url = NOTICE + nid
        a = fa.get(nid)
        hrows = [r for k, v in rows.items() if k[0] == url for r in v]
        published = a["published"] if a else hrows[0]["d"]
        doc = fetch(nid, cache)
        rel = release_of(doc, nid)
        types = notice_types(rel) if rel else set()
        title = a["title"] if a else hrows[0]["t"]
        buyer = a["buyer"]["name"] if a else hrows[0]["b"]
        if "UK5" in types:
            uk5.append({"u": url, "t": title, "b": buyer})
            continue
        signed = bool(rel) and any(c.get("dateSigned") for c in rel.get("contracts") or [])
        if not types and not signed and published >= ACT_START:
            unchecked.append(url)
            continue
        base = {"u": url, "t": clean(title, 300), "b": buyer, "pub": published, "src": "f",
                "spec": specs.get(url) or award_speciality.tag(title or "", buyer or ""),
                "read": doc["_read"] if rel else day(fafile.get("generated"))}
        if (a and a.get("is_framework")) or (rel and ((rel.get("tender") or {}).get("techniques") or {}).get("hasFrameworkAgreement")):
            base["fw"] = 1
        if types:
            base["type"] = sorted(types)[-1]
        contracts = from_release(rel) if rel else []
        if not any(c["end"] for c in contracts):
            if a:
                contracts = from_file(a)
            else:
                contracts = [{"start": None, "end": r["pe"][:10], "max": None, "opt": "", "sup": [r["sup"]]} for r in hrows]
            base["read"] = day(fafile.get("generated") if a else hist.get("generated"))
        items += list(group(base, contracts, lo, hi))

    seen = {}
    for it in items:
        seen.setdefault((norm(it["b"]), norm(it["t"]), it["end"]), it)
    barred = {(norm(x["b"]), norm(x["t"])) for x in uk5}
    for (url, end), group_rows in sorted(rows.items()):
        if notice_id(url) or not lo <= end <= hi:
            continue
        r = group_rows[0]
        key = (norm(r["b"]), norm(r["t"]), end)
        if key[:2] in barred:
            continue
        sup = list(dict.fromkeys(clean(x["sup"], 160) for x in group_rows if x.get("sup")))
        if key in seen:
            have = {norm(x) for x in seen[key]["sup"]}
            seen[key]["sup"] += [x for x in sup if norm(x) not in have]
            continue
        seen[key] = {"u": url, "t": clean(r["t"], 300), "b": r["b"], "pub": r["d"], "end": end, "sup": sup,
                     "src": "c" if r["s"] == "c" else r["s"], "spec": r.get("spec") or "unclassified",
                     "read": day(hist.get("generated"))}

    cat = json.load(open(os.path.join(ROOT, "hub", "my-hub-catalogue.json"), encoding="utf-8"))
    labels = {i["id"]: i["label"] for i in cat["items"] if i.get("group") == "specialities"}
    awards = [a for a in fafile["awards"] if any(t.startswith(("award", "contract")) for t in a.get("tag") or [])]
    col = hist["schema"].index("pe")
    out = sorted(seen.values(), key=lambda x: (x["end"], x["b"], x["t"]))
    return {
        "generated": today.isoformat(),
        "source": "Find a Tender and Contracts Finder award notices, Open Government Licence v3",
        "rule": "Dates and extension wording are as the notice states them. UK5 transparency notices are left out. "
                "An end date does not show that a new competition will follow.",
        "months": MONTHS,
        "coverage": {
            "frameworkAwards": {"notices": len(awards),
                                "withEnd": sum(any(c.get("end") for c in a.get("contracts") or []) for a in awards)},
            "tenderHistory": {"awards": len(hist["rows"]), "withEnd": sum(bool(r[col]) for r in hist["rows"])},
        },
        "counts": {"items": len(out), "withLatestDate": sum("max" in x for x in out),
                   "withExtensionWording": sum("opt" in x for x in out),
                   "uk5LeftOut": len(uk5), "typeNotReadLeftOut": len(unchecked)},
        "specialities": {s: labels.get(s, s.replace("-", " ").capitalize())
                         for s in sorted({x["spec"] for x in out}) if s != "unclassified"},
        "uk5": [x["u"] for x in uk5],
        "items": out,
    }


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--cache", required=True)
    ap.add_argument("--today", default=datetime.date.today().isoformat())
    ap.add_argument("--fetch-only", action="store_true")
    args = ap.parse_args()
    today = datetime.date.fromisoformat(args.today)
    os.makedirs(args.cache, exist_ok=True)
    fa, th, hist = candidates(today)
    ids = sorted(set(fa) | {n for n in (notice_id(r["u"]) for r in th) if n}, reverse=True)
    print("notices to read:", len(ids), "framework-awards:", len(fa), "history rows:", len(th), flush=True)
    for i, nid in enumerate(ids, 1):
        fetch(nid, args.cache)
        if i % 100 == 0:
            print(i, "of", len(ids), time.strftime("%H:%M:%S"), flush=True)
    print("fetch done", flush=True)
    if args.fetch_only:
        return 0
    doc = build(today, args.cache, fa, th, hist)
    stamp_notice_block = stamp_notice.notice_for("contract-ends.json") if "contract-ends.json" in stamp_notice.REFS else None
    if stamp_notice_block:
        doc = dict([("_notice", stamp_notice_block)] + list(doc.items()))
    with open(OUT, "w", encoding="utf-8") as f:
        json.dump(doc, f, ensure_ascii=False, separators=(",", ":"))
        f.write("\n")
    print(json.dumps({"counts": doc["counts"], "coverage": doc["coverage"]}, indent=1))
    return 0


if __name__ == "__main__":
    sys.exit(main())
