#!/usr/bin/env python3
"""Tender and contract awards, keyed to the Hub company they were awarded to.

WHAT THIS IS, AND WHY IT IS IN THIS REPOSITORY
----------------------------------------------
The Company Intelligence report's sections 13–16 (tender awards, contract
awards) had no data source at all. Award data existed only as <tr> rows
appended to WordPress page 703 (the Award Tracker) by cloud-pipeline/awards.py,
which writes no data file — so nothing in msh-compare-data could read it, the
`awards` and `tenders` keys in the report schema were unpopulated in every
record, and a company fact was being typed into a WordPress page, which the
standing rule forbids.

This is the fix's first half: the same two statutory OCDS feeds, fetched here,
matched to Hub companies here, written to data/company-awards.json here, and
gated by verify.py like every other data file. It lives in this repository
rather than in cloud-pipeline because cloud-pipeline publishes to WordPress and
would have to push cross-repo to reach the data layer.

THE TWO FEEDS (both public, no key)
-----------------------------------
Find a Tender    — above-threshold, UK statutory. OCDS release packages.
    https://www.find-tender.service.gov.uk/api/1.0/ocdsReleasePackages
        ?limit=100&updatedFrom=…&updatedTo=…      (NO stages filter: it drops
        every Procurement Act 2023 notice, see fetch_fts; award releases are
        picked client-side from tag and awards[])
    Notice URL:  /Notice/{id}      id is "nnnnnn-yyyy"   (capital N)

Contracts Finder — below-threshold and sub-£139k. OCDS search.
    https://www.contractsfinder.service.gov.uk/Published/Notices/OCDS/Search
        ?size=100&stages=award
    Notice URL:  /Notice/{GUID}    GUID is the release id with its trailing
                 "-NNNNNN" removed. NOT the ocid.   (capital N)

Getting the notice URL wrong is what put six dead links in the 20/07/2026
briefing, so URL construction is done in one place and nowhere else.

⚠️ CONTRACTS FINDER MUST BE PAGED, AND THE REASON IS MEASURED.
A single size=100 page of award notices covers the WHOLE UK public sector,
newest first. Measured 14/08/2026, those 100 notices spanned 14:57 back to
09:51 the SAME DAY — about five hours. A weekly job reading one page is reading
five hours and calling it a week. So the cursor in links.next is walked until
the release dates cross the cutoff. max_pages is a runaway guard, NOT a
coverage limit: if the walk stops there the window was not fully covered, and
this script SAYS SO in the file it writes rather than handing over a short list
that reads as complete.

WHICH SECTION AN AWARD LANDS IN
-------------------------------
Find a Tender carries above-threshold procurements — the report's "Tender
awards". Contracts Finder carries below-threshold ones — "Contract awards".
That split is a fact about which statutory service published the notice, not a
judgement this script makes.

MATCHING, AND WHAT IS DELIBERATELY NOT PUBLISHED
------------------------------------------------
Notices name legal entities; the seed holds trading names. The resolution rule
is in scripts/company_match.py, is exact-only, and verify.py re-derives every
published match from the same module. Anything that does not resolve to exactly
one Hub company is written to the quarantine blocks (`unmatched`, `ambiguous`)
and is NOT attached to any company. A quarantined row is a question for a
human, answered by adding the alias to that company's seed record — never by
loosening the rule here.

USAGE
    python3 scripts/refresh_awards.py                # weekly: last 8 days
    python3 scripts/refresh_awards.py --days 30      # catch up after an outage
    python3 scripts/refresh_awards.py --dry-run      # fetch, report, write nothing
    python3 scripts/refresh_awards.py --rematch      # re-resolve what is stored,
                                                     # no network (after a seed edit)

Then:
    python3 verify.py

This writer stamps data/company-awards.json's own ownership notice as it writes
(see write()), so `python3 scripts/stamp_notice.py` is no longer needed to clear
the gate after a run here. Running it is still harmless and still required for
any OTHER file a run touched.
"""

import argparse
import datetime as dt
import json
import os
import re
import sys
import time
import urllib.error
import urllib.parse
import urllib.request

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import company_match
import notice_type as NT
import seed_format
import stamp_notice

SEED_PATH = "data/supplier-seed.json"
OUT_PATH = "data/company-awards.json"

UA = {"User-Agent": "MedicalSalesHub/1.0 (+https://elevateandthrive.uk; award index)",
      "Accept": "application/json"}

FTS_API = "https://www.find-tender.service.gov.uk/api/1.0/ocdsReleasePackages"
FTS_NOTICE = "https://www.find-tender.service.gov.uk/Notice/{}"
CF_API = "https://www.contractsfinder.service.gov.uk/Published/Notices/OCDS/Search"
CF_NOTICE = "https://www.contractsfinder.service.gov.uk/Notice/{}"

HUB_AWARD_TRACKER = "https://medsalesintelligencehub.co.uk/medical-sales-hub/awards/"

