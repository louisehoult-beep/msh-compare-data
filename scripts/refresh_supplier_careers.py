#!/usr/bin/env python3
"""Read each supplier's OWN careers page and record what it publishes there.

WHY THIS EXISTS (added 28/08/2026)
----------------------------------
Lou asked whether LinkedIn's company `/insights/` tab — headcount growth, hires,
open roles — could feed the Hub's company intelligence. It cannot, and the
reasons are settled: LinkedIn answers automated fetches with HTTP 999, the
insights tab is a paid Sales Navigator feature, republishing licensed LinkedIn
data inside a paid subscription product breaches their User Agreement, and a
paywalled panel is not a source a member can follow, so it fails the Hub's own
verification standard (root rules 12 and 16).

The signal Lou actually wanted from it was HIRING. That signal is available from
a source with none of those problems: the company's own careers page. It is
public, it is the company speaking about itself, it can be cited with a URL a
member can click, and reading it breaches nothing.

WHAT COUNTS AS EVIDENCE HERE (root rule 14 — state the rule, set a floor)
-------------------------------------------------------------------------
Two facts are recorded, and they are held to DIFFERENT bars, because they are
not equally knowable.

  THE CAREERS PAGE ITSELF is recorded whenever the company's own site points at
  it — an anchor in its own navigation, or a well-known path that answers 200
  from its own domain. A URL is a weak claim ("this company has a careers page")
  and the evidence is proportionate. This alone is publishable: a report that
  says "Mediq's own careers page" and links it is useful and cannot be wrong.

  THE ROLE COUNT is recorded ONLY where each role was read as a DISCRETE RECORD:

    ats       the careers page embeds an applicant tracking system whose public
              API returns one object per role — Greenhouse, Lever, Workable,
              Recruitee, SmartRecruiters, BambooHR. Strongest tier: the record
              carries title, location and its own URL, and the count is the
              company's own count.
    jsonld    the page publishes schema.org JobPosting structured data. Also one
              record per role, published by the company for exactly this purpose.

  ANYTHING ELSE IS REFUSED, and the refusal reason is recorded. Specifically it
  will NOT count roles by pattern-matching a rendered layout. That is the failure
  this is built around: a careers page saying "we have no vacancies right now"
  above a six-item footer counts as six roles to a regex, and the Hub would state
  it as a fact on a paid page. An honest empty state beats a confident wrong
  number, every time. Publishing nothing is the correct output when the evidence
  is thin.

  Where an ATS is detected but cannot be read as records (Ashby, Personio,
  iCIMS, Taleo render client-side or gate their API), that is a refusal WITH
  the ATS named and the URL kept — a human can click it. It is not dressed up
  as a zero. Workday is read through its own JSON endpoint; Teamtailor and
  SuccessFactors (from 23/09/2026) through the JobPosting record on each job
  page, the listing serving only to find those pages.

UK ROLES. Every role keeps the location string the company published. `uk` is
true only where that string names a UK nation, a UK city, or a UK postcode area;
false where it names somewhere else; and null where the company published no
location at all. There is no inference from the company being UK-registered — a
UK supplier's board can be entirely Dutch roles. A UK count is therefore stated
only over roles whose location was actually published, and the file records how
many had none so a reader can judge the denominator.

COMMERCIAL AND CLINICAL roles are flagged from the job title alone, against a
listed vocabulary held in this file. It is a filing aid, not a claim about the
role, and `roleFlagRule` says so in the output.

NEW SINCE LAST RUN. Each role is keyed on its own URL where it has one, else
title+location. A key not present in the previous run is `new: true`. On the very
first run nothing is new — there is no previous run to be new against — and the
file says `firstRun: true` rather than reporting every role as a fresh posting.

robots.txt is honoured, every fetch carries a timeout, and each site gets a
bounded wall-clock slot.

REPORT ONLY BY DEFAULT. This writes state/careers-report.json, which no consumer
reads. `--write` additionally writes data/supplier-careers.json, which IS served
to the Hub — see root rule 13: a push to this repo is a publish. Nothing should
be written there until the report has been read and the refusals understood.

Run:  python3 scripts/refresh_supplier_careers.py --limit 25
      python3 scripts/refresh_supplier_careers.py --supplier "Mediq Healthcare UK"
      python3 scripts/refresh_supplier_careers.py --auto --limit 200
      python3 scripts/refresh_supplier_careers.py --auto --write
Then: python3 scripts/stamp_notice.py && python3 verify.py
"""
import argparse
import datetime as dt
import difflib
import html as H
import json
import re
import socket
import sys
import time
import urllib.error
import urllib.parse
import urllib.request
import urllib.robotparser

socket.setdefaulttimeout(45)

SEED = "data/supplier-seed.json"
REPORT = "state/careers-report.json"
OUT = "data/supplier-careers.json"
# COMMITTED by the workflow, unlike REPORT. See "ROTATION STATE" below.
ROTATION = "state/careers-rotation.json"
# Every UK role key a check read, before the fetch cap trimmed `roles` and before
# one-role-one-supplier attribution moved roles to another record. Carried on a
# row only in memory, into ROTATION; stripped before any file is written.
ALL_KEYS_FIELD = "_allRoleKeys"

UA_STR = ("Mozilla/5.0 (Macintosh; Intel Mac OS X 10_15_7) AppleWebKit/537.36 "
          "(KHTML, like Gecko) Chrome/120 Safari/537.36")
UA = {"User-Agent": UA_STR}
PAUSE = 0.4
SITE_BUDGET_S = 60
# How many roles will be pulled back from a paginated source before the fetch is
# stopped. A global manufacturer posts over a thousand; retrieving them all costs
# sixty requests per supplier and tells a UK rep nothing extra. Past this point
# the company's OWN stated total is still recorded — it is a record — but the
# UK/commercial/clinical breakdown is NOT, because it would be computed over a
# partial list and would read as a complete one.
#
# Raised from 300 to 500 on 28/08/2026 (Lou). At 300, Smith+Nephew's 343 roles
# fell just outside and lost their breakdown for the sake of 43 roles. This is a
# COST ceiling, not an evidence one — the rule that governs correctness is the
# withholding below, and it is unchanged — so moving it weakens nothing. Stryker
# (1,184) still exceeds it and still withholds, which is the proof that raising
# the cap did not quietly turn into tuning until a number appears.
WORKDAY_CAP = 500
# Rows per Workday page. The loop stops at the stated total in whole pages of
# this size, because an offset past the end makes Workday wrap (29/09/2026).
WORKDAY_PAGE = 20
TODAY = dt.date.today().isoformat()

# Paths a company files its careers page under, tried in order, only after the
# homepage's own navigation has been asked first. Order matters: the earlier
# entries are the ones a UK company most often uses.
CAREER_PATHS = [
    "/careers", "/careers/", "/jobs", "/jobs/", "/vacancies", "/vacancies/",
    "/careers/vacancies", "/about/careers", "/about-us/careers", "/company/careers",
    "/work-with-us", "/join-us", "/work-for-us", "/current-vacancies",
    "/en-gb/careers", "/uk/careers", "/careers/current-opportunities",
]

# Anchor text or href that means "this is our careers page", in the company's
# own words. Deliberately narrow: "opportunities" alone matches sales copy.
NAV_RE = re.compile(
    r"career|vacanc|job openings|job vacanc|current vacanc|work with us|"
    r"work for us|join (our team|us)|life at ", re.I)

UK_RE = re.compile(
    r"\b(uk|u\.k\.|united kingdom|england|scotland|wales|northern ireland|"
    r"london|manchester|birmingham|leeds|glasgow|edinburgh|bristol|sheffield|"
    r"liverpool|cardiff|belfast|newcastle|nottingham|leicester|coventry|"
    r"southampton|portsmouth|brighton|oxford|cambridge|reading|milton keynes|"
    r"lincoln|york|hull|derby|stoke|swansea|aberdeen|dundee|norwich|exeter|"
    r"plymouth|luton|northampton|warwick|basingstoke|slough|crawley|swindon|"
    r"remote, uk|home based|field based)\b", re.I)

# "Boyne City, MI" is not the UK, but nothing in the country list says so, and
# the honest answer for an unrecognised place is "unknown", not "not UK". A
# trailing two-letter US or Canadian state code IS recognisable, so it is named
# here rather than left to fall through into the unknown bucket.
# How a country facet spells the UK. Anchored: "United Kingdom" must be the
# whole descriptor, so this never matches a region that merely contains it.
UK_COUNTRY_RE = re.compile(
    r"^(united kingdom|uk|great britain|"
    r"united kingdom of great britain and northern ireland)$", re.I)

US_STATE_RE = re.compile(
    r",\s*(AL|AK|AZ|AR|CA|CO|CT|DE|FL|GA|HI|ID|IL|IN|IA|KS|KY|LA|ME|MD|MA|MI|MN|"
    r"MS|MO|MT|NE|NV|NH|NJ|NM|NY|NC|ND|OH|OK|OR|PA|RI|SC|SD|TN|TX|UT|VT|VA|WA|WV|"
    r"WI|WY|DC|AB|BC|MB|NB|NL|NS|ON|PE|QC|SK)\b")

NON_UK_RE = re.compile(
    r"\b(usa|u\.s\.|united states|germany|deutschland|france|netherlands|"
    r"belgium|spain|italy|poland|sweden|denmark|norway|finland|ireland|dublin|"
    r"switzerland|austria|australia|canada|india|china|japan|singapore|"
    r"new zealand|new plymouth|auckland|christchurch|"
    r"new york|boston|chicago|paris|berlin|munich|amsterdam|madrid|milan)\b", re.I)

