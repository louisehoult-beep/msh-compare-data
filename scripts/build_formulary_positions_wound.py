#!/usr/bin/env python3
"""
build_formulary_positions_wound.py — data/formulary-positions-wound.json, the
Hub's trust-and-system-level formulary directory for WOUND CARE (dressings and
wound management products).

WHY THIS FILE EXISTS
--------------------
Lou's Hub check on 09/12/2026 found the Formulary directory covered diabetes
technology only (data/formulary-positions.json, built by
build_formulary_positions.py). Lou chose to widen it to wound care,
dermatology/emollients and ostomy/continence, one file each. This is wound care.
The standing instruction is the same one the diabetes file was built for
(Lou, 04/09/2026): "Formulary needs to be trust specific with links."

Same shape as formulary-positions.json: one row per PUBLISHED FORMULARY
DOCUMENT, naming the body that actually published it, at the level it publishes
at (ICB, Area Prescribing Committee, joint ICB-and-trust formulary, community
trust, legacy pre-merger ICB), with a link a rep can open. `devices` holds the
products exactly as the document lists them (the key keeps its diabetes name so
the Formulary tab reads all therapy-area files the same way). One column is
added at the end: `suppliers`, supplier names exactly as the document prints
them, or "" where it prints none.

THE VERIFICATION RULE (state the rule in the file)
--------------------------------------------------
1. Every row was READ at source on its own `verified` date: the document was
   fetched (HTTP 200, browser user agent) and its text read, not a search
   summary. No URL is pattern-matched or inferred from a sibling document.
2. `doc`, `publisher`, `statusNote`, `reviewDate`, `devices` and `suppliers` are
   transcribed from the document itself. A position is never paraphrased into
   a claim, and a product is never inferred to be listed.
3. `status` is DERIVED here and nowhere else (derive_status):
      - "Publisher abolished 01/04/2026 — document still published"  the ICB
        PRINTED as publisher was abolished on 01/04/2026 (ODS change summary,
        ICB_MERGER_SOURCE). Follows the printed publisher, not the geography.
      - "Publisher was a clinical commissioning group (CCG), replaced by ICBs from 01/07/2022 — ..."  the
        body PRINTED as publisher is a clinical commissioning group. Source:
        CCG_SOURCE (SI 2022/734, which names each CCG's "successor integrated
        care board" and dates the change "immediately before 1st July 2022").
      - "Expired — ..."          the publisher itself says so.
      - "Past review date"       the printed review date is before today.
      - "Current"                the printed review date is today or later.
      - "No review date printed" exactly that; never inferred as current.
   Because status compares against TODAY, the monthly workflow re-derives it, so
   a document passing its review date is flagged the month it happens.
4. The monthly run (--check-links) re-opens every URL. A link check is NOT a
   re-read, so it never moves `verified`. A URL that fails is listed in the
   top-level `linkCheck.failing` and that row's status says so, keeping the
   date it was last actually read.
5. An ICB with no findable wound formulary is listed by name in `notFound`
   with the reason and the URLs tried. It carries no position and no products.
6. CLIENT FILTER, NOT CLAIM. `clientInterest` makes HARTMANN and Urgo rows easy
   to filter. A row is indexed only where (a) the document's own printed
   supplier text names the company, or (b) a brand name read today on that
   company's own UK website appears in the row's transcribed product text.
   It never adds a product to a row and never says a product is listed beyond
   what the document prints.
7. No framework award or supplier-on-framework statement appears anywhere in
   this file (test enforces). No medicine fact is added by this builder; any
   product wording is the document's own.

COVERAGE AND SOURCES
--------------------
The records live in scripts/formulary_wound_records.json (rows, notFound and
the brand lists with their source URLs), so a refresh edits data, not code.

USAGE
    python3 scripts/build_formulary_positions_wound.py               # rebuild
    python3 scripts/build_formulary_positions_wound.py --check-links # monthly

Run stamp_notice.py after this, then verify.py (scripts/gate.sh), then push.
"""
import json
import pathlib
import re
import sys
from datetime import date

ROOT = pathlib.Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT / "scripts"))
from redact_personal import redact_text  # noqa: E402  (public repo: no person-shaped emails)
OUT = ROOT / "data" / "formulary-positions-wound.json"
RECORDS_FILE = ROOT / "scripts" / "formulary_wound_records.json"

BROWSER_UA = ("Mozilla/5.0 (Macintosh; Intel Mac OS X 10_15_7) "
              "AppleWebKit/537.36 (KHTML, like Gecko) Chrome/126.0 Safari/537.36")

ICB_MERGER_SOURCE = (
    "https://digital.nhs.uk/services/organisation-data-service/"
    "upcoming-code-changes/icb-mergers-2026-change-summary"
)

CCG_SOURCE = "https://www.legislation.gov.uk/uksi/2022/734/made"

# Same columns as formulary-positions.json, plus `suppliers` at the end.
SCHEMA = [
    "body", "level", "publisher", "doc", "status", "statusNote",
    "reviewDate", "devices", "url", "verified", "suppliers",
]