# Default window. 8 days against a weekly (Monday) job is a deliberate one-day
# overlap, so a notice published while the job is mid-run is picked up the
# following week rather than lost. Duplicates cost nothing — rows de-dup on the
# notice link plus the supplier named on it.
DEFAULT_DAYS = 8
MAX_PAGES = 40
PAGE_SLEEP = 1.0
MAX_WAIT = 600

# PRIMARY FILTER — CPV code. The award feeds are the entire UK public sector,
# so keyword matching alone is fooled by volume. CPV division 33 is "Medical
# equipments, pharmaceuticals and personal care products". Keywords are only a
# backstop for notices a buyer has mis-coded.
CPV_MEDICAL_PREFIX = "33"

# Fixed 12/11/2026. The list used to be one alternation closed by \b, so a stem
# such as "surgic" or "laparoscop" could only match when the word ENDED there:
# "Surgical stapling", "Laparoscopic consumables" and "Endoscopy stack" were all
# missed, and so was every stapling, closure and MIS title, which had no term at
# all. Whole words keep the closing \b; stems may run on (\w*); and the surgical
# consumable terms are added. "ventilat" stays whole-word only, so a building
# "Ventilation" contract is not pulled in.
_KW_WORDS = (
    r'theatre|catheter|cannula|vascular access|wound care|dressing|stoma|'
    r'continence|implants?|ultrasound|ct scanner|mri scanner|x-ray|infusion pump|'
    r'syringe driver|ventilator|ventilators|dialysis|mattress|spineboard|scoop|'
    r'hoist|ligation|biopsy|sutures?|pacemaker|stent|guidewire|nebuliser|'
    r'oximeter|spirometer|audiometer|ophthalmic|wound closure|clip appliers?|'
    r'ligating clips?|ligation clips?|trocars?|minimally invasive|'
    r'tissue adhesives?|hernia mesh|vessel sealing|surgical energy|'
    r'hernia|surgical mesh|skin closure|diathermy|thoracic|robotic surgery|'
    r'robot(?:ic)?[- ]assisted')
_KW_STEMS = (
    r'surgic|endoscop|laparoscop|arthroscop|prosthe|orthopaed|radiotherap|'
    r'mammograph|sterilis|steriliz|decontaminat|anaesthe|defibrillat|'
    r'lymphoedema|dosimet|electrosurg|haemostat|hemostat|endomechanic|stapling|surgical robot|'
    r'(?:surgical|skin|circular|linear|endo|endoscopic) stapl')
STRONG_KW = re.compile(
    r'\b(?:(?:%s)\b|(?:%s)\w*)' % (_KW_WORDS, _KW_STEMS), re.I)

EXCLUDE = re.compile(
    r'\b(mental health|talking therap|counsell|homecare|home care|floor walker|'
    r'nhs\.net|migration|software|licen[cs]e|onboarding|it services|saas|'
    r'estates|facilities management|construction|design contract|refurbish|'
    r'grounds|catering|cleaning|security|car park|landscap|roof|boiler|'
    r'painting|legal serv|recruit|translat|taxi|vehicle|leasing|fleet|courier|'
    r'waste|training|leadership programme|consultancy|advertising|insurance|'
    r'audit services|drug (and|&) alcohol|substance misuse|sexual health|'
    r'domestic abuse|advocacy|helpline|outreach|recovery service|vape|'
    r'smoking cessation|assertive|supported living|placement)\b',
    re.I)


# ------------------------------------------------------------------ fetching

def _stated(amount):
    """A notice value, or None when the notice did not state one. Procurement Act
    notices can carry 0 where no value was entered (Organon UK, 20/11/2026); a 0 is
    never a free contract, so it is treated as not stated, as the history path does."""
    if isinstance(amount, bool) or not isinstance(amount, (int, float)) or amount <= 0:
        return None
    return amount


def get(url, timeout=90, retries=3):
    """GET + parse JSON, honouring Retry-After. Both feeds rate-limit with 429."""
    attempt = 0
    while True:
        try:
            req = urllib.request.Request(url, headers=UA)
            with urllib.request.urlopen(req, timeout=timeout) as r:
                return json.loads(r.read().decode("utf-8", "replace"))
        except urllib.error.HTTPError as exc:
            if exc.code in (429, 503):
                wait = int(exc.headers.get("Retry-After") or 30)
                if wait > MAX_WAIT:
                    raise SystemExit(
                        "ABORT: the feed asked for a %ds wait — stopping rather than "
                        "hammering it. Re-run later." % wait)
                time.sleep(min(wait, MAX_WAIT) + 2)
                continue
            attempt += 1
            if attempt >= retries:
                raise
            time.sleep(5 * attempt)
        except Exception:
            attempt += 1
            if attempt >= retries:
                raise
            time.sleep(5 * attempt)


def _cpvs(items):
    """Every CPV on a list of OCDS items, in order, de-duplicated."""
    out = []
    for item in items or []:
        for c in [item.get("classification") or {}] + list(item.get("additionalClassifications") or []):
            cid = str(c.get("id") or "")
            if c.get("scheme") == "CPV" and cid and cid not in out:
                out.append(cid)
    return out