COMMERCIAL_RE = re.compile(
    r"\b(sales|account manager|account executive|territory|business development|"
    r"key account|commercial|regional manager|area manager|bdm|"
    r"product specialist|product manager|marketing|category manager|"
    r"tender|bid manager|customer success)\b", re.I)

CLINICAL_RE = re.compile(
    r"\b(clinical|nurse|nursing|specialist nurse|clinical specialist|"
    r"clinical advisor|clinical educator|clinical support|applications specialist|"
    r"medical science liaison|msl|therapy|physiotherap|radiograph|"
    r"biomedical scientist|theatre)\b", re.I)


def open_retrying(req, timeout=25, waits=(20, 60)):
    """urlopen, waiting and retrying when the source says "too many requests"."""
    for wait in waits:
        try:
            return urllib.request.urlopen(req, timeout=timeout)
        except urllib.error.HTTPError as e:
            if e.code not in (429, 503):
                raise
            time.sleep(wait)
    return urllib.request.urlopen(req, timeout=timeout)


def get(url, as_json=False, timeout=25):
    time.sleep(PAUSE)
    r = urllib.request.urlopen(urllib.request.Request(url, headers=UA), timeout=timeout)
    raw = r.read(4_000_000)
    body = raw.decode("utf-8", "replace")
    if as_json:
        return json.loads(body), r.geturl()
    return body, r.geturl()


def allowed(domain, path="/"):
    """Honour robots.txt, with a timeout, and treat a refusal to show it as a no.

    Same rule as crawl_supplier_site.py, and for the same reasons: a site that
    answers /robots.txt with 401/403 is not inviting a crawler, and a site that
    answers it with a block page must not be read as "no rules, crawl anything".
    """
    rp = urllib.robotparser.RobotFileParser()
    try:
        body, _ = get("https://%s/robots.txt" % domain, timeout=12)
    except urllib.error.HTTPError as e:
        if e.code in (401, 403):
            return False
        return True
    except Exception:
        return True
    head = body.lstrip()[:400].lower()
    if "<html" in head or "<!doctype" in head or (body.strip() and "user-agent" not in body.lower()):
        # AN HTML RESPONSE AT /robots.txt IS TWO DIFFERENT THINGS, and reading
        # them the same way is wrong in both directions.
        #
        #   A BLOCK PAGE. The site is refusing automated reads and saying so in
        #   HTML instead of a status code. Medtronic returned "Incorrect Browser"
        #   this way. Feeding that to RobotFileParser yields NO rules, i.e.
        #   "crawl anything" — precisely backwards. This must be a refusal.
        #
        #   A SOFT 404. The site simply has no robots.txt and its framework
        #   renders a not-found page with HTTP 200. Nobody has refused anything.
        #   Mediq Healthcare UK does this (confirmed 28/08/2026: its /robots.txt
        #   is its own 404 page, HTTP 200, 103KB of app shell).
        #
        # crawl_supplier_site.py separates them by similarity to the HOMEPAGE at
        # 0.99. That test has drifted — measured 28/08/2026, Mediq scores 0.9627,
        # because the shell renders route-specific content — and lowering the
        # threshold would start waving genuine block pages through. Nor does
        # probing a nonexistent path help: Mediq hard-404s those while soft-404ing
        # /robots.txt, so the two responses disagree on a site that is refusing
        # nothing.
        #
        # So ask what actually distinguishes them: a block page SAYS it is
        # blocking. Match on that vocabulary, and treat everything else as "no
        # robots file here". A genuine refusal still has two other ways to be
        # heard — 401/403 above, and a real robots.txt with a Disallow below.
        if re.search(r"cloudflare|captcha|access denied|attention required|"
                     r"incorrect browser|unsupported browser|bot detection|"
                     r"request blocked|you have been blocked|are you a robot",
                     body[:60000], re.I):
            return False
        return True
    rp.parse(body.splitlines())
    return rp.can_fetch(UA_STR, "https://%s%s" % (domain, path))


def clean(s):
    return " ".join(H.unescape(re.sub(r"<[^>]+>", " ", str(s or ""))).split())


def uk_flag(loc):
    """True / False / None. None means the company published no location.

    NON_UK_RE and US_STATE_RE are checked BEFORE UK_RE, not after. Several UK
    place names in UK_RE are also US place names — "York" is Albany's own
    borough as much as it is England's — so "Albany, New York" and "Syracuse,
    New York" were both matching UK_RE on "york" and publishing as UK roles.
    An explicit non-UK signal (a named country, "New York", or a two-letter
    US/Canadian state code) is stronger evidence than a bare city-name
    substring collision, so it wins. Found live in AOTI's data 09/09/2026.
    The same collision again 28/09/2026: CardioScan's "New Plymouth, Central"
    (Taranaki, New Zealand) matched UK_RE's "plymouth". NON_UK_RE now names
    New Zealand and its places that collide with, or are, cities a UK board
    would never list ("Wellington" and "Hamilton" are left out: both are also
    UK towns). verify.py check (k) calls this function, so there is one
    definition of a UK place.
    """
    if not loc or not loc.strip():
        return None
    if NON_UK_RE.search(loc) or US_STATE_RE.search(loc):
        return False
    if UK_RE.search(loc):
        return True
    return None


def role_flags(title):
    t = title or ""
    return {"commercial": bool(COMMERCIAL_RE.search(t)),
            "clinical": bool(CLINICAL_RE.search(t))}


def role(title, location, url, posted=None):
    title = clean(title)
    location = clean(location)
    if not title:
        return None
    r = {"title": title, "location": location or "", "uk": uk_flag(location)}
    if url:
        r["url"] = url
    if posted:
        r["posted"] = str(posted)[:10]
    r.update(role_flags(title))
    return r


# Corporate and trade words that carry no identity. "Medical", "Healthcare" and
# "UK" are in almost every name in this seed, so a match on them is not evidence.
NOISE = {"ltd", "limited", "plc", "llp", "inc", "corp", "corporation", "company",
         "group", "holdings", "uk", "gb", "united", "kingdom", "europe", "european",
         "international", "global", "medical", "medic", "medics", "healthcare",
         "health", "care", "surgical", "科", "the", "and", "solutions", "systems",
         "services", "products", "supplies", "technologies", "technology", "science",
         "sciences", "diagnostics", "pharma", "pharmaceuticals", "labs", "laboratories"}


def _cores(name, domain):
    """The distinctive words that identify this company, name and domain."""
    words = re.split(r"[^a-z0-9]+", (name or "").lower())
    core = {w for w in words if len(w) >= 4 and w not in NOISE}
    host = re.sub(r"^www\.", "", (domain or "").lower())
    host = re.sub(r"\.(co\.uk|org\.uk|com|net|co|uk|eu|care|health|io|de|nl)$", "", host)
    for w in re.split(r"[^a-z0-9]+", host):
        if len(w) >= 4 and w not in NOISE:
            core.add(w)
    return core


def tenant_matches(token, name, domain):
    """Is this applicant tracking account THIS company's, or its parent group's?

    THE FAILURE THIS PREVENTS, found 28/08/2026. Acumed Ltd's own careers page
    links to Workday tenant `marmon` — its parent conglomerate — which returns 40
    roles, most of them US machine operators in Boyne City, Michigan. Read
    without this guard, the Hub would state "Acumed: 40 open roles" on a paid
    page. Not one of them is Acumed's, and a member would act on it.

    A group careers site is not evidence about a subsidiary. So the count is
    attributed only where the ATS account carries this company's own identity —
    a distinctive word from its name or its domain, in either direction. Anything
    else keeps the URL and refuses the count, naming the tenant so a reader can
    see exactly why.
    """
    t = re.sub(r"[^a-z0-9]", "", str(token or "").lower())
    if not t or t in NOISE:
        return False
    # ONE DIRECTION ONLY: a distinctive word from this company must appear IN the
    # account name. The reverse — account name inside the company word — waves
    # generic tokens through, because "medical" sits inside "advmedical" and
    # "healthcare" inside "amhealthcaregroup". Caught by test_careers_evidence.py
    # on 28/08/2026, before this ran wide.
    return any(c in t for c in _cores(name, domain))

# ---------------------------------------------------------------- ATS routes
#
# An applicant tracking system is the best possible source here: the roles are
# records, the count is the company's own count, and the API is public and meant
# to be read (it is what the company's own careers page calls to draw itself).
#
# Each entry is (name, regex over the page HTML capturing the account token,
# reader). A reader returns a list of role dicts, or raises.

def _greenhouse(token):
    doc, _ = get("https://boards-api.greenhouse.io/v1/boards/%s/jobs" % token, as_json=True)
    return [role(j.get("title"), (j.get("location") or {}).get("name"),
                 j.get("absolute_url"), j.get("updated_at"))
            for j in (doc.get("jobs") or [])]


def _lever(token):
    doc, _ = get("https://api.lever.co/v0/postings/%s?mode=json" % token, as_json=True)
    out = []
    for j in doc if isinstance(doc, list) else []:
        cat = j.get("categories") or {}
        posted = j.get("createdAt")
        if isinstance(posted, (int, float)):
            posted = dt.datetime.utcfromtimestamp(posted / 1000).date().isoformat()
        out.append(role(j.get("text"), cat.get("location"), j.get("hostedUrl"), posted))
    return out