CLIENTS = ("Hartmann", "Urgo")

MONTHS = {m: i for i, m in enumerate(
    ["january", "february", "march", "april", "may", "june", "july",
     "august", "september", "october", "november", "december"], start=1)}


def load_records():
    return json.loads(RECORDS_FILE.read_text(encoding="utf-8"))


def _parse_review(s):
    """'November 2026', '31/03/2029' or '2027' -> a date, else None.

    Month-only dates are read as the LAST day of that month, year-only as
    31 December: a document due for review in 2026 is not past it on 1 March.
    """
    s = (s or "").strip()
    m = re.fullmatch(r"(\d{1,2})/(\d{1,2})/(\d{4})", s)
    if m:
        d, mo, y = (int(x) for x in m.groups())
        try:
            return date(y, mo, d)
        except ValueError:
            return None
    parts = s.split()
    if len(parts) == 2 and parts[0].lower() in MONTHS and parts[1].isdigit():
        mo, y = MONTHS[parts[0].lower()], int(parts[1])
        nxt = date(y + 1, 1, 1) if mo == 12 else date(y, mo + 1, 1)
        return date.fromordinal(nxt.toordinal() - 1)
    if re.fullmatch(r"\d{4}", s):
        return date(int(s), 12, 31)
    return None


def derive_status(r, today=None, failing=()):
    """The ONLY place status is set. See rule 3 and 4 in the docstring."""
    today = today or date.today()
    if r.get("url") in failing:
        return ("Link failed at the last monthly check — content as last read on %s"
                % r.get("verified", ""))
    if r.get("expired"):
        return "Expired — publisher says so"
    if r.get("abolishedPublisher"):
        return "Publisher abolished 01/04/2026 — document still published"
    if r.get("ccgPublisher"):
        return "Publisher was a clinical commissioning group (CCG), replaced by ICBs from 01/07/2022 — document still published"
    parsed = _parse_review(r.get("reviewDate"))
    if parsed is None:
        return "No review date printed"
    return "Past review date" if parsed < today else "Current"


def _brand_hit(brand, text):
    return re.search(r"(?<![A-Za-z])%s(?![A-Za-z])" % re.escape(brand), text, re.I) is not None


def client_index(rows, brands):
    """Row indices per client, by printed supplier or by an own-site brand name."""
    out = {}
    i_sup, i_dev = SCHEMA.index("suppliers"), SCHEMA.index("devices")
    for client in CLIENTS:
        info = brands.get(client) or {}
        names = info.get("brands") or []
        by_sup, by_brand = [], {}
        for i, row in enumerate(rows):
            if _brand_hit(client, row[i_sup] or ""):
                by_sup.append(i)
            hits = [b for b in names if _brand_hit(b, row[i_dev] or "")]
            if hits:
                by_brand[str(i)] = hits
        out[client] = {
            "brandSource": info.get("urls") or ([info["url"]] if info.get("url") else []),
            "brandsReadOn": info.get("readOn", ""),
            "brands": names,
            "rowsBySupplier": by_sup,
            "rowsByBrandName": by_brand,
        }
    return out


def scope_text(rows, not_found):
    """What the file covers, plus the places inside covered ICBs with no document."""
    cov = icb_coverage(rows, not_found)
    whole = {x["icb"].lower() for x in cov["withNone"]}
    inner = [x["body"] for x in not_found
             if not any(x["body"].lower().startswith(w) for w in whole)]
    t = ("Dressings and wound management products, plus compression only where the "
         "formulary document itself groups it with wound care.")
    if inner:
        t += (" Inside ICBs that do have a document here, no wound formulary could be "
              "read for: " + "; ".join(inner) + ".")
    return t


def icb_coverage(rows, not_found):
    """Each current English ICB (data/trust-map.json) with rows, or with none."""
    tm = json.loads((ROOT / "data" / "trust-map.json").read_text(encoding="utf-8"))
    icbs = sorted({t["icbName"] for t in tm["trusts"]
                   if t.get("nation") == "England" and t.get("icbName")})
    with_rows, none = [], []
    for icb in icbs:
        n = sum(1 for r in rows if r[0].lower().startswith(icb.lower()))
        if n:
            with_rows.append({"icb": icb, "rows": n})
        else:
            why = [x["reason"] for x in not_found if x["body"].lower().startswith(icb.lower())]
            none.append({"icb": icb, "reason": " ".join(why) or "No entry recorded"})
    return {"icbCount": len(icbs), "withRows": with_rows, "withNone": none}