def headline_cpv(tender, awards=None):
    """The buyer's primary classification of the WHOLE contract.

    A stray medical sub-code on one line item does not make a social-care
    service a device award, so only the headline counts for CPV inclusion.

    Fixed 20/11/2026: Procurement Act 2023 notices (legalBasis 2023/54) carry NO
    tender.classification. On an Act tender the CPVs sit on tender.items[]; on an
    Act award notice (UK6/UK7) tender has no items either and they sit only on
    awards[].items[]. In both, the first CPV is the main code. Reading
    tender.classification alone gave "" for every Act award, so a medical award
    with a plain title ("MLPA Reagents", 107411-2026, CPV 33696300) was dropped.
    """
    cl = tender.get("classification") or {}
    if cl.get("scheme") == "CPV" and cl.get("id"):
        return str(cl["id"])
    found = _cpvs(tender.get("items"))
    for award in awards or []:
        found += [c for c in _cpvs(award.get("items")) if c not in found]
    return found[0] if found else ""


def relevant(tender, title, awards=None):
    """Headline CPV in division 33, or a high-confidence device term in the
    TITLE — never the buyer name, or every award by "NHS Blood and Transplant"
    would false-match. Always subject to the exclude list."""
    if EXCLUDE.search(title):
        return False
    if headline_cpv(tender, awards).startswith(CPV_MEDICAL_PREFIX):
        return True
    return bool(STRONG_KW.search(title))


def cf_guid(release_id):
    """Contracts Finder notice GUID = release id minus its trailing -NNNNNN."""
    return re.sub(r"-\d+$", "", release_id or "")


def rows_from_release(rel, source, section, only_award=None):
    """One row per SUPPLIER named on the release, not one per notice.

    A framework award naming four suppliers is four companies' news. Joining
    them into one string and splitting it later loses any name that contains a
    comma, so the OCDS supplier array is kept as an array all the way through.
    """
    tender = rel.get("tender") or {}
    awards = rel.get("awards") or []
    title = (tender.get("title") or "").strip()
    if not relevant(tender, title, awards):
        return []
    cpv = headline_cpv(tender, awards)
    ntype = NT.notice_type(rel)
    buyer = ((rel.get("buyer") or {}).get("name") or "").strip()
    out = []
    for award in (awards if only_award is None else [only_award]):
        # A cancelled or unsuccessful award names nobody who won anything.
        if (award.get("status") or "").strip().lower() in DEAD_AWARD_STATUSES:
            continue
        value = award.get("value") or {}
        amount, currency = _stated(value.get("amount")), value.get("currency") or "GBP"
        if amount is None:
            tv = tender.get("value") or {}
            amount, currency = _stated(tv.get("amount")), tv.get("currency") or "GBP"
        period = award.get("contractPeriod") or {}
        date = (award.get("date") or rel.get("date") or "")[:10]
        rid = rel.get("id", "")
        url = (FTS_NOTICE.format(rid) if source == "Find a Tender"
               else (CF_NOTICE.format(cf_guid(rid)) if cf_guid(rid) else ""))
        for supplier in (award.get("suppliers") or []):
            name = (supplier.get("name") or "").strip()
            # Some buyers type a contact's email into the supplier name field
            # (Notice 109814-2026, 20/11/2026). An email is not a company, and a
            # named person's address must never reach this public repo.
            if not name or "@" in name:
                continue
            out.append({
                "noticeSupplierName": name,
                "title": title,
                "buyer": buyer,
                "date": date,
                "url": url,
                "hubUrl": HUB_AWARD_TRACKER,
                "source": source,
                "section": section,
                "cpv": cpv,
                # Null means the notice did not state a value. It is NEVER 0 —
                # a 0 in a value field is a parse bug, not a free contract.
                "valueAmount": amount,
                "valueCurrency": currency if amount is not None else "",
                "periodStart": period.get("startDate"),
                "periodEnd": period.get("endDate"),
                "ocid": rel.get("ocid", ""),
                **({"noticeType": ntype} if ntype else {}),
            })
    return out


FTS_TIMEOUT = 300
FTS_RETRIES = 6
DEAD_AWARD_STATUSES = {"cancelled", "unsuccessful"}
AWARD_TAGS = {"award", "awardupdate", "contract", "contractupdate"}


def is_award_release(rel):
    """An award release, judged from the release itself (see fetch_fts)."""
    tags = {str(t).strip().lower() for t in (rel.get("tag") or [])}
    return bool(tags & AWARD_TAGS) or bool(rel.get("awards"))