def _workable(token):
    doc, _ = get("https://apply.workable.com/api/v1/widget/accounts/%s?details=true" % token,
                 as_json=True)
    out = []
    for j in (doc.get("jobs") or []):
        loc = j.get("location") or {}
        where = ", ".join(x for x in [loc.get("city"), loc.get("country")] if x) \
            if isinstance(loc, dict) else str(loc)
        out.append(role(j.get("title"), where, j.get("url") or j.get("shortlink"),
                        j.get("published_on")))
    return out


def _recruitee(token):
    doc, _ = get("https://%s.recruitee.com/api/offers/" % token, as_json=True)
    return [role(j.get("title"), j.get("location"), j.get("careers_url"),
                 j.get("published_at"))
            for j in (doc.get("offers") or [])]


def _smartrecruiters(token):
    doc, _ = get("https://api.smartrecruiters.com/v1/companies/%s/postings?limit=100" % token,
                 as_json=True)
    out = []
    for j in (doc.get("content") or []):
        loc = j.get("location") or {}
        where = ", ".join(x for x in [loc.get("city"), loc.get("country")] if x)
        out.append(role(j.get("name"), where,
                        "https://jobs.smartrecruiters.com/%s/%s" % (token, j.get("id")),
                        (j.get("releasedDate") or "")))
    return out


def _bamboohr(token):
    doc, _ = get("https://%s.bamboohr.com/careers/list" % token, as_json=True)
    out = []
    for j in (doc.get("result") or []):
        loc = j.get("location") or {}
        where = ", ".join(x for x in [loc.get("city"), loc.get("state"),
                                      loc.get("country")] if x) if isinstance(loc, dict) else ""
        out.append(role(j.get("jobOpeningName"), where,
                        "https://%s.bamboohr.com/careers/%s" % (token, j.get("id"))))
    return out


# Path segments and API version markers that are never an ATS account name.
BAD_TOKENS = {"v0", "v1", "v2", "v3", "api", "embed", "job_board", "jobs",
              "careers", "www", "assets", "static", "board", "boards"}

def _workday(url):
    """Workday's own career-site API — the endpoint its front-end calls.

    Workday renders its listings in the browser, which is why it sits in the
    detect-only list in most crawlers. But the page draws itself from a public
    JSON endpoint that needs no key, and that endpoint returns ONE OBJECT PER
    ROLE with the company's own total. That is a record source, so it counts.

    A career site URL looks like
        https://<tenant>.wd3.myworkdayjobs.com/en-US/<site>
    and the API sits at
        https://<tenant>.wd3.myworkdayjobs.com/wday/cxs/<tenant>/<site>/jobs

    UK ROLES ARE FILTERED AT THE SOURCE, NOT HERE. The first response carries a
    `Location_Country` facet listing every country the company is hiring in, each
    with its own count and id. Re-querying with the United Kingdom id returns the
    company's own UK roles and its own UK total — which is both more accurate
    than reading location strings, and far cheaper: Stryker posts 1,187 roles
    worldwide and 30 in the UK, so this fetches 30 instead of 1,187 and the fetch
    cap stops mattering.

    The facet id is DISCOVERED from the response, never guessed. Workday's ids
    are per-tenant, so a hardcoded one would silently filter by the wrong country
    on every site but the one it was copied from.
    """
    m = re.match(r"https?://([a-z0-9-]+)\.(wd\d+)\.myworkdayjobs\.com/"
                 r"(?:[a-z]{2}-[A-Za-z]{2,4}/)?([A-Za-z0-9_-]+)", url, re.I)
    if not m:
        raise ValueError("not a Workday career site URL")
    tenant, wd, site = m.group(1), m.group(2), m.group(3)
    api = "https://%s.%s.myworkdayjobs.com/wday/cxs/%s/%s/jobs" % (tenant, wd, tenant, site)
    base = "https://%s.%s.myworkdayjobs.com/%s" % (tenant, wd, site)

    def page(offset, facets):
        payload = json.dumps({"appliedFacets": facets, "limit": WORKDAY_PAGE,
                              "offset": offset, "searchText": ""}).encode()
        req = urllib.request.Request(
            api, data=payload,
            headers=dict(UA, **{"Content-Type": "application/json",
                                "Accept": "application/json"}))
        time.sleep(PAUSE)
        return json.loads(open_retrying(req).read().decode("utf-8", "replace"))

    first = page(0, {})
    total_all = first.get("total") if isinstance(first.get("total"), int) else None

    uk_id = None
    for f in (first.get("facets") or []):
        if f.get("facetParameter") != "Location_Country":
            continue
        for v in (f.get("values") or []):
            if UK_COUNTRY_RE.match(str(v.get("descriptor") or "").strip()):
                uk_id = v.get("id")
                uk_total = v.get("count")
                break
        # The facet exists and names no UK entry: this company is hiring, and
        # not here. That is a real, complete answer — an honest zero, not a gap.
        if uk_id is None:
            return {"roles": [], "ukTotal": 0, "serverFilteredUK": True,
                    "totalAllLocations": total_all}
        break

    if uk_id is None:
        # No country facet at all. Fall back to reading everything and placing
        # roles from their location strings, which the fetch cap still bounds.
        out, offset, stated, blank = [], 0, total_all, 0
        seen_paths = set()
        doc = first
        while True:
            rows = doc.get("jobPostings") or []
            for j in rows:
                path = j.get("externalPath") or ""
                r = role(j.get("title"), j.get("locationsText"),
                         base + path if path.startswith("/") else None,
                         j.get("startDate"))
                # Same rules as the UK-facet read below: a blank posting or a
                # repeated one is one of the source's rows, counted and dropped,
                # so the loop reaches the stated end without walking past it.
                if not r or (path and path in seen_paths):
                    blank += 1
                    continue
                if path:
                    seen_paths.add(path)
                out.append(r)
            offset += WORKDAY_PAGE
            if (not rows or len(rows) < WORKDAY_PAGE
                    or (stated is not None and (offset >= stated or len(out) + blank >= stated))
                    or len(out) >= WORKDAY_CAP):
                break
            doc = page(offset, {})
        res = {"roles": out, "ukTotal": None, "serverFilteredUK": False,
               "totalAllLocations": stated - blank if stated is not None else len(out)}
        if blank:
            res["excludedBlank"] = blank
        return res

    facets = {"Location_Country": [uk_id]}
    out, offset, doc, excluded, blank = [], 0, page(0, facets), 0, 0
    seen_paths = set()
    # WHAT COMES BACK THROUGH THE COUNTRY FILTER IS PLACED BY THE COMPANY, and
    # that beats reading its location string. Workday writes multi-site postings
    # as "4 Locations", which no string matcher can place — but the company's own
    # UK facet returned it, so at least one of those sites is here. Marking these
    # uk=True is the source's judgement, not ours. (It means "open to UK
    # applicants", not "UK only" — a role may also be posted elsewhere.)
    if isinstance(doc.get("total"), int):
        uk_total = doc["total"]
    while True:
        rows = doc.get("jobPostings") or []
        for j in rows:
            path = j.get("externalPath") or ""
            r = role(j.get("title"), j.get("locationsText"),
                     base + path if path.startswith("/") else None,
                     j.get("startDate"))
            if not r:
                # A BLANK POSTING IS STILL ONE OF THE SOURCE'S ROWS. Abbott's UK
                # board (29/09/2026) stated 53 and served 53, one of them with no
                # title, no location and no path. Skipping it uncounted left the
                # loop one short of the stated total, so it asked for offset 60 —
                # past the end — and Workday answered by WRAPPING to the top of
                # the board: 71 roles held, 19 of them twice, under a stated 53,
                # and the gate refused the run. Counted here, like a non-UK row,
                # and taken out of the total: it is not a role a member can open.
                blank += 1
                continue
            if path and path in seen_paths:
                # The same posting served twice is held once. Counted, so a
                # board that repeats itself still reads to its stated end.
                blank += 1
                continue
            if path:
                seen_paths.add(path)
            # ...EXCEPT where the company's own location string names somewhere
            # else. "4 Locations" cannot be placed by a string, so the facet's
            # judgement stands; "Remote - New York" (Alcon, 28/09/2026) is the
            # company saying the role is not here, and that beats the facet.
            # Dropped from the UK list AND the UK total, and counted, so the
            # doubt stays visible rather than silently shrinking the figure.
            if r["uk"] is False:
                excluded += 1
                continue
            r["uk"] = True
            out.append(r)
        offset += WORKDAY_PAGE
        # Stop at the board's END, never one page past it: an offset at or beyond
        # the stated total makes Workday wrap round and serve the board again
        # from the top. A short page is the last page for the same reason.
        if (not rows or len(rows) < WORKDAY_PAGE or offset >= uk_total
                or len(out) + excluded + blank >= uk_total or len(out) >= WORKDAY_CAP):
            break
        doc = page(offset, facets)
    res = {"roles": out, "ukTotal": uk_total - excluded - blank, "serverFilteredUK": True,
           "totalAllLocations": total_all}
    if excluded:
        res["excludedNonUK"] = excluded
    if blank:
        res["excludedBlank"] = blank
    return res



# Path segments and API version markers that are never an ATS account name.
BAD_TOKENS = {"v0", "v1", "v2", "v3", "api", "embed", "job_board", "jobs",
              "careers", "www", "assets", "static", "board", "boards"}