def build(today=None, write=True):
    today = today or date.today()
    rec = load_records()
    link = rec.get("linkCheck") or {}
    failing = set(link.get("failing") or [])
    rows = []
    for r in rec["rows"]:
        r = dict(r)
        r["status"] = derive_status(r, today, failing)
        if r.get("abolitionNote"):
            r["statusNote"] = (r.get("statusNote", "").rstrip() + " "
                               + r["abolitionNote"]).strip()
        rows.append([redact_text(r.get(k, "")) for k in SCHEMA])

    bodies = sorted({row[0] for row in rows})
    not_found = sorted(({k: (redact_text(v) if isinstance(v, str) else v) for k, v in x.items()}
                        for x in rec.get("notFound") or []), key=lambda x: x["body"])
    read_dates = sorted({row[SCHEMA.index("verified")] for row in rows})
    doc = {
        "dataAsOf": read_dates[-1] if read_dates else "",
        "therapyArea": "Wound care — wound dressings and wound management products",
        "icbMergerSource": ICB_MERGER_SOURCE,
        "ccgSource": CCG_SOURCE,
        "method": (
            "Every row's document was fetched (HTTP 200) and read at source on that row's "
            "own 'verified' date. Titles, publishers, versions, approval wording, review "
            "dates, products and supplier names are transcribed from the document itself, "
            "never from a search summary or trade coverage, and a product is never inferred "
            "to be listed. 'level' records the level the source publishes at and is never "
            "forced up to 'ICB'. 'status' is the only derived field: it compares the review "
            "date PRINTED on the document with the date of the build, follows the printed "
            "publisher for ICB abolition on 01/04/2026, and defers to the publisher where "
            "they say a document has expired. A monthly run re-opens every link; a failed "
            "link is flagged on its row and never re-stamps the read date. ICBs with no "
            "findable wound formulary are listed by name in 'notFound' with the reason."
        ),
        "scope": scope_text(rows, not_found),
        "clientFilterRule": (
            "clientInterest indexes rows for HARTMANN and Urgo by the supplier text the "
            "document prints, or by a brand name read on that company's own UK website "
            "appearing in the row's transcribed products. It is a filter, not a listing "
            "claim: it adds nothing to any row."
        ),
        "bodyCount": len(bodies),
        "rowCount": len(rows),
        "notFoundCount": len(not_found),
        "linkCheck": link,
        "schema": SCHEMA,
        "rows": rows,
        "notFound": not_found,
        "clientInterest": client_index(rows, rec.get("brands") or {}),
        "icbCoverage": icb_coverage(rows, not_found),
    }
    # The Formulary tab's gaps panel reads this key first and heads it "N ICBs
    # where no formulary could be found or opened", so it holds whole ICBs only.
    # Gaps for places inside covered ICBs are named in `scope` instead.
    doc["icbsWithNoVerifiedFormulary"] = doc["icbCoverage"]["withNone"]
    if write:
        OUT.parent.mkdir(parents=True, exist_ok=True)
        # Keep an existing _notice first so stamp_notice.py has nothing to move.
        old = {}
        if OUT.exists():
            try:
                old = json.loads(OUT.read_text(encoding="utf-8"))
            except json.JSONDecodeError:
                old = {}
        if old.get("_notice"):
            doc = {"_notice": old["_notice"], **doc}
        OUT.write_text(json.dumps(doc, ensure_ascii=False, indent=1) + "\n", encoding="utf-8")
        cov = doc["icbCoverage"]
        print("wrote %s — %d documents across %d bodies; %d of %d ICBs with a row; "
              "none found for: %s" % (OUT.relative_to(ROOT), len(rows), len(bodies),
                                      len(cov["withRows"]), cov["icbCount"],
                                      ", ".join(x["icb"] for x in cov["withNone"]) or "-"))
        for st in sorted({row[SCHEMA.index("status")] for row in rows}):
            n = sum(1 for row in rows if row[SCHEMA.index("status")] == st)
            print("  %-62s %d" % (st, n))
    return doc


def check_links():
    """Re-open every row URL; record failures in the records file's linkCheck.

    Exit 0 even when links fail: a dead NHS link is news for the row, not a
    reason to stop the refresh (the failure is published on the row). Exit 1
    only if every link failed, which means the runner, not the sources, broke.
    """
    import urllib.request
    import urllib.error
    rec = load_records()
    failing, results = [], []
    for r in rec["rows"]:
        url = r["url"]
        req = urllib.request.Request(url, headers={"User-Agent": BROWSER_UA})
        try:
            with urllib.request.urlopen(req, timeout=45) as resp:
                code = resp.getcode()
        except urllib.error.HTTPError as e:
            code = e.code
        except Exception as e:                      # noqa: BLE001
            code = "ERR %s" % type(e).__name__
        if code != 200:
            failing.append(url)
        results.append((code, r["body"], url))
        print("%-10s %s  %s" % (code, r["body"], url))
    rec["linkCheck"] = {"date": date.today().isoformat(),
                        "checked": len(results), "failing": sorted(set(failing))}
    RECORDS_FILE.write_text(json.dumps(rec, ensure_ascii=False, indent=1) + "\n",
                            encoding="utf-8")
    print("\n%d of %d link(s) not returning 200" % (len(failing), len(results)))
    return 1 if results and len(failing) == len(results) else 0


if __name__ == "__main__":
    if "--check-links" in sys.argv:
        rc = check_links()
        build()
        sys.exit(rc)
    build()