def fts_award_rows(releases):
    """Rows from the award releases in an unstaged walk, newest release first.

    One procurement often has several award releases in the window (a UK6
    award notice, then a corrected UK6 or the UK7 contract details notice, each
    with its own notice id and so its own URL). The same supplier on the same
    award of the same procurement is one award, so only the newest release's
    row is kept: (ocid, award id, supplier) is the identity.
    """
    rows, seen = [], set()
    for rel in sorted(releases, key=lambda r: r.get("date") or "", reverse=True):
        if not is_award_release(rel):
            continue
        if NT.notice_type(rel) == NT.PLANNED:
            continue
        ocid = rel.get("ocid") or rel.get("id") or ""
        for award in rel.get("awards") or []:
            for row in rows_from_release(rel, "Find a Tender", "tender-awards", award):
                k = (ocid, str(award.get("id") or ""),
                     company_match.key(row["noticeSupplierName"]))
                if k in seen:
                    continue
                seen.add(k)
                rows.append(row)
    return rows


def fetch_fts(days, max_pages=150):
    """Find a Tender award notices for the window. updatedFrom bounds the
    window server-side, so paging stops naturally; the cap is a runaway guard.

    Fixed 20/11/2026: this used to ask for "stages=award". Verified live
    20/11/2026: Find a Tender's stages filter returns ONLY old-regime notices
    (legalBasis 32014L0024/5, PCR 2015) and silently drops every Procurement Act
    2023 notice (legalBasis 2023/54). For 09:00-10:00 on 12/11/2026,
    stages=award returned 6 releases, all old-regime; the unstaged feed held
    about 19 award releases in the same hour, 13 of them Act notices (107411,
    107414, 107416 among them) that never reached this file. The walk is now
    unstaged and award releases are picked here (is_award_release). It reads
    every release type, so it is several times as many pages; the guard is
    raised to match and still says so in the file if it is hit.
    """
    now = dt.datetime.now(dt.timezone.utc)
    qs = urllib.parse.urlencode({
        "limit": 100,
        "updatedFrom": (now - dt.timedelta(days=days)).strftime("%Y-%m-%dT00:00:00"),
        "updatedTo": now.strftime("%Y-%m-%dT23:59:59")})
    url = "%s?%s" % (FTS_API, qs)
    releases, pages, scanned, complete = [], 0, 0, True
    failed = ""
    while url and pages < max_pages:
        try:
            # Measured 20/11/2026: an unstaged page takes 90-120s from Find a
            # Tender and sometimes answers 502, so the default 90s read timeout
            # failed the first page on the Actions runner (run 44795973936).
            data = get(url, timeout=FTS_TIMEOUT, retries=FTS_RETRIES)
        except Exception as exc:  # network failure after get()'s own retries
            failed, complete = "%s: %s" % (type(exc).__name__, exc), False
            break
        got = data.get("releases", [])
        scanned += len(got)
        releases += got
        pages += 1
        url = (data.get("links") or {}).get("next")
        if url:
            time.sleep(PAGE_SLEEP)
    if url and pages >= max_pages:
        complete = False
    NT.register(r["id"] for r in releases if NT.notice_type(r) == NT.PLANNED)
    award_releases = sum(1 for r in releases if is_award_release(r)
                         and NT.notice_type(r) != NT.PLANNED)
    rows = fts_award_rows(releases)
    note = ("Find a Tender: %d supplier row(s) from %d award release(s) among %d "
            "release(s) of all notice types over %d page(s)"
            % (len(rows), award_releases, scanned, pages))
    if failed:
        note += (" — ⚠️ THE FEED FAILED (%s) after %d page(s), so this window was "
                 "NOT fully walked and awards are missing." % (failed, pages))
    elif not complete:
        note += (" — ⚠️ STOPPED AT THE %d-PAGE GUARD before the window was exhausted, "
                 "so this window was NOT fully walked and awards are missing."
                 % max_pages)
    return rows, note, complete


def fetch_cf(days, max_pages=MAX_PAGES):
    """Contracts Finder award notices, cursor walked back to the cutoff.

    See the module docstring for why a single page is five hours of notices.
    """
    cutoff = (dt.date.today() - dt.timedelta(days=days)).isoformat()
    url = "%s?size=100&stages=award" % CF_API
    rows, pages, scanned, reached = [], 0, 0, False
    failed = ""
    no_cursor = False
    while url and pages < max_pages:
        try:
            data = get(url)
        except Exception as exc:  # network failure after get()'s own retries
            failed = "%s: %s" % (type(exc).__name__, exc)
            break
        releases = data.get("releases", [])
        if not releases:
            reached = True
            break
        pages += 1
        scanned += len(releases)
        for rel in releases:
            rdate = (rel.get("date") or "")[:10]
            if rdate and rdate < cutoff:
                reached = True
                continue
            rows.extend(rows_from_release(rel, "Contracts Finder", "contract-awards"))
        if reached:
            break
        url = (data.get("links") or {}).get("next")
        if url:
            time.sleep(PAGE_SLEEP)
        else:
            no_cursor = True
    note = ("Contracts Finder: %d supplier row(s) from %d release(s) over %d page(s), "
            "back to %s" % (len(rows), scanned, pages, cutoff))
    if failed:
        note += (" — ⚠️ THE FEED FAILED (%s) after %d page(s), so this window was "
                 "NOT fully walked and awards are missing." % (failed, pages))
    elif not reached and no_cursor:
        # Fixed 20/10/2026. This case used to fall through to the guard message
        # below, so a feed that simply stopped handing back a next cursor after
        # 7 pages was published as "STOPPED AT THE 40-PAGE GUARD". The guard was
        # never the cause (measured 20/10/2026: about one page per day, so 40
        # pages covers about 40 days against an 8-day window).
        note += (" — ⚠️ THE FEED RETURNED NO NEXT CURSOR after %d page(s), before "
                 "reaching the cutoff, so this window was NOT fully walked and awards "
                 "are missing." % pages)
    elif not reached:
        note += (" — ⚠️ STOPPED AT THE %d-PAGE GUARD before reaching the cutoff, so "
                 "this window was NOT fully walked and awards are missing." % max_pages)
    return rows, note, reached