ATS_READABLE = [
    # NOT boards-api.greenhouse.io — that host is the API's own URL, which the
    # embed script prints, and capturing from it yields the token "v1" (seen on
    # Aidoc, 28/08/2026). Only the board host and the ?for= parameter name a real
    # account.
    ("greenhouse",      re.compile(r"(?:job-)?boards\.greenhouse\.io/(?:embed/job_board\?for=)?([a-z0-9_-]+)"
                                   r"|greenhouse\.io/embed/job_board\?for=([a-z0-9_-]+)", re.I), _greenhouse),
    ("lever",           re.compile(r"jobs\.lever\.co/([a-z0-9_-]+)", re.I),              _lever),
    ("workable",        re.compile(r"apply\.workable\.com/(?:api/v\d/widget/accounts/)?([a-z0-9_-]+)", re.I), _workable),
    ("recruitee",       re.compile(r"([a-z0-9_-]+)\.recruitee\.com", re.I),              _recruitee),
    ("smartrecruiters", re.compile(r"(?:careers|jobs)\.smartrecruiters\.com/([A-Za-z0-9_-]+)", re.I), _smartrecruiters),
    ("bamboohr",        re.compile(r"([a-z0-9_-]+)\.bamboohr\.com/(?:careers|jobs)", re.I), _bamboohr),
    # Captures the whole URL, not a token — _workday re-parses it for the tenant,
    # the wd host number and the site name, all three of which the API needs.
    ("workday",         re.compile(r"(https?://[a-z0-9-]+\.wd\d+\.myworkdayjobs\.com/[^\s\"'<>\\]*)", re.I), _workday),
]


# ------------------------------------------------- job-page record routes
#
# Two platforms render their LISTING in the browser but publish a schema.org
# JobPosting record on EVERY job page: Teamtailor career sites and SAP
# SuccessFactors Career Site Builder ("careers.<company>.com/search/"). The
# listing is only used to find the job pages; nothing is counted from it. Each
# role is then read from its own page's JSON-LD, which is the same evidence bar
# as the jsonld route below — one record per role, published by the company
# for machines to read. Layouts are still never pattern-counted: a listing
# with a job link but no JobPosting record behind it yields no role.
#
# The listing's link count is reported as the board total, so a run that hits
# the site budget part-way is refused by run_one as a partial board rather
# than published as a count. Added 23/09/2026; the two platforms sat in the
# detect-only list before that (Abilia, Agfa, Arjo, Arthrex, Bausch & Lomb,
# Coloplast, Advanced Bionics on the 22/09 rows).

JOBPAGE_CAP = 40   # job pages fetched per company, inside SITE_BUDGET_S

_TT_HOST = re.compile(r"https?://([a-z0-9_-]+\.teamtailor\.com)", re.I)
_TT_JOB = re.compile(r"href=[\"'](?:https?://[a-z0-9_.-]+\.teamtailor\.com)?(/jobs/\d+[^\"'?#\s]*)", re.I)
_SF_JOB = re.compile(r"href=[\"']((?:https?://[a-z0-9.-]+)?/job/[^\"'?#\s]+?/\d{5,}/?)[\"']", re.I)
_SF_SEARCH = re.compile(r"href=[\"'](https?://[a-z0-9.-]+/search/?[^\"'\s]*)[\"']", re.I)
_SF_NEXT = re.compile(r"href=[\"']([^\"']*[?&]startrow=\d+[^\"']*)[\"']", re.I)


def _absolute(link, base):
    return urllib.parse.urljoin(base, H.unescape(link))


def _records_from_pages(links, deadline):
    """Read each job page's JobPosting record. Returns (roles, pages_read)."""
    roles, read = [], 0
    for link in links[:JOBPAGE_CAP]:
        if time.time() > deadline:
            break
        try:
            body, final = get(link, timeout=20)
        except Exception:
            read += 1
            continue
        read += 1
        got = jsonld_roles(body, final)
        if got:
            r = got[0]
            if not r.get("url") or r["url"] == final:
                r["url"] = link
            roles.append(r)
    return roles, read


def _teamtailor_pages(host, deadline):
    """Teamtailor: /jobs lists every role as a link to /jobs/<id>-<slug>; each
    job page carries a JobPosting record. The list is paged with ?page=N."""
    base = "https://%s" % host
    links, seen_pages = [], 0
    for page in range(1, 11):
        url = base + "/jobs" + ("" if page == 1 else "?page=%d" % page)
        body, final = get(url, timeout=20)
        seen_pages += 1
        found = [_absolute(m, final) for m in _TT_JOB.findall(body)]
        new = [u for u in dict.fromkeys(found) if u not in links]
        if not new:
            break
        links.extend(new)
        if time.time() > deadline:
            break
    roles, _ = _records_from_pages(links, deadline)
    return {"roles": roles, "ukTotal": None, "serverFilteredUK": False,
            "totalAllLocations": len(links)}


def _successfactors_pages(search_url, deadline):
    """SAP SuccessFactors Career Site Builder: a /search/ page lists roles as
    links to /job/<slug>/<id>/, paged with ?startrow=N; each job page carries a
    JobPosting record."""
    links, visited = [], set()
    queue = [search_url]
    while queue and len(visited) < 8:
        url = queue.pop(0)
        if url in visited:
            continue
        visited.add(url)
        body, final = get(url, timeout=20)
        for m in _SF_JOB.findall(body):
            u = _absolute(m, final)
            if u not in links:
                links.append(u)
        for m in _SF_NEXT.findall(body):
            u = _absolute(m, final)
            if u not in visited and u not in queue:
                queue.append(u)
        if time.time() > deadline:
            break
    roles, _ = _records_from_pages(links, deadline)
    return {"roles": roles, "ukTotal": None, "serverFilteredUK": False,
            "totalAllLocations": len(links)}


def _sf_search_page(body, final):
    """The Career Site Builder search page: this page if it lists jobs, else the
    first /search/ link it carries (a company site handing off to its CSB host)."""
    if _SF_JOB.search(body):
        return final
    for m in _SF_SEARCH.findall(body):
        return _absolute(m, final)
    return None


def _host_token(url):
    m = re.match(r"https?://([a-z0-9.-]+)", url or "", re.I)
    host = (m.group(1) if m else "").lower()
    host = re.sub(r"^(www|jobs|careers?|career\d*)\.", "", host)
    return host.split(".")[0] if host else ""

# Detected but NOT readable as records. These render their listings client-side
# or gate the API behind a key. Naming them is honest and useful — a human can
# click through — and it is emphatically not reported as "0 roles".
ATS_DETECT_ONLY = [
    # myworkdayjobs.com is handled above as a READABLE source. What stays here is
    # the other Workday shape — a company-hosted /careers page on workday.com —
    # which exposes no such endpoint.
    ("workday",     re.compile(r"workday\.com/[a-z-]+/careers", re.I)),
    ("ashby",       re.compile(r"jobs\.ashbyhq\.com", re.I)),
    ("personio",    re.compile(r"[a-z0-9_-]+\.jobs\.personio\.(?:de|com)", re.I)),
    ("icims",       re.compile(r"\.icims\.com", re.I)),
    ("taleo",       re.compile(r"\.taleo\.net", re.I)),
]


# ------------------------------------------------------------ JSON-LD route

def _walk_jobpostings(node, out):
    if isinstance(node, list):
        for n in node:
            _walk_jobpostings(n, out)
        return
    if not isinstance(node, dict):
        return
    t = node.get("@type")
    types = t if isinstance(t, list) else [t]
    if any(str(x).lower() == "jobposting" for x in types if x):
        out.append(node)
    for key in ("@graph", "itemListElement", "item", "mainEntity"):
        if key in node:
            _walk_jobpostings(node[key], out)


def jsonld_roles(html_doc, page_url):
    """schema.org JobPosting blocks — one record per role, published by the
    company for machines to read. A real record, so it counts."""
    found = []
    for m in re.finditer(
            r'<script[^>]+type=["\']application/ld\+json["\'][^>]*>(.*?)</script>',
            html_doc, re.S | re.I):
        blob = m.group(1).strip()
        try:
            doc = json.loads(blob)
        except Exception:
            continue
        _walk_jobpostings(doc, found)
    out = []
    for j in found:
        loc = j.get("jobLocation")
        where = ""
        if isinstance(loc, list):
            loc = loc[0] if loc else None
        if isinstance(loc, dict):
            addr = loc.get("address") or {}
            if isinstance(addr, dict):
                where = ", ".join(str(x) for x in [
                    addr.get("addressLocality"), addr.get("addressRegion"),
                    addr.get("addressCountry") if isinstance(addr.get("addressCountry"), str)
                    else (addr.get("addressCountry") or {}).get("name")] if x)
            elif isinstance(addr, str):
                where = addr
        elif isinstance(loc, str):
            where = loc
        if not where and j.get("jobLocationType"):
            where = clean(j.get("jobLocationType"))
        out.append(role(j.get("title"), where,
                        j.get("url") or j.get("sameAs") or page_url, j.get("datePosted")))
    return [r for r in out if r]


# --------------------------------------------------- finding the careers page

def find_careers_url(domain, deadline):
    """Ask the company's own navigation first, then well-known paths.

    Returns (url, how) or (None, reason). "how" is recorded in the output so a
    reader can see whether the company named this page itself (`nav`) or whether
    it was found by trying a conventional path (`path`). The first is the
    company's own filing; the second is a convention it happens to follow.
    """
    home = None
    for base in ("https://%s/" % domain, "https://www.%s/" % domain):
        try:
            home, final = get(base, timeout=20)
            domain = urllib.parse.urlparse(final).netloc or domain
            break
        except Exception:
            continue
    if home:
        best = None
        for m in re.finditer(r'<a\b[^>]*href=["\']([^"\']+)["\'][^>]*>(.*?)</a>',
                             home, re.S | re.I):
            # Unescape the href: an anchor written with &amp; in the markup
            # would otherwise be recorded as a URL that does not resolve.
            href, text = H.unescape(m.group(1)).strip(), clean(m.group(2))
            if not (NAV_RE.search(text) or NAV_RE.search(href)):
                continue
            url = urllib.parse.urljoin("https://%s/" % domain, href)
            if not url.lower().startswith("http"):
                continue
            # An off-site careers link (an ATS, a job board) is still the
            # company's own answer to "where are our jobs" — keep it.
            best = best or url
            if urllib.parse.urlparse(url).netloc.endswith(domain.replace("www.", "")):
                return url, "nav"
        if best:
            return best, "nav"

    for path in CAREER_PATHS:
        if time.time() > deadline:
            return None, "site budget exhausted before a careers page was found"
        url = "https://%s%s" % (domain, path)
        try:
            body, final = get(url, timeout=15)
        except Exception:
            continue
        # A site that answers every unknown path with its homepage (a SPA) would
        # otherwise "have" a careers page at the first path tried. Require the
        # page to actually talk about jobs.
        if NAV_RE.search(body[:20000]) or re.search(r"vacanc|job openings|apply now",
                                                    body[:40000], re.I):
            return final, "path"
    return None, "no careers page found in the site's own navigation or at a conventional path"


# A careers LANDING page is often just prose — "why work here" — with the actual
# list one click further on. These are the words a company uses for that link.
VACANCY_LINK_RE = re.compile(
    r"current vacanc|our vacanc|view vacanc|all vacanc|open (role|position|vacanc)|"
    r"current opportunit|job search|search jobs|view (our )?jobs|browse jobs|"
    r"see all jobs|job listings|live roles", re.I)


def _vacancy_subpage(html_doc, base_url):
    """One link deeper, and only one, from the careers landing page."""
    for m in re.finditer(r'<a\b[^>]*href=["\']([^"\']+)["\'][^>]*>(.*?)</a>',
                         html_doc, re.S | re.I):
        href, text = H.unescape(m.group(1)).strip(), clean(m.group(2))
        if VACANCY_LINK_RE.search(text) or VACANCY_LINK_RE.search(href):
            url = urllib.parse.urljoin(base_url, href)
            if url.lower().startswith("http") and url.rstrip("/") != base_url.rstrip("/"):
                return url
    return None


def read_roles(careers_url, deadline, ident, _depth=0):
    """Return (roles, method, ats, note, sourceUrl). Only ats/jsonld return roles.

    sourceUrl is the page the roles were actually read from, which is not always
    the careers page: a prose careers page keeps its list one hop away, and the
    output must say which page the count came from.
    """
    try:
        body, final = get(careers_url, timeout=25)
    except urllib.error.HTTPError as e:
        return None, None, None, "careers page returned HTTP %s" % e.code, None
    except Exception as e:
        return None, None, None, "careers page could not be read (%s)" % type(e).__name__, None

    for name, rx, reader in ATS_READABLE:
        m = rx.search(body)
        if not m:
            continue
        token = next((g for g in m.groups() if g), None)
        if not token or token.lower() in BAD_TOKENS:
            continue
        # Workday's token is a whole URL; the tenant is the identity in it.
        ident_token = token
        if name == "workday":
            tm = re.match(r"https?://([a-z0-9-]+)\.", token, re.I)
            ident_token = tm.group(1) if tm else token
        if not tenant_matches(ident_token, ident[0], ident[1]):
            return None, None, name, (
                "the careers page hands off to a %s account named \u201c%s\u201d, which does not "
                "carry this company's own identity \u2014 a parent or group careers site. Its roles "
                "are not this company's, so no count is stated. The page is linked."
                % (name, ident_token)), None
        if time.time() > deadline:
            return None, None, name, "%s detected but the site budget ran out before reading it" % name, None
        try:
            got = reader(token)
            # Readers return either a plain list — they fetched the whole board,
            # so UK roles must be picked out of it here — or a dict, where the
            # source itself did the UK filtering and states its own UK total.
            if isinstance(got, dict):
                fetched = dict(got)
            else:
                fetched = {"roles": got, "ukTotal": None,
                           "serverFilteredUK": False, "totalAllLocations": None}
            fetched["roles"] = [r for r in (fetched.get("roles") or []) if r]
        except Exception as e:
            return None, None, name, ("%s detected (account %s) but its public API did not "
                                      "answer (%s)" % (name, token, type(e).__name__)), None
        fetched["atsAccount"] = ident_token
        return fetched, "ats", name, None, final

    roles = jsonld_roles(body, final)
    if roles:
        return {"roles": roles, "ukTotal": None, "serverFilteredUK": False,
                "totalAllLocations": len(roles), "atsAccount": None}, \
            "jsonld", None, None, final

    # Job-page record routes (Teamtailor, SuccessFactors CSB): the listing only
    # finds the pages, every role is its own page's JobPosting record.
    tt = _TT_HOST.search(body) or _TT_HOST.search(final or "")
    sf = _sf_search_page(body, final) if (
        re.search(r"successfactors\.(?:eu|com)|career\d*\.sap|jobTitle-link|/job/[^\"']+/\d{5,}/", body, re.I)
        or "/search/" in (final or "")) else None
    for name, key, reader in (("teamtailor", tt.group(1).lower() if tt else None, _teamtailor_pages),
                              ("successfactors", sf, _successfactors_pages)):
        if not key:
            continue
        token = _host_token("https://" + key if name == "teamtailor" else key)
        if not tenant_matches(token, ident[0], ident[1]):
            return None, None, name, (
                "the careers page hands off to a %s site named \u201c%s\u201d, which does not "
                "carry this company's own identity \u2014 a parent or group careers site. Its roles "
                "are not this company's, so no count is stated. The page is linked."
                % (name, token)), None
        if time.time() > deadline:
            return None, None, name, "%s detected but the site budget ran out before reading it" % name, None
        try:
            fetched = reader(key, deadline)
        except Exception as e:
            return None, None, name, ("%s detected (%s) but its job pages could not be read (%s)"
                                      % (name, key, type(e).__name__)), None
        if not fetched.get("totalAllLocations"):
            # The listing named no job pages at all. That is not "0 roles": it is
            # a page that turned out not to be this platform's listing (a site
            # search, a marketing page). Fall through to the other routes.
            continue
        if not fetched.get("roles"):
            return None, None, name, ("%s listing links %d job pages but none carries a JobPosting "
                                      "record, so no count is stated. The page is linked."
                                      % (name, fetched["totalAllLocations"])), None
        fetched["atsAccount"] = token
        return fetched, "jsonld", name, None, final

    for name, rx in ATS_DETECT_ONLY:
        if rx.search(body):
            return None, None, name, ("%s detected — it renders its listings in the browser, "
                                      "so the roles cannot be read as records. The page is "
                                      "linked; the count is not stated." % name), None

    # Nothing on the landing page. Follow the company's own "current vacancies"
    # link ONCE — that is where a prose careers page keeps the actual list — and
    # hold the sub-page to exactly the same evidence bar. One hop only: deeper
    # than that and it stops being the company's careers page.
    if _depth == 0 and time.time() < deadline:
        sub = _vacancy_subpage(body, final)
        if sub:
            roles, method, ats, note, src = read_roles(sub, deadline, ident, _depth=1)
            if roles is not None:
                return roles, method, ats, note, src
            return None, None, ats, note, None

    return None, None, None, ("the page publishes no role records (no applicant tracking "
                              "system and no JobPosting structured data), so no count is "
                              "stated"), None


def website_for(rec):
    """The supplier's OWN site, from a link the seed labels as such.

    Deliberately stricter than crawl_supplier_site.py's domain_for(): that one
    takes the first non-excluded link of any label, which here could hand back a
    trade-press article and have this reading a magazine's careers page as the
    supplier's. Only an explicitly labelled website counts.
    """
    for l in (rec.get("links") or []):
        if not isinstance(l, dict):
            continue
        label = (l.get("label") or "").strip().lower()
        if label in ("website", "company website") or label.endswith("— website"):
            m = re.search(r"https?://([^/]+)", str(l.get("url") or ""))
            if m and not any(x in m.group(1) for x in
                             ("gov.uk", "supplychain", "nhs.uk", "linkedin")):
                return m.group(1)
    return None


# --------------------------------------------------------------------- run

def role_key(r):
    return r.get("url") or ("%s|%s" % (r.get("title", ""), r.get("location", "")))


# ------------------------------------------------ one role, one supplier
#
# ADDED 28/09/2026 (Lou, OUTSTANDING ^o190: "make rule so not shown 4 times,
# only once"). Policy `shared-careers-site-role-attribution` in
# data/identity-vocabulary-policy.json is the rule; this is its implementation.
#
# Several seed records can be one group's entities on ONE careers site. Abbott
# Diabetes Care, Abbott Diagnostics, Abbott Laboratories Limited and Abbott
# Medical U.K. Ltd all resolve to the same Abbott Workday board, so each of its
# 67 UK roles was collected four times and the file read 279 UK roles when there
# were 78. A Careers panel built on that reads "Abbott, Abbott, Abbott, Abbott".
#
# So every role URL is attributed ONCE, to one record chosen deterministically:
#   1. the record whose own domain IS the careers site's domain;
#   2. otherwise the group's parent/umbrella record — one that every other
#      member's own `ownership` text names;
#   3. otherwise the lowest record by name (the seed carries no numeric supplier
#      id, so the name, case-folded, is the stable tie-break).
# The other records do not repeat the role. A record left holding none of its own
# states no count and says where its roles are attributed instead — never a zero.