# ------------------------------------------------------- the award history
#
# ADDED 30/09/2026. The feeds above are walked over a rolling 8-day window, so on
# its own this file only ever held a few weeks of awards (129 rows, 70
# companies, Contracts Finder back to 14/09/2026). A company report showed no
# awards for Hollister while data/tender-history.json — the same two statutory
# feeds, walked back to 2021 by the pipeline's tender-history-refresh — held its
# £1.98m Solent NHS Trust stoma care award and its place on NHS Scotland's
# "Stoma Acute Patient" award. So every run now ALSO reads that history and
# resolves it under exactly the same rule (company_match.resolve, unchanged).
#
# The history rows are re-derived from that file on every run, never copied into
# `_rows`: the file is already in this repo, and copying it would double the
# weight of a file the Company Report fetches on every page load.
#
# SUPPLIER STRINGS. The history export holds one supplier STRING per award, and a
# multi-supplier award is joined with commas ("Clinimed Limited, Coloplast Ltd,
# ConvaTec Ltd, Hollister Ltd, Peak Medical Ltd, "). So:
#   1. The whole string is tried first, exactly as the notice wrote it. A legal
#      name containing a comma ("Becton, Dickinson U.K. Limited") resolves here
#      or not at all — it is never split into two companies.
#   2. Otherwise it is split on commas and semicolons outside brackets. That is
#      splitting only: every piece then faces the same exact-only resolve().
#      A piece that is nothing but legal-form or territory words ("Inc.") is
#      rejoined to the piece before it rather than tried as a name.
#   3. The export cuts supplier strings at 80 characters. A string that long may
#      end mid-name ("Organon Pharma (UK"), so its LAST piece is quarantined
#      unmatched with that reason — a cut-off name is never tried against the
#      seed, because a fragment can exactly equal a shorter, different company.
HISTORY_PATH = "data/tender-history.json"
HISTORY_SUPPLIER_CAP = 80
HISTORY_SOURCE = {"f": "Find a Tender", "c": "Contracts Finder"}
SECTION_FOR = {"Find a Tender": "tender-awards", "Contracts Finder": "contract-awards"}
_BARE_FORM = re.compile(r"^(?:(?:%s|%s)\s*)+$"
                        % (company_match.LEGAL_SUFFIX, company_match.TERRITORY))


def split_suppliers(text):
    """Split a joined supplier string on , and ; outside brackets. Pieces that
    are only legal-form/territory words are rejoined to the previous piece."""
    pieces, buf, depth = [], "", 0
    for ch in text or "":
        if ch in "([":
            depth += 1
        elif ch in ")]" and depth:
            depth -= 1
        if ch in ",;" and depth == 0:
            pieces.append(buf)
            buf = ""
        else:
            buf += ch
    pieces.append(buf)
    out = []
    for p in (x.strip() for x in pieces):
        if not p:
            continue
        if out and _BARE_FORM.match(company_match.norm(p)):
            out[-1] = out[-1] + ", " + p
        else:
            out.append(p)
    return out


def history_source(url, code):
    """Which statutory service published the notice. The URL host is the fact;
    the export's source code is the fallback (legacy rows carry 'l')."""
    if "find-tender.service.gov.uk" in (url or ""):
        return "Find a Tender"
    if "contractsfinder.service.gov.uk" in (url or ""):
        return "Contracts Finder"
    return HISTORY_SOURCE.get(code)


def history_rows(history, index):
    """(rows, quarantined, stats) from data/tender-history.json.

    rows are award rows in this file's own shape, one per supplier piece, still
    to be resolved. quarantined are pieces that must not be tried at all (cut
    off by the export), already carrying their reason."""
    schema = (history or {}).get("schema") or []
    rows, quarantined = [], []
    stats = {"awards": 0, "noSupplier": 0, "noSource": 0, "split": 0, "truncated": 0}
    if not schema:
        return rows, quarantined, stats
    col = {name: i for i, name in enumerate(schema)}

    def f(r, name):
        i = col.get(name)
        return r[i] if i is not None and i < len(r) else None

    # The export stopped cutting supplier names on 30/09/2026 (pipeline ab6801e).
    # Read that from the file itself, not a date: if ANY supplier string runs past
    # the old cap, the export that wrote this file did not cap, so no name in it is
    # a fragment. Only a file whose longest name is <= the cap is treated as capped.
    capped = all(len(str(f(r, "sup") or "")) <= HISTORY_SUPPLIER_CAP
                 for r in history.get("rows") or [])
    stats["capped"] = capped
    for r in history.get("rows") or []:
        stats["awards"] += 1
        url = str(f(r, "u") or "")
        source = history_source(url, f(r, "s"))
        sup = str(f(r, "sup") or "")
        if not source:
            stats["noSource"] += 1
            continue
        if not sup.strip():
            stats["noSupplier"] += 1
            continue
        amount = f(r, "v")
        if isinstance(amount, bool) or not isinstance(amount, (int, float)) or amount <= 0:
            amount = None
        base = {
            "title": str(f(r, "t") or "").strip(),
            "buyer": str(f(r, "b") or "").strip(),
            "date": str(f(r, "d") or "")[:10],
            "url": url,
            "hubUrl": HUB_AWARD_TRACKER,
            "source": source,
            "section": SECTION_FOR[source],
            "valueAmount": amount,
            "valueCurrency": "GBP" if amount is not None else "",
            "periodEnd": f(r, "pe"),
            "origin": "tender-history",
        }
        cut = capped and len(sup) >= HISTORY_SUPPLIER_CAP
        whole = sup.strip().rstrip(",;").strip()
        if not cut and company_match.resolve(whole, index)[1] == "confirmed":
            pieces = [whole]
        else:
            pieces = split_suppliers(sup)
        if len(pieces) > 1:
            stats["split"] += 1
        for n, piece in enumerate(pieces):
            row = dict(base, noticeSupplierName=piece)
            if len(pieces) > 1 or cut:
                row["noticeSupplierString"] = sup
                row["noticeSupplierCount"] = len(pieces)
            if cut:
                row["supplierCut"] = True       # company-report.js says "at least N"
            if cut and n == len(pieces) - 1:
                stats["truncated"] += 1
                row["cutOff"] = True
                row["reason"] = (
                    "the award history export cuts supplier names at %d characters and "
                    "this one reaches that limit, so \"%s\" may be the start of a longer "
                    "name. A cut-off name is never matched; read the notice to settle it."
                    % (HISTORY_SUPPLIER_CAP, piece))
                quarantined.append(row)
            else:
                rows.append(row)
    return rows, quarantined, stats


def history_floor(history):
    """The earliest publication date the history's walk covers, as the history
    file itself states it. Falls back to its earliest award date."""
    cov = (history or {}).get("coverage") or {}
    m = re.search(r"published from (\d{4}-\d{2}-\d{2})", str(cov.get("note") or ""))
    return m.group(1) if m else cov.get("awardsFrom")


# ------------------------------------------------------------------ assembly

def award_key(row):
    """The same award seen twice: once on the weekly feed walk, once in the
    history (which lists a republished award once, under its latest notice, so
    the notice URL alone does not always line up)."""
    return (company_match.key(row.get("noticeSupplierName", "")),
            company_match.norm(row.get("title", "")),
            row.get("date") or "",
            row.get("valueAmount"))


def dedup_key(row):
    """One award, one supplier. The notice link alone would collapse a
    four-supplier framework award into one row."""
    return (row.get("url", ""), company_match.key(row.get("noticeSupplierName", "")))