SHARED_ROLE_RULE = (
    "Each role URL is attributed once. Where several supplier records share one "
    "careers site (e.g. four Abbott entities on one Abbott board), the role is held "
    "by one record chosen deterministically — the record whose own domain is the "
    "careers site's domain; otherwise the group's parent record; otherwise the "
    "lowest record by name — and the others do not repeat it. Identity policy "
    "shared-careers-site-role-attribution (Lou, 28/09/2026).")

# Fields that only describe a count. Removed together when a record's roles are
# all attributed elsewhere, so no half of a count is left behind to read as one.
COUNT_FIELDS = ("ukRoleCount", "rolesRetrieved", "complete", "commercialRoles",
                "clinicalRoles", "newRoles", "roles", "ukCountFrom",
                "rolesUnplaceable", "breakdownWithheld", "countMethod")


def _bare_host(url_or_host):
    s = str(url_or_host or "").strip().lower()
    m = re.match(r"^[a-z]+://([^/?#]+)", s)
    host = m.group(1) if m else s.split("/")[0]
    host = host.split(":")[0]
    return re.sub(r"^www\.", "", host)


def _own_domains(row, rec):
    out = {_bare_host(row.get("domain"))}
    if rec and rec.get("domain"):
        out.add(_bare_host(rec["domain"]))
    return {d for d in out if d}


def _is_umbrella(name, rec, group, seed_by_name):
    """True where every OTHER member's own ownership text names this record."""
    names = {name.lower()} | {a.lower() for a in ((rec or {}).get("aliases") or [])
                              if isinstance(a, str) and len(a) >= 4}
    others = [g for g in group if g.get("name") != name]
    if not others:
        return False
    for g in others:
        own = str((seed_by_name.get(g.get("name")) or {}).get("ownership") or "").lower()
        if not own or not any(n in own for n in names):
            return False
    return True


def rank_group(group, seed_by_name):
    """Order the records sharing a careers site, best claimant first.

    Returns [(row, basis)], basis naming which tier placed the record, so the
    file can say WHY a role sits where it does."""
    seed_by_name = seed_by_name or {}
    hosts = set()
    for g in group:
        for k in ("careersUrl", "rolesUrl"):
            if g.get(k):
                hosts.add(_bare_host(g[k]))

    def tier(g):
        rec = seed_by_name.get(g.get("name"))
        doms = _own_domains(g, rec)
        if any(h == d or h.endswith("." + d) for h in hosts for d in doms):
            return 0, "own domain is the careers site's domain"
        if _is_umbrella(g.get("name") or "", rec, group, seed_by_name):
            return 1, "parent record of the group"
        return 2, "lowest record by name (no domain match, no parent record)"

    ranked = []
    for g in group:
        t, basis = tier(g)
        ranked.append((t, (g.get("name") or "").casefold(), g, basis))
    ranked.sort(key=lambda x: (x[0], x[1]))
    return [(g, basis) for _, _, g, basis in ranked]


def attribute_shared_roles(rows, seed_by_name=None):
    """Hold each role URL under one record only. Mutates and returns `rows`.

    Idempotent: a record whose roles were attributed away on an earlier run holds
    none, so it takes no part, and running this twice changes nothing."""
    holders = {}
    for i, r in enumerate(rows):
        for x in (r.get("roles") or []):
            u = x.get("url")
            if u:
                holders.setdefault(u, set()).add(i)

    # Records sharing any role URL form one group (union-find over the URLs).
    parent = list(range(len(rows)))

    def find(a):
        while parent[a] != a:
            parent[a] = parent[parent[a]]
            a = parent[a]
        return a

    for idx in holders.values():
        idx = sorted(idx)
        for j in idx[1:]:
            parent[find(j)] = find(idx[0])
    groups = {}
    for idx in holders.values():
        if len(idx) > 1:
            groups.setdefault(find(min(idx)), set()).update(idx)

    for members in groups.values():
        group = [rows[i] for i in sorted(members)]
        ranked = rank_group(group, seed_by_name)
        # Each URL goes to the best-ranked record that actually holds it.
        owner_of = {}
        for g, _ in ranked:
            for x in (g.get("roles") or []):
                u = x.get("url")
                if u and u not in owner_of:
                    owner_of[u] = g
        shared = {u for u, idx in holders.items() if len(idx) > 1 and u in owner_of}
        for g, basis in ranked:
            lost = {}
            kept_shared = False
            for x in (g.get("roles") or []):
                u = x.get("url")
                if not u:
                    continue
                if owner_of.get(u) is g:
                    kept_shared = kept_shared or u in shared
                else:
                    lost[owner_of[u]["name"]] = lost.get(owner_of[u]["name"], 0) + 1
            if kept_shared:
                g["sharedRolesAttributedHere"] = basis
            if lost:
                _drop_attributed(g, owner_of, lost)
    return rows


def _drop_attributed(row, owner_of, lost):
    to = sorted(lost)
    keep = [x for x in (row.get("roles") or [])
            if not x.get("url") or owner_of.get(x["url"]) is row]
    row["rolesAttributedElsewhere"] = [{"to": n, "roles": lost[n]} for n in to]
    if row.get("complete") and keep:
        # Every role this record held is known, so the count is simply what is
        # left once the shared ones are attributed to the other record.
        row["roles"] = keep
        row["ukRoleCount"] = len(keep)
        row["rolesRetrieved"] = len(keep)
        row["commercialRoles"] = sum(1 for x in keep if x.get("commercial"))
        row["clinicalRoles"] = sum(1 for x in keep if x.get("clinical"))
        if "newRoles" in row:
            row["newRoles"] = sum(1 for x in keep if x.get("new"))
        return
    # Nothing of its own left — or an incomplete fetch, whose stated total holds
    # roles we never saw and so cannot be split between the records. No count is
    # stated; the record says where its roles are held instead.
    for f in COUNT_FIELDS:
        row.pop(f, None)
    row.pop("sharedRolesAttributedHere", None)
    row["rolesAttributedTo"] = to[0] if len(to) == 1 else to
    row["attributionNote"] = (
        "This record shares its careers site with %s. Each role there is counted "
        "once, under that record, so no separate count is stated here."
        % " and ".join(to))


def settle_orphaned_attributions(rows):
    """A record pointing at a record that no longer holds a count is refused.

    On a rotating run the owning record can come back refused (a failed fetch)
    while the others still say "counted under X". Pointing at nothing would be an
    empty state that does not say why; so the record says so plainly and waits
    for its own next re-read."""
    counted = {r.get("name") for r in rows if r.get("ukRoleCount") is not None}
    for r in rows:
        to = r.get("rolesAttributedTo")
        if not to:
            continue
        targets = [to] if isinstance(to, str) else list(to)
        if all(t in counted for t in targets):
            continue
        r["refused"] = (
            "its roles were last attributed to %s, which holds no readable count on "
            "this run, so no count is stated until this record is re-read."
            % " and ".join(targets))
        r.pop("rolesAttributedTo", None)
        r.pop("attributionNote", None)
    return rows


def summary_counts(out):
    """The file's counts block, derived from the rows as they will be written."""
    # Keyed on the count being PRESENT, not on the absence of a refusal: a merged
    # row from an older run may carry neither, and summing roleCount over it would
    # crash the run that was meant to be routine.
    counted = [r for r in out if r.get("ukRoleCount") is not None]
    urls = {x.get("url") for r in counted for x in (r.get("roles") or []) if x.get("url")}
    return {
        "checked": len(out),
        "withCareersPage": sum(1 for r in out if r.get("careersUrl")),
        "withRoleCount": len(counted),
        "refused": sum(1 for r in out if r.get("refused")),
        "ukRoles": sum(r["ukRoleCount"] for r in counted),
        "distinctRoleUrls": len(urls),
        "attributedToAnotherRecord": sum(1 for r in out if r.get("rolesAttributedTo")),
        "completeBreakdowns": sum(1 for r in counted if r.get("complete")),
        "rolesUnplaceable": sum(r.get("rolesUnplaceable", 0) for r in counted),
    }


def existing_rows(path):
    """Rows from a previous run, by supplier name."""
    try:
        with open(path) as f:
            return {r.get("name"): r for r in (json.load(f).get("suppliers") or [])}
    except Exception:
        return {}


# ROTATION STATE — fixed 28/09/2026 (^o190 follow-on).
#
# The workflow runs on a fresh checkout every Tuesday, so it only ever sees what
# git holds. data/supplier-careers.json keeps only rows WITH a careers page, and
# state/careers-report.json was never committed. A supplier that was checked and
# refused therefore left no trace, sorted as never-checked, and was re-picked
# ahead of the rest of the alphabet every week: four sweeps (01-22/09/2026) all
# sat between "2San Global" and "Cortrium". The same missing report meant
# previous_keys() found nothing, so `firstRun` stayed true and no role was ever
# `new`.
#
# This file is small, committed by the workflow beside the published file, and
# holds for EVERY supplier checked — refusals included — the date it was last
# checked, and (only where the check read roles) the UK role keys it read. Keys
# are recorded before one-role-one-supplier attribution, so a record whose roles
# are published under another record still diffs against what it actually saw.

def load_rotation():
    try:
        with open(ROTATION) as f:
            return (json.load(f).get("suppliers") or {})
    except Exception:
        return {}


def save_rotation(state):
    doc = {
        "_notice": "Rotation state for scripts/refresh_supplier_careers.py, committed "
                   "by .github/workflows/supplier-careers.yml. Per supplier: the date "
                   "it was last checked (refusals included), and the UK role keys "
                   "that check read, for marking `new` next time. Not a Hub feed.",
        "suppliers": {k: state[k] for k in sorted(state)},
    }
    with open(ROTATION, "w") as f:
        json.dump(doc, f, indent=1, ensure_ascii=False, sort_keys=False)
        f.write("\n")