def assemble(rows, seed, existing, window, notes, complete, history=None):
    """Resolve every row and lay the file out. Pure — no network, no clock
    beyond today's date — so the gate and the tests can drive it directly."""
    index = company_match.build_index(seed)
    today = dt.date.today()

    planned = NT.planned_ids()
    rows = [r for r in rows if not NT.is_planned(r.get("url"), planned)]

    kept = {}
    for row in (existing or {}).get("_rows", []):
        if NT.is_planned(row.get("url"), planned):
            continue
        kept[dedup_key(row)] = row
    for row in rows:
        kept[dedup_key(row)] = row

    # The history, resolved under the same rule. A feed row already held wins
    # over its history twin: it carries CPV, ocid and the contract start date.
    h_rows, h_quarantined, h_stats = history_rows(history, index)
    seen_url = set(kept)
    seen_award = {award_key(r) for r in kept.values()}
    to_resolve = list(kept.values())
    h_dupes = 0
    for row in h_rows:
        if NT.is_planned(row.get("url"), planned):
            continue
        if dedup_key(row) in seen_url or award_key(row) in seen_award:
            h_dupes += 1
            continue
        seen_url.add(dedup_key(row))
        seen_award.add(award_key(row))
        to_resolve.append(row)

    companies, unmatched, ambiguous = {}, list(h_quarantined), []
    for row in to_resolve:
        company, state, reason = company_match.resolve(row["noticeSupplierName"], index)
        entry = dict(row)
        if state == "confirmed":
            entry["company"] = company
            entry["matchedOn"] = reason
            companies.setdefault(company, []).append(entry)
        else:
            entry["reason"] = reason
            (ambiguous if state == "ambiguous" else unmatched).append(entry)

    for rows_for_company in companies.values():
        rows_for_company.sort(key=lambda r: (r.get("date") or "", r.get("title") or ""),
                              reverse=True)
    unmatched.sort(key=lambda r: (r.get("date") or ""), reverse=True)
    ambiguous.sort(key=lambda r: (r.get("date") or ""), reverse=True)

    matched_rows = sum(len(v) for v in companies.values())

    feeds_note = ("the weekly walk of both feeds over the windows listed" if complete else
                  "the weekly walk of both feeds over the windows listed, which is "
                  "INCOMPLETE: at least one feed hit its page guard before the window "
                  "was exhausted, so awards from that window are missing (re-run with a "
                  "shorter window)")
    coverage = {"complete": bool(complete), "feedsComplete": bool(complete),
                "window": window, "notes": notes}
    if history:
        hcov = history.get("coverage") or {}
        floor = history_floor(history)
        coverage["complete"] = bool(complete) and hcov.get("complete") is True
        coverage["historyFrom"] = floor
        coverage["history"] = {
            "file": HISTORY_PATH,
            "dataAsOf": history.get("dataAsOf"),
            "complete": hcov.get("complete"),
            "note": hcov.get("note"),
        }
        coverage["note"] = (
            "Awards are indexed from (1) the Hub's tender and award history, drawn from "
            "Find a Tender and Contracts Finder (data as of %s), "
            "covering notices published from %s — %s — and (2) %s. Coverage is "
            "INCOMPLETE before %s. %s An absence here is a "
            "statement about this index, never about the company."
            % (history.get("dataAsOf") or "not stated", floor or "not stated",
               "earlier notices are not fetched on either feed",
               feeds_note, floor or "the history's floor",
               ("%d supplier name(s) that the history export cut off at %d characters "
                "are quarantined, never matched." % (h_stats["truncated"], HISTORY_SUPPLIER_CAP))
               if h_stats.get("capped") else
               "Supplier names are exported in full, uncut."))
    else:
        coverage["note"] = (
            "Awards indexed from %s. An absence here is a statement about this index, "
            "never about the company." % feeds_note if complete else
            "⚠️ INCOMPLETE — at least one feed hit its page guard before the window was "
            "exhausted, so awards from this window are missing. Re-run with a shorter "
            "window.")
    doc = {
        "dataAsOf": today.strftime("%d/%m/%Y"),
        "generated": today.isoformat(),
        "source": ("Find a Tender and Contracts Finder award-stage OCDS notices, "
                   "Open Government Licence v3" +
                   (" — the weekly walk of both feeds, plus the award history of the "
                    "same two feeds, held as the Hub's tender and award history" if history else "")),
        "sourceUrls": {
            "Find a Tender": "https://www.find-tender.service.gov.uk/",
            "Contracts Finder": "https://www.contractsfinder.service.gov.uk/",
        },
        "sectionRule": (
            "Find a Tender publishes above-threshold procurements and its awards are "
            "the report's TENDER AWARDS; Contracts Finder publishes below-threshold "
            "ones and its awards are CONTRACT AWARDS. The split is a fact about which "
            "statutory service published the notice, not a judgement made here."
        ),
        "filterRule": (
            "A notice is in scope when the buyer's HEADLINE CPV classification is in "
            "division 33 (medical equipment, pharmaceuticals and personal care "
            "products), or its TITLE carries a high-confidence device term. Buyer "
            "names are never matched on. Services, estates, IT, transport and "
            "consumer notices are excluded even under a medical buyer."
        ),
        "matchRule": company_match.RULE,
        "coverage": coverage,
        "counts": {
            "companies": len(companies),
            "awardRows": matched_rows,
            "unmatched": len(unmatched),
            "ambiguous": len(ambiguous),
            "rowsHeld": len(kept),
            "historyAwardsRead": h_stats["awards"],
            "historyAlreadyHeldFromFeeds": h_dupes,
            "historySupplierNotNamed": h_stats["noSupplier"],
            "historyMultiSupplierSplit": h_stats["split"],
            "historySupplierCutOff": h_stats["truncated"],
        },
        "companies": companies,
        # QUARANTINE. Not published to any company, kept so the gap is countable
        # and so a human can settle it by adding the alias to the seed record.
        "unmatched": unmatched,
        "ambiguous": ambiguous,
        # Every row as fetched, before resolution. This is what --rematch
        # re-resolves after a seed edit, so a newly-added alias attaches its
        # awards without re-fetching the feeds.
        "_rows": sorted(kept.values(),
                        key=lambda r: (r.get("date") or "", r.get("url") or "")),
    }
    windows = ((existing or {}).get("windows") or [])
    if window:
        windows = (windows + [window])[-60:]
    doc["windows"] = windows
    return doc


def load(path, default=None):
    if os.path.exists(path):
        with open(path) as fh:
            return json.load(fh)
    return default