def update_rotation(state, rows):
    """Record this run's checks. Mutates and returns `state`."""
    for r in rows:
        entry = {"checkedOn": r.get("checkedOn")}
        keys = r.get(ALL_KEYS_FIELD)
        if keys is None and r.get("ukRoleCount") is not None:
            keys = [role_key(x) for x in (r.get("roles") or [])]
        if keys is not None:
            entry["roleKeys"] = sorted(set(keys))
        state[r["name"]] = entry
    return state


def holds_roles(row):
    """True where a published row puts roles on the Hub's careers page.

    A row holds roles if it states a count (zero included: a board read and
    found empty is still a statement about today) or if its roles are held
    under another record by one-role-one-supplier attribution (the Abbott
    entities pointing at Abbott Diabetes Care). Either way, what the page
    shows for it is only as fresh as its last read."""
    return row.get("ukRoleCount") is not None or bool(row.get("rolesAttributedTo"))


KEEP_ON_FAILED_READ_DAYS = 21
FAILED_READ_RE = re.compile(r"did not answer|^run failed|returned HTTP (429|5\d\d)")


def keep_previous(old, new):
    """True where a failed READ must not erase roles we read recently.

    ADDED 16/12/2026. Workday refused the runner's calls and the 15/12 run
    took the file from 100 UK roles to 11. A source not answering says nothing
    about its vacancies, so the earlier row stays, with its own older
    checkedOn. After KEEP_ON_FAILED_READ_DAYS it is dropped as too stale."""
    if not (old and holds_roles(old) and FAILED_READ_RE.search(new.get("refused") or "")):
        return False
    try:
        age = (dt.date.fromisoformat(new["checkedOn"])
               - dt.date.fromisoformat(old["checkedOn"])).days
    except (KeyError, TypeError, ValueError):
        return False
    return age <= KEEP_ON_FAILED_READ_DAYS


def rotation_targets(targets, rows, known, n):
    """This sweep's targets: EVERY role holder, plus the N oldest of the rest.

    ADDED 28/09/2026. The slice alone put never-checked suppliers first, so a
    supplier that actually held roles waited for the whole list to cycle
    (about six weeks) before it was read again. Abbott was last read 01/09 and
    by 28/09 7 of its 19 listed roles had closed at source. Role holders are
    now re-read on every sweep ON TOP of the slice, so no role on the page is
    more than a week old, and a closed role drops off the next Tuesday. The
    slice is taken from the non-holders only, so it still cycles the list at
    the same pace."""
    holders = {name for name, r in rows.items() if holds_roles(r)}
    keep = [t for t in targets if t[0] in holders]
    prio = priority_names()
    rest = sorted((t for t in targets if t[0] not in holders),
                  key=lambda t: (0 if (not known.get(t[0]) and _is_priority(t[0], prio)) else 1,
                                 known.get(t[0]) or ""))
    return keep + rest[:n]


EXTRA = "config/careers-extra-employers.json"


def extra_targets(targets, only=None):
    """Pharma and med tech employers outside the NHS Supply Chain seed (22/10/2026).

    Skipped where a seed supplier already carries the name, so nobody is read twice."""
    try:
        with open(EXTRA, encoding="utf-8") as f:
            doc = json.load(f)
    except Exception:
        return []
    have = [t[0].lower() for t in targets]
    out = []
    for e in (doc.get("pharma") or []) + (doc.get("medtech") or []):
        n = e["name"]
        key = re.split(r" \(", n.lower())[0]
        if any(h.startswith(key) or key.startswith(h) for h in have) \
                or any(n == o[0] for o in out):
            continue
        if only and not any(w.strip().lower() in n.lower() for w in only.split(",") if w.strip()):
            continue
        out.append((n, e["domain"]))
    return out


PRIORITY = "config/careers-priority-suppliers.json"


def priority_names():
    """Lower-cased name fragments of the employers to read first (22/10/2026)."""
    try:
        with open(PRIORITY, encoding="utf-8") as f:
            return [x.lower() for x in json.load(f).get("names", [])]
    except Exception:
        return []


def _is_priority(name, prio):
    n = (name or "").lower()
    return any(p in n for p in prio)


def previous_keys():
    """Roles seen on the last check, per supplier. Used only to mark `new`.

    From the committed rotation state; the uncommitted working report only as a
    fallback for a local run. A supplier whose last check read no roles (refused)
    is absent, so its roles are neither new nor old — there is nothing to diff."""
    seen = {n: set(e["roleKeys"]) for n, e in load_rotation().items()
            if isinstance(e, dict) and e.get("roleKeys") is not None}
    if seen:
        return seen
    try:
        with open(REPORT) as f:
            old = json.load(f)
    except Exception:
        return None
    for row in (old.get("suppliers") or []):
        seen[row.get("name")] = {role_key(r) for r in (row.get("roles") or [])}
    return seen or None


def run_one(name, domain, prev):
    deadline = time.time() + SITE_BUDGET_S
    row = {"name": name, "domain": domain, "checkedOn": TODAY}

    if not allowed(domain, "/careers"):
        row["refused"] = "robots.txt disallows automated reads of this site"
        return row

    url, how = find_careers_url(domain, deadline)
    if not url:
        row["refused"] = how
        return row
    if url.startswith("http://"):
        # the publish gate (verify.py) requires https; a nav link can still be plain http (Amgen, 01/12/2026)
        url = "https://" + url[len("http://"):]
    row["careersUrl"] = url
    row["careersUrlFoundBy"] = how

    result, method, ats, note, src = read_roles(url, deadline, (name, domain))
    if ats:
        row["ats"] = ats
    if result is None:
        row["refused"] = note
        return row

    if result.get("atsAccount"):
        # The account the count was taken from, recorded beside the count. A
        # reader (and verify.py) must be able to re-run the parent-group guard
        # without re-fetching the site — the Acumed/Marmon failure is invisible
        # from the numbers alone.
        row["atsAccount"] = result["atsAccount"]
    row["countMethod"] = method
    if src and src.rstrip("/") != url.rstrip("/"):
        row["rolesUrl"] = src
    if result.get("totalAllLocations") is not None:
        # Context only, and always the source's own figure. Never the headline:
        # Stryker's 1,187 worldwide roles tell a UK rep nothing.
        row["totalRolesAllLocations"] = result["totalAllLocations"]

    if result.get("excludedBlank"):
        # Rows the source served that were not a role (blank, or a repeat of one
        # already held). Taken out of the stated total, and published, so the
        # figure a member sees says what was left out of it (29/09/2026).
        row["rolesExcludedBlank"] = result["excludedBlank"]

    if result.get("serverFilteredUK"):
        # BEST CASE: the source filtered by its own country facet, so this is the
        # company's own UK count, not ours derived from location strings. There
        # is nothing to be unplaceable — every role came back already placed.
        uk_roles = result["roles"]
        uk_total = result["ukTotal"]
        row["ukCountFrom"] = "source"
        row["rolesUnplaceable"] = 0
        if result.get("excludedNonUK"):
            row["rolesExcludedNonUK"] = result["excludedNonUK"]
    else:
        # The whole board came back and UK roles are picked out of it here. Roles
        # the company published with NO location are counted separately and
        # EXCLUDED — they might be UK and might not, and quietly folding them
        # either way invents a number. The count of them is published so a reader
        # can see how much doubt sits beside the figure.
        all_roles = result["roles"]
        board_total = result.get("totalAllLocations")
        if board_total is None:
            board_total = len(all_roles)
        # A TRUNCATED BOARD CANNOT YIELD A UK COUNT. Picking UK roles out of the
        # first 500 of 800 gives a floor, not a count, and a floor published as a
        # count is the Stryker failure again in a new place: it would read as "8
        # UK roles" when the true figure is unknown and larger. There is no
        # honest number here, so none is stated.
        if len(all_roles) < board_total:
            row["refused"] = (
                "the source publishes no country filter, and only %d of its %d roles "
                "were retrieved before the fetch cap. UK roles picked out of a partial "
                "board would be a floor, not a count, so none is stated. The page is "
                "linked." % (len(all_roles), board_total))
            return row
        uk_roles = [r for r in all_roles if r["uk"] is True]
        uk_total = len(uk_roles)
        row["ukCountFrom"] = "location strings published by the company"
        row["rolesUnplaceable"] = sum(1 for r in all_roles if r["uk"] is None)

    seen = prev.get(name) if prev else None
    for r in uk_roles:
        if seen is not None:
            r["new"] = role_key(r) not in seen
    uk_roles.sort(key=lambda r: (not r.get("new"), r["title"].lower()))

    row["ukRoleCount"] = uk_total
    row["rolesRetrieved"] = len(uk_roles)
    row[ALL_KEYS_FIELD] = [role_key(r) for r in uk_roles]
    row["complete"] = len(uk_roles) >= uk_total

    if not row["complete"]:
        row["breakdownWithheld"] = (
            "The source states %d UK roles; %d were retrieved before the fetch cap. "
            "Commercial and clinical counts are not stated, because they would be "
            "computed over part of the list and read as all of it."
            % (uk_total, len(uk_roles)))
        row["roles"] = uk_roles[:40]
        return row

    row["commercialRoles"] = sum(1 for r in uk_roles if r["commercial"])
    row["clinicalRoles"] = sum(1 for r in uk_roles if r["clinical"])
    if seen is not None:
        row["newRoles"] = sum(1 for r in uk_roles if r.get("new"))
    row["roles"] = uk_roles
    return row