def write(doc, path=OUT_PATH):
    """Write the award index back STAMPED and in the byte format it already has.

    WHY THIS STAMPS ITSELF (17/11/2026). assemble() builds the document from
    scratch, so it does not carry the `_notice` block stamp_notice.py put in the
    file. A plain write therefore published an UNMARKED copy of a 20MB data file
    and left the next gate red on

        [notice] data/company-awards.json is missing its ownership notice

    which bit twice in one day: a `--rematch` run after a seed edit dropped the
    notice, the gate failed, and it took a separate `scripts/stamp_notice.py`
    run to clear. Re-applying the notice here means this writer's own output can
    never be the thing that fails the gate. A later stamp_notice.py run is still
    correct and now a no-op for this file, so the documented two-step order is
    unchanged — it just no longer matters whether anyone remembers the second
    step.

    `_notice` goes back FIRST, as stamp_notice.py puts it, so the two writers
    produce identical bytes and neither re-orders the other's keys.

    The format is matched, not asserted, through seed_format.write_like() — the
    same rule as supplier-seed.json. This file is indent 1 with no trailing
    newline today; hardcoding indent=1 happened to agree, but a hardcoded style
    is exactly what reformatted 9.6MB elsewhere, and a whole-file diff in a repo
    where a push to main IS the publish means the review disappears.
    """
    name = os.path.basename(path)
    if name in stamp_notice.REFS:
        stamped = {"_notice": stamp_notice.notice_for(name)}
        stamped.update({k: v for k, v in doc.items() if k != "_notice"})
        doc = stamped
    else:
        # A path with no minted ref (a test temp file, or a new data file whose
        # ref is not in REFS yet). Say so rather than inventing a notice: mint
        # it with `python3 scripts/stamp_notice.py --mint <file>`.
        print("note: %s has no marker ref in stamp_notice.REFS, so no ownership "
              "notice was stamped." % name)
    fmt, round_trips = seed_format.write_like(path, doc)
    print(seed_format.describe(path, fmt, round_trips))


def main(argv=None):
    ap = argparse.ArgumentParser(description=__doc__.split("\n")[0])
    ap.add_argument("--days", type=int, default=DEFAULT_DAYS)
    ap.add_argument("--dry-run", action="store_true",
                    help="fetch and report, write nothing")
    ap.add_argument("--rematch", action="store_true",
                    help="re-resolve the stored rows against the seed, no network")
    args = ap.parse_args(argv)

    root = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
    os.chdir(root)

    seed = load(SEED_PATH, {"suppliers": []})
    existing = load(OUT_PATH)
    history = load(HISTORY_PATH)

    if args.rematch:
        if not existing:
            sys.exit("%s does not exist yet — nothing to re-match. Run without "
                     "--rematch first." % OUT_PATH)
        # The feed notes still describe the stored rows, so they are carried.
        kept_notes = [n for n in ((existing.get("coverage") or {}).get("notes") or [])
                      if not str(n).startswith("re-matched")]
        doc = assemble([], seed, existing, None,
                       kept_notes + ["re-matched from stored rows, no fetch"],
                       (existing.get("coverage") or {}).get("feedsComplete",
                           (existing.get("coverage") or {}).get("complete", True)),
                       history)
        write(doc)
        print("re-matched %d stored row(s): %d company/ies, %d unmatched, %d ambiguous"
              % (doc["counts"]["rowsHeld"], doc["counts"]["companies"],
                 doc["counts"]["unmatched"], doc["counts"]["ambiguous"]))
        return 0

    today = dt.date.today()
    window = {"from": (today - dt.timedelta(days=args.days)).isoformat(),
              "to": today.isoformat(), "days": args.days, "run": today.isoformat()}

    fts_rows, fts_note, fts_ok = fetch_fts(args.days)
    print(" ", fts_note, flush=True)
    cf_rows, cf_note, cf_ok = fetch_cf(args.days)
    print(" ", cf_note, flush=True)

    doc = assemble(fts_rows + cf_rows, seed, existing, window,
                   [fts_note, cf_note], fts_ok and cf_ok, history)

    print("\n%d row(s) held: %d attached to %d Hub company/ies, %d unmatched, "
          "%d ambiguous."
          % (doc["counts"]["rowsHeld"], doc["counts"]["awardRows"],
             doc["counts"]["companies"], doc["counts"]["unmatched"],
             doc["counts"]["ambiguous"]))
    if doc["counts"]["unmatched"]:
        print("\nUnmatched supplier names (add the alias to that company's seed record "
              "to attach these — never loosen the match rule):")
        seen = []
        for row in doc["unmatched"]:
            if row["noticeSupplierName"] not in seen:
                seen.append(row["noticeSupplierName"])
        for name in seen[:40]:
            print("  - %s" % name)
        if len(seen) > 40:
            print("  … and %d more (all in the file's unmatched block)" % (len(seen) - 40))

    if args.dry_run:
        print("\n--dry-run: nothing written.")
        return 0

    write(doc)
    print("\nwrote %s, stamped. Now: python3 verify.py" % OUT_PATH)
    return 0


if __name__ == "__main__":
    sys.exit(main())