def reattribute(seed_by_name):
    """Apply the one-role-one-supplier rule to the files already on disk."""
    for path in (OUT, REPORT):
        try:
            with open(path) as f:
                doc = json.load(f)
        except FileNotFoundError:
            continue
        rows = doc.get("suppliers") or []
        refused_before = sum(1 for r in rows if r.get("refused"))
        attribute_shared_roles(rows, seed_by_name)
        settle_orphaned_attributions(rows)
        doc["sharedRoleRule"] = SHARED_ROLE_RULE
        counts = summary_counts(rows)
        if path == OUT:
            # The published file holds only rows with a careers page, but its
            # `checked` and `refused` were written over every row checked. Keep
            # those, moving `refused` only by what this pass itself changed.
            old = doc.get("counts") or {}
            counts["checked"] = old.get("checked", counts["checked"])
            counts["refused"] = (old.get("refused", refused_before)
                                 + counts["refused"] - refused_before)
        doc["counts"] = counts
        with open(path, "w") as f:
            json.dump(doc, f, indent=1, ensure_ascii=False)
            f.write("\n")
        print("%s: %d UK role(s), %d distinct role URL(s), %d record(s) counted, "
              "%d attributed to another record"
              % (path, counts["ukRoles"], counts["distinctRoleUrls"],
                 counts["withRoleCount"], counts["attributedToAnotherRecord"]))
    return 0


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--supplier", help="run one supplier, or several: a comma-separated "
                                       "list of names or aliases, matched as substrings")
    ap.add_argument("--auto", action="store_true", help="run every supplier with a website")
    ap.add_argument("--limit", type=int, default=25)
    ap.add_argument("--rotate", type=int, metavar="N",
                    help="check the N least-recently-checked suppliers and MERGE them "
                         "into the existing rows, rather than replacing the file. A full "
                         "sweep of all 483 takes about four hours, which no scheduled "
                         "run should hold open; rotation keeps each run bounded and "
                         "cycles the whole list over several weeks.")
    ap.add_argument("--write", action="store_true",
                    help="ALSO write data/supplier-careers.json, which the Hub serves. "
                         "A push to this repo is a publish — read the report first.")
    ap.add_argument("--reattribute", action="store_true",
                    help="fetch nothing: re-apply the one-role-one-supplier rule "
                         "(identity policy shared-careers-site-role-attribution) to "
                         "the existing data/supplier-careers.json and state/"
                         "careers-report.json, and recompute their counts.")
    a = ap.parse_args()

    seed = json.load(open(SEED))
    rows = seed["suppliers"]
    seed_by_name = {rec.get("name"): rec for rec in rows}

    if a.reattribute:
        return reattribute(seed_by_name)

    targets = []
    for rec in rows:
        dom = website_for(rec)
        if not dom:
            continue
        if a.supplier:
            names = [rec.get("name", "")] + list(rec.get("aliases") or [])
            wanted = [w.strip().lower() for w in a.supplier.split(",") if w.strip()]
            if not any(w in n.lower() for w in wanted for n in names):
                continue
        targets.append((rec["name"], dom))
    targets += extra_targets(targets, a.supplier)

    if a.rotate:
        # Oldest first, never-checked before ever-checked. A supplier whose row
        # is stale is more useful to re-read than one checked yesterday.
        existing = existing_rows(OUT) or existing_rows(REPORT)
        known = {n: r.get("checkedOn") for n, r in existing.items()}
        # The committed rotation state wins: it is the only record of a check
        # that was refused, which the published file drops.
        known.update({n: e.get("checkedOn") for n, e in load_rotation().items()
                      if isinstance(e, dict)})
        targets = rotation_targets(targets, existing, known, a.rotate)
        held = sum(1 for t in targets if holds_roles(existing.get(t[0]) or {}))
        print("re-checking %d supplier(s) that hold roles, plus %d from the rotation."
              % (held, len(targets) - held))

    if not a.supplier and not a.auto and not a.rotate:
        print("%d suppliers carry an official website link in the seed." % len(targets))
        print("Run with --supplier NAME, or --auto --limit N.")
        return 0
    if not targets:
        print("No supplier matched.")
        return 1
    if a.auto:
        targets = targets[:a.limit]

    prev = previous_keys()
    out = []
    for i, (name, dom) in enumerate(targets, 1):
        print("[%d/%d] %s (%s)" % (i, len(targets), name, dom), flush=True)
        try:
            row = run_one(name, dom, prev)
        except Exception as e:
            row = {"name": name, "domain": dom, "checkedOn": TODAY,
                   "refused": "run failed (%s: %s)" % (type(e).__name__, e)}
        if row.get("refused"):
            print("      refused: %s" % row["refused"])
        else:
            if row.get("complete"):
                print("      %d UK role(s) via %s, %d commercial, %d clinical  %s"
                      % (row["ukRoleCount"], row["countMethod"], row["commercialRoles"],
                         row["clinicalRoles"], row["careersUrl"]))
            else:
                print("      %d UK role(s) stated via %s (%d retrieved; breakdown "
                      "withheld)  %s"
                      % (row["ukRoleCount"], row["countMethod"], row["rolesRetrieved"],
                         row["careersUrl"]))
        out.append(row)

    # Before attribution moves roles between records, and before the private
    # all-keys field is stripped: what each check actually read.
    save_rotation(update_rotation(load_rotation(), out))
    for r in out:
        r.pop(ALL_KEYS_FIELD, None)

    if a.rotate or a.supplier:
        # MERGE, never replace. A rotating run touches a slice of the list; the
        # rows it did not visit must survive it untouched, carrying their own
        # older checkedOn date so a reader can see how stale each one is.
        # `--supplier` merges too (28/09/2026): it used to replace the file with
        # only the named rows, so a targeted `--supplier X --write` would have
        # unpublished every other supplier's roles.
        merged = existing_rows(OUT) or existing_rows(REPORT)
        for r in out:
            if keep_previous(merged.get(r["name"]), r):
                print("      kept %s from %s: the source did not answer."
                      % (r["name"], merged[r["name"]]["checkedOn"]))
                continue
            merged[r["name"]] = r
        out = sorted(merged.values(), key=lambda r: r.get("name") or "")
        print("\nmerged %d checked row(s) into %d total." % (len(targets), len(out)))

    # ONE ROLE, ONE SUPPLIER (Lou, 28/09/2026). Applied to the MERGED rows, so a
    # record checked today is de-duplicated against records checked weeks ago on
    # the same careers site, not only against those in this run's slice.
    attribute_shared_roles(out, seed_by_name)
    settle_orphaned_attributions(out)

    report = {
        "_notice": "Working report for scripts/refresh_supplier_careers.py. "
                   "No consumer reads this file.",
        "generatedOn": TODAY,
        "firstRun": prev is None,
        "rule": "A careers page URL is recorded on the company's own link or a "
                "conventional path answering from its own domain. A role COUNT is "
                "recorded only where each role was read as a discrete record — an "
                "applicant tracking system's public API, or schema.org JobPosting "
                "structured data. Layouts are never pattern-counted. Everything else "
                "is refused, with the reason kept.",
        "scope": "UK ROLES ONLY. Where the source can filter by its own country "
                 "facet, ukRoleCount is the company's own UK total and ukCountFrom "
                 "says 'source'. Otherwise the whole board is read and UK roles are "
                 "picked out from the locations the company published; roles it "
                 "published with NO location are EXCLUDED and counted in "
                 "rolesUnplaceable, because folding them in either direction would "
                 "invent a number. totalRolesAllLocations, where present, is the "
                 "source's own worldwide figure — context, never the headline.",
        "roleFlagRule": "commercial/clinical are matched from the job title against a "
                        "fixed vocabulary in the script. A filing aid, not a claim "
                        "about the role.",
        "ukRule": "uk is true only where the company's own published location names a "
                  "UK nation, city or region; false where it names somewhere else; "
                  "null where no location was published. rolesWithoutLocation gives "
                  "the denominator a UK count must be read against.",
        "sharedRoleRule": SHARED_ROLE_RULE,
        "counts": summary_counts(out),
        "suppliers": out,
    }
    with open(REPORT, "w") as f:
        json.dump(report, f, indent=1, ensure_ascii=False)
        f.write("\n")
    c = report["counts"]
    print("\n%d checked | %d careers pages | %d with a readable role count | %d refused"
          % (c["checked"], c["withCareersPage"], c["withRoleCount"], c["refused"]))
    # "1,527 roles, 0 of them UK" is true and reads as a finding. It is not one:
    # the UK figure is 0 because every countable supplier exceeded the fetch cap
    # and had its breakdown withheld. Say how many breakdowns there actually are,
    # or the summary line invents a conclusion the data does not support.
    print("%d UK role(s) across %d supplier(s); %d of those have a full breakdown. "
          "%d role(s) could not be placed and are excluded. Report: %s"
          % (c["ukRoles"], c["withRoleCount"], c["completeBreakdowns"],
             c["rolesUnplaceable"], REPORT))

    if a.write:
        pub = {k: v for k, v in report.items() if k != "_notice"}
        pub["suppliers"] = [r for r in out if r.get("careersUrl")]
        with open(OUT, "w") as f:
            json.dump(pub, f, indent=1, ensure_ascii=False)
            f.write("\n")
        print("WROTE %s — this is published. Run stamp_notice.py then verify.py." % OUT)
    return 0


if __name__ == "__main__":
    sys.exit(main())
