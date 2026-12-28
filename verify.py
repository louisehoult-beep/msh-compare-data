#!/usr/bin/env python3
"""
verify.py — publish gate for everything this repo serves to the Medical Sales Hub.

WHY THIS EXISTS
---------------
On 24/07/2026 the Stakeholder Mapper's "recent changes in who is named" panel
went live telling members about 145 job changes at named NHS trusts. All 145
were false. Moves were detected by diffing the contact index before and after a
run, which assumes runs walk forward in time; the backfill walked backwards, so
every earlier month's names were logged as having "replaced" people they
actually preceded — Paul Greenwood, first seen 30/06, recorded as replacing
Hannah Dimmick, last seen 24/07.

The check that would have caught it is one line: a person cannot replace
somebody who was still signing notices three weeks later. It was never written,
because this repo had no gate — unlike cloud-pipeline, which has hub_verify.py
and a standing rule that nothing sends until it passes.

The same day, data/trust-contacts.json and data/people-moves.json — real named
NHS staff and their work emails — were published by accident, swept into a
commit by `git add -A` before anyone had decided they should be public.

So: nothing in this repo reaches the Hub until this script exits 0.

WHAT IT CHECKS
--------------
1. MOVES         every claimed handover must be chronologically possible, and
                 clear the gap the file itself declares. This is the incident.
2. CONTACTS      dates sane, retention honoured, opt-outs absent, trusts real,
                 names look like people rather than departments.
3. TRUST MAP     size, unique ODS codes, ICB codes from the current 36, and
                 the ICB name matching the code it is paired with.
4. CONSENT GATE  if named personal data is present, the LIVE privacy notice
                 must carry its Article 14 section and the SAME retention
                 period the code enforces. Personal data cannot outrun its
                 own notice.
5. JAVASCRIPT    every app/*.js parses. A syntax error here takes out the whole
                 Med Sales Tools page, not one panel.
6. SHRINK        datasets may not silently collapse against what is committed.
7. SOURCE LINKS  every citation in the Compare feed must still open. WARNS, never
                 fails — see the note above check_source_links for why.
8. ONE LIST      the Hub is meant to hold one supplier list and one speciality
                 vocabulary. It holds several, and they disagree. Each drift
                 count carries a baseline: rising FAILS, falling WARNS, and any
                 company name NEW in this commit that reaches no supplier
                 record FAILS by name whatever the totals say.
9. COMPANY REPT  Companies House facts, and the two claims the Company Report
                 DERIVES. No market share as a percentage, no count typed into
                 prose, no figure on a probable name match, no band without the
                 dated threshold it was assigned under, no phantom company.
                 A no-op until the feature's files exist.
10. AWARDS       every award attached to a named company is re-matched from the
                 same rule the writer used, carries its notice link and date,
                 and never a value of 0. The quarantine may hold nothing that
                 is publishable, the counts must equal the rows, an incomplete
                 walk must say so, and the page may never say a company HAS no
                 awards — only that this index has not captured any.

11. COMPANY PRESS  every published news story is re-derived from the same
                 match rule the writer applied, carries two distinct publishers
                 and working links, states honestly whether each link was
                 resolved to the publisher or is still a Google News redirect,
                 and the header counts equal the rows. Every supplier carries the
                 date it was last checked, so an empty panel reads as empty
                 rather than broken. A no-op until the file exists.

Usage
    python3 verify.py            # full run, including the live privacy check
    python3 verify.py --offline  # skip network checks (still fails on logic)
    python3 verify.py --no-links # skip only the source-link check
    python3 verify.py --json

Exit codes
    0  passed — safe to push
    1  FAILED — do not push until every FAIL is resolved
"""

import glob, hashlib, json, os, re, subprocess, sys, datetime, shutil, tempfile, time
from urllib.request import Request, urlopen

DATA = "data"
PRIVACY_URL = "https://medsalesintelligencehub.co.uk/privacy-policy/"
PRIVACY_MARKER = "NHS Contact Information in the Medical Sales Hub"
UA = {"User-Agent": "Mozilla/5.0 (msh-compare-data verify)"}

# The 36 ICBs effective 01/04/2026. Kept in step with scripts/refresh_trusts.py.
ICB_CODES = {
    'QOQ','QHM','QF7','QWO','QYG','QOP','QE1','QHL','QUA','QWU','QJ2','QGH',
    'QK1','QJM','QPM','QT1','QOC','QNC','S1Y5D','D7T5G','T6Y0W','QMF','QKK',
    'QWE','Z9B2Z','QRL','QKS','S9B9J','S0E4D','QOX','QUY','QT6','QJK','QVV',
    'QR1','QSL',
}
# 'Local Health Board' added 16/11/2026 with the seven Welsh boards. It is the
# one sector the ODS register PROVES rather than leaves to the name: the primary
# role RO142 says it. app/mst-logic.js groups this label in fillTrust's `order`.
KINDS = {None, 'Ambulance service', 'Mental health', 'Community',
         'Local Health Board'}
DEPARTMENTAL = re.compile(
    r"\b(team|dept|department|office|procurement|purchasing|supplies|supply|"
    r"contracts?|commercial|admin|helpdesk|mailbox|enquir|info|general|shared|"
    r"group|services?|unit|division|directorate|noreply)\b", re.I)

fails, warns = [], []
def FAIL(check, msg): fails.append((check, msg))
def WARN(check, msg): warns.append((check, msg))


def load(name):
    p = os.path.join(DATA, name)
    if not os.path.exists(p):
        return None
    with open(p) as f:
        return json.load(f)


# This file's own directory: ALWAYS the real repo, whatever --root says. Used
# for the two things that are properties of the repository rather than of the
# data being checked — `git show` below, and the scripts/ import path.
REPO_DIR = os.path.dirname(os.path.abspath(__file__))


def committed(path):
    """The version of a file currently on main, for shrink comparison."""
    try:
        # cwd=REPO_DIR, not the process cwd: under --root the cwd is a COPY of
        # the data with no .git in it, and a bare `git show` there would fail
        # and be swallowed by the except below — silently turning every shrink
        # comparison into "no previous version", i.e. a check that always
        # passes. The version on main is a fact about the repo either way.
        out = subprocess.run(["git", "show", "HEAD:" + path], cwd=REPO_DIR,
                             capture_output=True, text=True, timeout=30)
        return json.loads(out.stdout) if out.returncode == 0 else None
    except Exception:
        return None


def today():
    return datetime.date.today()


def as_date(s):
    try:
        return datetime.date.fromisoformat(str(s)[:10])
    except Exception:
        return None


# --------------------------------------------------------------------------
# 1. MOVES — the incident check
# --------------------------------------------------------------------------
def check_moves(moves, trust_codes, blocked, contacts):
    if moves is None:
        return
    rows = moves.get("moves", [])
    gap = int(moves.get("gapDays") or 0)
    min_notices = int(moves.get("minNotices") or 0)
    # A moves file must DECLARE every rule it was generated under. Anything
    # missing means it came from an older generator, and the checks below would
    # silently skip rather than fail — which is how the Lancashire false
    # handover came back after being fixed: a background backfill rewrote the
    # file with pre-fix code and the gate waved it through. Fail closed.
    if rows:
        for flag in ("gapDays", "minNotices", "minSpanDays", "singleThreadedOnly"):
            if moves.get(flag) in (None, ""):
                FAIL("moves", "people-moves.json does not declare %r. It was written by an older "
                              "generator than the one in scripts/, so the rules it claims cannot be "
                              "checked. Re-run: python3 scripts/refresh_fts_contacts.py "
                              "--rebuild-moves" % flag)
    if rows and min_notices < 2:
        FAIL("moves", "people-moves.json declares minNotices=%s. Below 2, a single notice becomes "
                      "a claimed job change — do not publish moves on that basis." % min_notices)
    if gap <= 0:
        FAIL("moves", "people-moves.json declares no gapDays — the rule a reader "
                      "is being asked to trust must be stated in the file.")
    impossible = chrono = 0
    for m in rows:
        first, prev_last = as_date(m.get("firstSeen")), as_date(m.get("replacesLastSeen"))
        if not first:
            FAIL("moves", "move for %r has no usable firstSeen" % m.get("name")); continue
        if first > today():
            FAIL("moves", "move for %r is dated in the future (%s)" % (m.get("name"), first))
        if m.get("replaces") and not prev_last:
            FAIL("moves", "move for %r claims to replace %r with no date for that person"
                          % (m.get("name"), m.get("replaces")))
            continue
        if prev_last:
            # THE INCIDENT: you cannot take over from somebody who was still there.
            if first <= prev_last:
                impossible += 1
                if impossible <= 5:
                    FAIL("moves", "IMPOSSIBLE HANDOVER — %r first seen %s but is recorded as "
                                  "replacing %r, last seen %s. A person cannot replace someone "
                                  "who came after them."
                                  % (m.get("name"), first, m.get("replaces"), prev_last))
            elif gap and (first - prev_last).days < gap:
                chrono += 1
                if chrono <= 5:
                    FAIL("moves", "GAP TOO SHORT — %r appeared %d days after %r was last seen, "
                                  "below the %d-day rule this file declares."
                                  % (m.get("name"), (first - prev_last).days, m.get("replaces"), gap))
        if m.get("trust") and trust_codes and m["trust"] not in trust_codes:
            FAIL("moves", "move for %r is attached to trust code %r, which is not in "
                          "trust-map.json" % (m.get("name"), m["trust"]))
        if (m.get("name") or "").strip().lower() in blocked:
            FAIL("moves", "%r has opted out but still appears in people-moves.json" % m.get("name"))

        # CONCURRENT BUYERS. A trust where two contacts were active at the same
        # time has more than one buyer, so a new name cannot be read as taking
        # over from anyone. Lancashire and South Cumbria passed the gap rule and
        # the evidence floor and was still wrong on exactly this.
        if contacts:
            ent = sorted(contacts.get(m.get("trust"), []), key=lambda e: e["first"])
            for a_i in range(len(ent)):
                clash = None
                for b_i in range(a_i + 1, len(ent)):
                    a, b = ent[a_i], ent[b_i]
                    if a["last"] >= b["first"] and b["last"] >= a["first"]:
                        clash = (a["name"], b["name"]); break
                if clash:
                    FAIL("moves", "CONCURRENT BUYERS — trust %r has %r and %r active at the same "
                                  "time, so the move claimed for %r is not a handover, it is a "
                                  "trust with more than one buyer."
                                  % (m.get("trust"), clash[0], clash[1], m.get("name")))
                    break

        # EVIDENCE FLOOR. A name on a single notice is a data point, not a
        # post-holder. The first two moves that cleared the 60-day rule were
        # both one-notice-each at large trusts — i.e. two different buyers, not
        # a handover. Telling a rep someone changed role on that basis is the
        # same failure as the 145, just quieter.
        if contacts:
            held = {e["name"].lower(): e for e in contacts.get(m.get("trust"), [])}
            for who, label in ((m.get("name"), "new name"), (m.get("replaces"), "predecessor")):
                if not who:
                    continue
                e = held.get(who.lower())
                if e is None:
                    # Every claim about a person must be traceable to the index it
                    # was derived from. A name that is not there is unsourced, and
                    # unsourced is worse than thin.
                    FAIL("moves", "UNSOURCED — %s %r is not in the contact index for trust %r. "
                                  "A published claim about a named person must be traceable to "
                                  "the notices it came from."
                                  % (label, who, m.get("trust")))
                    continue
                if e.get("n", 1) < min_notices:
                    FAIL("moves", "THIN EVIDENCE — %s %r appears on only %d notice(s). One notice "
                                  "is a data point, not a post-holder; this is a trust with more "
                                  "than one buyer, not a handover."
                                  % (label, who, e.get("n", 1)))
    if impossible > 5:
        FAIL("moves", "...and %d further impossible handovers (suppressed)" % (impossible - 5))
    if chrono > 5:
        FAIL("moves", "...and %d further sub-gap handovers (suppressed)" % (chrono - 5))

    # Plausibility. Real procurement handovers are uncommon; a burst means the
    # detection has broken again, in some new way this script does not yet name.
    if trust_codes and rows:
        share = len({m.get("trust") for m in rows}) / max(len(trust_codes), 1)
        if share > 0.20:
            FAIL("moves", "%d moves across %.0f%% of all trusts — implausible. Real handovers "
                          "are rare; this is what a broken detector looks like."
                          % (len(rows), share * 100))


# --------------------------------------------------------------------------
# 2. CONTACTS
# --------------------------------------------------------------------------
def check_contacts(store, trust_codes, blocked, retention_months):
    if store is None:
        return
    trusts = store.get("trusts", {})
    cutoff = today() - datetime.timedelta(days=int(retention_months * 30.44)) if retention_months else None
    n = 0
    for code, entries in trusts.items():
        if trust_codes and code not in trust_codes:
            FAIL("contacts", "contacts filed under trust code %r, which is not in trust-map.json" % code)
        for e in entries:
            n += 1
            nm = (e.get("name") or "").strip()
            first, last = as_date(e.get("first")), as_date(e.get("last"))
            if not nm or " " not in nm:
                FAIL("contacts", "%r under %s does not look like a person's name" % (nm, code))
            if DEPARTMENTAL.search(nm):
                FAIL("contacts", "%r under %s looks like a department, not a person — a rep would "
                                 "address a desk by name" % (nm, code))
            if nm.lower() in blocked:
                FAIL("contacts", "%r has opted out but is still in the contact index" % nm)
            if not first or not last:
                FAIL("contacts", "%r under %s has unusable dates" % (nm, code)); continue
            if first > last:
                FAIL("contacts", "%r under %s: first seen %s is after last seen %s" % (nm, code, first, last))
            if last > today():
                FAIL("contacts", "%r under %s is dated in the future (%s)" % (nm, code, last))
            if cutoff and last < cutoff:
                FAIL("contacts", "%r under %s was last seen %s, past the %d-month retention this "
                                 "repo publishes. Retention is enforced on every run — if this "
                                 "fires, it stopped working." % (nm, code, last, retention_months))
            em = (e.get("email") or "").strip()
            if em and not re.match(r"^[^@\s]+@[^@\s]+\.[^@\s]+$", em):
                FAIL("contacts", "%r under %s has a malformed email %r" % (nm, code, em))
    if n and store.get("contactsTotal") not in (None, n):
        WARN("contacts", "contactsTotal says %s, actual count is %d" % (store.get("contactsTotal"), n))
    return n


# --------------------------------------------------------------------------
# 2b. NOTICE TAGS — the relevance sort on the contacts panel
#
# The panel puts names whose notice title matches the rep's speciality above
# the rest. That ordering is a DERIVED claim, so under root constitution rule
# 14 it needs the rule shipped with it, an invariant that fails if the logic
# broke, and a refusal to fire on thin evidence.
#
# The invariant that matters: tags in the published file must equal what the
# current vocabulary produces from the same title. If someone edits the
# vocabulary and only the day's new rows get tagged, half the index sorts under
# the old rules and nothing else would notice.
# --------------------------------------------------------------------------
def check_tags(store, products):
    if store is None:
        return
    try:
        sys.path.insert(0, os.path.join(os.path.dirname(os.path.abspath(__file__)), "scripts"))
        import notice_tags
    except Exception as e:
        FAIL("tags", "cannot import scripts/notice_tags.py (%s) — the contacts panel sorts by "
                     "these tags, so a broken vocabulary must not publish." % e)
        return

    # Tag against what the member can actually SELECT, not against the wider
    # canonical list. A tag for a speciality missing from the dropdown is work
    # nobody will ever see. (products.json -> SPECS fills that dropdown.)
    selectable = {s.get("id") for s in (products or {}).get("SPECS", [])}
    if not selectable:
        FAIL("tags", "no SPECS read from products.json — cannot check the tag vocabulary "
                     "against the speciality dropdown.")
        return
    unknown = set(notice_tags.SPEC_TERMS) - selectable
    if unknown:
        FAIL("tags", "notice_tags.py tags specialities the dropdown has no entry for: %s. A name "
                     "filed under a speciality nobody can select is invisible."
                     % ", ".join(sorted(unknown)))

    total = drift = untagged = 0
    spec_hits = {}
    for code, entries in store.get("trusts", {}).items():
        for e in entries:
            total += 1
            want_spec, want_cls = notice_tags.tag(e.get("notice"))
            if e.get("spec") is None or e.get("cls") is None:
                untagged += 1
                continue
            if sorted(e.get("spec") or []) != want_spec or e.get("cls") != want_cls:
                drift += 1
                if drift == 1:
                    FAIL("tags", "stored tags disagree with the current vocabulary — e.g. %r under "
                                 "%s is stored as %s/%s but re-derives as %s/%s. Run "
                                 "`python3 scripts/refresh_fts_contacts.py --retag`."
                                 % ((e.get("notice") or "")[:60], code, e.get("cls"),
                                    e.get("spec"), want_cls, want_spec))
            for s in (e.get("spec") or []):
                spec_hits[s] = spec_hits.get(s, 0) + 1
    if drift > 1:
        FAIL("tags", "%d of %d contacts carry tags that disagree with the current vocabulary."
                     % (drift, total))
    if untagged:
        FAIL("tags", "%d of %d contacts have no tags at all — they would sort to the bottom for "
                     "every speciality. Run --retag." % (untagged, total))

    # EVIDENCE FLOOR. A term broad enough to claim a large share of every
    # trust's notices is not evidence of a speciality, it is a bad regex. At
    # 27/07/2026 the biggest single speciality holds 40 of 1,400 (2.9%).
    for s, hits in spec_hits.items():
        if total and hits / total > 0.25:
            FAIL("tags", "speciality %r matches %d of %d notice titles (%.0f%%). No real speciality "
                         "is a quarter of NHS tendering — the vocabulary for it is too greedy, and "
                         "a rep would be shown everyone." % (s, hits, total, 100.0 * hits / total))

    # The rule must travel with the data (rule 14a). A member sorting by
    # relevance has to be able to see what "relevant" was taken to mean.
    if not (store.get("tagRule") or "").strip():
        FAIL("tags", "trust-contacts.json carries tags but not the rule they were derived under. "
                     "A derived claim ships with its rule or it does not ship.")
    counts = store.get("noticeClassCounts") or {}
    if counts and counts.get("clinical", 0) == 0:
        FAIL("tags", "not one notice classified as clinical across the whole index — the classifier "
                     "is broken, and every rep would see an empty relevant list.")


# --------------------------------------------------------------------------
# 3. TRUST MAP
# --------------------------------------------------------------------------
def check_trust_map(tm):
    if tm is None:
        FAIL("trustmap", "data/trust-map.json is missing — the trust picker cannot work without it.")
        return set()
    trusts = tm.get("trusts", [])
    if len(trusts) < 180:
        FAIL("trustmap", "only %d trusts — expected ~200. Refusing a shrunken directory." % len(trusts))
    codes = [t.get("code") for t in trusts]
    dupes = {c for c in codes if codes.count(c) > 1}
    if dupes:
        FAIL("trustmap", "duplicate ODS codes: %s" % ", ".join(sorted(dupes)[:8]))
    for t in trusts:
        if t.get("kind") not in KINDS:
            FAIL("trustmap", "%s has kind %r, which is not one the UI knows how to group"
                             % (t.get("n"), t.get("kind")))
        if t.get("nation") == "England":
            if t.get("icb") not in ICB_CODES:
                FAIL("trustmap", "%s has ICB code %r, not one of the 36 effective 01/04/2026. "
                                 "If the April 2027 round has landed, update ICB_CODES here AND "
                                 "in scripts/refresh_trusts.py together."
                                 % (t.get("n"), t.get("icb")))
            if not t.get("icbName"):
                FAIL("trustmap", "%s has an ICB code but no ICB name" % t.get("n"))
        elif t.get("icb"):
            FAIL("trustmap", "%s is tagged %s but carries an ICB code" % (t.get("n"), t.get("nation")))
    # Wales, added 16/11/2026. Seven Local Health Boards and three NHS Trusts, and
    # the count is checked because the failure mode is silent: a crawl that drops
    # RO142 leaves app/mst-logic.js with a Wales picker whose every board entry
    # resolves to nothing, and no page errors — Wales just quietly goes empty.
    boards = [t for t in trusts if t.get("kind") == "Local Health Board"]
    welsh = [t for t in trusts if t.get("nation") == "Wales"]
    if len(boards) != 7:
        FAIL("trustmap", "%d Welsh Local Health Board(s); expected 7. Wales has had "
                         "seven since 01/04/2019. If a boundary change has landed, "
                         "update this count AND the floor in scripts/refresh_trusts.py "
                         "together." % len(boards))
    if len(welsh) < 10:
        FAIL("trustmap", "%d Welsh organisation(s); expected at least 10 (7 health "
                         "boards, 3 NHS trusts)." % len(welsh))
    for t in boards:
        if t.get("nation") != "Wales":
            FAIL("trustmap", "%s is a Local Health Board but is tagged nation %r. The "
                             "role RO142 is Welsh-only." % (t.get("n"), t.get("nation")))
    return set(codes)


# --------------------------------------------------------------------------
# 3a. WALES BUYER MAP (16/11/2026)
# --------------------------------------------------------------------------
def check_wales_buyer_map(doc, trust_codes):
    """data/wales-buyer-map.json — who buys in Wales and how a supplier reaches
    them. Built by scripts/build_wales_buyer_map.py.

    What this refuses, and why each one is the failure that would actually
    happen rather than a tidiness rule:

    * An organisation whose ODS code is not in trust-map.json. The two files are
      built from the same register by two scripts, and a code in one and not the
      other means one of them silently fell behind. The Hub joins them by code.
    * A procurement-route field with no source URL. Every fact on this page is
      read at NWSSP's own site; one that loses its source is indistinguishable
      from one somebody remembered.
    * A buyer-name spelling with no award notice behind it. The spellings exist
      so a rep searching "NWSSP" finds all 243 notices. A spelling nothing was
      awarded under is a guess at how a buyer MIGHT be written, which is exactly
      what this dataset must not contain.
    """
    if doc is None:
        FAIL("wales", "data/wales-buyer-map.json is missing — the Wales buyer map "
                      "cannot render and app/mst-logic.js's Wales branch has no "
                      "source behind its NWSSP note.")
        return
    if not doc.get("rule"):
        FAIL("wales", "wales-buyer-map.json states no derivation rule (root rule 14).")
    if not doc.get("sources"):
        FAIL("wales", "wales-buyer-map.json lists no sources.")

    orgs = doc.get("organisations") or []
    if len(orgs) < 10:
        FAIL("wales", "%d Welsh organisation(s); expected at least 10." % len(orgs))
    seen = set()
    for o in orgs:
        code = o.get("code")
        if not code:
            FAIL("wales", "%r has no ODS code." % o.get("n"))
            continue
        if code in seen:
            FAIL("wales", "%s: duplicate ODS code." % code)
        seen.add(code)
        if o.get("nation") != "Wales":
            FAIL("wales", "%s is in the Wales map but tagged nation %r."
                          % (code, o.get("nation")))
        if not o.get("source"):
            FAIL("wales", "%s carries no source URL." % code)
        if trust_codes and code not in trust_codes:
            FAIL("wales", "%s (%s) is in wales-buyer-map.json but not in "
                          "trust-map.json. Both are built from the ODS register; one "
                          "of the two crawls has fallen behind, and the Hub joins "
                          "these files by code." % (code, o.get("n")))

    route = doc.get("procurementRoute") or {}
    if not route.get("shortName"):
        FAIL("wales", "wales-buyer-map.json names no procurement route. NWSSP is the "
                      "whole point of the file.")
    for field in ("whatItIs", "buysOnBehalfOf", "frameworkScope", "frameworkTerm",
                  "smes"):
        if route.get(field) and not route.get(field + "Source"):
            FAIL("wales", "procurementRoute.%s has no %sSource. A fact read at a "
                          "supplier-facing page keeps the URL it was read at."
                          % (field, field))
    if not (route.get("advertisedOn") or {}).get("url"):
        FAIL("wales", "procurementRoute.advertisedOn has no url. Wales advertises on "
                      "Sell2Wales and a supplier watching only Find a Tender misses "
                      "the pipeline — that is the single most useful fact here.")
    if not route.get("checkedAt"):
        FAIL("wales", "procurementRoute carries no checkedAt date.")

    for e in (doc.get("buyerNames") or []):
        if not e.get("name"):
            FAIL("wales", "a buyerNames entry has no name.")
        elif not e.get("awards"):
            FAIL("wales", "buyer spelling %r has no award notice behind it. These are "
                          "read from captured notices, never guessed at."
                          % e.get("name"))


# --------------------------------------------------------------------------
# 3b. ICB WATCH — the ICB count, clusters and leadership events (30/09/2026)
# --------------------------------------------------------------------------
# data/icb-watch.json feeds the NHS structure page (884) and the Live Desk's
# NHS ENGLAND NEWS panel. Everything in it is about the structure of the NHS or
# about NAMED ICB executives, so the same two failures the 24/07/2026 moves
# incident taught are refused here: a claim about a named person without a
# source, and a "change" that was not derived from a stored earlier state.
ICB_EVENT_KINDS = {"leadership", "legal-end", "new-icb", "national", "curated", "cluster"}


# --------------------------------------------------------------------------
# 3b. TRUST JAG ACCREDITATION (16/11/2026)
# --------------------------------------------------------------------------
# data/trust-jag.json, built by scripts/refresh_trust_jag.py from JAG's own
# participating services register. The accuracy of this file is sold, so the
# failures refused here are the ones that would be invisible on the page:
# a shrunken register that still renders, a status word the UI has no branch
# for, a count that no longer adds up to the rows behind it, and a trust code
# that does not resolve in trust-map.json so the panel silently never shows.
JAG_STATUSES = {
    "Accredited",
    "Deferred",
    "Not awarded",
    "Undergoing JAG onsite assessment",
    "Undergoing self-assessment/not assessed",
}


def check_trust_jag(doc, trust_codes):
    if doc is None:
        WARN("trust-jag", "data/trust-jag.json is missing, so trust profiles show no "
                          "JAG panel. Run scripts/refresh_trust_jag.py.")
        return
    counts = doc.get("counts") or {}
    trusts = doc.get("trusts") or []
    unmatched = doc.get("unmatched") or []

    # 1. Row count. The register held 511 services on 16/11/2026. A crawl that
    #    silently truncates (the DataTables grid paginates client-side, so a
    #    partial fetch parses cleanly) must not pass as a smaller register.
    services = counts.get("services")
    if not isinstance(services, int):
        FAIL("trust-jag", "counts.services is %r, not a number — the file did not build."
                          % (services,))
        return
    if services < 480:
        FAIL("trust-jag", "only %d endoscopy service(s) — the register held 511 on "
                          "16/11/2026. Refusing a shrunken register: a client-side "
                          "truncation parses cleanly and would quietly empty trust "
                          "panels. If JAG really has fewer, lower this floor AND the "
                          "floor in scripts/refresh_trust_jag.py together." % services)

    # 2. No unknown statuses. refresh_trust_jag.py parks an unlisted status in
    #    unknownStatuses rather than guessing a bucket; if one is sitting there,
    #    app/meeting-prep.js is showing a word the panel was never designed for.
    unknown = doc.get("unknownStatuses") or []
    if unknown:
        FAIL("trust-jag", "JAG is publishing status(es) this repo does not know: %s. "
                          "Add them to STATUSES in scripts/refresh_trust_jag.py and to "
                          "JAG_STATUSES here together, and check the panel renders them."
                          % ", ".join(sorted(str(u) for u in unknown)[:6]))
    declared = set(doc.get("statusValues") or [])
    if declared and declared != JAG_STATUSES:
        FAIL("trust-jag", "statusValues no longer matches the five statuses this check "
                          "knows. Added: %s. Dropped: %s."
                          % (", ".join(sorted(declared - JAG_STATUSES)) or "none",
                             ", ".join(sorted(JAG_STATUSES - declared)) or "none"))

    # 3. The counts add up to the rows behind them. A summary that drifts from
    #    its own rows is the one failure a member would never spot.
    by_status = doc.get("summary", {}).get("byStatus") or {}
    summed = sum(v for v in by_status.values() if isinstance(v, int))
    if summed != services:
        FAIL("trust-jag", "summary.byStatus totals %d but counts.services is %d. The "
                          "summary has drifted from its own rows." % (summed, services))
    for status in by_status:
        if status not in JAG_STATUSES:
            FAIL("trust-jag", "summary.byStatus carries %r, which is not one of JAG's "
                              "five statuses." % status)

    if len(trusts) != counts.get("trustsJoined"):
        FAIL("trust-jag", "counts.trustsJoined is %r but %d trust(s) are listed."
                          % (counts.get("trustsJoined"), len(trusts)))
    if len(unmatched) != counts.get("unmatchedOrganisations"):
        FAIL("trust-jag", "counts.unmatchedOrganisations is %r but %d organisation(s) "
                          "are listed as unmatched."
                          % (counts.get("unmatchedOrganisations"), len(unmatched)))

    joined_rows = 0
    for t in trusts:
        name = t.get("name") or t.get("code")
        rows = t.get("jagServices") or []
        joined_rows += len(rows)

        # 4. Every code must resolve, or the panel never shows for that trust
        #    and nothing on the page says why.
        if trust_codes and t.get("code") not in trust_codes:
            FAIL("trust-jag", "%s has ODS code %r, which is not in trust-map.json, so "
                              "its JAG panel can never render." % (name, t.get("code")))
        if t.get("services") != len(rows):
            FAIL("trust-jag", "%s says %r service(s) but lists %d."
                              % (name, t.get("services"), len(rows)))
        statuses = t.get("statuses") or {}
        if sum(v for v in statuses.values() if isinstance(v, int)) != len(rows):
            FAIL("trust-jag", "%s's statuses tally does not match its %d service row(s)."
                              % (name, len(rows)))
        accredited = sum(1 for r in rows if r.get("status") == "Accredited")
        if t.get("accredited") != accredited:
            FAIL("trust-jag", "%s says %r accredited service(s) but %d row(s) read "
                              "Accredited." % (name, t.get("accredited"), accredited))
        for r in rows:
            if r.get("status") not in JAG_STATUSES:
                FAIL("trust-jag", "%s / %s has status %r, which the panel has no branch "
                                  "for." % (name, r.get("service"), r.get("status")))
            if not r.get("service"):
                FAIL("trust-jag", "%s has a service row with no service name." % name)

    if joined_rows != counts.get("servicesJoined"):
        FAIL("trust-jag", "counts.servicesJoined is %r but the trust rows hold %d "
                          "service(s)." % (counts.get("servicesJoined"), joined_rows))

    unmatched_rows = sum(u.get("services", 0) for u in unmatched
                         if isinstance(u.get("services"), int))
    if joined_rows + unmatched_rows != services:
        FAIL("trust-jag", "%d joined service(s) plus %d unmatched do not add up to the "
                          "%d on the register — rows have been lost between the parse "
                          "and the join." % (joined_rows, unmatched_rows, services))

def check_npm_finder(doc, fwdoc):
    """NPM Finder (data/npm-finder.json, scripts/refresh_npm_finder.py).

    Three things must hold, or a member sees a wrong route to a discount:
    every category joined to a framework is joined to a LIVE framework the Hub
    publishes, with the same dates (WARN only: other workflows write
    frameworks.json and must not be blocked by this file); no category carries a supplier list (which
    suppliers offer an NPM is not public, so the file must not claim to know);
    and the published counts agree with the rows.
    """
    if doc is None:
        WARN("npm-finder", "data/npm-finder.json is missing; the NPM Finder page shows its "
                           "unavailable message.")
        return
    cats = doc.get("categories") or []
    if len(cats) < 15:
        FAIL("npm-finder", "only %d NPM categories; the refresh guard should have refused "
                           "this. Do not publish a partial list." % len(cats))
    if doc.get("categoryCount") != len(cats):
        FAIL("npm-finder", "categoryCount %r does not match %d rows." % (doc.get("categoryCount"), len(cats)))
    matched = [c for c in cats if c.get("framework")]
    if doc.get("matchedCount") != len(matched):
        FAIL("npm-finder", "matchedCount %r does not match %d matched rows."
             % (doc.get("matchedCount"), len(matched)))
    live = {f.get("name"): f for f in (fwdoc or {}).get("frameworks", []) if f.get("name")}
    for c in cats:
        if "suppliers" in c or "suppliers" in (c.get("framework") or {}):
            FAIL("npm-finder", "%s carries a supplier list. Which suppliers offer an NPM is "
                               "behind NHS Supply Chain's login; the Finder must not claim it."
                 % c.get("category"))
        fw = c.get("framework")
        if not fw:
            continue
        ref = live.get(fw.get("name"))
        # WARN, not FAIL: data/frameworks.json has five other writers, and a
        # framework expiring there must never block their publish. The weekly
        # refresh re-joins and clears the warning.
        if ref is None:
            WARN("npm-finder", "%s is joined to '%s', which is not a live framework in "
                               "data/frameworks.json. Re-run scripts/refresh_npm_finder.py."
                 % (c.get("category"), fw.get("name")))
        elif (ref.get("starts"), ref.get("ends")) != (fw.get("starts"), fw.get("ends")):
            WARN("npm-finder", "%s shows framework dates %s to %s but data/frameworks.json says "
                               "%s to %s. Re-run scripts/refresh_npm_finder.py."
                 % (c.get("category"), fw.get("starts"), fw.get("ends"),
                    ref.get("starts"), ref.get("ends")))


def check_board_papers(doc, name):
    """Every published board paper item has passed the quote-on-page check
    (scripts/board_papers.py verify) and carries what the Hub prints about it."""
    if not doc:
        FAIL("board-papers", "data/%s is missing." % name)
        return
    for n, it in enumerate(doc.get("items") or []):
        missing = [k for k in ("board", "meetingDate", "paperTitle", "paperUrl",
                               "page", "headline", "quote", "verifiedOn")
                   if not it.get(k)]
        if name.startswith("trust-") and not it.get("odsCode"):
            missing.append("odsCode")
        if missing:
            FAIL("board-papers", "%s item %d (%s) lacks %s. Run "
                 "scripts/board_papers.py verify; never add verifiedOn by hand."
                 % (name, n, str(it.get("headline"))[:60], ", ".join(missing)))


def check_icb_watch(doc, today_iso=None):
    today_iso = today_iso or today().isoformat()
    if doc is None:
        FAIL("icb-watch", "data/icb-watch.json is missing — the structure page's ICB watch and "
                          "the Live Desk's ICB rows have nothing to read.")
        return
    icbs = doc.get("icbs") or []
    codes = [i.get("code") for i in icbs]
    if set(codes) != ICB_CODES:
        extra = sorted(set(codes) - ICB_CODES)
        gone = sorted(ICB_CODES - set(codes))
        FAIL("icb-watch", "the live ICB list from ODS no longer matches the 36 in ICB_CODES "
                          "(new: %s; missing: %s). If a merger round has landed, update ICB_CODES "
                          "here, ICB in scripts/refresh_trusts.py and the structure page together; "
                          "never publish a count nobody reconciled." % (extra or "none", gone or "none"))
    if doc.get("count") != len(icbs):
        FAIL("icb-watch", "count says %r but %d ICBs are listed." % (doc.get("count"), len(icbs)))
    for c in doc.get("clusters") or []:
        if len(c) < 2 or not set(c) <= set(codes):
            FAIL("icb-watch", "cluster %r names an ICB that is not live, or has one member." % (c,))
    gen = doc.get("generated") or ""
    if gen > today_iso:
        FAIL("icb-watch", "generated date %s is in the future." % gen)
    elif gen and (as_date(gen) and (as_date(today_iso) - as_date(gen)).days > 10):
        WARN("icb-watch", "data/icb-watch.json was last refreshed %s — icb-watch.yml may have "
                          "stopped running." % gen)
    for label, when in (("NHS England's list of ICB leaders", doc.get("leadersCheckedOn")),
                        ("NHS England's merger statement",
                         (doc.get("nationalStatement") or {}).get("checkedOn"))):
        if when and as_date(when) and (as_date(today_iso) - as_date(when)).days > 10:
            WARN("icb-watch", "%s was last read %s; the refresh has been keeping the stored "
                              "copy (sourceErrors: %s)." % (label, when, doc.get("sourceErrors")))
    st = doc.get("nationalStatement") or {}
    if not str(st.get("url", "")).startswith("https://www.england.nhs.uk/") or not st.get("text"):
        FAIL("icb-watch", "the national merger statement has no NHS England source or no text.")
    for i in icbs:
        who = i.get("name") or i.get("code")
        for l in i.get("leaders") or []:
            if l.get("name") and not str(i.get("leadersSource", "")).startswith("https://"):
                FAIL("icb-watch", "%s: %s is named with no https source." % (who, l["name"]))
        for e in i.get("execs") or []:
            if not e.get("name") or not e.get("title"):
                FAIL("icb-watch", "%s: an executive entry has no name or no title." % who)
            if not str(e.get("url", "")).startswith("https://"):
                FAIL("icb-watch", "%s: %r is named as %r with no https source."
                     % (who, e.get("name"), e.get("title")))
        dated = (i.get("digital") or {}).get("dated")
        if dated:
            # A dated digital lead (Lou, 21/10/2026) is shown starred with its
            # document and date; it must say where and when it was read, and an
            # ICB with a current named lead never also carries a dated one.
            if (i.get("digital") or {}).get("published") is True:
                FAIL("icb-watch", "%s publishes a current digital lead but also carries a dated "
                                  "one; only the current one may show." % who)
            if not str(dated.get("source", "")).startswith("https://") or not dated.get("document"):
                FAIL("icb-watch", "%s: dated digital lead %r has no https source or no document "
                                  "name." % (who, dated.get("name")))
            dd = str(dated.get("docDate") or "")
            if not as_date(dd) or dd < "2022-01-01" or dd > today_iso:
                FAIL("icb-watch", "%s: dated digital lead %r has document date %r; it must be a "
                                  "real date from 2022 onwards." % (who, dated.get("name"), dd))
            if not dated.get("name") or not dated.get("title") or not dated.get("verifiedOn"):
                FAIL("icb-watch", "%s: dated digital lead has no name, title or verifiedOn." % who)
    for ev in doc.get("events") or []:
        tag = (ev.get("headline") or "")[:70]
        if ev.get("kind") not in ICB_EVENT_KINDS:
            FAIL("icb-watch", "event %r has unknown kind %r." % (tag, ev.get("kind")))
        if ev.get("icb") is not None and ev.get("icb") not in ICB_CODES:
            FAIL("icb-watch", "event %r is about ICB %r, which is not live." % (tag, ev.get("icb")))
        if not ev.get("date") or ev["date"] > today_iso:
            FAIL("icb-watch", "event %r has no date or a future date (%r)." % (tag, ev.get("date")))
        srcs = ev.get("sources") or []
        if not srcs or not all(str(u).startswith("https://") for u in srcs):
            FAIL("icb-watch", "event %r carries no https source. A claim about an ICB's "
                              "leadership or structure must be traceable to where it was read."
                              % tag)
        if not ev.get("headline") or not ev.get("detail"):
            FAIL("icb-watch", "event %r has no headline or no detail." % tag)
        if ev.get("kind") == "curated" and not ev.get("verifiedOn"):
            FAIL("icb-watch", "curated event %r has no verifiedOn date — nobody has recorded "
                              "reading its source." % tag)
        if ev.get("kind") == "leadership" and " (was " not in ev.get("headline", "") \
                and "Previously listed" not in ev.get("detail", ""):
            FAIL("icb-watch", "leadership event %r does not say what it replaced. A change is "
                              "only publishable against a stored earlier observation." % tag)


# --------------------------------------------------------------------------
# 4. CONSENT GATE — personal data may not outrun its own privacy notice
# --------------------------------------------------------------------------
def check_privacy(contact_count, retention_months, offline):
    if not contact_count:
        return
    if offline:
        WARN("privacy", "skipped the live privacy-notice check (--offline). Do not push on this.")
        return
    try:
        html = urlopen(Request(PRIVACY_URL, headers=UA), timeout=30).read().decode("utf-8", "replace")
    except Exception as e:
        FAIL("privacy", "could not read %s (%s). %d named people are in this repo and the gate "
                        "cannot confirm their privacy notice is live — treat as a failure, not a "
                        "network blip." % (PRIVACY_URL, e, contact_count))
        return
    if PRIVACY_MARKER not in html:
        FAIL("privacy", "%d named NHS contacts are about to be published, but the live privacy "
                        "notice has no %r section. Article 14 information must be up BEFORE the "
                        "data is." % (contact_count, PRIVACY_MARKER))
        return
    if retention_months:
        if not re.search(r"more than\s+%d\s+months" % retention_months, html):
            FAIL("privacy", "the code enforces %d-month retention but the published privacy notice "
                            "does not state that figure. The promise and the behaviour must match."
                            % retention_months)


# --------------------------------------------------------------------------
# 5. JAVASCRIPT
# --------------------------------------------------------------------------
JSC = "/System/Library/Frameworks/JavaScriptCore.framework/Versions/A/Helpers/jsc"

def check_js():
    runner = None
    if shutil.which("node"):
        runner = "node"
    elif os.path.exists(JSC):
        runner = "jsc"
    if not runner:
        WARN("js", "no JavaScript engine available — app/*.js not syntax-checked.")
        return
    for fn in sorted(os.listdir("app")):
        if not fn.endswith(".js"):
            continue
        path = os.path.join("app", fn)
        if runner == "node":
            r = subprocess.run(["node", "--check", path], capture_output=True, text=True, timeout=60)
            ok, err = r.returncode == 0, (r.stderr or "").strip().split("\n")[0]
        else:
            script = ("try{new Function(read(%r));print('OK');}"
                      "catch(e){print('ERR '+e);}" % os.path.abspath(path))
            # A PRIVATE temp file, per check, always cleaned up.
            #
            # This used to be a hardcoded "/tmp/_verify_js.js". Two runs at the
            # same moment overwrote each other's script, and whichever process
            # got there second handed jsc a half-written or foreign file — which
            # comes back as a SYNTAX ERROR against whatever app/*.js was being
            # checked at the time. That is a FALSE FAIL, and a false FAIL blocks
            # a push: the refresh workflows commit unattended, so the data simply
            # stops moving and the reason on screen is a parse error in a file
            # that parses perfectly.
            #
            # Not theoretical. On 05/08/2026 a clean clone reported
            # app/supplier-search.js and app/whos-who.js as not parsing, while a
            # second run seconds later passed; a Claude session was running
            # verify.py concurrently. Concurrent runs are now the norm here — CI,
            # the pre-push hook, two refresh workflows, and more than one session.
            fd, tmp = tempfile.mkstemp(prefix="verify_js_", suffix=".js")
            try:
                with os.fdopen(fd, "w") as f:
                    f.write(script)
                r = subprocess.run([JSC, tmp], capture_output=True, text=True, timeout=60)
            finally:
                try:
                    os.unlink(tmp)
                except OSError:
                    pass
            out = (r.stdout or "").strip()
            ok, err = out.startswith("OK"), out
        if not ok:
            FAIL("js", "%s does not parse (%s). This breaks the entire Med Sales Tools page, "
                       "not one panel." % (path, err))


# --------------------------------------------------------------------------
# 4b. SPECIALITY NEWS FRESHNESS
# --------------------------------------------------------------------------
# Added 15/09/2026, the same day the whole speciality-news mechanism was
# built, specifically so the class of bug that prompted it can't recur
# silently. The original problem was never a crash — it was a scheduled
# publisher that quietly stopped existing (cloud-pipeline's own
# publish_speciality.py, referenced in that repo's comments and tests, but
# never actually built). Nothing failed loudly, so nobody noticed for a
# month. This check is the guard against the same shape of failure here: if
# .github/workflows/speciality-news.yml stops firing, or starts failing
# before it writes anything, every data/speciality-news/<slug>.json file
# just sits there with an ageing generatedAt timestamp and this WARNs on
# every subsequent verify.py run — CI, hooks/pre-push, every session that
# lands work here — until someone looks. It WARNs rather than FAILs: a data
# file going stale should be visible, but must never block an unrelated
# push to this repo (root rule 12's "publish nothing rather than something
# thin" is about content, not about refusing everyone else's work over a
# feed this repo doesn't itself control the uptime of).
STALE_NEWS_AFTER_DAYS = 5   # daily cadence + generous room for a missed run or two


def check_speciality_news_freshness():
    d = os.path.join(DATA, "speciality-news")
    if not os.path.isdir(d):
        return   # nothing built yet — not this check's job to demand it exists
    now = datetime.datetime.now(datetime.timezone.utc)
    stale = []
    unparsed = []
    for fn in sorted(os.listdir(d)):
        if not fn.endswith(".json"):
            continue
        path = os.path.join(d, fn)
        try:
            with open(path, encoding="utf-8") as fh:
                doc = json.load(fh)
            gen = doc.get("generatedAt")
            dt = datetime.datetime.strptime(gen, "%Y-%m-%dT%H:%M:%SZ").replace(tzinfo=datetime.timezone.utc)
        except (OSError, ValueError, TypeError, json.JSONDecodeError):
            unparsed.append(fn)
            continue
        age_days = (now - dt).total_seconds() / 86400
        if age_days > STALE_NEWS_AFTER_DAYS:
            stale.append((fn, round(age_days, 1)))
    if unparsed:
        WARN("speciality-news", "%d speciality-news file(s) have no readable generatedAt timestamp "
                                "(build_speciality_news.py always writes one — check the file wasn't "
                                "hand-edited or truncated): %s" % (len(unparsed), ", ".join(unparsed)))
    if stale:
        WARN("speciality-news", "%d speciality-news file(s) are more than %d days old — the daily "
                                "speciality-news.yml workflow has likely stopped firing or failing "
                                "silently before it writes anything; this is exactly the class of bug "
                                "root-caused 15/09/2026: %s"
             % (len(stale), STALE_NEWS_AFTER_DAYS,
                ", ".join("%s (%sd)" % (fn, age) for fn, age in stale[:8])
                + (" ..." if len(stale) > 8 else "")))


# --------------------------------------------------------------------------
# 5b. TRUST PRESSURES
# --------------------------------------------------------------------------
def check_trust_pressures(doc, trust_codes):
    """The published figures behind every trust's Meeting Prep profile.

    This file is a COPY of someone else's numbers — NHS England's RTT return,
    the CQC's ratings, UKHSA's C. difficile counts — put in front of a rep who
    will quote them to the trust that produced them. Two ways that goes wrong,
    and both are checked here rather than trusted:

    1. A number that cannot be true. A percentage over 100, a median wait of
       900 weeks, an oversight segment of 7 — each means the upstream column
       moved and we copied the wrong one. The rep finds out in the meeting.
    2. A number with no period on it. "52,000 waiting" is not a fact without
       the month it describes; RTT is monthly and a figure quoted a year late
       is simply wrong. So every period must be present and every source must
       carry a resolvable URL, because root rule 12 says a figure without its
       source does not get published.

    Codes are checked against the trust map for the same reason the contacts
    check is: a figure filed against a trust that does not exist is a figure
    attached to nothing.
    """
    if not doc:
        return                                  # optional file — absence is not a failure
    trusts = doc.get("trusts") or {}
    if len(trusts) < 120:
        FAIL("pressures", "only %d trusts carry published figures (expected ~148). A shrunken "
                          "snapshot means the upstream fetch failed — rebuild with "
                          "scripts/build_trust_pressures.py rather than publishing a gap."
                          % len(trusts))

    for key in ("rtt", "cqc", "neverEvents", "cdiff", "eric"):
        if not (doc.get("periods") or {}).get(key):
            FAIL("pressures", "no period recorded for the %s figures. A trust-level number "
                              "without the period it covers cannot be quoted safely." % key)
    for name, src in (doc.get("sources") or {}).items():
        if not str(src.get("url", "")).startswith("http"):
            FAIL("pressures", "source '%s' has no URL. Every figure a member reads must link "
                              "to the publisher that issued it." % name)

    # Ranges that would have to be a mis-read column, not a real trust.
    BOUNDS = {"pct18": (0, 100), "med": (0, 200), "seg": (1, 4),
              "wl": (0, 5_000_000), "ne": (0, 100), "cdi": (0, 5000)}
    unknown = []
    for code, t in trusts.items():
        if trust_codes and code not in trust_codes:
            unknown.append(code)
        for field, (lo, hi) in BOUNDS.items():
            v = t.get(field)
            if v is None:
                continue
            if not isinstance(v, (int, float)) or v < lo or v > hi:
                FAIL("pressures", "%s (%s) has %s=%r, outside the possible range %s-%s. The "
                                  "upstream column has almost certainly moved — do not publish "
                                  "it." % (t.get("name", code), code, field, v, lo, hi))
        for sp, wks in (t.get("spec") or {}).items():
            if not isinstance(wks, (int, float)) or wks < 0 or wks > 200:
                FAIL("pressures", "%s: median wait for %s is %r weeks, which cannot be right."
                                  % (t.get("name", code), sp, wks))
    if unknown:
        FAIL("pressures", "%d ODS codes carry figures but are not in the trust map (%s). A "
                          "figure filed against a trust that does not exist is attached to "
                          "nothing." % (len(unknown), ", ".join(sorted(unknown)[:8])))

    # STALENESS. This file cannot refresh itself in CI — it is built from the
    # PRIVATE pipeline repo, which this repo's Actions runner has no credential
    # for — so the only thing standing between a member and a year-old waiting
    # list is somebody remembering to rebuild it. Make the gate remember
    # instead: WARN at six weeks (RTT is monthly, so one missed cycle), FAIL at
    # twelve. Fix: python3 scripts/build_trust_pressures.py
    try:
        stamped = datetime.datetime.strptime(doc.get("asOf", ""), "%d/%m/%Y").date()
        days = (datetime.date.today() - stamped).days
    except Exception:
        FAIL("pressures", "no readable asOf date (got %r). Figures with no date on them "
                          "cannot be published." % doc.get("asOf"))
        return
    if days > 84:
        FAIL("pressures", "the published figures were last rebuilt %d days ago (%s). RTT is a "
                          "monthly return — this is at least two cycles behind and members "
                          "would be quoting it as current. Run: python3 "
                          "scripts/build_trust_pressures.py" % (days, doc.get("asOf")))
    elif days > 42:
        WARN("pressures", "the published figures were last rebuilt %d days ago (%s). Rebuild "
                          "before the next push: python3 scripts/build_trust_pressures.py"
                          % (days, doc.get("asOf")))


def check_prep_speciality_units(prep, pressures):
    """A speciality wait in a Meeting Prep profile must be in weeks, never a percentage.

    Found 30/09/2026: thirteen trust profiles printed NHS England's median wait by
    treatment function (weeks) with a "%" sign and a label naming another measure
    ("21.5% within 18 weeks", "percentage of the total waiting list", "52-week breach
    rates"). Every number was the trust's own speciality MEDIAN in weeks for June or
    July 2026. Two profiles then read the shortest waits as the worst. The Hub holds no
    per-speciality percentage at all: trust-pressures.json carries speciality figures
    as median weeks only (fieldMeanings.spec), so a percentage attached to a treatment
    function has no source in this repo and cannot be published.

    The one percentage allowed beside a treatment function is the trust's own
    whole-trust "% within 18 weeks" (a single-speciality trust says "all under Trauma &
    Orthopaedics, with 97.0% seen within 18 weeks"), checked against trust-pressures.
    Fix: scripts/fix_speciality_wait_units.py shows the corrected wording pattern.
    """
    if not prep:
        return
    fns = (r"Trauma (?:&|and) Orthopaedics|Orthopaedics|Ophthalmology|\bENT\b|Ear,? Nose"
           r"|Urology|Cardiology|Gynaecology|General Surgery|Dermatology")
    rx = re.compile(r"(?:%s)[^.;%%\d]{0,40}?(\d{1,3}(?:\.\d)?)\s?%%" % fns, re.I)
    ptr = (pressures or {}).get("trusts") or {}
    bad = []
    for t in prep.get("trusts") or []:
        code = t.get("code")
        whole = (ptr.get(code) or {}).get("pct18")
        for field in ("context", "news", "structure"):
            txt = t.get(field)
            if not isinstance(txt, str):
                continue
            for m in rx.finditer(txt):
                v = float(m.group(1))
                if whole is not None and abs(v - whole) <= 0.05:
                    continue
                bad.append("%s %s: %r" % (code, field, m.group(0)[:70]))
    if bad:
        FAIL("prep-units", "SPECIALITY WAIT AS %%: %d speciality figure(s) in Meeting Prep "
                           "profiles carry a percentage (%s). The Hub's speciality figures are "
                           "NHS England RTT median waits in WEEKS; there is no per-speciality "
                           "percentage in trust-pressures.json to source one from. State the "
                           "figure as 'N weeks (median wait by treatment function, NHS England "
                           "RTT, <month>)'." % (len(bad), "; ".join(bad[:6])))


# --------------------------------------------------------------------------
# 5b. PERSONAL-DATA REINTRODUCTION GUARD
# --------------------------------------------------------------------------
def check_no_personal_data_reintroduction():
    """data/trust-contacts.json and data/people-moves.json hold real named NHS
    staff and their work emails. They were committed here by accident on
    24/07/2026 (swept in by a `git add -A` before anyone decided they should
    be public) and were world-readable for three weeks before the 17/08/2026
    fix moved them to the private repo msh-hub-private, served to members
    only through the authenticated gate (see 'Process flows for all
    brands/hub-data-gate.md'). This repo's .gitignore blocks a routine
    `git add -A` from picking them up again, but that is a soft guard — an
    explicit `git add -f`, or a future edit that drops the two .gitignore
    lines, would not be caught by it. This is the hard guard: it fails the
    push outright if either file is tracked by git at all, however it got
    there. Deliberately checks `git ls-files` (what's actually tracked), not
    disk presence — test_verify.py's synthetic fixture writes a stand-in copy
    to disk for the duration of a run and must not trip this."""
    tracked = subprocess.run(
        ["git", "ls-files", "--", "data/trust-contacts.json", "data/people-moves.json"],
        cwd=REPO_DIR, capture_output=True, text=True, timeout=30,
    ).stdout.split()
    if tracked:
        FAIL("privacy-reintroduction",
             "%s tracked in this PUBLIC repo. Real NHS staff names and work "
             "emails must live only in msh-hub-private. This is the "
             "24/07/2026 class of error recurring — do not commit, do not "
             "override: `git rm --cached %s`, confirm the two lines are "
             "still in .gitignore, and re-run this gate."
             % (", ".join(sorted(tracked)), " ".join(sorted(tracked))))


# --------------------------------------------------------------------------
# 5c. NO NAMED INDIVIDUAL'S CONTACT DETAILS IN THE PUBLIC FILES
# --------------------------------------------------------------------------
def check_no_person_contact_details():
    """Added 29/09/2026. The two-file guard above catches the files that were
    published by accident; it does not catch the same class of data arriving
    a sentence at a time. An independent review that day found 92 distinct
    person-shaped work emails (NHS buyers, NHS Supply Chain category managers,
    tender site-visit contacts, one supplier employee) and their direct lines
    across eleven data files, copied verbatim from tender descriptions, ICC
    support-document text, supplier page snippets and trust profiles. Lou's
    rule the same day: no personal data in the public repo.

    Every generator now passes its text through scripts/redact_personal.py.
    This is the gate behind that: any tracked JSON under data/ or state/ that
    still carries a person-shaped address (first.last, f.last or a bare first
    name at any domain — see is_person_email for the exact rule; generic role
    mailboxes like procurement@ or NEY.Maintenance@ are allowed) fails the
    push. Fix the generator, never the gate."""
    sys.path.insert(0, os.path.join(REPO_DIR, "scripts"))
    try:
        from redact_personal import find_person_emails, unattributed_person_emails
    except Exception as e:  # pragma: no cover
        FAIL("personal-contact", "cannot import scripts/redact_personal.py (%s) — the gate "
                                 "cannot confirm no named individual's address is about to "
                                 "be published." % e)
        return
    tracked = subprocess.run(
        ["git", "ls-files", "--", "data/*.json", "state/*.json"],
        cwd=REPO_DIR, capture_output=True, text=True, timeout=30,
    ).stdout.split()
    for rel in tracked:
        try:
            with open(os.path.join(REPO_DIR, rel), encoding="utf-8", errors="replace") as fh:
                raw = fh.read()
        except OSError:
            continue
        # 14/10/2026 (Lou): an email the publishing organisation itself made
        # public may stay, if its field carries redact_personal.published_note()
        # (publisher named + data protection statement). Only unattributed
        # addresses fail.
        try:
            hits = unattributed_person_emails(json.loads(raw))
        except ValueError:
            hits = find_person_emails(raw)
        if hits:
            FAIL("personal-contact",
                 "%s carries %d person-shaped email address(es) (%s%s) with no "
                 "'published by' note. This repo is public: a named individual's email "
                 "goes in only when the organisation that published it is named beside it. "
                 "Pass the text through scripts/redact_personal.py redact_text(..., "
                 "published_by=<organisation>) in the generator that wrote this file, or "
                 "without published_by to withhold it, then regenerate."
                 % (rel, len(hits), ", ".join(hits[:4]), ", …" if len(hits) > 4 else ""))


# --------------------------------------------------------------------------
# 5c. MHRA DRUG SAFETY UPDATES and DRUG TARIFF PART VIIIA (added 29/09/2026)
# --------------------------------------------------------------------------
# Two speciality-panel sources, each with one writer: scripts/refresh_mhra_dsu.py
# (.github/workflows/mhra-dsu.yml) and scripts/refresh_drug_tariff_part_viiia.py
# (.github/workflows/drug-tariff.yml). Both optional: an absent file is a no-op.
#
# The DSU check RE-DERIVES every row's specialities from
# config/mhra-dsu-speciality-map.json with the writer's own map_facets(), so the
# table and the data cannot drift, and a speciality can only ever come from
# GOV.UK's own facet, never from a guess. Every target must be a real panel.
DSU_URL_PREFIX = "https://www.gov.uk/drug-safety-update/"
DSU_MAP = os.path.join("config", "mhra-dsu-speciality-map.json")
VIIIA_SCHEMA = ["medicine", "packSize", "unit", "category", "price", "vmpSnomed"]
VIIIA_CATEGORIES = {"A", "C", "H", "M"}
VIIIA_MIN_ROWS = 3000   # NHSBSA's file has run ~3,530 rows in 2026


def _panel_slugs():
    d = os.path.join(DATA, "speciality-panels")
    if not os.path.isdir(d):
        return set()
    return {fn[:-5] for fn in os.listdir(d) if fn.endswith(".json")}


def check_mhra_dsu(doc):
    if doc is None:
        return
    sys.path.insert(0, os.path.join(REPO_DIR, "scripts"))
    try:
        from refresh_mhra_dsu import map_facets, validate_map
        # The table is code, not data: read the checked copy if one is present
        # (test_verify.py's --root copy), otherwise the repo's own.
        path = DSU_MAP if os.path.exists(DSU_MAP) else os.path.join(REPO_DIR, DSU_MAP)
        with open(path, encoding="utf-8") as fh:
            table = json.load(fh)["facets"]
    except Exception as exc:
        FAIL("mhra-dsu", "cannot load the writer's mapping rule or %s (%s), so no "
                         "speciality on data/mhra-dsu.json can be re-derived." % (DSU_MAP, exc))
        return
    slugs = _panel_slugs()
    for e in validate_map(table, sorted(slugs)):
        FAIL("mhra-dsu", "mapping table: %s" % e)
    rows = doc.get("updates") or []
    counts = doc.get("counts") or {}
    if counts.get("updates") != len(rows):
        FAIL("mhra-dsu", "counts.updates is %r but the file holds %d rows"
             % (counts.get("updates"), len(rows)))
    if not (doc.get("coverage") or {}).get("complete"):
        FAIL("mhra-dsu", "coverage.complete is not true: a partial walk of GOV.UK's index "
                         "must not publish (the writer refuses; this file was not written by it)")
    seen, by_spec, bad = set(), {}, []
    t = today().isoformat()
    for r in rows:
        url = r.get("url") or ""
        if not url.startswith(DSU_URL_PREFIX):
            bad.append("url not a GOV.UK Drug Safety Update: %r" % url)
        if url in seen:
            bad.append("duplicate row %s" % url)
        seen.add(url)
        if not (r.get("title") or "").strip():
            bad.append("no title: %s" % url)
        pub = r.get("published") or ""
        if not re.match(r"^\d{4}-\d{2}-\d{2}$", pub) or pub > t:
            bad.append("published %r is not a real past date: %s" % (pub, url))
        want = sorted(map_facets(r.get("therapeuticAreas") or [], table)[0])
        if r.get("specialities") != want:
            bad.append("%s carries specialities %s but its GOV.UK facets map to %s"
                       % (url, r.get("specialities"), want))
        for s_ in r.get("specialities") or []:
            by_spec[s_] = by_spec.get(s_, 0) + 1
            if s_ not in slugs:
                bad.append("%s tagged %r, which has no speciality panel" % (url, s_))
    for b in bad[:10]:
        FAIL("mhra-dsu", b)
    if len(bad) > 10:
        FAIL("mhra-dsu", "... and %d more row problem(s)" % (len(bad) - 10))
    stated = {k: v for k, v in (counts.get("bySpeciality") or {}).items() if v}
    if stated != by_spec:
        FAIL("mhra-dsu", "counts.bySpeciality does not equal the rows")


def check_framework_dates_in_panels():
    """One framework, one expiry date, and no unnamed expiry dates (16/10/2026).

    Hub page 2802's calendar note gave the compression framework's expiry as
    "February 2028" and, two sentences on, an unnamed "confirmed 26 Feb 2027
    expiry" that belongs to the IC/IR framework. Nothing flagged it. The rules
    live in scripts/framework_date_guard.py; this runs them over the prose of
    every speciality panel. Live-page text is checked with
    `python3 scripts/framework_date_guard.py <file.html>` before publishing."""
    import glob
    import importlib.util
    spec = importlib.util.spec_from_file_location(
        "framework_date_guard", os.path.join("scripts", "framework_date_guard.py"))
    guard = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(guard)
    fws = guard.load_frameworks()

    def strings(o):
        if isinstance(o, str):
            yield o
        elif isinstance(o, dict):
            for v in o.values():
                yield from strings(v)
        elif isinstance(o, list):
            for v in o:
                yield from strings(v)

    for path in sorted(glob.glob(os.path.join("data", "speciality-panels", "*.json"))):
        with open(path, encoding="utf-8") as f:
            doc = json.load(f)
        for text in strings(doc):
            for problem in guard.check_text("<p>" + text + "</p>", fws):
                FAIL("framework-dates", "%s: %s" % (os.path.basename(path), problem))


def check_drug_tariff_viiia(doc):
    if doc is None:
        return
    if doc.get("schema") != VIIIA_SCHEMA:
        FAIL("tariff-viiia", "schema drifted: %r" % doc.get("schema"))
        return
    rows = doc.get("rows") or []
    if doc.get("rowCount") != len(rows):
        FAIL("tariff-viiia", "rowCount %r does not match %d rows" % (doc.get("rowCount"), len(rows)))
    if len(rows) < VIIIA_MIN_ROWS:
        FAIL("tariff-viiia", "%d rows is implausibly low for Part VIIIA (floor %d)"
             % (len(rows), VIIIA_MIN_ROWS))
    em = doc.get("effectiveMonth") or ""
    nxt = today().replace(day=1) + datetime.timedelta(days=32)
    if not re.match(r"^\d{4}-\d{2}$", em) or em > nxt.strftime("%Y-%m"):
        FAIL("tariff-viiia", "effectiveMonth %r is not a real month at or before next month" % em)
    if not (doc.get("source") or "").startswith("https://www.nhsbsa.nhs.uk/"):
        FAIL("tariff-viiia", "source %r is not an NHSBSA file" % doc.get("source"))
    cats, bad = {}, 0
    for r in rows:
        if (len(r) != len(VIIIA_SCHEMA) or r[3] not in VIIIA_CATEGORIES
                or not isinstance(r[4], int) or isinstance(r[4], bool) or r[4] <= 0
                or not str(r[0]).strip()):
            bad += 1
            continue
        cats[r[3]] = cats.get(r[3], 0) + 1
    if bad:
        FAIL("tariff-viiia", "%d row(s) with a bad shape, category, price or name" % bad)
    stated = {k: v for k, v in (doc.get("categoryCounts") or {}).items() if v}
    if stated != cats:
        FAIL("tariff-viiia", "categoryCounts %r does not equal the rows %r" % (stated, cats))


# --------------------------------------------------------------------------
# 6. SHRINK GUARD
# --------------------------------------------------------------------------
def check_shrink():
    for path, count in (("data/trust-map.json", lambda d: len(d.get("trusts", []))),
                        ("data/trust-pressures.json",
                         lambda d: len(d.get("trusts", {}))),
                        ("data/trust-contacts.json",
                         lambda d: sum(len(v) for v in d.get("trusts", {}).values())),
                        ("data/mhra-dsu.json", lambda d: len(d.get("updates", []))),
                        ("data/drug-tariff-part-viiia.json", lambda d: len(d.get("rows", [])))):
        if not os.path.exists(path):
            continue
        old = committed(path)
        if not old:
            continue
        with open(path) as f:
            new = json.load(f)
        o, n = count(old), count(new)
        if o and n < o * 0.9:
            FAIL("shrink", "%s drops from %d to %d (-%.0f%%). Say why in the commit message and "
                           "override deliberately, or find out what broke."
                           % (path, o, n, (1 - n / o) * 100))


# --------------------------------------------------------------------------
# 6b. PRODUCT TYPES — data/product-types.json is the ONE product-type taxonomy
# --------------------------------------------------------------------------
# Added 07/09/2026 (Stage 4 of the data-architecture build). The taxonomy that
# decides whether two products are "the same kind of thing" — used both by
# cloud-pipeline/sdt_match.py's Supply Disruption Tracker alternatives (Python)
# and by app/comparison.js's Compare tool (browser, served straight to members)
# — was implemented TWICE and had silently drifted: sdt_match.py was rewritten
# 04/09/2026 (167 entries, +20 categories: theatre caps, PPE, continence,
# nutrition), but comparison.js still carried its own literal copy of the
# PRE-rewrite 147-entry list, word for word. A member comparing two continence
# or theatre-cap products on the live Compare tool got no match where the
# Tracker would — live functional drift with no gate to catch it.
#
# data/product-types.json is now the single source of truth both sides read.
# This check enforces two things: the file itself never silently shrinks
# against what is committed (the exact failure mode above), and comparison.js
# is still actually FETCHING it rather than reverting to its own separately-
# maintained literal — which is how the original drift happened in the first
# place. A baked-in fallback literal is fine (it is what keeps the tool alive
# if the fetch itself fails) but it must stay byte-for-byte in step with the
# authoritative file; if it has drifted, someone is hand-maintaining it again
# instead of editing data/product-types.json, and that is the bug recurring.
def check_product_types(pt):
    if not pt:
        FAIL("product-types", "data/product-types.json is missing. comparison.js's fetch of it "
                              "has nothing to load and falls back to its own baked-in TYPES "
                              "literal — the exact drift this file exists to close.")
        return
    types = pt.get("types")
    if not isinstance(types, list) or not types:
        FAIL("product-types", "data/product-types.json has no non-empty `types` array.")
        types = []
    else:
        if len(set(types)) != len(types):
            dupes = sorted({t for t in types if types.count(t) > 1})
            FAIL("product-types", "data/product-types.json's `types` carries duplicate entries: "
                                  "%s" % ", ".join(dupes[:8]))
    if not isinstance(pt.get("generic_type_override"), dict) or not pt.get("generic_type_override"):
        FAIL("product-types", "data/product-types.json has no non-empty `generic_type_override` map "
                              "— sdt_match.py's GENERIC_TYPE_OVERRIDE has no single source without it.")
    if not isinstance(pt.get("cannula_disqualifiers"), list) or not pt.get("cannula_disqualifiers"):
        FAIL("product-types", "data/product-types.json has no non-empty `cannula_disqualifiers` list.")
    if not isinstance(pt.get("_meta"), dict) or not pt["_meta"].get("warning"):
        FAIL("product-types", "data/product-types.json has no `_meta.warning` — this file changes "
                              "live member-facing matching on both the Tracker and the Compare "
                              "tool the moment it's edited, and that has to be stated inline, not "
                              "remembered.")

    old = committed("data/product-types.json")
    if old and types:
        old_types = set(old.get("types") or [])
        lost = old_types - set(types)
        if lost:
            FAIL("product-types", "data/product-types.json lost %d entries versus the committed "
                                  "version: %s. Removing a product type silently loses matches "
                                  "members were getting before — say why in the commit message "
                                  "or restore them." % (len(lost), ", ".join(sorted(lost)[:10])))

    try:
        js_src = open(os.path.join("app", "comparison.js")).read()
    except Exception as exc:
        FAIL("product-types", "could not read app/comparison.js (%s) — cannot check it still "
                              "fetches data/product-types.json instead of carrying its own copy "
                              "of the taxonomy." % exc)
        return
    src = _js_scan(js_src)[0]
    if "data/product-types.json" not in src:
        FAIL("product-types", "app/comparison.js no longer fetches data/product-types.json. The "
                              "tool is back to a hardcoded, separately-maintained TYPES list with "
                              "no way to stay in step with cloud-pipeline/sdt_match.py — this is "
                              "the exact drift data/product-types.json was built to close.")
        return
    # The baked-in fallback is expected (it is what keeps the tool alive if the
    # fetch fails) — but if it has drifted from the authoritative file, someone
    # is maintaining a separate copy of the taxonomy by hand again.
    m = re.search(r"var\s+TYPES\s*=\s*\[(.*?)\]\s*;", src)
    if m and types:
        js_types = re.findall(r"'((?:[^'\\]|\\.)*)'", m.group(1))
        if js_types and set(js_types) != set(types):
            missing = set(types) - set(js_types)
            extra = set(js_types) - set(types)
            detail = []
            if missing:
                detail.append("missing from the JS fallback: %s" % ", ".join(sorted(missing)[:8]))
            if extra:
                detail.append("only in the JS fallback, not in the authoritative file: %s"
                              % ", ".join(sorted(extra)[:8]))
            FAIL("product-types", "app/comparison.js's baked-in TYPES fallback has drifted from "
                                  "data/product-types.json (%s). Edit data/product-types.json and "
                                  "keep the JS fallback literal a straight copy of its `types` "
                                  "array — do not maintain the fallback separately."
                                  % "; ".join(detail))


# --------------------------------------------------------------------------
# 7. COMPARE FEED — the Compare tab's live issues
# --------------------------------------------------------------------------
# Added 30/07/2026. Until today this gate did not look at compare-issues.json at
# all, which is why three false positives sat in front of paying members for over
# a week: gov.uk weekly round-up INDEX pages filed as though each were a single
# notice about a single product, plus a respiratory notice outside every tracked
# speciality. Deleting them by hand on 29/07 held for one night; the 30/07 refresh
# re-added them because nothing stopped it. These are the checks that would have.
COMPARE_ROUNDUP = re.compile(r"^\s*field safety notices\b", re.I)


def check_compare(store, suppress, comptab_js):
    if not store:
        WARN("compare", "data/compare-issues.json is missing — the Compare tab's live "
                        "issues panel will fall back to whatever is baked into comptab.js.")
        return
    specs = store.get("specialities") or {}
    if not specs:
        FAIL("compare", "compare-issues.json carries no specialities at all.")
        return

    seen_urls = {}
    total = 0
    for sp, blk in specs.items():
        for it in (blk or {}).get("issues", []) or []:
            total += 1
            url = (it.get("url") or "").strip()
            title = it.get("p") or ""

            # Every claim needs a source a reader can open. No exceptions.
            if not url:
                FAIL("compare", "%s: %r has no source URL. Nobody can check it, and the "
                                "dashboard keys your tick boxes on that URL." % (sp, title[:60]))
            elif not url.startswith("https://"):
                FAIL("compare", "%s: %r has a non-HTTPS source (%r)." % (sp, title[:60], url[:60]))
            else:
                key = url.rstrip("/")
                if key in seen_urls:
                    FAIL("compare", "the same notice is filed twice: %r appears under %s and %s."
                                    % (url[:70], seen_urls[key], sp))
                seen_urls[key] = sp

            # The incident check. An index of other people's notices is not a
            # notice: it names no product and never says what the fault was.
            # Citing a round-up as a SOURCE is fine — a person can open it and
            # read out the one notice that matters, which is what happened to the
            # 16-20 February page (now "Convatec EsteemBody ... ref 38578479").
            # What is not fine is an item still WEARING the round-up's title,
            # because then nobody has done that reading.
            curated = not it.get("autoDetected") or (it.get("use") or "").strip()
            if COMPARE_ROUNDUP.match(title):
                if curated:
                    WARN("compare", "%s: %r has been curated but still carries the round-up's "
                                    "title. Name the actual notice and product, as the Convatec "
                                    "EsteemBody entry does." % (sp, title[:70]))
                else:
                    FAIL("compare", "%s: %r is a gov.uk weekly ROUND-UP index page, not a notice "
                                    "about a product — it names no product and never says what "
                                    "the fault was. This is the 22/07-30/07 false-positive class. "
                                    "Automation must refuse these; extracting one notice from a "
                                    "round-up is a person's job." % (sp, title[:70]))

            # A judgement already made must not be silently undone by a re-run.
            if url.rstrip("/") in suppress and not (it.get("use") or "").strip():
                FAIL("compare", "%s: %r is on the suppression list but is back in the feed. "
                                "That is exactly what happened on 30/07/2026 — check "
                                "fetch_issues.py is reading data/suppressed-notices.json."
                                % (sp, title[:60]))

            if not (it.get("d") or "").strip():
                WARN("compare", "%s: %r carries no date label." % (sp, title[:60]))

            # Return and resolution dates became a FIELD on 05/08/2026, so the
            # Compare tab can count down to them instead of burying them in a
            # paragraph. A countdown is a derived claim: if the field is wrong,
            # the page tells a rep with total confidence that they have a week
            # when the stock went back yesterday. So the field is gated.
            for dt in (it.get("dates") or []):
                if not isinstance(dt, dict):
                    FAIL("compare", "%s: %r has a malformed entry in `dates` (%r)."
                                    % (sp, title[:50], dt))
                    continue
                kind = dt.get("kind")
                if kind not in ("deadline", "resolve", "resolved"):
                    FAIL("compare", "%s: %r has a date of unknown kind %r. Use 'deadline' (the "
                                    "trust must act by this date), 'resolve' (the supplier hopes "
                                    "to be back) or 'resolved' (already closed) — the tab colours "
                                    "them differently and must not guess."
                                    % (sp, title[:50], kind))
                on = as_date(dt.get("on"))
                if not on or not re.match(r"^\d{4}-\d{2}-\d{2}$", str(dt.get("on") or "")):
                    FAIL("compare", "%s: %r has a date %r that is not a plain ISO YYYY-MM-DD. "
                                    "The page does the arithmetic on this string."
                                    % (sp, title[:50], dt.get("on")))
                    continue
                if not (dt.get("what") or "").strip():
                    WARN("compare", "%s: %r has a %s date with nothing saying what it is, so the "
                                    "tab will show a bare countdown." % (sp, title[:50], kind))
                # A resolution date in the past means the notice has either
                # closed or slipped, and nobody has looked. Publishing "back in
                # stock 3 weeks ago" next to a live supply gap is worse than
                # publishing no date at all.
                if kind == "resolve" and on < today():
                    WARN("compare", "%s: %r says the supply issue resolves %s, which has passed. "
                                    "Re-read the notice: either it closed and the kind should be "
                                    "'resolved', or the date slipped and needs updating."
                                    % (sp, title[:50], on.isoformat()))
                if kind == "resolved" and on > today():
                    FAIL("compare", "%s: %r is marked resolved on %s, a date in the future."
                                    % (sp, title[:50], on.isoformat()))

    # A cluster pins a group of notices above the speciality picker. It holds no
    # facts of its own — only pointers — so the one way it can lie is by
    # pointing at something that is no longer in the feed, or by claiming a
    # count that no longer matches. Both are checked here rather than trusted.
    for c in (store.get("clusters") or []):
        cid = c.get("id") or "?"
        if not (c.get("title") or "").strip():
            FAIL("compare", "cluster %r has no title." % cid)
        if not (c.get("rule") or "").strip():
            FAIL("compare", "cluster %r states no membership rule. A pinned group that does not "
                            "say what put a notice in it is a claim a reader cannot judge."
                            % cid)
        urls = c.get("urls") or []
        if not urls:
            FAIL("compare", "cluster %r pins no notices." % cid)
        for u in urls:
            if u.rstrip("/") not in seen_urls:
                FAIL("compare", "cluster %r pins %r, which is not in the feed. Either the notice "
                                "was removed and the cluster was not updated, or the URL is "
                                "mistyped — either way the pinned panel is now wrong."
                                % (cid, u[:70]))
        # The rule text quotes a count. If the group grows and the sentence does
        # not, the page states a number that is verifiably false on its own page.
        m = re.search(r"\b(\d+)\s+notices\b", c.get("rule") or "")
        if m and int(m.group(1)) != len(urls):
            FAIL("compare", "cluster %r says %s notices in its membership rule but pins %d."
                            % (cid, m.group(1), len(urls)))

    # Until 30/07/2026 comptab.js merged the feed with `if(D[k])`, so a speciality
    # without a hand-researched entry was silently dropped and 14 of 24 items were
    # in the data and invisible on the page. It now creates an entry for any
    # speciality carrying notices, so the guard is that nobody reinstates the drop.
    if comptab_js:
        if "feedOnly" not in comptab_js:
            FAIL("compare", "app/comptab.js no longer creates entries for specialities it has no "
                            "researched supplier set for. That is the 30/07/2026 regression: items "
                            "stay in the feed and vanish from the page. Look for the merge loop "
                            "and the feedOnly branch.")
        if re.search(r"for\s*\(\s*var\s+k\s+in\s+j\.specialities\s*\)\s*\{\s*if\s*\(\s*D\[k\]\s*\)",
                     comptab_js):
            FAIL("compare", "app/comptab.js has gone back to `if(D[k])` when merging the feed, "
                            "which drops every speciality without a baked-in entry.")

    # A speciality that reaches the dropdown needs a name a rep would recognise.
    # Without one the tab offers "Bloodtx" instead of "Blood and transfusion".
    #
    # products.json SPECS is the authority, so it is asked first. Some real
    # labels are simply the id capitalised — "cardiology" is "Cardiology",
    # "respiratory" is "Respiratory" — and the shape test alone cannot tell
    # those from a missing label. It warned on both, which is the kind of noise
    # that teaches people to skim the gate's output.
    canon = {}
    try:
        canon = {s["id"]: (s.get("label") or "")
                 for s in (load("products.json") or {}).get("SPECS", [])}
    except Exception:
        pass
    for sp, blk in specs.items():
        n = len((blk or {}).get("issues", []) or [])
        if not n:
            continue
        lab = ((blk or {}).get("label") or "").strip()
        if lab and canon.get(sp, "").strip() == lab:
            continue
        if not lab or lab.lower() == sp.lower() or lab.lower() == sp.replace("-", " ").lower():
            WARN("compare", "speciality %r carries %d notice(s) but no proper label (%r), so the "
                            "Compare tab will name it after its internal id. Labels come from "
                            "products.json SPECS via fetch_issues.py." % (sp, n, lab))

    # 'unsorted' is a holding pen, and the tab must go on skipping it. If that
    # skip is ever removed, whatever the vocabulary could not place goes live
    # with a blank tactical line — which is what happened on 06/08/2026, when the
    # first overnight run after the fallback landed put 28 generic medicines
    # recalls in front of members.
    if (specs.get("unsorted") or {}).get("issues") and comptab_js:
        if "k==='unsorted'" not in comptab_js.replace('"', "'"):
            FAIL("compare", "data carries %d unsorted notice(s) but app/comptab.js no longer skips "
                            "the 'unsorted' holding pen, so items nobody has filed yet would "
                            "publish with blank tactical lines."
                            % len(specs["unsorted"]["issues"]))
    if (specs.get("unsorted") or {}).get("issues"):
        n_un = len(specs["unsorted"]["issues"])
        if n_un >= 25:
            WARN("compare", "%d notices are sitting in the unsorted holding pen. They are not "
                            "published, but nothing is learning from them either — either file "
                            "them under a speciality or tighten what the fetcher collects."
                            % n_un)

    if total == 0:
        FAIL("compare", "the Compare feed is empty — refusing to publish a blank live-issues panel.")
    return total


# --------------------------------------------------------------------------
# 6b. SUPPLIER SETS — the researched half of the Compare tab
# --------------------------------------------------------------------------

# A framework entry that asserts a MONEY VALUE or an AWARD DATE is the single
# most quotable thing on the product: a rep reads "£140m ex VAT" off the tab and
# says it out loud to a category manager who negotiates that contract for a
# living. Getting it wrong is not a cosmetic error, it is the rep's credibility.
#
# The launch-brief entries are safe: refresh_frameworks.py stamps every one with
# url + source + capturedOn, so they are re-read and they carry a link a reader
# can open. The hand-curated entries are not. Nothing revisits them, so a
# "re-tender, award ~27/07/2026" typed in months ago is still sitting there
# three weeks after that date with nobody told.
#
# check_trust_pressures and check_compare already refuse to publish a figure
# with no source ("Every claim needs a source a reader can open. No exceptions").
# This applies the same rule to the seed, where the biggest numbers actually are.
def check_seed_framework_provenance(seed):
    suppliers = seed.get("suppliers") if isinstance(seed, dict) else seed
    if isinstance(suppliers, dict):
        suppliers = list(suppliers.values())
    suppliers = suppliers or []

    # An award DATE is a claim with a fuse on it: "award ~27/07/2026" is fine on
    # the day it is written and misleading the day after, so it needs the same
    # provenance as a price. Plain "Awarded supplier" / "Awarded on Lot 7" is a
    # different, non-perishable kind of statement — a record of a past fact, not
    # a countdown — so only a date sitting next to the word counts here. Without
    # that qualifier this fired on hundreds of harmless "Awarded supplier" notes
    # and buried the handful of genuinely stale, undated re-tender claims.
    award_claim = re.compile(r"(?:award|re-?tender)\D{0,20}\d{1,2}/\d{1,2}/\d{2,4}"
                              r"|\d{1,2}/\d{1,2}/\d{2,4}\D{0,20}(?:award|re-?tender)", re.I)
    unsourced_no_value = 0

    for s in suppliers:
        who = s.get("name") or "(unnamed supplier)"
        for f in (s.get("frameworks") or []):
            sourced = bool((f.get("source") or "").strip()
                           or (f.get("url") or "").strip()
                           or (f.get("capturedOn") or "").strip())
            if sourced:
                u = (f.get("url") or "")
                if u and not u.startswith("https://"):
                    FAIL("seed-frameworks",
                         "%s: framework %r has a non-HTTPS source (%r)."
                         % (who, str(f.get("name"))[:50], u[:60]))
                continue

            value = (f.get("value") or "").strip()
            dates = (f.get("dates") or "").strip()
            note = (f.get("note") or "").strip()
            asserts_award = bool(award_claim.search(dates) or award_claim.search(note))

            if value:
                FAIL("seed-frameworks",
                     "%s: framework %r states a value of %r with no source, url or capturedOn. "
                     "A money figure a rep will quote has to link to the page it came from. "
                     "Add the NHS Supply Chain or Find a Tender URL it was read from, or "
                     "remove the value and keep the framework name."
                     % (who, str(f.get("name"))[:50], value[:40]))
            elif asserts_award:
                FAIL("seed-frameworks",
                     "%s: framework %r asserts an award or re-tender (%r) with no source, url or "
                     "capturedOn. An award date goes stale on a known day and nothing re-reads "
                     "this entry, so it has to carry the notice it came from."
                     % (who, str(f.get("name"))[:50], (dates or note)[:60]))
            else:
                unsourced_no_value += 1

    # Not a failure, but it should not be invisible either. These are entries
    # carrying only a framework name, so the harm is much lower, but every one
    # is a claim nothing in the pipeline will ever re-check.
    if unsourced_no_value:
        print("  note: %d seed framework entries carry no provenance but assert no value or "
              "award date. Lower risk, still unmaintained." % unsourced_no_value)


def check_seed_product_categories(seed):
    """`productCategories` (added 25/08/2026 by scripts/backfill_product_categories.py)
    holds framework CATEGORY labels — "Diagnostic Equipment and Services" — not
    product names, and it must stay legible as a different kind of fact to
    `products`, which is reserved for genuine branded/model-level names.

    Checked here:
    - every entry names a category and cites a source
    - the cited frameworkRef actually exists in THAT supplier's own
      `frameworks[]` — a category cannot be sourced to a framework the
      supplier isn't even on
    - `productCategories` and `products` never collide: no string appears in
      both, which would be the first sign of the two fields being conflated
      instead of kept separate
    """
    suppliers = seed.get("suppliers") if isinstance(seed, dict) else seed
    if isinstance(suppliers, dict):
        suppliers = list(suppliers.values())
    suppliers = suppliers or []

    checked = 0
    for s in suppliers:
        pcs = s.get("productCategories")
        if not pcs:
            continue
        who = s.get("name") or "(unnamed supplier)"
        checked += 1

        own_refs = {fw.get("reference") for fw in (s.get("frameworks") or [])
                    if isinstance(fw, dict) and fw.get("reference")}
        products = set()
        for p in (s.get("products") or []):
            products.add(p if isinstance(p, str) else (p.get("name") if isinstance(p, dict) else None))
        products.discard(None)

        seen_categories = set()
        for row in pcs:
            if not isinstance(row, dict):
                FAIL("seed-product-categories", "%s: productCategories entry is not an object "
                                                 "(%r) — every entry must carry `category` and "
                                                 "`source`." % (who, row))
                continue
            cat = (row.get("category") or "").strip()
            if not cat:
                FAIL("seed-product-categories", "%s: a productCategories entry has no category." % who)
            if cat in seen_categories:
                FAIL("seed-product-categories", "%s: category %r appears more than once in "
                                                 "productCategories — should be deduped per "
                                                 "supplier." % (who, cat))
            seen_categories.add(cat)

            src = row.get("source")
            if not isinstance(src, dict) or not (src.get("frameworkRef") or src.get("frameworkName")):
                FAIL("seed-product-categories", "%s: productCategories entry %r has no source "
                                                 "(frameworkRef/frameworkName) — a derived category "
                                                 "must say which framework it came from."
                                                 % (who, cat[:50]))
                continue
            ref = src.get("frameworkRef")
            if ref and own_refs and ref not in own_refs:
                FAIL("seed-product-categories", "%s: productCategories entry %r cites framework "
                                                 "reference %r, which is not in this supplier's own "
                                                 "frameworks[] — a category cannot be sourced to a "
                                                 "framework the supplier isn't recorded as being on."
                                                 % (who, cat[:50], ref))

            # The conflation guard: a framework CATEGORY label must never also
            # be sitting in `products` as if it were a product name.
            if cat and cat in products:
                FAIL("seed-product-categories", "%s: %r appears in both `products` and "
                                                 "`productCategories` — these are different kinds "
                                                 "of fact (branded product vs. framework category) "
                                                 "and must never be conflated." % (who, cat[:60]))

    if checked:
        print("  note: %d supplier(s) carry productCategories, checked for provenance and no "
              "overlap with `products`." % checked)
    # Follow-up, not a gate failure: this repo has no page renderer to check.
    # Whatever WordPress/app code reads supplier-seed.json for the Hub pages
    # must label a `productCategories` chip distinctly from `products` (e.g.
    # "Framework category" vs "Products") rather than merging the two arrays
    # into one undifferentiated list — that check has to happen where the
    # renderer actually lives, which is outside this repo/session.


# --------------------------------------------------------------------------
# 6c. SEED LEADERSHIP AND PARTNERSHIPS — named people and named counterparties
# --------------------------------------------------------------------------
# Added 19/08/2026 alongside the leadership/partnerships panels in
# app/company-report.js.
#
# A NAMED PERSON PLUS AN UNSOURCED CLAIM IS THE 24/07/2026 CLASS OF ERROR.
# That incident published 145 job changes about named NHS staff, every one
# false, because a plausible derivation was allowed to stand without evidence a
# reader could open. Leadership claims are the same shape with different names
# in them: "ran GBUK's Banana division", "18 years in patient handling" — each
# is a statement about a real, identifiable person's career, published on a paid
# product. It carries the URL it was read from or it does not publish.
#
# A PARTNERSHIP ROW IS A CLAIM ABOUT TWO COMPANIES AT ONCE, so it needs the same
# floor, plus a declared confidence. The Arjo/Jeenie arrangement is the case
# that forced the field: both parties state it, it appears on neither party's
# own website, and it must never render as a verified commercial agreement just
# because a link exists. So `confidence` is required and always shown — a row
# that omits it would default to reading as confirmed, which is the failure.
def _sp_norm(s):
    return re.sub(r"[^a-z0-9]+", " ", str(s or "").lower()).strip()


def _structured_corpus(s):
    """All prose a supplier carries in the structured background fields."""
    bits = []
    for b in (s.get("background") or []):
        bits.append(b.get("text") or "")
    lead = s.get("leadership") or {}
    for p in (lead.get("people") or []):
        bits.append(p.get("note") or "")
        for c in (p.get("claims") or []):
            bits.append(c.get("text") or "")
    for p in (s.get("partnerships") or []):
        bits.append(p.get("note") or "")
    ft = s.get("frameworkTiming") or {}
    bits.append(ft.get("note") or "")
    return _sp_norm(" ".join(bits))


ALERT_KINDS = ("safety", "supply")


def _curated_alert(a):
    """True for a hand-written alert. An issue-derived one carries `_id`."""
    return not (isinstance(a, dict) and a.get("_id"))


def _alert_text(a):
    if isinstance(a, str):
        return a
    return " ".join(x for x in (a.get("title"), a.get("text"), a.get("detail")) if x)


def check_curated_alerts_are_typed(index):
    """A curated alert must say which of the two things it is.

    "Alerts & recalls" was one bucket holding two unlike things: a dated safety
    or availability event a rep must answer for, and curated background prose
    about who owns the company. 272 of 383 curated entries were the second kind,
    so the panel a member reads for safety was mostly corporate history — and a
    genuine FDA Class I recall sat in the same list as a note about a site move.

    There is no heuristic that separates them reliably: "delisting" is a product
    leaving a catalogue in one entry and a share listing ending in the next, and
    a company called Advanced Sterilization Products trips every keyword there
    is. So the distinction is DECLARED, not guessed. Every curated alert carries
    `kind`, and background prose has no valid kind — its home is `background[]`,
    which renders in Part 1 where it belongs.

    This is the check that stops the bucket refilling.
    """
    suppliers = (index or {}).get("suppliers") or []
    if not suppliers:
        WARN("alert-kind", "could not read supplier-index.json, so curated alert typing was "
                           "not checked.")
        return
    bad = []
    for s in suppliers:
        for a in (s.get("alerts") or []):
            if not _curated_alert(a):
                continue
            kind = a.get("kind") if isinstance(a, dict) else None
            if kind not in ALERT_KINDS:
                bad.append((s.get("name") or "(unnamed)", _alert_text(a)[:80], kind))
    for name, text, kind in bad[:5]:
        FAIL("alert-kind",
             "%s: a curated alert declares kind=%r. Every hand-written alert must declare "
             "`kind`: \"safety\" (a recall, field safety notice or regulator action) or "
             "\"supply\" (a product delisted, suspended, discontinued, end-of-life or "
             "unavailable). If it is neither — ownership, legal entity, a categorisation "
             "correction, an acquisition, a re-tagging note — it is BACKGROUND and belongs in "
             "`background[]`, not in the panel members read for safety. Entry: %r"
             % (name, kind, text))
    if len(bad) > 5:
        FAIL("alert-kind", "...and %d further untyped curated alert(s) (suppressed)."
                           % (len(bad) - 5))


def check_seed_links(seed):
    """A member-facing link that returns 200 and still shows an error page.

    Added 27/08/2026. 191 supplier records carried
    `https://my.supplychain.nhs.uk/catalogue/search/0?query=<name>` as their
    "NHS Supply Chain catalogue" link. Every one of them was dead: the stray
    `/0` segment redirects to `/catalogue/Error/Http404`. The correct path is
    `/catalogue/search?query=<name>`, which renders "Search products - NHS
    Supply Chain Online Catalogue".

    check_source_links() could never have caught this, and that is the point
    worth remembering. It asks for an HTTP status, and the dead URL answers
    200 — the 404 is a redirect to an error PAGE, not an error CODE. A soft
    404 is invisible to a status check, so the shape is banned by name here
    instead. When a link is found dead by hand, ban the shape; do not assume
    the status check will pick up the next one.
    """
    suppliers = seed.get("suppliers") if isinstance(seed, dict) else seed
    if isinstance(suppliers, dict):
        suppliers = list(suppliers.values())
    suppliers = suppliers or []

    # Shapes proven dead by hand, with the date and the replacement. A URL is
    # only ever added here after somebody has opened both and seen the
    # difference — never on suspicion.
    DEAD = [
        ("my.supplychain.nhs.uk/catalogue/search/0?",
         "redirects to /catalogue/Error/Http404 (checked by hand 27/08/2026). "
         "Drop the '/0': my.supplychain.nhs.uk/catalogue/search?query=<name>"),
    ]

    bad = []
    for s in suppliers:
        who = s.get("name") or "(unnamed supplier)"
        for l in (s.get("links") or []):
            u = (l.get("url") or "") if isinstance(l, dict) else ""
            for shape, why in DEAD:
                if shape in u:
                    bad.append((who, l.get("label") if isinstance(l, dict) else None, u, why))

    for who, label, u, why in bad[:5]:
        FAIL("seed-links",
             "%s: the %r link points at a URL known to be dead — %s. Members click this from "
             "the Company Report and land on an error page, and the source-link check cannot "
             "see it because the dead URL answers HTTP 200. URL: %s"
             % (who, label or "(unlabelled)", why, u))
    if len(bad) > 5:
        FAIL("seed-links", "...and %d further supplier record(s) carrying the same dead link "
                           "shape (suppressed)." % (len(bad) - 5))

    # The seed was only where the shape was FOUND. Read on 27/08/2026 it was also
    # in differentiator.json (287), interview-prep.json (174), supplier-index.json
    # and four deepDive blocks — and hardcoded twice in the script that rebuilds
    # the Differential every night, so fixing the data alone would have let it
    # regenerate by morning. A banned URL has to be banned everywhere it can be
    # written, generator included, or the ban only holds until the next rebuild.
    ALSO = ["data/differentiator.json", "data/interview-prep.json",
            "data/supplier-index.json", "data/compare-suppliers.json",
            "scripts/build_differentiator.py", "scripts/build_interview_prep.py",
            "build_supplier_index.py"]
    for rel in ALSO:
        try:
            with open(rel, encoding="utf-8") as fh:
                raw = fh.read()
        except (IOError, OSError):
            continue
        for shape, why in DEAD:
            n = raw.count(shape)
            if n:
                FAIL("seed-links",
                     "%s carries the dead link shape %d time(s) — %s. Fix the file AND whatever "
                     "generates it; a data-only fix regenerates broken on the next run."
                     % (rel, n, why))


def check_seed_index_alert_parity(seed, index):
    """The seed and the index must agree about curated alerts.

    THE ASYMMETRY THAT CAUSED THE 19/08/2026 DEFECT. `alerts` is the one field
    mergeSuppliers() does NOT copy from the seed: the page reads it from the
    index alone. So editing the seed's alerts changes nothing a member sees, and
    editing only the index is undone by the next rebuild, which regenerates a
    curated supplier's record from the seed. Either edit on its own looks like a
    clean commit and is silently wrong, in opposite directions.

    Requiring the two to agree makes that impossible to ship: a one-sided edit
    fails here, naming the file that was missed.
    """
    seed_suppliers = seed.get("suppliers") if isinstance(seed, dict) else seed
    if isinstance(seed_suppliers, dict):
        seed_suppliers = list(seed_suppliers.values())
    idx_suppliers = (index or {}).get("suppliers") or []
    if not seed_suppliers or not idx_suppliers:
        WARN("alert-kind", "could not read both supplier-seed.json and supplier-index.json, so "
                           "seed/index alert parity was not checked.")
        return

    idx_by = {s.get("name"): s for s in idx_suppliers}
    drifted = []
    for s in seed_suppliers:
        rec = idx_by.get(s.get("name"))
        if rec is None:
            continue                    # seed-only supplier: the index has yet to be rebuilt
        a = sorted(_sp_norm(_alert_text(x)) for x in (s.get("alerts") or []) if _curated_alert(x))
        b = sorted(_sp_norm(_alert_text(x)) for x in (rec.get("alerts") or []) if _curated_alert(x))
        if a != b:
            drifted.append((s.get("name") or "(unnamed)", len(a), len(b)))
    for name, ns, ni in drifted[:5]:
        FAIL("alert-kind",
             "%s: curated alerts disagree between the seed (%d) and the index (%d). The page "
             "reads alerts from data/supplier-index.json, and the nightly rebuild regenerates "
             "the index from data/supplier-seed.json — so an edit to one file alone is either "
             "invisible to members or silently reverted. Make the same edit in both, in this "
             "commit." % (name, ns, ni))
    if len(drifted) > 5:
        FAIL("alert-kind", "...and %d further supplier(s) whose curated alerts disagree "
                           "(suppressed)." % (len(drifted) - 5))


def check_supplier_index_awards(index, committed_index=None):
    """Awards are append-only. Prove it against what is already published.

    THE BLEED THIS CATCHES, found 06/09/2026 and fixed 11/09/2026.
    build_supplier_index.py's own rules line said "append-only for awards", and
    for the 1,238 CURATED suppliers in the index it was not. main() rebuilds
    `by_name` from data/supplier-seed.json, which holds no awards at all — they
    only ever accumulate in the index — and the carry-forward loop underneath it
    re-attached AUTO-DETECTED records only. So a curated supplier's awards lasted
    exactly one run: anything that had scrolled out of the Contracts Finder scan
    window since the last build was dropped in silence, one run at a time. Across
    this file's own git history the index went 121 awards (23/08/2026) -> 54
    (11/09/2026) with nothing ever withdrawn at source.

    The builder now carries them forward, and this is the check that keeps it
    honest. It does not take the builder's word for anything: it reads the
    PUBLISHED index straight out of git and compares it with the one about to go
    out. A supplier that is still in the index cannot come back with fewer awards
    than it was published with — the only ways that happens are the carry-forward
    being removed again, or a hand edit that meant to remove one and should say
    so in the commit.

    A supplier that has LEFT the index is not this check's business: records get
    merged and dropped deliberately (a multi-company auto-detected name, an
    identity correction), and that path is reported by the builder for a human
    rather than guessed at here.
    """
    new_suppliers = (index or {}).get("suppliers") or []
    if committed_index is None:
        committed_index = committed("data/supplier-index.json")
    old_suppliers = (committed_index or {}).get("suppliers") or []
    if not new_suppliers or not old_suppliers:
        WARN("index-awards", "could not read both the committed and the working "
                             "data/supplier-index.json, so award append-only was not checked.")
        return

    def _keys(rec):
        out = set()
        for a in (rec.get("awards") or []):
            if isinstance(a, dict):
                out.add(a.get("_id") or (a.get("title", ""), a.get("date", ""), a.get("url", "")))
            else:
                out.add(("raw", str(a)))
        return out

    new_by = {s.get("name"): s for s in new_suppliers}
    lost = []
    for s in old_suppliers:
        rec = new_by.get(s.get("name"))
        if rec is None:
            continue                    # left the index deliberately — not this check
        gone = _keys(s) - _keys(rec)
        if gone:
            lost.append((s.get("name") or "(unnamed)", len(gone), len(_keys(s))))
    for name, n, had in lost[:5]:
        FAIL("index-awards",
             "%s loses %d of its %d published award(s) in this build. Awards are append-only: a "
             "contract award is a dated historical fact and does not stop having happened "
             "because it has scrolled out of Contracts Finder's scan window. This is the exact "
             "shape of the 23/08-11/09/2026 bleed (121 awards down to 54) — check that "
             "build_supplier_index.py still carries the previous index's awards forward before "
             "section 3 appends this run's." % (name, n, had))
    if len(lost) > 5:
        FAIL("index-awards", "...and %d further supplier(s) losing published awards (suppressed)."
                             % (len(lost) - 5))


def check_migrated_prose_not_in_alerts(seed, index):
    """The prose must leave alerts[] when it moves to a structured panel.

    THIS IS THE 19/08/2026 ERROR, GATED.

    mergeSuppliers() in app/company-report.js does NOT copy `alerts` from the
    seed — alerts are read from data/supplier-index.json only. So removing a
    curated entry from the SEED's alerts changes nothing on the page: the prose
    keeps rendering under "Alerts & recalls" while the new panel renders the
    same fact beside it. One fact, two homes, on a paid product, which is what
    root rule 18 exists to stop. It happened between 2b9205a and 692d14a in one
    direction and again on the migration commit in the other.

    The check is deliberately narrow. Curated prose in alerts[] is normal and
    widespread across this index, so its mere presence cannot fail. What fails
    is prose that has ALREADY been given a structured home on the same company
    and is still sitting in alerts as well — a duplicate, not a judgement call.
    """
    seed_suppliers = seed.get("suppliers") if isinstance(seed, dict) else seed
    if isinstance(seed_suppliers, dict):
        seed_suppliers = list(seed_suppliers.values())
    idx_suppliers = (index or {}).get("suppliers") or []
    if not seed_suppliers or not idx_suppliers:
        WARN("seed-people", "could not read both supplier-seed.json and supplier-index.json, so "
                            "the migrated-prose duplication check did not run.")
        return

    idx_by_name = {s.get("name"): s for s in idx_suppliers}
    for s in seed_suppliers:
        corpus = _structured_corpus(s)
        if len(corpus) < 80:
            continue                    # nothing migrated on this company
        rec = idx_by_name.get(s.get("name"))
        if not rec:
            continue
        for a in (rec.get("alerts") or []):
            # An issue-derived alert carries _id and is written by the refresh,
            # not by hand. It is never a migration leftover.
            if isinstance(a, dict) and a.get("_id"):
                continue
            text = a if isinstance(a, str) else (a.get("text") or a.get("detail") or "")
            n = _sp_norm(text)
            if len(n) < 60:
                continue
            # A 60-character run of the alert appearing verbatim in a structured
            # field is a copy, not a coincidence.
            if any(n[i:i + 60] in corpus for i in range(0, max(1, len(n) - 60), 20)):
                FAIL("seed-people",
                     "%s: prose that already has a structured panel (background, leadership, "
                     "partnerships or frameworkTiming) is STILL in data/supplier-index.json "
                     "alerts[]: %r. The page reads alerts from the INDEX, not the seed — "
                     "removing it from the seed alone changes nothing a member sees, and the "
                     "fact then renders twice. Delete it from the index in the same commit "
                     "(root rule 18)." % (s.get("name") or "(unnamed)", text[:90]))


CURATOR_HEADINGS = {"product range verification", "product attribution correction",
                    "speciality re-tagging", "duplicate and record merge"}
CURATOR_HEADING_PREFIXES = ("duplicate merged", "third record folded", "awarded name ")


def _is_curator_heading(h):
    h = (h or "").strip().lower()
    return h in CURATOR_HEADINGS or h.startswith(CURATOR_HEADING_PREFIXES)


def check_seed_people_and_partners(seed):
    suppliers = seed.get("suppliers") if isinstance(seed, dict) else seed
    if isinstance(suppliers, dict):
        suppliers = list(suppliers.values())
    if not suppliers:
        WARN("seed-people", "could not read supplier-seed.json, so leadership and partnership "
                            "provenance was not checked.")
        return

    for s in suppliers:
        who = s.get("name") or "(unnamed supplier)"

        # Background is the one field here that MAY be unsourced: the panel
        # draws an unsourced entry on a dashed edge and says it is a prompt to
        # check, which is the honest state for "read off the company's own
        # about page". What it may not do is carry a broken or insecure link,
        # or an entry with no text at all.
        for b in (s.get("background") or []):
            if not (b.get("text") or "").strip():
                FAIL("seed-people", "%s: a background entry carries no text." % who)
            # 30/09/2026: background renders to members. A note about OUR
            # record-keeping (a verification pass, an attribution correction, a
            # re-tag, a merge) is not company background: GBUK's "Product range
            # verification" note was read by members as the report talking to
            # itself. Its home is `_curatorNotes`, which nothing renders.
            if _is_curator_heading(b.get("heading")):
                FAIL("seed-people", "%s: background entry %r is curator record-keeping, not "
                                    "company background; move it to _curatorNotes."
                                    % (who, (b.get("heading") or "")[:60]))
            u = (b.get("url") or "").strip()
            if u and not u.startswith("https://"):
                FAIL("seed-people", "%s: background entry %r cites a non-HTTPS source (%r)."
                                    % (who, (b.get("heading") or "")[:40], u[:60]))

        lead = s.get("leadership") or {}
        for p in (lead.get("people") or []):
            name = (p.get("name") or "").strip()
            if not name:
                FAIL("seed-people", "%s: a leadership entry has no person name." % who)
                continue
            # `officer: true` asserts a Companies House register fact. The
            # register states an appointment date for every officer, so an
            # officer with no date means the register was not actually read.
            if p.get("officer") and not (p.get("appointed") or "").strip():
                FAIL("seed-people", "%s: %r is published as a Companies House officer with no "
                                    "appointed date. Officer status is a register fact and the "
                                    "register carries the date — read it, or set officer:false "
                                    "and describe them as an employee."
                                    % (who, name[:60]))
            for c in (p.get("claims") or []):
                text = (c.get("text") or "").strip()
                if not text:
                    FAIL("seed-people", "%s: %r carries an empty claim." % (who, name[:60]))
                    continue
                u = (c.get("url") or "").strip()
                if not u:
                    FAIL("seed-people", "%s: the claim %r about %r has no source URL. This is a "
                                        "statement about a named, identifiable person on a paid "
                                        "product — it carries the page it was read from, or it "
                                        "does not publish. (Root rule 16; the 24/07/2026 class of "
                                        "error.)" % (who, text[:70], name[:60]))
                elif not u.startswith("https://"):
                    FAIL("seed-people", "%s: the claim about %r cites a non-HTTPS source (%r)."
                                        % (who, name[:60], u[:60]))

        for p in (s.get("partnerships") or []):
            with_who = (p.get("with") or "").strip()
            if not with_who:
                FAIL("seed-people", "%s: a partnership row names no counterparty." % who)
                continue
            u = (p.get("url") or "").strip()
            if not u:
                FAIL("seed-people", "%s: the partnership with %r has no source URL. A partnership "
                                    "row is a claim about two companies at once and is read by "
                                    "reps as a route to market — it carries the page it was read "
                                    "from, or it does not publish."
                                    % (who, with_who[:60]))
            elif not u.startswith("https://"):
                FAIL("seed-people", "%s: the partnership with %r cites a non-HTTPS source (%r)."
                                    % (who, with_who[:60], u[:60]))
            if not (p.get("confidence") or "").strip():
                FAIL("seed-people", "%s: the partnership with %r declares no `confidence`. Without "
                                    "it the row renders as a verified commercial agreement, which "
                                    "is precisely what an uncorroborated arrangement is not. Use "
                                    "\"confirmed\", or say it is claimed by the parties."
                                    % (who, with_who[:60]))


def check_suppliers(sup, store):
    """Researched supplier sets moved out of app/comptab.js on 05/08/2026.

    A supplier table is what a rep reads INSTEAD of doing their own research, so
    it fails in ways the issues feed cannot: a framework that expired last year
    still reads as current, and a warning chip can silently point at the wrong
    notice because `iss` indexes the issues array BY POSITION. Both are checked.
    """
    if sup is None:
        WARN("suppliers", "data/compare-suppliers.json is missing — the Compare tab falls back "
                          "to the two sets baked into app/comptab.js and every other speciality "
                          "shows notices only.")
        return
    specs = sup.get("specialities") or {}
    if not specs:
        FAIL("suppliers", "compare-suppliers.json carries no specialities.")
        return
    if not (sup.get("sourceRule") or "").strip():
        FAIL("suppliers", "compare-suppliers.json states no sourceRule. A supplier table is read "
                          "in place of a rep's own research; the reader must be able to see what "
                          "it was built from.")

    feed = (store or {}).get("specialities") or {}
    canon = {}
    try:
        canon = {s["id"]: (s.get("label") or "")
                 for s in (load("products.json") or {}).get("SPECS", [])}
    except Exception:
        pass

    for sp, blk in specs.items():
        who = "suppliers/%s" % sp
        # The real question is whether the Compare tab can show this set, not
        # whether the id is in the canonical vocabulary. Two ids the tab renders
        # every day are deliberately NOT in products.json SPECS: `skin-prep`,
        # one of the original keyword buckets, and `product-match`, which is not
        # a body system at all. Failing on those would be the gate refusing to
        # publish a speciality the feed itself uses.
        if canon and sp not in canon and sp not in feed:
            FAIL("suppliers", "%s is a speciality the Compare tab cannot show: it is neither in "
                              "products.json SPECS nor carrying notices in the feed, so nothing "
                              "would ever select it." % who)
        rows = (blk or {}).get("suppliers") or []
        if not rows:
            # A speciality may legitimately have no supplier table. Medicines are
            # the case that forced this: NHS England's MPSC frameworks publish no
            # award list and their prices are confidential to authorised NHS
            # pharmacy staff, so there is no public competitor set to show. The
            # honest output is to say so — inventing one to fill the space is how
            # a comparison tool starts lying to a rep in a meeting. But it has to
            # be a DECLARED absence with a reason a reader can judge, never an
            # empty array somebody forgot to fill.
            if (blk or {}).get("noSuppliers", "").strip():
                continue
            FAIL("suppliers", "%s has no suppliers and no `noSuppliers` explanation, so it would "
                              "replace a working notices-only panel with an empty table. If the "
                              "competitor set genuinely is not public, say so in `noSuppliers`."
                              % who)
            continue

        # A route to market with no dates is the claim most likely to go stale
        # unnoticed — a rep quotes a framework in a tender that ended last year.
        for r in (blk.get("route") or []):
            for field in ("name", "dates", "url"):
                if not (r.get(field) or "").strip():
                    FAIL("suppliers", "%s: a framework entry is missing %r." % (who, field))
            u = (r.get("url") or "")
            if u and not u.startswith("https://"):
                FAIL("suppliers", "%s: framework source %r is not HTTPS." % (who, u[:60]))
            # The expiry is shown on the tab with a countdown, so it is a real
            # field, not something re-parsed out of prose at render time. It is
            # cross-checked against the prose here: if someone updates the date
            # range and forgets the field, the page counts down to the old one
            # and says so with total confidence.
            ends = re.findall(r"\b(\d{2})/(\d{2})/(\d{4})\b", r.get("dates") or "")
            if not (r.get("endsOn") or "").strip():
                # A rolling programme genuinely has no single end date —
                # NHS England's medicines frameworks are the case. That is
                # allowed, but only as a DECLARED absence with a reason, so
                # nobody can quietly ship a route with no expiry at all.
                if not (r.get("noExpiry") or "").strip():
                    FAIL("suppliers", "%s: framework %r has no endsOn and no `noExpiry` reason, so "
                                      "the tab cannot show when it runs out — the most perishable "
                                      "fact on the panel." % (who, (r.get("name") or "")[:50]))
            elif ends:
                d2, m2, y2 = ends[-1]
                if r["endsOn"] != "%s-%s-%s" % (y2, m2, d2):
                    FAIL("suppliers", "%s: framework %r says it ends %s in its date range but "
                                      "endsOn is %r. The page counts down to endsOn."
                                      % (who, (r.get("name") or "")[:40],
                                         "/".join((d2, m2, y2)), r["endsOn"]))
            if ends:
                d, m, y = ends[-1]
                try:
                    end = datetime.date(int(y), int(m), int(d))
                    if end < today():
                        FAIL("suppliers", "%s: the framework it names ended %s. A rep quoting an "
                                          "expired route to market in a tender conversation is "
                                          "worse than no tool at all — re-read the contract launch "
                                          "brief and update it." % (who, end.strftime("%d/%m/%Y")))
                    elif (end - today()).days <= 90:
                        WARN("suppliers", "%s: the framework it names ends %s, within 90 days. "
                                          "Check whether a successor has been awarded."
                                          % (who, end.strftime("%d/%m/%Y")))
                except ValueError:
                    FAIL("suppliers", "%s: framework dates %r are not readable." % (who, r.get("dates")))

        types = (blk.get("types") or {})
        n_iss = len(((feed.get(sp) or {}).get("issues") or []))
        seen_co = set()
        for s in rows:
            co = (s.get("co") or "").strip()
            if not co:
                FAIL("suppliers", "%s: a supplier row has no company name." % who)
                continue
            if co in seen_co:
                FAIL("suppliers", "%s: %r is listed twice." % (who, co))
            seen_co.add(co)
            if not (s.get("brands") or "").strip():
                FAIL("suppliers", "%s: %r names no brands, so the row tells a rep nothing." % (who, co))
            # A row's link is the company's OWN site. Where Lou has ruled that no
            # site can be attributed (^o604/^o287: GS Medical's only web presence
            # is gsmedical.ie, an Irish same-brand site that never names the UK
            # entity), the row carries a `noUrl` reason instead: a DECLARED
            # absence, same pattern as `noSuppliers` and `noExpiry`. Never both.
            u = (s.get("url") or "")
            no_url = (s.get("noUrl") or "").strip()
            if u:
                if not u.startswith("https://"):
                    FAIL("suppliers", "%s: %r has no HTTPS link of its own." % (who, co))
                if no_url:
                    FAIL("suppliers", "%s: %r carries both a link and a `noUrl` reason. "
                                      "One or the other." % (who, co))
            elif not no_url:
                FAIL("suppliers", "%s: %r has no HTTPS link of its own and no `noUrl` reason. "
                                  "Where no site can be attributed to the company, say why in "
                                  "`noUrl` rather than linking a site that is not theirs." % (who, co))
            for t in (s.get("t") or []):
                if t not in types:
                    FAIL("suppliers", "%s: %r covers product type %r, which is not in this "
                                      "speciality's `types` map, so the dropdown can never show it."
                                      % (who, co, t))
            # THE POSITIONAL TRAP. Chips index the issues array; a notice removed
            # from the middle renumbers everything after it and every chip past
            # that point starts pointing at somebody else's recall.
            for i in (s.get("iss") or []):
                if not isinstance(i, int) or i < 0 or i >= n_iss:
                    FAIL("suppliers", "%s: %r flags issue index %r, but that speciality carries %d "
                                      "notice(s). `iss` indexes the issues array BY POSITION — a "
                                      "notice removed or reordered renumbers every chip after it. "
                                      "Re-point them in the same commit."
                                      % (who, co, i, n_iss))


# --------------------------------------------------------------------------
# 7b. SOURCE LINKS — every citation must still open
# --------------------------------------------------------------------------
# Added 05/08/2026. That morning three Continence/Urology items pointed at NHS
# Supply Chain notices that had been retired, and paying members clicking through
# from Med Sales Tools landed on a 404. Nothing in this gate had ever opened a
# source link, so the only reason it was caught at all was a human reading the
# dashboard. Every claim in this repo is only as good as the link under it.
#
# THIS WARNS AND NEVER FAILS, DELIBERATELY.
# A hard FAIL would let one transient 503, or one rate-limited host, block a
# legitimate push — including the daily refresh workflows, which commit
# unattended. A push blocked by a network blip is a worse outcome than a stale
# link surviving one more run, because the first one stops the data moving at
# all. If a link is genuinely dead the warning repeats every run until somebody
# fixes it; it does not go quiet.
#
# THE CONTROL URL IS THE POINT.
# The other false-alarm mode is the host itself being down or throttling us: then
# every source under it "fails" at once and the output is noise that trains you
# to ignore it. So the control is checked first, and if the control cannot be
# reached the check says so and reports nothing else. This mirrors how the
# 05/08/2026 incident was actually confirmed — the three dead URLs were
# re-checked against a control ICN URL that returned 200, which is what proved
# it was retirement and not rate limiting.
#
# The fix when this warns is in README.md: find the notice's current URL, and if
# it is no longer live on NHSSC anywhere, drop the item and log why.
CONTROL_URL = "https://www.supplychain.nhs.uk/icn/"
LINK_WORKERS = 6


def http_status(url, timeout=15):
    """Status code, or a string describing why there wasn't one."""
    try:
        return urlopen(Request(url, headers=UA), timeout=timeout).getcode()
    except Exception as exc:
        return getattr(exc, "code", None) or ("%s: %s" % (type(exc).__name__, exc))


def check_source_links(store, offline, fetch=http_status, pause=time.sleep):
    if offline:
        WARN("links", "skipped the source-link check (--offline). A dead link is member-facing, "
                      "so do not push on this without running it.")
        return
    if not store:
        return

    control = fetch(CONTROL_URL)
    if control != 200:
        WARN("links", "could not run the source-link check: the control URL %s returned %s, so "
                      "NHS Supply Chain is unreachable or throttling us and every source under it "
                      "would look dead. Checked nothing. Re-run later." % (CONTROL_URL, control))
        return

    # Collected first, in feed order, then checked several at a time.
    # PARALLEL SINCE 07/12/2026: 262 sequential requests at roughly a second each
    # were 310 of the gate's 341 seconds, and every daily refresh runs the gate
    # at least once and again after any rejected push, so the scheduled jobs
    # spent most of their wall time here. The check itself is unchanged: every
    # unique URL is fetched, a non-200 is re-fetched once after a pause, and the
    # warnings are emitted in feed order from this thread only. LINK_WORKERS is
    # kept small on purpose -- almost every URL is on one host (NHS Supply
    # Chain) and the control-URL rule above exists because it throttles.
    seen, todo = set(), []
    for sp, blk in (store.get("specialities") or {}).items():
        for it in (blk or {}).get("issues", []) or []:
            url = (it.get("url") or "").strip()
            if not url or url in seen:
                continue
            seen.add(url)
            todo.append((sp, it, url))

    def one(url):
        status = fetch(url)
        if status != 200:
            # Re-check once before saying anything, the way the incident was
            # confirmed. One retry, not a loop: this runs on every push.
            pause(3)
            status = fetch(url)
        return status

    from concurrent.futures import ThreadPoolExecutor
    with ThreadPoolExecutor(max_workers=max(1, LINK_WORKERS)) as pool:
        statuses = list(pool.map(one, [u for _, _, u in todo]))

    dead = 0
    for (sp, it, url), status in zip(todo, statuses):
        if status != 200:
            dead += 1
            WARN("links", "%s: the source for %r returned %s and members clicking through from "
                          "Med Sales Tools land on it. Find the notice's current URL; if it is "
                          "no longer live on NHSSC anywhere, drop the item and log why (see "
                          "README). %s" % (sp, (it.get("p") or "")[:60], status, url))
    if dead:
        WARN("links", "%d of %d source link(s) in the Compare feed did not return 200, checked "
                      "twice each against a control URL that did." % (dead, len(seen)))


# --------------------------------------------------------------------------
# 7. OWNERSHIP NOTICE
# --------------------------------------------------------------------------
def check_notice():
    """Every data file must carry its ownership notice and its marker.

    These files are served to the Hub from a PUBLIC repo, so the page watermark
    and the paywall never touch them. The notice is the only thing on a copy
    that says who owns it, and the ref is the only thing that ties a copy back
    here. Both are easy to lose by accident: build_supplier_index.py rebuilds
    its output from scratch every run and drops anything it was not told to
    write. So the gate checks, rather than trusting the stamper to have run.

    Fix: python3 scripts/stamp_notice.py
    """
    try:
        sys.path.insert(0, "scripts")
        import stamp_notice
    except Exception as exc:
        FAIL("notice", "cannot import scripts/stamp_notice.py (%s), so the ownership "
                       "notice cannot be checked." % exc)
        return

    for name in sorted(os.listdir(DATA)):
        if not name.endswith(".json"):
            continue
        doc = load(name)
        if not isinstance(doc, dict):
            continue
        if name not in stamp_notice.REFS:
            FAIL("notice", "data/%s has no marker ref. Mint one from the private salt in "
                           "the NDA pack and add it to scripts/stamp_notice.py before "
                           "publishing this file." % name)
            continue
        got = doc.get("_notice")
        if got != stamp_notice.notice_for(name):
            FAIL("notice", "data/%s is missing its ownership notice, or it has drifted. "
                           "Run: python3 scripts/stamp_notice.py" % name)

    # Speciality panels sit one level down and carry their own per-file refs.
    pdir = os.path.join(DATA, "speciality-panels")
    if os.path.isdir(pdir):
        for name in sorted(os.listdir(pdir)):
            if not name.endswith(".json"):
                continue
            key = "speciality-panels/" + name
            doc = load(key)
            if not isinstance(doc, dict):
                continue
            if key not in stamp_notice.REFS:
                FAIL("notice", "data/%s has no marker ref. Mint one with "
                               "`python3 scripts/stamp_notice.py --mint %s` and add it to "
                               "REFS before publishing this file." % (key, name))
                continue
            if doc.get("_notice") != stamp_notice.notice_for(key):
                FAIL("notice", "data/%s is missing its ownership notice, or it has drifted. "
                               "Run: python3 scripts/stamp_notice.py" % key)


# --------------------------------------------------------------------------
# 8. COMPANY REPORT — Companies House facts, and the two claims that are DERIVED
# --------------------------------------------------------------------------
# Added 06/08/2026, written against docs/COMPANY-REPORT-METHOD.md and BEFORE the
# feature ships. Of the panels James Moloney asked for, two are computed rather
# than read: "also on this framework" (co-listing, which is not competition) and
# the field-position band (co-listing x statutory accounts category). Root rule
# 14 governs both — a derived claim carries the rule it was derived under, is
# tested against an invariant that would fail if the logic broke, and refuses to
# fire on thin evidence. The method doc is the specification. If the doc and
# this file disagree, the doc wins and this file is wrong.
#
# BOTH INPUTS ARE OPTIONAL, AND ABSENCE IS A NO-OP.
# Neither data/company-financials.json nor app/company-report.js exists yet.
# Nothing is being published, so there is nothing to refuse — this behaves like
# check_shrink does for a missing path. The two halves are checked
# independently: the source invariants run whenever the JavaScript is there,
# because a percentage in the source is a percentage whether or not today's data
# would reach it.
#
# WHAT THIS CANNOT ENFORCE, SAID PLAINLY RATHER THAN FAKED:
#   * The two evidence floors — fewer than two suppliers on the lot, and fewer
#     than half the field with a resolved accounts category — are runtime
#     conditions over data the page assembles in the browser. This gate can see
#     whether a guard of roughly that shape exists in the source (the same
#     technique as the `feedOnly` guard in check_compare); it cannot prove the
#     guard fires, and it does not claim to.
#   * "Every name rendered resolves to a supplier record carrying that
#     framework" is a render-time fact for the same reason. What IS enforced is
#     the other end of it: every company in the data must resolve to a supplier
#     this repo actually holds.
#   * Whether a probable match is excluded from the size bands. What is
#     enforced is that it carries no figures, and that the source reads
#     matchConfidence at all when probable matches are present — code that
#     never looks at the field cannot be filtering on it.

# The statutory categories, from the method doc's table. Companies House
# publishes other values; mapping one of them belongs in the refresh script and
# in that table, NOT in a quietly widened enum here. A band a reader cannot look
# up is a band nobody can audit.
ACCOUNTS_CATEGORIES = {
    "micro-entity", "small", "small-abridged", "medium", "full", "group", "dormant",
}
# The three statutory thresholds. There is no fourth: "large" is not a
# threshold, it is the name for being above the medium one.
THRESHOLD_BANDS = {"micro", "small", "medium"}
BAND_LABELS = THRESHOLD_BANDS | {"large"}
MATCH_CONFIDENCE = {"confirmed", "probable", "corroborated"}
# Ordering only, for readability in messages below - not a comparison table.
MATCH_CONFIDENCE_ORDER = ["probable", "corroborated", "confirmed"]

# A share claim, in the words it would actually be written in. Deliberately
# phrase-based: bare "share" is the Share button on the interview pack, and bare
# "position" is a CSS property. Both would false-FAIL, and a false FAIL blocks
# the unattended refresh workflows from committing — see the long note above
# check_source_links for why that is the worse outcome.
SHARE_CTX = re.compile(
    r"market\s*share|share\s*of\s*(?:the\s*)?(?:market|lot|framework|field)|"
    r"field\s*position|position\s*band|of\s*th(?:is|e)\s*(?:market|lot)|"
    r"share\s*(?:pc|pct|percent)|(?:pc|pct|percent)\s*of\s*(?:the\s*)?market",
    re.I)

# CSS lengths that legitimately end in a percent sign. The property name must be
# followed IMMEDIATELY by its colon, which is what keeps "Position band: 12%"
# out of the exclusion — hence a list of LENGTH properties, not of CSS
# properties. The value may contain quotes and plus signs, because in this repo
# a width is nearly always built by string concatenation.
CSS_LENGTH = re.compile(
    r"\b(?:width|height|max-width|min-width|max-height|min-height|top|left|right|"
    r"bottom|margin(?:-\w+)?|padding(?:-\w+)?|flex|flex-basis|basis|gap|inset|"
    r"border-radius|radius|translate|translatex|translatey|background-size|"
    r"background-position|stroke-dashoffset|size)\s*:\s*[^;{}]{0,30}$", re.I)

# A count typed into rendered prose. Same failure class as the cluster `rule`
# count in check_compare: the sentence and the rows drift apart, and the page
# states a number that its own table contradicts.
COUNT_IN_PROSE = re.compile(
    r"\b(?:\d+|one|two|three|four|five|six|seven|eight|nine|ten|eleven|twelve)\s+"
    r"(?:suppliers?|companies|competitors?|firms?|manufacturers?|files?|filed)\b", re.I)
# ...except where the number is the THRESHOLD being refused, not a count of what
# was rendered. "Only one supplier on this lot" and "fewer than two suppliers on
# the lot" are the evidence floor's own honest empty states — the exact strings
# the method doc requires — and a gate that fails on those is a gate that gets
# the empty state deleted to make a push go through. That is the failure this
# whole file exists to prevent, pointed the wrong way.
COUNT_QUALIFIED = re.compile(r"(?:only|than|least|fewer|under|below)\s+$", re.I)

CO_SUFFIX = re.compile(r"\b(?:limited|ltd|plc|llp|llc|inc|incorporated)\b", re.I)


def _js_scan(src):
    """Blank out comments (length preserved) and return the string-literal spans.

    Literal-aware on purpose. A regex that strips `//` comments eats the tail of
    every "https://..." in the file, and the lines this check reads are exactly
    the lines that carry URLs. Comments are BLANKED rather than removed so the
    offsets still point at the real line, and they are excluded from the scan at
    all because a check that trips on the comment explaining the rule is a check
    somebody deletes — test_verify.py strips comments before its own temp-path
    guard for that same reason.
    """
    out = list(src)
    spans = []
    i, n, quote, start = 0, len(src), None, 0
    while i < n:
        c = src[i]
        if quote:
            if c == "\\":
                i += 2
                continue
            if c == quote:
                spans.append((start, i + 1))
                quote = None
            i += 1
            continue
        if c == "\\":                      # an escape inside a regex literal
            i += 2
            continue
        if c in "\"'`":
            quote, start = c, i
            i += 1
            continue
        if c == "/" and i + 1 < n and src[i + 1] == "/":
            while i < n and src[i] != "\n":
                out[i] = " "
                i += 1
            continue
        if c == "/" and i + 1 < n and src[i + 1] == "*":
            j = src.find("*/", i + 2)
            j = n if j < 0 else j + 2
            for k in range(i, j):
                if out[k] != "\n":
                    out[k] = " "
            i = j
            continue
        i += 1
    return "".join(out), spans


def _line_at(src, i):
    a = src.rfind("\n", 0, i) + 1
    b = src.find("\n", i)
    return src[a:(len(src) if b < 0 else b)]


def _norm_co(name):
    """A company name flattened enough that "GBUK GROUP LIMITED" meets "GBUK Group".

    Deliberately shallow. Stripping more — "group", "healthcare", "UK" — would
    start matching different companies to each other, and medtech is full of
    similarly-named entities: the seed already records that Abbott Diabetes Care
    was formerly MediSense (U.K.) Holding Ltd.
    """
    s = re.sub(r"[^\w\s&-]", " ", str(name or "").lower())
    s = CO_SUFFIX.sub(" ", s)
    return re.sub(r"\s+", " ", s).strip()


WEBSITE_ROUTE_PHRASE = "published on the company's own website"


def _seed_by_name():
    """Seed suppliers keyed by their exact `name`. Empty dict if unreadable."""
    doc = load("supplier-seed.json")
    if not isinstance(doc, dict):
        return {}
    return {sup.get("name"): sup for sup in (doc.get("suppliers") or [])
            if isinstance(sup, dict) and sup.get("name")}


DEAD_STATUSES = {"dissolved", "closed", "converted-closed", "removed",
                 "liquidation", "administration", "receivership",
                 "insolvency-proceedings"}
# "active" is live. "open" is the normal live state of a BR/FC overseas UK
# establishment and "registered" of an OE overseas entity — neither is dead.


def _check_dead_company_matches(companies, seed_by_name):
    """A company cannot hold a framework awarded after it ceased to exist.

    WHY THIS IS A PUBLISH GATE AND NOT A REPORT. On 03/09/2026 three suppliers
    were showing members a struck-off company as their identity — HC21 (UK) Ltd
    as MISS TINA'S HC21 LTD, a takeaway dissolved in 2018; Gemini Surgical as a
    company dissolved in 2017; Semperit as a shell struck off in 2025. None was
    caught by match_check.py, which had no dissolved check, and match_check.py
    is a report somebody has to remember to run. `^o238`. A report nobody runs
    is how this sat there for a fortnight, so the check lives here too, where
    nothing can ship past it.

    WHY IT DOES NOT SIMPLY FAIL ON "dissolved". A supplier genuinely can be
    dissolved and saying so is correct — Emmat Medical (03621176, dissolved
    07/07/2026, `^o204`) and BK Medical UK are real examples, and a supplier
    going under is intelligence a member wants, not something to hide. Failing
    all of them would make a gate people route around. What is never possible is
    a company holding a framework awarded after it died.

    The test is deliberately the mirror of the incorporation test: check 5 in
    match_check.py catches a company born too late, this catches one that died
    too early. Both compare against the framework year the seed itself asserts,
    so the data is checked against the data, not against a hunch.
    """
    for name in sorted(companies):
        rec = companies[name]
        if not isinstance(rec, dict) or not rec.get("companyNumber"):
            continue
        status = str(rec.get("status") or "").lower()
        if status not in DEAD_STATUSES:
            continue
        supplier = seed_by_name.get(name)
        if not supplier:
            continue
        years = []
        for fw in supplier.get("frameworks") or []:
            years += [int(y) for y in
                      re.findall(r"\b((?:19|20)\d{2})\b", str(fw.get("dates") or ""))]
        if not years:
            continue
        earliest = min(years)
        ceased = str(rec.get("dissolvedOn") or "")[:4]
        if not ceased.isdigit():
            # Dead but with no cessation date recorded — liquidation and
            # administration have none until they finish. Not publishable as a
            # fault, but a member is being shown a company in trouble, so say so.
            WARN("company-report", "%s is matched to %s (%s), which is %s on the register. "
                                   "Not a fault, but check the supplier still trades through "
                                   "that entity."
                 % (name, rec.get("registeredName"), rec.get("companyNumber"), status))
            continue
        if int(ceased) < earliest:
            FAIL("company-report", "%s is matched to %s (%s), %s on %s — but this supplier is "
                                   "recorded as holding a framework starting %d, after that "
                                   "company ceased to exist. It cannot be the holder. Clear the "
                                   "number or record the right one; never publish an identity "
                                   "the register contradicts."
                 % (name, rec.get("registeredName"), rec.get("companyNumber"),
                    status, rec.get("dissolvedOn"), earliest))
        else:
            WARN("company-report", "%s is matched to %s (%s), %s on %s. That is after its "
                                   "earliest framework (%d), so it is plausible and is reported "
                                   "to members as real intelligence rather than hidden."
                 % (name, rec.get("registeredName"), rec.get("companyNumber"),
                    status, rec.get("dissolvedOn"), earliest))


def _check_website_proofs(companies):
    """Route 2 must be able to show its working, or it is not a route.

    A record confirmed by route 2 (docs/COMPANY-REPORT-METHOD.md — the number the
    company publishes on its own site) claims a source a reader can open. This is
    the invariant root rule 14 asks for: it fails if the chain from evidence to
    published confidence ever breaks, in either direction.

      * a record whose `matchedOn` claims route 2 must have a matching
        `companyNumberProof` in supplier-seed.json, with the SAME number, a URL
        and a verbatim evidence string;
      * a seed proof must not be malformed, or refresh_companies_house.py will
        silently ignore it and the supplier stays probable for no visible reason.

    Without this, a bug that dropped `companyNumberProof` on the seed rewrite —
    exactly the failure mode the 14/08/2026 commit warns about, where the nightly
    rebuild destroys index-only edits — would leave records asserting a website
    source that no longer exists anywhere in the repo.
    """
    seed = load("supplier-seed.json")
    if not isinstance(seed, dict):
        WARN("company-report", "could not read supplier-seed.json, so website-proved company "
                               "numbers were not checked against their evidence.")
        return

    proofs = {}
    for s in (seed.get("suppliers") or []):
        if not isinstance(s, dict):
            continue
        p = s.get("companyNumberProof")
        if p is None:
            continue
        name = s.get("name")
        if not isinstance(p, dict):
            FAIL("company-report", "supplier %r carries a companyNumberProof that is not a "
                                   "record. It will be ignored, and the supplier will stay "
                                   "`probable` with nothing on the page saying why." % name)
            continue
        number = str(p.get("number") or "").strip().upper()
        if not re.match(r"^(?:[A-Z]{2}\d{6}|\d{8})$", number):
            FAIL("company-report", "supplier %r records a companyNumberProof number %r, which is "
                                   "not a company number (eight digits, or two letters and six)."
                                   % (name, p.get("number")))
        if not str(p.get("url") or "").strip() or not str(p.get("evidence") or "").strip():
            FAIL("company-report", "supplier %r records a companyNumberProof with no %s. Route 2 "
                                   "confirms a company number by quoting the company's own page — "
                                   "a proof nobody can open is not a proof, and must not raise a "
                                   "record to `confirmed`."
                                   % (name, "url" if not str(p.get("url") or "").strip() else "evidence"))
        if name:
            proofs[name] = number

    for name in sorted(companies):
        rec = companies[name]
        if not isinstance(rec, dict):
            continue
        if WEBSITE_ROUTE_PHRASE not in str(rec.get("matchedOn") or ""):
            continue
        if name not in proofs:
            FAIL("company-report", "company %r is confirmed on the strength of a number published "
                                   "on its own website, but supplier-seed.json holds no "
                                   "companyNumberProof for it. The evidence has been lost and the "
                                   "page is citing a source this repo can no longer produce." % name)
            continue
        held = str(rec.get("companyNumber") or "").strip().upper()
        if held != proofs[name]:
            FAIL("company-report", "company %r is confirmed by website proof of %s, but the record "
                                   "carries company number %s. The confirmation belongs to a "
                                   "different company from the one whose finances are published."
                                   % (name, proofs[name], held or "(none)"))



def _check_candidate_wording(companies):
    """A seed record must not still call a number unverified after it was confirmed.

    `companyNumberCandidate` is written by backfill_seed_from_frameworks.py when a
    number is first found by NAME SEARCH, and its `matchedOn` says so in terms:
    "NOT verified against a number published by the company". That sentence is true
    on the day it is written. It stops being true the moment
    confirm_company_numbers.py and refresh_companies_house.py raise the company to
    `matchConfidence: "confirmed"` in data/company-financials.json — and nothing was
    updating the seed block when that happened, so 54 records were still calling a
    confirmed number unverified on 27/08/2026. Lou read that as "probably wrong",
    which is exactly the wrong impression: the number had been proved off the
    company's own website.

    This is the same class of failure as `_check_website_proofs` above and is held
    the same way: the two files may only be separated by a bug, and the gate is what
    notices. Root rule 18 — a superseded statement is corrected, never left standing.

    HARD CHECK, no baseline. It was cleared to zero on 27/08/2026.

    Note it deliberately does NOT touch the 804 records that are genuinely still
    `probable`. Their wording is correct and is the honest empty state the Company
    Report renders as "IDENTITY NOT CONFIRMED".

    A disagreement stops being "unchecked" the moment a human resolves it. When
    that happens the record is stamped `supersededOn` / `supersededBy`, kept as
    the audit trail of the original name search rather than deleted (Polyco is
    the case that exposed this: 06916369 was a same-named wood-products company
    in Warrington, settled 13/09/2026 against 02000388 in
    data/company-match-overrides.json). A record carrying that stamp has already
    been checked by hand — it is the FAIL, not the disagreement, that would be
    a superseded statement left standing.
    """
    seed = load("supplier-seed.json")
    if not isinstance(seed, dict):
        return                              # _check_website_proofs already warned

    stale, disagree = [], []
    for s in (seed.get("suppliers") or []):
        if not isinstance(s, dict):
            continue
        cand = s.get("companyNumberCandidate")
        if not isinstance(cand, dict):
            continue
        if cand.get("supersededBy"):
            continue                        # already resolved by hand, audit trail only
        rec = companies.get(s.get("name")) or {}
        if str(rec.get("matchConfidence") or "").lower() != "confirmed":
            continue
        held = str(cand.get("number") or "").strip().upper()
        conf = str(rec.get("companyNumber") or "").strip().upper()
        if held and conf and held != conf:
            disagree.append("%s: seed candidate %s, confirmed %s" % (s.get("name"), held, conf))
            continue
        if "NOT verified" in str(cand.get("matchedOn") or ""):
            stale.append(s.get("name"))

    _ratchet("company-report", "candidate_says_unverified_after_confirmation",
             len(stale), stale,
             "seed records still calling a CONFIRMED company number unverified",
             "Rewrite that record's companyNumberCandidate.matchedOn to say how the number "
             "was confirmed, and set confidence to 'confirmed'. The wording reads as "
             "'probably wrong' to anyone who opens the file.")

    for d in disagree:
        FAIL("company-report", "a seed companyNumberCandidate names a different company number "
                               "from the one the Company Report publishes as confirmed (%s). Two "
                               "sourced numbers disagreeing is a fact to check by hand, never a "
                               "tie for code to break." % d)



SUPPLIER_FILES = ("supplier-seed.json", "supplier-index.json")


def _supplier_universe(files=SUPPLIER_FILES):
    """Every supplier name and alias this repo holds, normalised. None if unreadable.

    `files` narrows it to one source. supplier-index.json is GENERATED — see
    check_vocab section 1b for why resolving against the seed alone matters.
    """
    names = set()
    seen_file = False
    for fn in files:
        doc = load(fn)
        if not isinstance(doc, dict):
            continue
        seen_file = True
        for s in (doc.get("suppliers") or []):
            if not isinstance(s, dict):
                continue
            for v in [s.get("name")] + list(s.get("aliases") or []):
                k = _norm_co(v)
                if k:
                    names.add(k)
    return names if seen_file else None


# --------------------------------------------------------------------------
# 9. ONE LIST — supplier and speciality vocabulary drift
# --------------------------------------------------------------------------
# WHY THIS EXISTS
# ---------------
# The Hub is supposed to hold ONE list of suppliers, so that adding a supplier
# makes it appear everywhere it should. It does not. On 06/08/2026 an audit
# found the same companies spelled differently in every file that names them:
# BD alone appears as nine distinct strings across five files — "BD / Bard",
# "Bard Access Systems / BD", "Becton Dickinson", "Becton Dickinson (BD)",
# "Becton Dickinson U.K.", "Becton Dickinson UK", "Becton Dickinson UK Ltd" and
# a corrupt record whose whole name is a sentence listing seven companies —
# against a master that calls it "BD — Becton, Dickinson".
#
# That is not cosmetic. app/supplier-search.js and app/company-report.js fall
# back to a SUBSTRING match when the exact name misses, and return the FIRST
# hit. Run every Compare-tab company name through the live find(): 63 return
# "not yet indexed", and of the 42 that only match on a substring, at least
# three land on the wrong company — "Becton Dickinson UK" resolves to the
# corrupt seven-company record, and "KaVo Dental" resolves to Dentaquip Ltd
# because Dentaquip's product list happens to contain the word KaVo. A rep
# reads that as a company report about the firm they typed.
#
# THE RATCHET
# -----------
# 73 of the 196 Compare-tab companies do not resolve today. Failing on that
# now would block every push, including the two scheduled refreshes, so each
# counter carries a baseline: the gate FAILS when a number RISES and WARNS
# when it falls. New drift is blocked from today; the standing backlog is
# worked down by lowering these numbers, never by raising them (rule 13 — if
# the gate and the data disagree, the data is wrong).
#
# The count is only the backstop. The precise catch is the git diff: any
# company name that is NEW in this commit and does not resolve fails by name,
# whatever the totals say. That is what stops the backlog masking a fresh
# mistake.
#
# WHAT THIS DELIBERATELY DOES NOT DO
# ----------------------------------
# It does not judge whether a company is real. 38 of the unresolved names are
# absent from the master entirely (Alpha Laboratories, Bunzl Healthcare,
# Rocialle, Vitalograph...) and are most likely real suppliers nobody has
# indexed yet. The gate says "this name reaches no record", never "delete it".
# It does not merge, rewrite or normalise any data — a mass merge changes what
# members read and needs Lou's sign-off.
VOCAB_BASELINE = {
    # `compare_internal_dupes` REACHED 0 on 07/08/2026 and is now a HARD FAIL
    # with no baseline. Lou's ruling that day: these are one company each and are
    # to be actioned as one. Two differed only in capitalisation
    # (ConvaTec/Convatec, ZOLL/Zoll Medical UK); the other nine differed by a
    # legal suffix or punctuation (Cook (UK) / Cook (UK) Ltd, Penlon / Penlon
    # Limited). All eleven already resolved to a single master through `ref`, so
    # nothing about who they are changes — this settles what the TABLE prints.
    # Where the two spellings were used equally often the master record's own
    # spelling wins; otherwise the one already dominant in the file does.
    #
    # docs/ONE-LIST-AUDIT.md step 5 had advised leaving these, on the grounds
    # that a `co` may be the procurement record's own wording. That was a
    # reasonable default and it has been overridden by the owner, on the specific
    # eleven, with the reasoning recorded here.
    # `supplier_spec_unresolved` REACHED 0 on 07/08/2026 and is now a HARD FAIL
    # with no baseline. It began the day at 5. The last two were "Matched to a
    # tracked product" — a tag fetch_issues.py retired on 05/08/2026 that stayed
    # on two carried-forward index records — and System C's "Social care / local
    # government software", now mapped to `digital`. A supplier tagged with a
    # string nothing can resolve is unreachable from every speciality filter, so
    # a new one must fail rather than accumulate.
    # `alias_steals_name` REACHED 0 on 07/08/2026 and is now a HARD FAIL with no
    # baseline. An alias on record A that is, normalised, record B's own NAME
    # hands A every lookup meant for B, because alias resolution is first-wins.
    # 18 of them: 15 were an auto-detected duplicate carried forward beside its
    # seed original ("Medtronic Limited" beside "Medtronic"), now merged and
    # prevented at source in build_supplier_index.py; 2 were duplicate seed
    # records (Vernacare, Nikkiso), merged with the dropped name kept as an
    # alias; 1 was "Abbott Diagnostics" holding "Abbott Laboratories", which is
    # a different company's registered name and sent every FreeStyle Libre
    # lookup to Abbott's diagnostics arm.
    # A supplier record whose name is a list of companies, not a company.
    #
    # REACHED 0 on 07/08/2026 and is now a HARD FAIL with no baseline. The one
    # offender was "B Braun, Baxter, Becton Dickinson UK Ltd, CODAN, Fannin,
    # GBUK Group Ltd and RPG Medical Ltd", deleted from supplier-index.json the
    # same day. split_companies() stops one being CREATED; the carry-forward
    # guard in build_supplier_index.py stops this one being resurrected; this
    # makes a third one impossible to publish by any route.

    # `compare_index_only` — Compare-tab names that resolve through the
    # GENERATED supplier-index.json but NOT through supplier-seed.json — REACHED
    # 0 on 15/09/2026 and is now a HARD FAIL with no baseline. The index is
    # rebuilt from the seed nightly, so one of these resolves today and resolves
    # nowhere tomorrow: 'Stryker UK' was one, and it cost four consecutive
    # nightly failures and four days of stale data on page 1109 before anyone
    # read the log.
    #
    # It was 17 when the check was written on 11/08/2026, 5 by 12/09/2026, and
    # the last three were decided on 15/09/2026 on Lou's instruction:
    #
    #   'Mölnlycke Health Care' and 'Polyco Healthline' were spellings, not
    #   companies, and became aliases on the record that already held the
    #   company — Mölnlycke, which carried "Molnlycke Health Care Limited" but
    #   not the umlaut spelling the Compare tab prints, and Polyco, whose own
    #   number has been CONFIRMED since 13/09/2026 as 02000388 POLYCO HEALTHLINE
    #   LIMITED, which is that Compare-tab name exactly.
    #
    #   'Nipro Medical UK Ltd' was a different company and got its own record.
    #   06993337 NIPRO MEDICAL UK LTD, against 03936551 NIPRO DIAGNOSTICS (UK)
    #   LIMITED for 'Nipro Medical Europe'. Lou settled it on 15/09/2026 by
    #   reading award notice 2026/S 000-078334 at source, and the Intravenous
    #   Cannula award moved to the company that actually won it. Closing it also
    #   needed scripts/company_match.py to try a verbatim name before stripping
    #   the territory word, because until then both names keyed to
    #   "nipro medical" and neither resolved.
}

# A name is a list-of-companies, not a company: two or more commas AND a
# conjunction. "BD — Becton, Dickinson" and "Cardinal Health U.K. 432 Ltd"
# both survive this; the seven-company record does not.
LIST_AS_NAME = re.compile(r"\band\b", re.I)


def _compare_companies(sup):
    """Distinct `co` strings across every speciality's supplier rows, in order."""
    out, seen = [], set()
    for blk in ((sup or {}).get("specialities") or {}).values():
        for row in ((blk or {}).get("suppliers") or []):
            co = (row or {}).get("co")
            if isinstance(co, str) and co.strip() and co not in seen:
                seen.add(co)
                out.append(co)
    return out


def _ratchet(check, key, actual, offenders, what, fix):
    """FAIL when a drift count rises above its baseline; WARN when it falls.

    Never silent: a standing backlog that stops being mentioned is a backlog
    that stops being worked.

    A key ABSENT from VOCAB_BASELINE is a backlog that has been cleared to zero
    and graduated to a hard check — the last step of the ratchet, per
    docs/ONE-LIST-AUDIT.md section D. Baseline 0, so a single offender fails the
    build. Deleting the entry is what makes that permanent: there is no longer a
    number anyone can quietly raise.
    """
    base = VOCAB_BASELINE.get(key, 0)
    graduated = key not in VOCAB_BASELINE
    sample = ", ".join(repr(o) for o in sorted(offenders)[:8])
    more = "" if len(offenders) <= 8 else " (+%d more)" % (len(offenders) - 8)
    if graduated:
        if actual:
            FAIL(check, "%s: %d. This reached zero and is now a hard check with no "
                        "baseline — it must stay at zero. %s Offenders: %s%s"
                        % (what, actual, fix, sample, more))
        return
    if actual > base:
        FAIL(check, "%s rose from %d to %d. %s Offenders: %s%s"
                    % (what, base, actual, fix, sample, more))
    elif actual < base:
        WARN(check, "%s is down to %d from a baseline of %d — lower "
                    "VOCAB_BASELINE[%r] to %d so it cannot drift back."
                    % (what, actual, base, key, actual))
    else:
        WARN(check, "%s: %d, unchanged against the recorded baseline. Standing "
                    "backlog, not new drift." % (what, actual))


def check_vocab(sup, products, specmap, index, comptab_js):
    """One list, or an honest count of how far from one list this repo is."""
    if sup is None:
        return                              # check_suppliers already warns

    universe = _supplier_universe()
    if universe is None:
        WARN("vocab", "neither supplier-seed.json nor supplier-index.json could be read, "
                      "so no supplier name can be reconciled. Nothing checked.")
        return

    # -- 1. Compare-tab companies that reach no supplier record --------------
    companies = _compare_companies(sup)
    unresolved = [c for c in companies if _norm_co(c) not in universe]

    # The precise catch: a name NEW in this commit that resolves to nothing.
    # Counts can hide this — remove one old offender, add one new one, and the
    # total is unchanged while a fresh mistake ships.
    was = committed("data/compare-suppliers.json")
    if was is not None:
        before = set(_compare_companies(was))
        fresh = [c for c in unresolved if c not in before]
        if fresh:
            FAIL("vocab", "new supplier name(s) on the Compare tab that reach no record in "
                          "supplier-seed.json or supplier-index.json: %s. A rep who reads "
                          "this name on Compare and types it into Supplier Search gets "
                          "“not yet indexed”, or worse, the first company whose "
                          "products happen to contain the words. Add the company to the "
                          "seed, or add this spelling to an existing record's `aliases`."
                 % ", ".join(repr(c) for c in sorted(fresh)))

    _ratchet("vocab", "compare_unresolved", len(unresolved), unresolved,
             "Compare-tab companies reaching no supplier record",
             "Every name here must exist in supplier-seed.json, as a `name` or in `aliases`.")

    # -- 1b. Names that resolve ONLY through the GENERATED index -------------
    # supplier-index.json is rebuilt from supplier-seed.json on every daily
    # refresh, so a name carried only by the index resolves today and stops
    # resolving the moment the index is rebuilt.
    #
    # This is not hypothetical. 'Stryker UK' lived in the index and not in the
    # seed. Every push went GREEN, because verify.yml gates the COMMITTED index
    # and the committed index still held the name. refresh.yml rebuilds the
    # index BEFORE it gates, so only the nightly job could see the break: it
    # failed on 08, 09, 10 and 11/08/2026 and the Compare tab served 07/08 data
    # to paying members for four days while looking current.
    #
    # Check 1 above cannot catch this — it resolves against seed AND index, so
    # it is green until the rebuild. This one names it on the commit that
    # introduces it, which is the only cheap moment to fix it.
    seed_only_universe = _supplier_universe(("supplier-seed.json",))
    if seed_only_universe is None:
        WARN("vocab", "supplier-seed.json could not be read, so no name could be checked "
                      "for index-only resolution — the failure mode that froze the "
                      "Compare tab for four days in August 2026 is unguarded this run.")
    else:
        index_only = [c for c in companies
                      if _norm_co(c) not in seed_only_universe
                      and _norm_co(c) in universe]
        _ratchet("vocab", "compare_index_only", len(index_only), index_only,
                 "Compare-tab companies resolving only through the generated supplier index",
                 "supplier-index.json is rebuilt from the seed every night, so these "
                 "resolve now and will not after the next rebuild. Add each spelling to "
                 "the matching record's `aliases` in supplier-seed.json.")

    # -- 2. The same company spelled two ways in the same file ---------------
    groups = {}
    for c in companies:
        groups.setdefault(_norm_co(c), set()).add(c)
    dupes = {k: sorted(v) for k, v in groups.items() if len(v) > 1}
    _ratchet("vocab", "compare_internal_dupes", len(dupes),
             [" / ".join(v) for v in dupes.values()],
             "companies spelled more than one way inside compare-suppliers.json",
             "Pick the master's spelling; the Compare tab lists them as separate companies.")

    # -- 3. The two speciality vocabularies -----------------------------------
    # A speciality has to be added ONCE. Today it has to be added to
    # products.json (which fills the dropdown on page 1109 and the Stakeholder
    # Mapper) AND to speciality-map.json (which Meeting Prep and the Company
    # Report reconcile supplier records through). Miss either and the
    # speciality exists in half the Hub.
    specs = {s.get("id") for s in (products or {}).get("SPECS") or [] if s.get("id")}
    canon = {s.get("id") for s in (specmap or {}).get("canonicalSpecialities") or []
             if s.get("id")}
    if specs and canon:
        diff = specs ^ canon
        _ratchet("vocab", "spec_vocab_mismatch", len(diff), sorted(diff),
                 "speciality ids in products.json SPECS but not speciality-map.json "
                 "canonicalSpecialities, or the reverse",
                 "A speciality in only one of the two is selectable in half the tools.")

    # -- 4. Supplier speciality strings that resolve to nothing --------------
    # supplier.specialities is free text. speciality-map.json exists to
    # reconcile it. A string in neither the canonical labels nor the map is a
    # supplier that no speciality filter can reach.
    if canon:
        labels = {s.get("label") for s in (specmap or {}).get("canonicalSpecialities") or []}
        mapped = set((specmap or {}).get("supplierSpecialityMap") or {})
        strings = set()
        for s in ((index or {}).get("suppliers") or []):
            for x in (s.get("specialities") or []):
                if isinstance(x, str) and x.strip():
                    strings.add(x)
        orphan = sorted(x for x in strings if x not in labels and x not in mapped)
        _ratchet("vocab", "supplier_spec_unresolved", len(orphan), orphan,
                 "supplier speciality strings resolving to no canonical speciality",
                 "Add the string to speciality-map.json supplierSpecialityMap, or fix "
                 "whatever wrote it.")

    # -- 5. A supplier record that is not one supplier -----------------------
    malformed = [s.get("name") for s in ((index or {}).get("suppliers") or [])
                 if isinstance(s.get("name"), str)
                 and s["name"].count(",") >= 2 and LIST_AS_NAME.search(s["name"])]
    # -- 6. An alias that is really another record's name ---------------------
    # Alias lookup is first-wins, so this does not just create a duplicate: it
    # silently redirects every reference to the record that owns the name.
    steals = []
    for fn in ("supplier-seed.json", "supplier-index.json"):
        doc = load(fn)
        if not isinstance(doc, dict):
            continue
        recs = [r for r in (doc.get("suppliers") or []) if isinstance(r, dict) and r.get("name")]
        own = {}
        for r in recs:
            own.setdefault(_norm_co(r["name"]), r["name"])
        for r in recs:
            for a in r.get("aliases") or []:
                k = _norm_co(a)
                if k in own and own[k] != r["name"]:
                    steals.append("%s: alias %r is %r's own name" % (r["name"], a, own[k]))
    _ratchet("vocab", "alias_steals_name", len(steals), steals,
             "aliases that are another supplier record's own name",
             "Alias lookup is first-wins, so the wrong record answers for that name. "
             "Remove the alias, or merge the two records.")

    _ratchet("vocab", "malformed_supplier_names", len(malformed), malformed,
             "supplier records whose name is a list of companies rather than a company",
             "build_supplier_index.py lifted a notice's whole supplier field into a "
             "record. Supplier Search will return it to anyone typing any name in it.")

    # -- 6. The baked fallback must reach the master -------------------------
    # HARD FAIL, no baseline: app/comptab.js carries vascular and continence
    # inline so the Compare tab is never empty if the fetch fails. It is clean
    # today and there is no reason it may ever stop being — it is 16 names.
    m = re.search(r"^var D=(\{.*\});\s*$", comptab_js or "", re.M)
    if m:
        try:
            baked = json.loads(m.group(1))
        except Exception:
            WARN("vocab", "app/comptab.js `var D=` is no longer a plain JSON literal, so the "
                          "baked fallback's company names cannot be reconciled.")
            baked = None
        if baked:
            bad = sorted({row["co"] for blk in baked.values()
                          for row in (blk.get("suppliers") or [])
                          if isinstance(row.get("co"), str)
                          and _norm_co(row["co"]) not in universe})
            if bad:
                FAIL("vocab", "app/comptab.js's baked fallback names companies that reach no "
                              "supplier record: %s. This is what members see when the data "
                              "fetch fails, so it is the one supplier list with no way to "
                              "correct it after publication."
                     % ", ".join(repr(b) for b in bad))


def check_company_report(financials, report_js):
    if financials is None and not (report_js or "").strip():
        return                              # feature not built yet — nothing to gate

    clean, spans = _js_scan(report_js or "")
    has_js = bool(clean.strip())

    # ---- source invariants -------------------------------------------------
    if has_js:
        # THE PERCENTAGE INVARIANT. Nobody holds market-share data — Drive
        # DeVilbiss's own commercial director told James Moloney their internal
        # figure is a guess — so a percentage published as share is an invented
        # fact, which is the 24/07/2026 class of error with a different label on
        # it. What may be published is a position band: the count on the lot,
        # and each supplier's statutory accounts category.
        offending = []
        for a, b in spans:
            for m in re.finditer("%", clean[a:b]):
                i = a + m.start()
                if CSS_LENGTH.search(clean[max(0, i - 40):i]):
                    continue                # width:100%, translate(-50%) and friends
                line = _line_at(clean, i).strip()
                if SHARE_CTX.search(line) and line not in offending:
                    offending.append(line)
        for line in offending[:5]:
            FAIL("company-report", "app/company-report.js emits a percent sign in a market-share "
                                   "context: %r. Market share is published as a POSITION BAND and "
                                   "never as a percentage — nobody has the underlying data, so a "
                                   "figure here is invented, not measured. Print the count on the "
                                   "lot and the statutory accounts categories instead."
                                   % line[:140])
        if len(offending) > 5:
            FAIL("company-report", "...and %d further percent sign(s) in a share context "
                                   "(suppressed)." % (len(offending) - 5))

        # A share computed but rendered without the sign is the same claim. This
        # WARNS rather than fails, because the identical arithmetic legitimately
        # sizes a bar in a counts chart and nothing in the source distinguishes
        # the two — a FAIL here would block a push over a bar width.
        for m in re.finditer(r"\*\s*100\b", clean):
            line = _line_at(clean, m.start()).strip()
            if SHARE_CTX.search(line) and not CSS_LENGTH.search(clean[max(0, m.start() - 40):m.start()]):
                WARN("company-report", "app/company-report.js computes a percentage on a line "
                                       "about market share or field position: %r. If that number "
                                       "reaches the page it is an invented market share; if it is "
                                       "only a bar width it is fine. The gate cannot tell them "
                                       "apart from the source — check it." % line[:140])
                break

        # THE COUNT INVARIANT. Same failure class as the cluster `rule` count in
        # check_compare: prose drifted from the data it described. A count in a
        # rendered string is typed, so it cannot follow the rows.
        typed = []
        for a, b in spans:
            lit = clean[a:b]
            for m in COUNT_IN_PROSE.finditer(lit):
                if COUNT_QUALIFIED.search(lit[max(0, m.start() - 16):m.start()]):
                    continue                # "only one supplier", "fewer than two suppliers"
                if lit not in typed:
                    typed.append(lit)
                break
        for lit in typed[:5]:
            FAIL("company-report", "app/company-report.js has a count typed into rendered prose: "
                                   "%r. The sentence must be built from the rows it describes "
                                   "(the length of the list you are about to render), or it states "
                                   "a number the table beneath it contradicts — which is exactly "
                                   "what the cluster `rule` count check exists to stop."
                                   % lit[:120])
        if len(typed) > 5:
            FAIL("company-report", "...and %d further typed count(s) in rendered prose "
                                   "(suppressed)." % (len(typed) - 5))

        # The evidence floors, as far as a source read can see them. This
        # recognises a SHAPE — it does not prove the floor fires. Said here
        # rather than left implied.
        if not re.search(r"<\s*2\b|<\s*=\s*1\b", clean):
            WARN("company-report", "app/company-report.js contains nothing shaped like the "
                                   "two-supplier evidence floor. One supplier on a framework is a "
                                   "framework with one supplier, not a competitive field, and the "
                                   "panel must refuse to render. This gate can only recognise the "
                                   "shape of that guard in the source; it cannot prove it fires.")
        # `known/2`, `known*2 < total`, `*0.5` and the word "half" are all the
        # same guard written four ways. Recognising all four keeps this quiet
        # once the floor is really there — a warning that fires on correct code
        # is the noise that teaches people to skim the gate's output. It is also
        # held back until the accounts categories exist at all: the floor guards
        # a comparison of resolved categories, and nagging for it while there is
        # no such data is nagging for something nobody can write yet.
        if financials is not None and not re.search(
                r"/\s*2\b|\*\s*2\b|\*\s*0?\.5\b|half", clean, re.I):
            WARN("company-report", "app/company-report.js contains nothing shaped like the "
                                   "half-the-field floor. A size comparison built on a third of "
                                   "the lot is not a size comparison. Same limitation: the gate "
                                   "sees a shape, not a behaviour.")

    if financials is None:
        WARN("company-report", "app/company-report.js is present but data/company-financials.json "
                               "is not, so every company fact and every size band in it is "
                               "unchecked. The source invariants above ran; nothing else did.")
        return

    # ---- data ---------------------------------------------------------------
    if not isinstance(financials, dict):
        FAIL("company-report", "data/company-financials.json is not a JSON object.")
        return
    if not has_js:
        WARN("company-report", "data/company-financials.json is present but app/company-report.js "
                               "is not, so the percentage invariant and the typed-count invariant "
                               "could not be checked at all. They are source checks.")

    companies = financials.get("companies")
    if not isinstance(companies, dict) or not companies:
        FAIL("company-report", "data/company-financials.json carries no companies. Refusing to "
                               "publish a company-facts panel with nothing in it — an honest empty "
                               "state is the page's job, not an empty data file's.")
        return

    as_of = as_date(financials.get("dataAsOf"))
    if not as_of:
        FAIL("company-report", "data/company-financials.json has no usable dataAsOf (%r). Every "
                               "figure on this panel is quoted as at a date."
                               % financials.get("dataAsOf"))
    elif as_of > today():
        FAIL("company-report", "data/company-financials.json is stamped dataAsOf %s, a date in the "
                               "future. Companies House cannot have been read tomorrow." % as_of)

    banded = sorted(n for n, r in companies.items()
                    if isinstance(r, dict) and str(r.get("accountsCategory") or "").strip())
    th = financials.get("thresholds")
    if not isinstance(th, dict) or not th:
        if banded:
            FAIL("company-report", "%d company record(s) carry an accountsCategory but the file has "
                                   "no `thresholds` block. A band assigned without the threshold it "
                                   "was assigned under is unauditable — and the thresholds changed "
                                   "for periods beginning on or after 6 April 2025, so which set "
                                   "was used is the whole question. e.g. %s"
                                   % (len(banded), ", ".join(banded[:3])))
    else:
        read_on = as_date(th.get("readOn"))
        if not read_on:
            FAIL("company-report", "the `thresholds` block has no usable readOn (%r). An undated "
                                   "threshold cannot be checked against the rules in force when "
                                   "the band was assigned." % th.get("readOn"))
        elif read_on > today():
            FAIL("company-report", "the `thresholds` block says it was read on %s, a date in the "
                                   "future." % read_on)
        src_url = str(th.get("readFrom") or "").strip()
        if not src_url:
            FAIL("company-report", "the `thresholds` block has no readFrom. The statutory figures "
                                   "are a fact with a shelf life; without the page they were read "
                                   "from, nobody can re-check them.")
        elif not src_url.startswith("https://"):
            FAIL("company-report", "the `thresholds` block cites a non-HTTPS source (%r)."
                                   % src_url[:70])
        if not (th.get("appliesTo") or "").strip():
            WARN("company-report", "the `thresholds` block does not say which accounting periods "
                                   "it applies to, so a reader cannot tell whether a band was "
                                   "assigned under the pre- or post-April-2025 figures.")
        bands = th.get("bands")
        if not isinstance(bands, dict) or not bands:
            if banded:
                FAIL("company-report", "the `thresholds` block carries no band figures, so the page "
                                       "would print a band with no threshold beside it. The whole "
                                       "point of the band is that a reader can look the figure up.")
        else:
            odd = sorted(set(bands) - THRESHOLD_BANDS)
            if odd:
                FAIL("company-report", "the `thresholds` block invents band(s) %s. The statutory "
                                       "set is %s — 'large' is not a threshold, it is the name for "
                                       "being above the medium one. A band nobody legislated is a "
                                       "band we made up."
                                       % (", ".join(repr(o) for o in odd),
                                          ", ".join(sorted(THRESHOLD_BANDS))))

    universe = _supplier_universe()
    if universe is None:
        WARN("company-report", "could not read supplier-seed.json or supplier-index.json, so the "
                               "companies in this file were not checked against the suppliers this "
                               "repo actually holds.")

    _check_website_proofs(companies)
    _check_candidate_wording(companies)
    _check_dead_company_matches(companies, _seed_by_name())

    probable = []
    probable_with_cat = []
    corroborated = []
    corroborated_with_cat = []
    for name in sorted(companies):
        rec = companies[name]
        who = "company %r" % name
        if not isinstance(rec, dict):
            FAIL("company-report", "%s is not a record." % who)
            continue

        conf = str(rec.get("matchConfidence") or "").strip().lower()
        if conf not in MATCH_CONFIDENCE:
            FAIL("company-report", "%s records matchConfidence %r. It must be one of %s — a third "
                                   "value slips past a `=== 'probable'` filter and a name-search "
                                   "match then feeds the size bands, which is how the wrong "
                                   "company's finances get attached to a named business."
                                   % (who, rec.get("matchConfidence"),
                                      ", ".join(sorted(MATCH_CONFIDENCE))))
        if conf == "probable":
            probable.append(name)
        if conf == "corroborated":
            corroborated.append(name)

        # OFFICERS ARE A CONFIRMED-ONLY FACT. Naming a board on a match that is
        # only probable or only corroborated is the 24/07/2026 false-job-changes
        # failure with a different label on it — see test T1.
        if conf != "confirmed" and rec.get("officers") is not None:
            FAIL("company-report", "%s has matchConfidence %r but carries an officers block. "
                                   "Officers are fetched for CONFIRMED matches only — naming a "
                                   "board on a match that is not confirmed by name attaches real "
                                   "people to the wrong company." % (who, conf))

        # CORROBORATEDBY IS THE CORROBORATED TIER'S OWN EVIDENCE FIELD. It must
        # be present (and non-empty) exactly when the tier is 'corroborated',
        # never as decoration on a probable or confirmed record.
        cb = rec.get("corroboratedBy")
        if conf == "corroborated" and not (isinstance(cb, str) and cb.strip()):
            FAIL("company-report", "%s has matchConfidence 'corroborated' but no corroboratedBy "
                                   "— root rule 14 requires the ONE independent corroborator to be "
                                   "named so a reader can judge the attachment before reading it "
                                   "as fact." % who)
        elif conf != "corroborated" and cb not in (None, ""):
            FAIL("company-report", "%s has matchConfidence %r but carries a corroboratedBy value "
                                   "(%r). That field belongs to the corroborated tier only."
                                   % (who, conf, cb))

        # NULL MEANS NOT DISCLOSED, AND 0 DOES NOT.
        # Small and micro companies are legally permitted to omit the profit and
        # loss account, and most UK medtech subsidiaries do. The page renders
        # null as "turnover not disclosed"; a 0 renders as a figure, and tells a
        # rep a trading company turned over nothing. It is a parse bug.
        for field in ("turnoverGBP", "employees"):
            v = rec.get(field)
            if v is None:
                continue
            if isinstance(v, bool) or not isinstance(v, (int, float)):
                FAIL("company-report", "%s has %s = %r, which is neither a number nor null."
                                       % (who, field, v))
            elif v == 0:
                FAIL("company-report", "%s has %s = 0. In this file null means 'not disclosed' and "
                                       "the page prints that phrase; 0 prints as a real figure — a "
                                       "trading company with no turnover, or no staff. It is a "
                                       "parse bug, not a fact. Use null." % (who, field))
            elif v < 0:
                FAIL("company-report", "%s has a negative %s (%r) — the same parse bug as a 0, one "
                                       "sign further on." % (who, field, v))

        # A name-search match is a guess about identity, and a corroborated match
        # is sourced but not confirmed BY NAME — neither may carry figures. A
        # wrong or unconfirmed match attaches the wrong company's finances to a
        # named business, which is the whole failure class this file guards.
        if conf in ("probable", "corroborated"):
            for field in ("turnoverGBP", "employees"):
                if rec.get(field) is not None:
                    FAIL("company-report", "%s is a %s match but carries %s = %r. Only a CONFIRMED "
                                           "match feeds a derived claim: medtech is full of "
                                           "similarly-named entities and a wrong or unconfirmed "
                                           "match puts another company's finances against this "
                                           "name. Confirm it by company number or drop the figure."
                                           % (who, conf.upper(), field, rec.get(field)))
            if str(rec.get("accountsCategory") or "").strip():
                if conf == "probable":
                    probable_with_cat.append(name)
                else:
                    corroborated_with_cat.append(name)

        cat = str(rec.get("accountsCategory") or "").strip()
        if cat and cat not in ACCOUNTS_CATEGORIES:
            FAIL("company-report", "%s has accountsCategory %r, which is not one of the statutory "
                                   "categories (%s). If Companies House has started returning a "
                                   "new value, map it in scripts/refresh_companies_house.py and "
                                   "add it to the table in docs/COMPANY-REPORT-METHOD.md — do not "
                                   "widen this list to let an unmapped value through."
                                   % (who, cat, ", ".join(sorted(ACCOUNTS_CATEGORIES))))

        for key in ("band", "sizeBand", "positionBand"):
            lab = str(rec.get(key) or "").strip().lower()
            if lab and lab not in BAND_LABELS:
                FAIL("company-report", "%s carries %s = %r, which is not one of the statutory band "
                                       "labels (%s). A band computed ad hoc is our estimate wearing "
                                       "a legal band's clothes."
                                       % (who, key, rec.get(key), ", ".join(sorted(BAND_LABELS))))

        if rec.get("turnoverGBP") is not None and not str(rec.get("accountsMadeUpTo") or "").strip():
            FAIL("company-report", "%s discloses a turnover with no accountsMadeUpTo. A turnover "
                                   "figure is shown WITH the date the accounts were made up to, "
                                   "never bare — otherwise a 2019 figure reads as this year's."
                                   % who)

        for field in ("accountsMadeUpTo", "incorporated"):
            d = rec.get(field)
            if d in (None, ""):
                continue
            when = as_date(d)
            if not when:
                FAIL("company-report", "%s has an unreadable %s (%r)." % (who, field, d))
            elif when > today():
                FAIL("company-report", "%s has %s = %s, a date in the future." % (who, field, when))

        # PHANTOM COMPANY. Every company on this panel must be one this repo
        # holds a supplier record for. A name that resolves to nothing is a
        # company we have invented a report about.
        if universe:
            keys = [_norm_co(name), _norm_co(rec.get("registeredName"))]
            if not any(k and k in universe for k in keys):
                FAIL("company-report", "%s does not resolve to any supplier in supplier-seed.json "
                                       "or supplier-index.json (tried %r and %r). A company report "
                                       "about a company this repo has no record of is a report "
                                       "about nobody — and the panels around it claim framework "
                                       "co-listings drawn from those very files."
                                       % (who, keys[0], keys[1]))

    # THE PROBABLE-MATCH BAND GUARD.
    # A probable match is a guess about identity, and its accounts category must
    # not reach the field-position band. This used to warn once per company: 258
    # identical lines on a 262-warning run, which is how a gate stops being read.
    # The count is not the question — the guard in the source is. So ask that
    # once, of the code, and say nothing while the answer is yes.
    #
    # Every conditional that admits a record to the band on accountsCategory must
    # also test matchConfidence, directly or through isConfirmed()/isProbable().
    # If one does not, a name-search guess (or an unconfirmed corroborated
    # match) is sizing a named company against its competitors, so it fails by
    # line rather than warning by company. isConfirmed/isCorroborated were
    # added 03/09/2026 with the corroborated tier — see test T1.
    unconfirmed_with_cat = probable_with_cat + corroborated_with_cat
    if unconfirmed_with_cat and has_js:
        for m in re.finditer(r"accountsCategory", clean):
            line = _line_at(clean, m.start()).strip()
            if not re.search(r"\bif\s*\(", line):
                continue                    # rendering a value, not admitting a record
            if re.search(r"isProbable|isConfirmed|isCorroborated|matchConfidence", line):
                continue                    # guarded
            FAIL("company-report", "app/company-report.js admits a record to the field-position "
                                   "band on accountsCategory without testing matchConfidence: %r. "
                                   "%d of the records carrying an accounts category are NOT "
                                   "confirmed matches (probable or corroborated), e.g. %s. Medtech "
                                   "is full of similarly named entities, so an unguarded read puts "
                                   "another company's filing against this one and sizes it against "
                                   "its competitors on that basis."
                                   % (line[:140], len(unconfirmed_with_cat),
                                      ", ".join(repr(p) for p in unconfirmed_with_cat[:3])))

    if probable and has_js and not re.search(r"matchConfidence|probable", clean):
        FAIL("company-report", "%d record(s) are probable name-search matches, and "
                               "app/company-report.js never reads matchConfidence or mentions "
                               "'probable'. Code that never looks at the field cannot be excluding "
                               "those records from the size bands, so a guess about identity is "
                               "feeding a derived claim. e.g. %s"
                               % (len(probable), ", ".join(repr(p) for p in probable[:3])))

    if corroborated and has_js and not re.search(r"matchConfidence|corroborated", clean, re.I):
        FAIL("company-report", "%d record(s) are corroborated (sourced, active, but not confirmed "
                               "by name) matches, and app/company-report.js never reads "
                               "matchConfidence or mentions 'corroborated'. Code that never looks "
                               "at the field cannot be excluding those records from the size bands "
                               "or rendering their labelled basis line. e.g. %s"
                               % (len(corroborated), ", ".join(repr(p) for p in corroborated[:3])))

    # THE NEGATED-COMPARISON TRAP (test T1). `!isProbable(rec)` / `matchConfidence
    # !== 'probable'` reads TRUE for 'corroborated' too — that is exactly how a
    # new tier silently becomes 'confirmed' by accident, and it is what actually
    # happened here until 03/09/2026 (panelCompanyFacts gated turnover/employees
    # on `!probable`). A confirmed-only gate must always read `=== 'confirmed'`
    # / `isConfirmed()`, never a negation of 'probable'. Checked across the
    # files that implement the tier, not just company-report.js, because the
    # writer (refresh_companies_house.py) carries the same risk in Python form.
    if has_js:
        for m in re.finditer(r"""!==?\s*['"]probable['"]|!\s*isProbable\s*\(|!\s*probable\b""", clean):
            FAIL("company-report", "app/company-report.js tests %r — a negated comparison "
                                   "against 'probable'. This reads true for 'corroborated' too, "
                                   "which is how a new tier silently becomes 'confirmed'. Use "
                                   "isConfirmed(rec) / matchConfidence === 'confirmed' instead."
                                   % _line_at(clean, m.start()).strip()[:140])
    for path in ("scripts/refresh_companies_house.py",):
        try:
            with open(path, encoding="utf-8") as f:
                py_src = f.read()
        except OSError:
            continue
        for m in re.finditer(r"""!=\s*["']probable["']""", py_src):
            line_no = py_src.count("\n", 0, m.start()) + 1
            FAIL("company-report", "%s:%d tests a negated comparison against 'probable' (%r). "
                                   "This reads true for 'corroborated' too — use "
                                   "`confidence == \"confirmed\"` instead." % (path, line_no,
                                   py_src.splitlines()[line_no - 1].strip()[:140]))


# --------------------------------------------------------------------------
# 8b. COMPANY AWARDS — a statutory notice attached to a NAMED company
# --------------------------------------------------------------------------
# Added 14/08/2026 with scripts/refresh_awards.py, which is the first thing in
# this repo to say "this company won this contract". That sentence is the
# 24/07/2026 failure mode with different nouns in it: the notice names a legal
# entity ("HILL-ROM LIMITED"), the seed holds a trading name ("Hill-Rom"), and
# a matching layer stands between them. A wrong match publishes a false, dated,
# sourced-looking claim about a real business under the Hub's name.
#
# So this gate does not take the writer's word for any match. It re-derives
# every published one from scripts/company_match.py — the SAME module the
# writer used — and fails on any disagreement. That is the technique
# check_tags() already uses for the contact index: the two can then only
# diverge because of a bug, and this is what notices.
#
# WHAT THIS CANNOT ENFORCE, SAID PLAINLY:
#   * Whether the alias in the seed is CORRECT. If somebody records "Acme
#     Surgical" as an alias of the wrong Acme, both the writer and this gate
#     resolve it the same way and agree. The defence against that is the alias
#     review queue and a human, not this file.
#   * Whether the CPV filter caught every medtech award. Coverage is measured
#     and declared in the file; it is not provable from here.
AWARD_SECTIONS = {
    # section key -> the feed that is allowed to produce it. Find a Tender is
    # above-threshold, Contracts Finder below. The split is a fact about which
    # statutory service published the notice, not a judgement.
    "tender-awards": "Find a Tender",
    "contract-awards": "Contracts Finder",
}

# Absolute-absence wording. The report may say an award is NOT CAPTURED — a
# statement about this index. It may never say the company HAS no awards, which
# is a statement about the company that neither feed supports: both cover only
# what was published in the windows walked, and only where the buyer coded it
# to CPV 33.
AWARD_ABSOLUTE = re.compile(
    r"no (?:tender |contract )?awards\b|has not won|never won|holds no (?:tender |contract )?awards",
    re.I)


def check_no_uk_entity(seed, fin):
    """`ukEntity: {"state": "none"}` on a seed record (added 20/10/2026) says the
    company's own site names a non-UK legal entity and Companies House holds none.
    It must carry its evidence and date, and the published Companies House record
    for that supplier must attach no company: a number beside "no UK company" is
    two statements that cannot both be true."""
    companies = ((fin or {}).get("companies") or {}) if isinstance(fin, dict) else {}
    for s in ((seed or {}).get("suppliers") or []):
        u = s.get("ukEntity") if isinstance(s, dict) else None
        if u is None:
            continue
        name = s.get("name")
        if not isinstance(u, dict) or u.get("state") != "none":
            FAIL("company-report", "%r carries a ukEntity that is not {\"state\": \"none\", ...}; "
                                   "no other state is defined." % name)
            continue
        if not str(u.get("evidence") or "").strip() or not as_date(u.get("checkedOn")):
            FAIL("company-report", "%r says it has no UK company but gives no evidence or no "
                                   "checkedOn date. A negative is a claim too." % name)
        rec = companies.get(name) or {}
        if rec.get("companyNumber"):
            FAIL("company-report", "%r is recorded as having no UK company, yet "
                                   "company-financials.json attaches %s (%s)."
                 % (name, rec.get("companyNumber"), rec.get("registeredName")))


def check_company_awards(doc, seed, report_js):
    """data/company-awards.json, and the source that renders it."""
    if doc is None and not (report_js or "").strip():
        return                              # feature not built yet — nothing to gate

    if doc is not None:
        try:
            sys.path.insert(0, "scripts")
            import company_match
        except Exception as exc:
            FAIL("company-awards", "cannot import scripts/company_match.py (%s), so no "
                                   "published match can be re-derived and nothing here is "
                                   "checked. Do not push." % exc)
            return

        seed_names = {s.get("name") for s in ((seed or {}).get("suppliers") or [])
                      if s.get("name")}
        index = company_match.build_index(seed or {"suppliers": []})

        # ---- the rule the file publishes must be the rule that ran ---------
        # A reader judges a match by the rule printed beside it. If the printed
        # rule and the code drift apart, every match on the page is being
        # judged against a rule that did not produce it.
        if doc.get("matchRule") != company_match.RULE:
            FAIL("company-awards", "the matchRule printed in data/company-awards.json is not the "
                                   "rule scripts/company_match.py actually applies. A reader "
                                   "judges every match by that printed rule. Re-run "
                                   "scripts/refresh_awards.py rather than editing the string.")
        for field in ("sectionRule", "filterRule", "source"):
            if not str(doc.get(field) or "").strip():
                FAIL("company-awards", "data/company-awards.json carries no %s. Every derived "
                                       "or filtered claim states the rule it was made under "
                                       "(root rule 14)." % field)

        # ---- dates ---------------------------------------------------------
        gen = as_date(doc.get("generated"))
        if gen and gen > today():
            FAIL("company-awards", "data/company-awards.json says it was generated on %s, which "
                                   "has not happened yet." % doc.get("generated"))

        companies = doc.get("companies") or {}
        rows_seen = 0
        for company, rows in sorted(companies.items()):
            # ---- INVARIANT: every company named resolves to a record --------
            # Same invariant as the Company Report's derived panels. A name the
            # Hub cannot open a page for is a claim about a company this repo
            # does not hold.
            if seed_names and company not in seed_names:
                FAIL("company-awards", "data/company-awards.json attaches award(s) to %r, which "
                                       "does not resolve to any supplier record in "
                                       "data/supplier-seed.json. Every company named on the Hub "
                                       "must open to a record; a name that does not is a bug, "
                                       "not a near-miss." % company)
            for row in (rows or []):
                rows_seen += 1
                supplier = row.get("noticeSupplierName") or ""

                # ---- INVARIANT: re-derive the match, independently ----------
                got, state, _ = company_match.resolve(supplier, index)
                if state != "confirmed" or got != company:
                    FAIL("company-awards", "the award notice naming %r is published against %r, "
                                           "but re-resolving that name against the seed gives "
                                           "%s (%s). The published file and the matching rule "
                                           "disagree, so one of them is wrong and a named "
                                           "company is carrying somebody else's contract. "
                                           "Re-run: python3 scripts/refresh_awards.py --rematch"
                                           % (supplier, company,
                                              repr(got) if got else "no company", state))

                # ---- INVARIANT: a fact whose link cannot be produced is not
                # published (the page standard, §4).
                url = str(row.get("url") or "")
                if not url.startswith("http"):
                    FAIL("company-awards", "an award published against %r carries no notice URL "
                                           "(%r). A contract award is a statutory notice; "
                                           "without the link the reader cannot check it and it "
                                           "does not publish." % (company, row.get("title")))
                if not as_date(row.get("date")):
                    FAIL("company-awards", "an award published against %r carries no usable date "
                                           "(%r). Every figure and event carries its date."
                                           % (company, row.get("date")))
                elif as_date(row.get("date")) > today():
                    FAIL("company-awards", "an award published against %r is dated %s, which has "
                                           "not happened yet."
                                           % (company, row.get("date")))

                # ---- INVARIANT: 0 is a parse bug, never a fact --------------
                amount = row.get("valueAmount")
                if amount is not None:
                    if isinstance(amount, bool) or not isinstance(amount, (int, float)):
                        FAIL("company-awards", "an award published against %r carries a value "
                                               "that is not a number (%r). A value is read from "
                                               "the notice or it is null — never coerced."
                                               % (company, amount))
                    elif amount == 0:
                        FAIL("company-awards", "an award published against %r carries a value of "
                                               "0. A notice that states no value gives null, "
                                               "which the page renders as 'value not stated'. "
                                               "A 0 here is a parse bug, never a free contract."
                                               % company)

                section = row.get("section")
                if section not in AWARD_SECTIONS:
                    FAIL("company-awards", "an award published against %r is filed under section "
                                           "%r, which is not one of %s."
                                           % (company, section, sorted(AWARD_SECTIONS)))
                elif row.get("source") and row["source"] != AWARD_SECTIONS[section]:
                    FAIL("company-awards", "an award from %r is filed as %r, but that section is "
                                           "the other feed's. Above-threshold notices are tender "
                                           "awards and below-threshold ones are contract awards; "
                                           "the split is the publishing service, not a judgement."
                                           % (row["source"], section))

        # ---- quarantine ----------------------------------------------------
        # Nothing in the quarantine may be publishable. If it is, the file is
        # stale against a seed that has since gained the alias — which is a
        # coverage miss, not a false claim, so it WARNS.
        stale, cut_off = [], []
        for row in (doc.get("unmatched") or []) + (doc.get("ambiguous") or []):
            got, state, _ = company_match.resolve(row.get("noticeSupplierName") or "", index)
            if state == "confirmed":
                # A name the award-history export cut off at its character limit
                # is held back ON PURPOSE (scripts/refresh_awards.py): a fragment
                # can equal a shorter, different company. --rematch cannot and
                # must not publish it, so it is counted apart, not called stale.
                (cut_off if row.get("cutOff") else stale).append(
                    (row.get("noticeSupplierName"), got))
        if cut_off:
            WARN("company-awards", "%d award-history supplier name(s) were cut off by the "
                                   "export's character limit and are held unmatched, though "
                                   "the fragment alone would resolve (e.g. %s). Read the "
                                   "notice to settle each; never match a cut-off name."
                                   % (len(cut_off), ", ".join("%r -> %r" % s for s in cut_off[:3])))
        if stale:
            WARN("company-awards", "%d quarantined award(s) now resolve to a Hub company (e.g. "
                                   "%s), so the seed has gained an alias since this file was "
                                   "written and those awards are missing from the page. Run: "
                                   "python3 scripts/refresh_awards.py --rematch"
                                   % (len(stale), ", ".join("%r -> %r" % s for s in stale[:3])))

        # ---- counts must equal the rows (prose-vs-data drift) --------------
        counts = doc.get("counts") or {}
        for label, stated, actual in (
                ("companies", counts.get("companies"), len(companies)),
                ("awardRows", counts.get("awardRows"), rows_seen),
                ("unmatched", counts.get("unmatched"), len(doc.get("unmatched") or [])),
                ("ambiguous", counts.get("ambiguous"), len(doc.get("ambiguous") or []))):
            if stated is not None and stated != actual:
                FAIL("company-awards", "data/company-awards.json states %s = %s but holds %d. "
                                       "The same drift class as a count typed into prose: the "
                                       "header is read as the summary of the rows."
                                       % (label, stated, actual))

        # ---- an incomplete walk must SAY it is incomplete -------------------
        cov = doc.get("coverage") or {}
        if cov.get("complete") is False and "INCOMPLETE" not in str(cov.get("note") or "").upper():
            FAIL("company-awards", "the award walk did not cover its window, and coverage.note "
                                   "does not say so. A short list that reads as complete is how "
                                   "a member concludes a company holds no awards.")

    # ---- source invariant ---------------------------------------------------
    clean, spans = _js_scan(report_js or "")
    if clean.strip() and "company-awards.json" in clean:
        offending = []
        for a, b in spans:
            for m in AWARD_ABSOLUTE.finditer(clean[a:b]):
                line = _line_at(clean, a + m.start()).strip()
                if line not in offending:
                    offending.append(line)
        for line in offending[:5]:
            FAIL("company-awards", "app/company-report.js renders an absolute absence of awards: "
                                   "%r. Both feeds cover only the windows walked, and only where "
                                   "the buyer coded the notice to CPV 33 — so the page may say "
                                   "the awards are NOT CAPTURED, which is about this index, and "
                                   "never that the company has none, which is about the company."
                                   % line[:140])


def check_pending_awards(doc, seed, fw_doc, report_js):
    """data/pending-awards.json — NHS Supply Chain framework awards public on
    Find a Tender but not yet on NHSSC's own contract launch brief. Every
    published match AND every published supersede decision is re-derived from
    scripts/refresh_pending_awards.py, the same module the writer used, so
    neither can drift from the file without the gate saying so."""
    if doc is None and not (report_js or "").strip():
        return                              # feature not built yet — nothing to gate

    if doc is not None:
        try:
            sys.path.insert(0, "scripts")
            import company_match
            import refresh_pending_awards as rpa
        except Exception as exc:
            FAIL("pending-awards", "cannot import scripts/refresh_pending_awards.py or "
                                   "scripts/company_match.py (%s), so no published match or "
                                   "supersede decision can be re-derived. Do not push." % exc)
            return

        seed_names = {s.get("name") for s in ((seed or {}).get("suppliers") or [])
                      if s.get("name")}
        index = company_match.build_index(seed or {"suppliers": []})
        confirmed_by_title = rpa.confirmed_frameworks_by_title(fw_doc or {"frameworks": []})

        if doc.get("matchRule") != company_match.RULE:
            FAIL("pending-awards", "the matchRule printed in data/pending-awards.json is not "
                                   "the rule scripts/company_match.py actually applies. Re-run "
                                   "scripts/refresh_pending_awards.py rather than editing the "
                                   "string.")

        awards = doc.get("awards") or []
        by_company_stated = doc.get("companies") or {}
        derived_by_company = {}

        for award in awards:
            title = award.get("title") or ""
            ocid = award.get("ocid") or ""

            # ---- INVARIANT: nothing published here may already be confirmed.
            # This is the whole point of the file — a stale entry here is a
            # member being shown "not yet live" for a framework that already
            # is, which is a worse error than the gap this file exists to fix.
            if rpa.superseded_by(title, award.get("contractStart"), confirmed_by_title):
                FAIL("pending-awards", "%r (ocid %s) is published as a PENDING award, but "
                                       "re-deriving the supersede check against the current "
                                       "data/frameworks.json shows NHS Supply Chain has now "
                                       "published its own brief for this same framework "
                                       "generation. Re-run: "
                                       "python3 scripts/refresh_pending_awards.py"
                                       % (title, ocid))

            url = str(award.get("url") or "")
            if not url.startswith("http"):
                FAIL("pending-awards", "the pending award %r carries no notice URL. A pending "
                                       "award is a statutory notice; without the link the "
                                       "reader cannot check it and it does not publish." % title)

            for field in ("reference", "buyer", "contractStart"):
                if not str(award.get(field) or "").strip():
                    FAIL("pending-awards", "the pending award %r carries no %s." % (title, field))

            # ---- INVARIANT: re-derive every published company match ---------
            matched_as = award.get("matchedAs") or {}
            for company in award.get("companies") or []:
                if seed_names and company not in seed_names:
                    FAIL("pending-awards", "the pending award %r names %r, which does not "
                                           "resolve to any supplier record in "
                                           "data/supplier-seed.json." % (title, company))
                notice_name = matched_as.get(company)
                if not notice_name:
                    FAIL("pending-awards", "the pending award %r attaches %r with no matchedAs "
                                           "entry — the page cannot show which name on the "
                                           "notice this company was identified by." % (title, company))
                    continue
                got, state, _ = company_match.resolve(notice_name, index)
                if state != "confirmed" or got != company:
                    FAIL("pending-awards", "the pending award %r naming %r is published against "
                                           "%r, but re-resolving that name against the seed "
                                           "gives %s (%s). Re-run: "
                                           "python3 scripts/refresh_pending_awards.py"
                                           % (title, notice_name, company,
                                              repr(got) if got else "no company", state))
                derived_by_company.setdefault(company, []).append(title)

        # ---- the published by-company index must match what was derived ----
        stated_pairs = set()
        for company, rows in by_company_stated.items():
            for row in (rows or []):
                stated_pairs.add((company, row.get("title")))
        derived_pairs = set()
        for company, titles in derived_by_company.items():
            for t in titles:
                derived_pairs.add((company, t))
        if stated_pairs != derived_pairs:
            missing = derived_pairs - stated_pairs
            extra = stated_pairs - derived_pairs
            FAIL("pending-awards", "data/pending-awards.json's `companies` index does not match "
                                   "its own `awards` list — missing %s, extra %s. Re-run: "
                                   "python3 scripts/refresh_pending_awards.py"
                                   % (sorted(missing)[:3], sorted(extra)[:3]))

        counts = doc.get("counts") or {}
        if counts.get("pending") is not None and counts["pending"] != len(awards):
            FAIL("pending-awards", "data/pending-awards.json states counts.pending = %s but "
                                   "holds %d." % (counts.get("pending"), len(awards)))

    # ---- source invariant: the panel must exist if the data does -----------
    clean, spans = _js_scan(report_js or "")
    if doc and (doc.get("awards")) and clean.strip() and "pending-awards.json" not in clean:
        FAIL("pending-awards", "data/pending-awards.json holds pending award(s) but "
                               "app/company-report.js does not reference the file — the panel "
                               "cannot be rendering.")


# --------------------------------------------------------------------------
# 10b. SUPPLIER RANGES — is the captured range actually a product range?
# --------------------------------------------------------------------------
# WHY THIS EXISTS (28/08/2026). crawl_supplier_site.py chose a WordPress post
# type by asking whether its rest_base CONTAINED the word "product". Nevro's
# site exposes no product post type at all, only `product-manuals` and
# `l-product-manuals`, so 483 warranties, clinician programmer manuals, patient
# information leaflets and MRI guidelines published on Nevro's company report as
# its product range. Agfa's `agfa_product_feature` type did the same with 41
# feature descriptions. Both were live on a member-facing report.
#
# The crawler now refuses those post types. This is the invariant that would
# fail if that guard were ever loosened or routed around: a range is a range,
# and a range made mostly of document titles is a document library.
#
# THE RULE, stated so a reader can judge it: a capture fails when MORE THAN A
# QUARTER of its product names are document titles. It is a share test, not a
# name ban, because a supplier may legitimately list the odd manual beside its
# range — Coolmed lists 9 in 89 (10%), Farla 15 in 8,267. Nevro's capture was
# 294 of 483 (61%). Nothing between 10% and 61% exists in the file today, so
# the threshold sits in a real gap rather than on a guess.
#
# This share test catches the document-library case only. Agfa's feature
# descriptions are not document titles, so nothing here would have caught them;
# that class is stopped at source by pick_product_type() in
# scripts/crawl_supplier_site.py, which is where the deny list lives.
DOC_TITLE_RE = re.compile(
    r"\b(limited warranty|warranty|instructions for use|user manual|"
    r"clinician programmer manual|physician implant manual|patient manual|"
    r"application manual|patient information leaflet|mri guidelines|"
    r"information for prescribers|declaration of conformity|safety notice)\b",
    re.I)
DOC_TITLE_SHARE = 0.25


def check_supplier_ranges(doc):
    """data/supplier-products.json — each supplier's OWN full range, as read
    from the company's own site. The company report renders this as the
    company's product range, so it has to be one."""
    if doc is None:
        return
    for name, rec in sorted((doc.get("suppliers") or {}).items()):
        prods = rec.get("products") or []
        if len(prods) < 8:
            continue                     # too small to judge a share on
        docs = [p.get("n") or "" for p in prods if DOC_TITLE_RE.search(p.get("n") or "")]
        share = len(docs) / float(len(prods))
        if share > DOC_TITLE_SHARE:
            FAIL("supplier-products",
                 "%s's captured range is %d document titles in %d records (%.0f%%) — that is a "
                 "document library read as a product range, not a range. Examples: %s. The "
                 "capture should be refused and recorded in 'refusals' with the reason, not "
                 "published on the company report."
                 % (name, len(docs), len(prods), share * 100,
                    "; ".join(docs[:3])))

    check_second_catalogues(doc)
    check_named_taxonomy_structure(doc)
    check_held_ranges(doc)
    check_not_products(doc)


def check_not_products(doc):
    """A page read at source and ruled not a product (_meta.notProducts) is never
    published again, whichever script wrote the range."""
    scripts = os.path.join(os.path.dirname(os.path.abspath(__file__)), "scripts")
    if scripts not in sys.path:
        sys.path.insert(0, scripts)
    from crawl_supplier_site import is_ruled_non_product
    for name in sorted((doc.get("_meta") or {}).get("notProducts") or {}):
        rec = (doc.get("suppliers") or {}).get(name) or {}
        back = [p.get("n") or "" for p in rec.get("products") or []
                if is_ruled_non_product(doc, name, p)]
        if back:
            FAIL("supplier-products",
                 "%s publishes %d row(s) ruled not products (%s). Run them out with "
                 "drop_non_products; never publish over _meta.notProducts."
                 % (name, len(back), "; ".join(back[:3])))


def check_held_ranges(doc):
    """A range held by a ruling (_meta.holds) stays out of member view. The only
    products a held supplier may publish are the ones the hold names as
    `publishable`; a hold with none may not appear in `suppliers` at all."""
    for name, hold in sorted(((doc.get("_meta") or {}).get("holds") or {}).items()):
        rec = (doc.get("suppliers") or {}).get(name)
        if rec is None:
            continue
        allowed = set(hold.get("publishable") or [])
        extra = [p.get("n") or "" for p in rec.get("products") or []
                 if p.get("n") not in allowed]
        if extra or not allowed:
            FAIL("supplier-products",
                 "%s is held since %s under %s but publishes %d product(s) the hold does "
                 "not allow (%s). Restore the hold; never publish over it."
                 % (name, hold.get("heldOn"), hold.get("policy"),
                    len(extra), "; ".join(extra[:3]) or "empty record"))


# A SITE THAT FILES ITS RANGE ACROSS TWO CATALOGUES (29/08/2026).
# The crawler reads one WordPress post type per site. Where a company keeps two
# genuine product catalogues, reading one publishes a PARTIAL range as the whole
# — Joint Operations' report carried 46 of its 155 products for that reason.
# scripts/crawl_supplier_site.py names those sites in SECOND_CATALOGUE, on
# evidence read live from each, and records the types it actually read on the
# capture as `postTypes`.
#
# THE INVARIANT: a capture for a site named there must show every one of those
# types in its own `postTypes`. This is what fails if the merge silently stops
# working — a refactor that drops the second read, a crawl by an older copy of
# the script, or a hand edit — none of which changes the product count in a way
# a human would notice on a 155-item list.
SECOND_CATALOGUE_SITES = {
    "jointoperations.co.uk": ("product", "product-recovery"),
}


# A COMPANY THAT NAMED ITS OWN SHELVES STILL HAS SHELVES.
#
# Until 30/08/2026 the crawler chose a post type's category taxonomy by one
# test: the slug had to contain "cat". Six suppliers register a product
# taxonomy under a name they chose themselves — `surgical`, `range`,
# `product_centres`, `opt_productgroup_tax` — so all six were skipped, and all
# six published "No usable category structure in the site's own taxonomy",
# which was false about the company.
#
# This is the failure that does not look like a failure. A flat range is a
# plausible thing for a company to have, the product list is complete and
# correct, and nothing on the page says the grouping was lost rather than
# absent. No count test and no name test can see it. Only the published
# division structure can, so that is what is gated: each of these six is
# recorded with the number of real divisions read live from its own site on
# 30/08/2026, and a capture that drops back to flat FAILS. A regression in the
# picker, a crawl by an older copy of the script, or a hand edit is caught the
# moment it lands.
#
# The floor is deliberately the count read on the day, not a round number
# below it: these are stable published taxonomies, and a site that genuinely
# reorganises should re-state its floor as a decision, not slip under one.
# Counts are REAL divisions — "Uncategorised" excluded, the same way the check
# below counts them — read live from each site on 30/08/2026.
NAMED_TAXONOMY_SITES = {
    "admedsol.com": 8,              # `product_centres`
    "jointoperations.co.uk": 9,     # `surgical` + `recovery`
    "www.sychem.co.uk": 26,         # `product_type` + 6 more
    "www.urathon.com": 5,           # `range`
    "www.leec.co.uk": 10,           # `products_product_type` + `products_sectors`
    "us.optelec.com": 5,            # `opt_productgroup_tax`
}


# A DIVISION RENAME SILENTLY UNPUBLISHES A CURATED MAPPING (20/09/2026, ^o459).
#
# build_differentiator.py keys its curated mapping in
# differentiator-category-map.json on the pair (supplier, division) — a human
# decision about what that division IS. `_breadcrumb_division` in
# scripts/crawl_supplier_site.py changed the same day to read the DEEPEST
# breadcrumb crumb rather than the top-level one (see the long comment on that
# function, and Hub/breadcrumb-second-level-blast-radius-2026-09-15.md for the
# measurement behind it) — a genuinely necessary fix, but exactly the kind of
# change that failure mode is missing. A re-crawl that reads a different
# `division` string for products that already have a mapped, published
# category does not error: build_differentiator.py just stops finding the old
# key, and the range quietly un-publishes on its next build.
#
# THE GATE: any (supplier, division) entry in the category map that is
# actually mapped (hub is not None, i.e. a real decision was made, not a held
# row) must still name a division that supplier's current
# supplier-products.json capture actually carries. If it doesn't, the mapping
# is stranded — either the site was re-crawled without re-curating the
# entries it affects (rule: re-curate in the same change), or something else
# renamed the division underneath it. Either way this must be loud, not
# silent, which is the whole point of writing it as a check rather than
# trusting the next person to remember.
def check_breadcrumb_division_stability(sup, cmap):
    if not sup or not cmap:
        return
    suppliers = sup.get("suppliers") or {}
    entries = cmap.get("entries") or []
    for row in entries:
        if row.get("hub") is None:
            continue                     # a held row, not a published decision
        # ONLY A PLAIN (supplier, division) ENTRY IS KEYED ON THE CRAWLED
        # DIVISION STRING AT ALL. A `product-override` entry stores an exact
        # PRODUCT NAME in the same `division` field (see `kinds` in
        # differentiator-category-map.json) so it reads with every other row
        # in this file, and build_differentiator.py matches it against each
        # product's own name, never against its division — confirmed live,
        # 20/09/2026: Electro Spyres' 27 product-override rows all carry the
        # product's URL SLUG as "division", which cannot and must not be
        # found in that supplier's divisions list. An `nhssc-term` entry is
        # keyed on an NHS Supply Chain catalogue search term, read from the
        # buyer's own published list, not from the supplier's site at all.
        # Flagging either kind here would be noise on every single crawl,
        # not a genuine stranding.
        if row.get("kind") in ("product-override", "nhssc-term"):
            continue
        name = row.get("supplier")
        rec = suppliers.get(name)
        if rec is None:
            continue                     # not a captured-from-the-supplier's-own-site
                                          # entry at all (NHSSC-term / product-override
                                          # kinds are keyed differently — see `kinds`
                                          # in differentiator-category-map.json)
        if "breadcrumb" not in (rec.get("structureFrom") or ""):
            continue                     # this supplier's division wasn't read off a
                                          # breadcrumb trail, so this fix cannot have
                                          # touched it
        current_divisions = {d.get("name") for d in (rec.get("divisions") or [])}
        division = row.get("division")
        if division not in current_divisions:
            FAIL("differentiator",
                 "%s's curated mapping for division %r (hub=%r, %s products) no longer "
                 "matches any division this supplier's current supplier-products.json "
                 "capture carries (%s). A re-crawl renamed or dropped it, and "
                 "build_differentiator.py will silently stop publishing this range. "
                 "Re-curate the category-map entry to the current division name in "
                 "the same change that re-crawled it."
                 % (name, division, row.get("hub"), row.get("products"),
                    ", ".join(sorted(current_divisions)[:10]) or "none"))

    check_product_override_stability(sup, cmap)


# THE SAME STRANDING, ONE TIER DOWN (20/09/2026). A `product-override` entry
# stores an exact PRODUCT NAME in its `division` field, not a division, and
# build_differentiator.py matches it against each product's own current name
# (`product_override.get((supplier, name))` in build_differentiator.py). A
# re-crawl that reads a BETTER name for the same product — exactly what the
# CSR headless-render fallback in scripts/crawl_supplier_site.py does for
# electrospyres.com, ^o575: its plain-HTTP capture could not read the site at
# all, so every product's "name" fell back to its own URL SLUG, and the
# product-override entries decided against that capture were curated against
# those slugs — strands every one of them the moment the real capture
# replaces the slug names with the site's own product names. Found and fixed
# in the same pass this check was added: 36 Electro Spyres product-override
# rows were re-curated from slug to real name.
def check_product_override_stability(sup, cmap):
    suppliers = sup.get("suppliers") or {}
    entries = cmap.get("entries") or []
    for row in entries:
        if row.get("kind") != "product-override" or row.get("hub") is None:
            continue
        name = row.get("supplier")
        rec = suppliers.get(name)
        if rec is None:
            continue
        current_names = {p.get("n") for p in (rec.get("products") or [])}
        override_name = row.get("division")
        if override_name not in current_names:
            FAIL("differentiator",
                 "%s's product-override mapping %r (hub=%r) no longer matches any "
                 "product name this supplier's current supplier-products.json capture "
                 "carries. A re-crawl read a different name for this product (a slug "
                 "replaced by a real name, or a rewording), and "
                 "build_differentiator.py's product_override lookup matches by exact "
                 "current name, so this mapping will silently stop publishing. "
                 "Re-curate the category-map entry to the current name in the same "
                 "change that re-crawled it."
                 % (name, override_name, row.get("hub")))




def check_named_taxonomy_structure(doc):
    """Suppliers whose own product taxonomy is not called "cat" anything. See above."""
    if doc is None:
        return
    for name, rec in sorted((doc.get("suppliers") or {}).items()):
        domain = (rec.get("domain") or "").lower()
        want = NAMED_TAXONOMY_SITES.get(domain)
        if not want:
            continue
        divs = [d for d in (rec.get("divisions") or [])
                if str(d.get("name", "")).strip().lower() not in ("uncategorised", "uncategorized")]
        if not rec.get("hasDivisions") or len(divs) < want:
            FAIL("supplier-products",
                 "%s (%s) files its range under a product taxonomy of its own naming, and read "
                 "live on 30/08/2026 that taxonomy published %d divisions. This capture carries "
                 "%d and hasDivisions=%r. Publishing it flat asserts \"no usable category "
                 "structure in the site's own taxonomy\" about a company that files its range in "
                 "detail. Re-crawl with the current scripts/crawl_supplier_site.py, whose "
                 "pick_taxonomies() reads what the post type actually registers rather than "
                 "matching the string \"cat\"."
                 % (name, domain, want, len(divs), rec.get("hasDivisions")))


# A SLICE IS NOT A RANGE.
#
# The WordPress route stops at MAX_PAGES (40 x 100 = 4,000 products) or at the
# per-site time budget, and until 31/08/2026 it stopped SILENTLY: the run handed
# back its slice with nothing recording that it was one. Everything computed
# downstream then described a fraction of the catalogue while reading as a
# statement about the company — the product count, the division breakdown, and
# worst of all the flat-or-not verdict, which is a ratio of "Uncategorised" to
# the rest.
#
# Emmat Medical is how it surfaced. 4,000 read of the 23,877 its own API
# declares, and because the WordPress default order is `date desc` the slice was
# the site's newest block, which happens to be the one carrying no terms. So
# 3,824 of the 4,000 read landed in "Uncategorised" and the report published
# "No usable category structure in the site's own taxonomy" about a company
# publishing 82 non-empty terms of its own. Both halves were false: the count
# and the verdict.
#
# The gate is on the two things a partial read must never do — assert the flat
# verdict, and omit that it was partial. Measured live 31/08/2026 across all 80
# WordPress-route suppliers: 3 are short of their site's declared total. Inspire
# Community Trust (248 of 254) is deliberately NOT registered here — 6 short is
# untitled or draft records, not a truncated walk, and gating on noise trains
# people to loosen gates.
CAPPED_CATALOGUE_SITES = {
    "emmat.co.uk": 23877,               # read cap: 4,000 of 23,877
    "surtex-instruments.com": 4938,     # page cap (MAX_PAGES=40x100): 4,000 of 4,938 (re-crawled 03/09/2026 with a larger per-run time budget; was ~3,100, time-budget-limited)
}

FLAT_RANGE_CLAIM = "No usable category structure"


def check_partial_reads(doc):
    """A capture that read part of a catalogue must say so, and must not judge it."""
    if doc is None:
        return
    for name, rec in sorted((doc.get("suppliers") or {}).items()):
        domain = (rec.get("domain") or "").lower()
        n = len(rec.get("products") or [])
        declared = rec.get("siteDeclaredProducts")
        partial = bool(rec.get("partialRead"))

        # 1. Registered sites publish more than one walk can read, so their
        #    capture is partial by construction and must be marked as such.
        floor = CAPPED_CATALOGUE_SITES.get(domain)
        if floor and not partial:
            FAIL("supplier-products",
                 "%s (%s) publishes %d products on its own API and this capture holds %d, but "
                 "partialRead is %r. An unmarked slice is published as the company's whole "
                 "range: the product count is wrong and every proportion drawn from it — the "
                 "division split, the flat-or-not verdict — describes the slice, not the "
                 "company. Re-crawl with the current scripts/crawl_supplier_site.py, which "
                 "reads X-WP-Total and records what it did not reach."
                 % (name, domain, floor, n, rec.get("partialRead")))

        # 2. No partial read may assert that the company has no structure. The
        #    verdict is a ratio over what was read; over a slice it states
        #    nothing about the company, and it reads as though it did.
        if partial and FLAT_RANGE_CLAIM in (rec.get("structure") or ""):
            FAIL("supplier-products",
                 "%s (%s) was read in part (%d product(s)%s) yet publishes \"%s...\". That "
                 "sentence is a claim about how the COMPANY files its range, reached from a "
                 "fraction of it. A partial read may show what it read; it may not conclude "
                 "the rest is unfiled."
                 % (name, domain, n,
                    (" of %d declared" % declared) if declared else "", FLAT_RANGE_CLAIM))

        # 3. A partial read must carry the evidence for the claim it is making.
        if partial and not str(rec.get("filingRule") or "").strip():
            FAIL("supplier-products",
                 "%s (%s) is marked partialRead but carries no filingRule saying so, so nothing "
                 "on the member-facing report distinguishes a slice from a full range."
                 % (name, domain))


def check_second_catalogues(doc):
    if doc is None:
        return
    for name, rec in sorted((doc.get("suppliers") or {}).items()):
        domain = (rec.get("domain") or "").lower()
        want = SECOND_CATALOGUE_SITES.get(domain)
        if not want:
            continue
        got = rec.get("postTypes") or []
        missing = [t for t in want if t not in got]
        if missing:
            FAIL("supplier-products",
                 "%s (%s) files its range across %d product post types (%s) and this capture "
                 "read %s. A partial range published as the whole range states a product count "
                 "that is not the company's. Re-crawl the supplier with the current "
                 "scripts/crawl_supplier_site.py, which reads every type named in its "
                 "SECOND_CATALOGUE registry."
                 % (name, domain, len(want), ", ".join(want),
                    ("only " + ", ".join(got)) if got else "no post type at all"))


# --------------------------------------------------------------------------
# 11. SUPPLIER PRODUCT DETAIL — per-product pages captured from each
#     supplier's own website (scripts/crawl_supplier_product_detail.py)
# --------------------------------------------------------------------------
def check_supplier_product_detail(doc, rangedoc):
    """data/supplier-product-detail.json — full spec/feature/image detail
    captured from each product's OWN page on its supplier's OWN website, plus
    the changedSince flag The Differential renders as sales intelligence."""
    if doc is None:
        return                              # feature not built yet — nothing to gate

    products = doc.get("products") or {}
    range_suppliers = (rangedoc or {}).get("suppliers") or {}

    for key, row in sorted(products.items()):
        supplier = row.get("supplier")
        product = row.get("product")
        label = "%s / %s" % (supplier or "?", product or "?")

        if not supplier or not product:
            FAIL("supplier-product-detail", "the entry keyed %r carries no supplier and/or "
                                            "product name." % key)
            continue

        url = str(row.get("sourceUrl") or "")
        if not url.startswith("http"):
            FAIL("supplier-product-detail", "%s carries no usable sourceUrl (%r). A product-detail "
                                            "claim without a link to where it came from does not "
                                            "publish." % (label, row.get("sourceUrl")))

        d = as_date(row.get("capturedDate"))
        if not d:
            FAIL("supplier-product-detail", "%s carries no usable capturedDate (%r). Every capture "
                                            "carries the date it was read." % (label, row.get("capturedDate")))
        elif d > today():
            FAIL("supplier-product-detail", "%s is dated %s, which has not happened yet."
                                            % (label, row.get("capturedDate")))
        elif (today() - d).days > 400:
            WARN("supplier-product-detail", "%s was last captured on %s, over a year ago — due a "
                                            "re-crawl." % (label, row.get("capturedDate")))

        parsed = row.get("parsed")
        if parsed not in ("structured", "heuristic"):
            FAIL("supplier-product-detail", "%s carries parsed=%r, not one of 'structured' or "
                                            "'heuristic'. comparison.js and anyone reviewing this "
                                            "file needs to know which confidence tier a capture "
                                            "sits in — that distinction is the whole point of the "
                                            "field." % (label, parsed))

        # ---- INVARIANT: every named supplier resolves to a known range record
        if range_suppliers and supplier not in range_suppliers:
            FAIL("supplier-product-detail", "%s does not resolve to any supplier in "
                                            "data/supplier-products.json — a product-detail entry "
                                            "should only exist for a supplier this repo already "
                                            "holds a range record for." % label)

        # ---- changedSince: a change flag must name a date and name what changed
        cs = row.get("changedSince")
        if cs is not None:
            if not as_date(cs.get("date")):
                FAIL("supplier-product-detail", "%s carries a changedSince block with no usable "
                                                "date (%r)." % (label, cs.get("date")))
            elif as_date(cs.get("date")) > today():
                FAIL("supplier-product-detail", "%s carries a changedSince date of %s, which has "
                                                "not happened yet." % (label, cs.get("date")))
            if not (cs.get("changed") or []):
                FAIL("supplier-product-detail", "%s carries a changedSince block with an empty "
                                                "'changed' list. A change flag naming nothing that "
                                                "changed is noise on a paying page, not a finding."
                                                % label)
            bad_fields = [f for f in (cs.get("changed") or [])
                         if f not in ("description", "features", "image")]
            if bad_fields:
                FAIL("supplier-product-detail", "%s carries a changedSince.changed list naming %s, "
                                                "which %s not a field this capture tracks."
                                                % (label, bad_fields,
                                                   "is" if len(bad_fields) == 1 else "are"))


# --------------------------------------------------------------------------
# 11b. WIX-SOURCED RANGES MUST NEVER CARRY AN INVENTED DIVISION
# --------------------------------------------------------------------------
def check_wix_crawl_divisions(sup):
    """scripts/crawl_supplier_site.py's Wix route (route 3, added 28/08/2026)
    exists precisely because Wix's JSON-LD Product block carries no
    category/division field this repo has ever found — checked live against
    several Jeenie Solutions product pages, 27-28/08/2026 (see
    02-Elevate-and-Thrive/Hub/Architecture/DIFFERENTIATOR-CRAWLER-ROUTES.md).
    So a Wix-sourced range must always say `hasDivisions: false` and file
    every product under the flat "Uncategorised" bucket.

    Root rule 14's invariant: a division on a Wix-sourced product is not
    evidence, it is a bug — either this crawler started inventing one, or a
    hand-edit slipped a curated division onto a record whose own site has
    nothing to back it. Either way it must never publish silently."""
    if not sup:
        return
    for name, rec in (sup.get("suppliers") or {}).items():
        structure_from = str(rec.get("structureFrom") or "")
        if "wix" not in structure_from.lower():
            continue
        if rec.get("hasDivisions"):
            FAIL("supplier-products", "%s is Wix-sourced (structureFrom=%r) but hasDivisions is "
                                      "true. Wix's own JSON-LD carries no category field on this "
                                      "supplier's product pages — a division here was invented, "
                                      "not read." % (name, structure_from))
        bad = sorted({p.get("division") or "Uncategorised" for p in (rec.get("products") or [])
                     if (p.get("division") or "Uncategorised") != "Uncategorised"})
        if bad:
            FAIL("supplier-products", "%s is Wix-sourced but %d product(s) carry a division "
                                      "other than 'Uncategorised' (%s). Wix's JSON-LD has no "
                                      "category field to read one from."
                                      % (name, len(bad), ", ".join(bad[:5])))


def check_no_clusters_on_tools(comptab_js):
    """Standing clusters must never render on the Med Sales Tools page.

    Ruled by Lou, 06/08/2026. A cluster was pinned ABOVE the speciality picker
    and shown whatever the member had selected, so a single running supply story
    sat in front of everybody and buried the speciality they came to read. That
    class of item belongs on the Live Desk.

    This is a check rather than a comment because a comment is a memory, and a
    memory is what the last person edited straight past. Rendering a cluster
    means iterating CLUSTERS — there is no other way to get one on screen — so
    that is what this looks for. The declaration, the assignment from the feed
    and any `.length` guard all stay legal: the data contract is unchanged and
    the Live Desk still consumes the same key.
    """
    if not comptab_js:
        return
    # _js_scan returns (comment-blanked source, string-literal spans) — take the
    # source. Comments are blanked so the note explaining this very rule, which
    # names CLUSTERS, cannot trip the check that enforces it.
    src = _js_scan(comptab_js)[0]
    for pat, why in (
        (r"CLUSTERS\s*\.\s*forEach", "iterates CLUSTERS"),
        (r"CLUSTERS\s*\[\s*\d", "indexes into CLUSTERS"),
        (r"for\s*\(\s*var\s+\w+\s*=\s*0\s*;[^;]*CLUSTERS\s*\.\s*length", "loops over CLUSTERS"),
    ):
        m = re.search(pat, src)
        if m:
            FAIL("clusters", "app/comptab.js %s at offset %d. Standing clusters must not "
                             "render on the tools page — that was ruled on 06/08/2026 after a "
                             "pinned thread buried the speciality picker for every member. "
                             "Put it on the Live Desk (page 675, via the cloud-pipeline) instead."
                             % (why, m.start()))
            return


def _lot_name_resolver(seed):
    """to_company() built exactly as scripts/refresh_framework_lots.resolver()
    builds it, or None when the seed or the matcher cannot be loaded.

    Same module, same rule. The gate must not sort a name into a cause by a
    matching rule the writer does not itself apply, or it would name a fix for a
    problem the writer does not have.
    """
    if not isinstance(seed, dict) or not seed.get("suppliers"):
        return None
    try:
        sys.path.insert(0, os.path.join(REPO_DIR, "scripts"))
        import company_match
        import brief_names
        index = company_match.build_index(seed)
    except Exception:
        return None

    def to_company(n):
        try:
            for cand in (brief_names.clean(n), n):
                if not cand:
                    continue
                got, state, _ = company_match.resolve(cand, index)
                if state == "confirmed":
                    return got
        except Exception:
            return None
        return None
    return to_company


def _warn_unresolved_lot_names(rows, seed):
    """One WARN per CAUSE, not one WARN for the pile.

    Added 17/11/2026. The pile had reached 138 source spellings across 42
    frameworks under a single warning whose remedy line said to add an alias.
    Read as a backlog of missing aliases it is wrong three ways: 86 of those
    names have no Hub record to alias to, 50 name a supplier the framework's own
    brief list omits (no alias can reach a supplier that is not on the brief),
    and 2 reach two rows on one brief. Each line below carries the fix that
    actually applies to the names it counts. See check_framework_lots().

    Corrected 18/11/2026: that third line originally called those two "the
    brief's own duplicate rows" and told the reader to de-duplicate the list.
    Both owner pages were re-read and neither row is a duplicate — each brief
    prints two REAL companies and its own stated supplier count matches the
    capture. The ambiguity is ours, not the owner's: company_match.key() strips
    a legal-form or territory word and collapses them. Verdicts in
    state/two-brief-rows-one-key-adjudication-1118.json.
    """
    if not rows:
        return
    to_company = _lot_name_resolver(seed)
    norecord, absent, ambiguous, unclassified = [], [], [], []
    for fwname, src, reason in sorted(rows):
        if reason.startswith("matches "):
            ambiguous.append((fwname, src))
        elif to_company is None:
            unclassified.append((fwname, src))
        elif to_company(src) is None:
            norecord.append((fwname, src))
        else:
            absent.append((fwname, src))

    def tell(items):
        return (len(items), len({f for f, _ in items}),
                "; ".join("%s: %s" % (f, s) for f, s in items[:5]))

    if norecord:
        n, nf, ex = tell(norecord)
        WARN("framework-lots", "%d lot-source supplier name(s) across %d framework(s) resolve to NO Hub "
                               "supplier record, so their lots show 'lot not confirmed'. These are candidate "
                               "NEW records, not missing aliases — an alias has nothing to point at, so this "
                               "line is a DECIDED STATE, not a backlog. Non-clinical suppliers stay out: "
                               "catering, facilities and electrical, furniture, office supplies and food were "
                               "ruled out on 17/11/2026 and are not to be re-asked. Hand hygiene was settled "
                               "name by name on product evidence — the clinical ones were added and the rest "
                               "recorded as out, with reasons, in "
                               "state/hand-hygiene-lot-source-adjudication.json, and the identity verdicts "
                               "for the names that DO reach a record are in "
                               "state/framework-lot-name-adjudication-1117.json. A name here is only work "
                               "when it is clinical and no adjudication file already covers it: %s."
             % (n, nf, ex))
    if absent:
        n, nf, ex = tell(absent)
        WARN("framework-lots", "%d lot-source supplier name(s) across %d framework(s) DO resolve to a Hub "
                               "company, but that company is not on the framework's own brief supplier list, "
                               "so the lot has no brief row to attach to. These are per-name IDENTITY "
                               "questions, answered at the Companies House bar one at a time — NOT a short "
                               "capture: on Hand Hygiene the brief states 21 suppliers and prints 21 while "
                               "the award notice awards 33, and on Airway Management the brief prints 54 and "
                               "states 54, so re-reading the brief changes nothing. Three shapes, three "
                               "fixes: the brief writes the SAME company's name another way, commonly as a "
                               "bare word (add that spelling as an alias on the record, which is the only "
                               "legal fix); the Hub holds ONE company twice and the brief names the other "
                               "record (merge them, on a shared registration number, never on a shared "
                               "name); or it is a DISTINCT company the brief genuinely does not name (leave "
                               "it, and write the verdict into the record's identityNote so it is not asked "
                               "again). The verdicts already reached are in "
                               "state/framework-lot-name-adjudication-1117.json and "
                               "state/hand-hygiene-lot-source-adjudication.json, so a name named below that "
                               "appears in one of those is a DECIDED state, not a backlog item: %s."
             % (n, nf, ex))
    if ambiguous:
        n, nf, ex = tell(ambiguous)
        WARN("framework-lots", "%d lot-source supplier name(s) across %d framework(s) reach TWO OR MORE rows "
                               "on the framework's own brief supplier list, so which row holds the lot cannot "
                               "be settled from the notice alone. This line USED to say to de-duplicate the "
                               "brief's supplier list. That is NOT the fix and the owner's pages disprove it: "
                               "both were re-read on 18/11/2026 and each prints two rows for two REAL "
                               "companies, with the page's own stated supplier count matching the capture — "
                               "Clinisupplies Ltd (04013240) beside Clinisupplies GB Limited (02503030), "
                               "Nestle Ltd beside Nestle UK. Editing the capture would delete a real supplier "
                               "and be restored by the next weekly run. What the rows share is only a "
                               "company_match.key() that strips a legal-form or territory word, so the fix is "
                               "attach_names()' territory-preserving tier, which fires only where the seed "
                               "holds BOTH the source name and one of the rows verbatim on one record. A name "
                               "left here is one the Hub has no such evidence for, and it stays quarantined on "
                               "purpose rather than being attached to a record that is not the awardee. The "
                               "verdicts reached are in state/two-brief-rows-one-key-adjudication-1118.json, "
                               "so a name named below that appears there is a DECIDED state, not a backlog "
                               "item: %s." % (n, nf, ex))
    if unclassified:
        n, nf, ex = tell(unclassified)
        WARN("framework-lots", "%d lot-source supplier name(s) across %d framework(s) did not attach to a "
                               "brief supplier, so their lots show 'lot not confirmed'. data/supplier-seed.json "
                               "was not passed to this check, so the cause (no Hub record / not on this brief / "
                               "ambiguous on this brief) could not be told apart and no one fix can be named "
                               "here: %s." % (n, nf, ex))


def check_framework_lots(fwdoc, lotsdoc, report_js, seed=None):
    """Every framework card must say which lot(s) the company holds, or say
    plainly that the owner does not publish it. Lou's standing rule, 30/09/2026:
    "When they are on a framework I want the company profile to pull the lots too."

    The lots are read by scripts/refresh_framework_lots.py into
    data/framework-lots.json and attached to data/frameworks.json. This gate
    fails when:
      * a live framework has no lotStatus, or one outside the three states — a
        card would then have nothing honest to say about the lot;
      * data/framework-lots.json has no record for a live framework — the lot
        source was never read for it;
      * THE RULE ITSELF: a framework whose owner's source publishes lots (the
        lots file holds a supplier-by-lot map for it, or the brief's own lot
        table was parsed) but whose frameworks.json record carries none;
      * a supplierLots key is not, verbatim, a supplier the brief names — the
        report matches companies on that exact string, so a stray key is a lot
        attached to nobody, or to the wrong somebody;
      * a lot value is not a "Lot ..." label;
      * the Company Report has lost the lot line or its honest empty state.
    A source that publishes lots whose supplier names could not be tied to the
    brief's own names is a WARN — but WHICH warning depends on why the name did
    not attach, and the three causes take three different fixes. Counted
    together on 17/11/2026 they were 138 spellings across 42 frameworks, and the
    single remedy this warning used to give ("add the spelling as an alias in
    data/supplier-seed.json") was the right answer for a minority of them:
      * the spelling resolves to no Hub supplier record at all — a candidate NEW
        record (86 of the 138, nearly all non-clinical framework suppliers:
        catering, facilities, furniture, hand hygiene). An alias has nothing to
        point at, and whether the Hub wants that kind of supplier is a decision,
        not a backlog item;
      * the Hub holds the company, but the framework's OWN brief supplier list
        does not name it (50 of the 138). attach_names() resolves a source name
        to a supplier ON THAT BRIEF, and there is none to resolve to, so no alias
        can fix it: either the brief capture missed a name the notice awards, or
        the Hub holds one company twice under two records and the brief names the
        other one;
      * two or more of the brief's own rows reach one Hub company (2 of the 138),
        so which brief row holds the lot cannot be settled from the notice; the
        brief's own supplier list is what needs de-duplicating.
    An alias remains the only legal fix where one applies — never a looser match.
    `seed` is optional: without it the three cannot be told apart, and the warning
    says exactly that rather than naming a remedy that may not apply.
    """
    if not isinstance(fwdoc, dict):
        return
    states = ("published", "notPublished", "noLots")
    lots_by_url = (lotsdoc or {}).get("frameworks") or {} if isinstance(lotsdoc, dict) else {}
    if not lots_by_url:
        FAIL("framework-lots", "data/framework-lots.json is missing or empty, so no framework card "
                               "can show a lot. Run scripts/refresh_framework_lots.py.")
    no_status, unread, dropped, stray, badlab = [], [], [], [], []
    unresolved_rows = []
    for f in fwdoc.get("frameworks") or []:
        if not isinstance(f, dict):
            continue
        name = f.get("name") or "(unnamed)"
        st = f.get("lotStatus")
        if st not in states:
            no_status.append(name)
        rec = lots_by_url.get(f.get("url"))
        if lots_by_url and rec is None:
            unread.append(name)
        published = bool(rec and rec.get("supplierLots")) or \
            "lot table" in (f.get("supplierSource") or "")
        if published and not f.get("supplierLots"):
            dropped.append(name)
        if published and st != "published":
            dropped.append(name + " (lotStatus %r)" % st)
        sups = set(f.get("suppliers") or [])
        for k, v in (f.get("supplierLots") or {}).items():
            if k not in sups:
                stray.append("%s: %r" % (name, k))
            if not v or any(not re.match(r"^Lot \S+", str(x)) for x in v):
                badlab.append("%s: %r -> %r" % (name, k, v))
        for u in (rec or {}).get("unresolved") or []:
            unresolved_rows.append((name, str(u.get("name")), str(u.get("reason") or "")))
    if no_status:
        FAIL("framework-lots", "%d live framework(s) carry no lotStatus, so their card has nothing honest "
                               "to say about the lot: %s. Run scripts/refresh_framework_lots.py --attach-only."
             % (len(no_status), "; ".join(no_status[:6])))
    if unread:
        FAIL("framework-lots", "%d live framework(s) have no record in data/framework-lots.json — their lot "
                               "source was never read: %s." % (len(unread), "; ".join(unread[:6])))
    if dropped:
        FAIL("framework-lots", "%d framework(s) whose owner's source publishes supplier-by-lot data carry no "
                               "supplierLots in data/frameworks.json, so the card would say nothing about a "
                               "lot NHS Supply Chain does publish: %s. Re-attach with "
                               "scripts/refresh_framework_lots.py --attach-only."
             % (len(dropped), "; ".join(dropped[:6])))
    if stray:
        FAIL("framework-lots", "%d supplierLots key(s) are not a supplier the brief names verbatim, so the lot "
                               "would attach to nobody or the wrong company: %s." % (len(stray), "; ".join(stray[:6])))
    if badlab:
        FAIL("framework-lots", "%d supplierLots value(s) are not 'Lot ...' labels: %s."
             % (len(badlab), "; ".join(badlab[:6])))
    _warn_unresolved_lot_names(unresolved_rows, seed)
    if report_js and ("function fwLotLine" not in report_js or "lot not published by" not in report_js):
        FAIL("framework-lots", "app/company-report.js no longer carries fwLotLine() and its honest empty state "
                               "('lot not published by ...'). Every framework card must show the lot or say "
                               "the owner does not publish it.")


def check_no_expired_frameworks(fwdoc):
    """data/frameworks.json's `frameworks` list must hold only live routes.

    NHS Supply Chain leaves a contract launch brief published after its
    framework ends, so a straight capture keeps returning them. On 07/08/2026
    three sat in the live list — one 515 days past its end date — and every
    consumer treats that list as current: 24 supplier rows across the seed and
    the index showed them under "Frameworks on" with the date range printed and
    no other signal. Medtronic, Boston Scientific and Abbott all read as
    currently on a Transcatheter Heart Valve framework that stopped in
    September 2025.

    The Compare tab has refused an expired ROUTE since 05/08/2026. This is the
    same rule one level down, on the file those routes are drawn from.

    An entry with no readable end date passes. Refusing on an unparseable date
    would drop live frameworks to satisfy a check, which is backwards.
    """
    if not isinstance(fwdoc, dict):
        return
    bad = []
    for f in fwdoc.get("frameworks") or []:
        if not isinstance(f, dict):
            continue
        end = None
        for fmt in ("%d %B %Y", "%d %b %Y", "%Y-%m-%d"):
            try:
                end = datetime.datetime.strptime(str(f.get("ends") or "").strip(), fmt).date()
                break
            except ValueError:
                pass
        if end and end < today():
            bad.append("%s (ended %s, %d days ago)"
                       % (f.get("name"), f.get("ends"), (today() - end).days))
    if bad:
        FAIL("frameworks", "%d framework(s) in data/frameworks.json have already ended but are "
                           "still in the live `frameworks` list, which every consumer reads as "
                           "current routes to market. Move them to `expired` — "
                           "scripts/refresh_frameworks.py does this on each run. %s"
             % (len(bad), "; ".join(bad[:6])))


def check_no_delisted_as_a_route(briefs, fwdoc, seed, index):
    """Nobody may be shown as ON a framework their own launch brief delisted them from.

    NHS Supply Chain's contract launch briefs name the awarded suppliers and,
    immediately beneath them, the suppliers being DELISTED at the framework's
    start. The two lists are adjacent prose under hand-written headings, so a
    capture that does not recognise a heading reads straight through the join
    and files the delisted names as awarded.

    That is exactly what happened, and it reached paying members. On 31/08/2026
    the Hub presented Motiva Implants UK Limited and Nagor Limited as on
    Surgical Implants for Men's and Women's Health, Euro Packaging and Fannin as
    on Surgical Gloves, and Athrodax, Avicenna, Empire Medical, One Surgical and
    Total Ortho LLP as on Total Orthopaedic Solutions 3 -- every one of them
    named on that framework's own brief as delisted from it. Motiva's whole Hub
    record was the one framework it had lost.

    A rep quoting a delisted competitor as an incumbent is the worst answer this
    dataset can give: it is confidently wrong, it is checkable in thirty seconds
    against a public page, and it is the exact fact the Hub charges for. So this
    is a hard gate, not a warning.

    Matching is EXACT on the name the brief prints, normalised only for case,
    punctuation and legal form, against the supplier's own name and recorded
    aliases. Anything looser removes correct rows: a loose matcher proposed
    dropping "Olympus (KeyMed)" against the brief's "Olympus KeyMed" and
    "Unisurge" against "Unisurge International Ltd".

    A supplier whose own name is ALSO on the awarded list is skipped: the brief
    is naming a different entity that happens to be a recorded alias of the same
    group (AM Healthcare Group holds Wheelchairs while its Opcare arm is
    delisted from it). That needs a human call about which entity the row is
    about, and this check must not silently make it.
    """
    if not isinstance(briefs, dict):
        return

    def nm(name):
        t = re.sub(r"\(.*?\)", " ", (name or "").lower())
        t = re.sub(r"[^a-z0-9 ]", " ", t)
        t = re.sub(r"\s+", " ", t).strip()
        w = t.split()
        while w and w[-1] in ("ltd", "limited", "plc", "llp", "inc", "corp",
                              "corporation", "co", "company", "holdings",
                              "uk", "gb"):
            w.pop()
        return " ".join(w) or t

    by_url = {}
    for b in briefs.get("briefs") or []:
        if not isinstance(b, dict) or not b.get("delisted_suppliers"):
            continue
        by_url[str(b.get("url") or "").rstrip("/")] = (
            {nm(d.get("name")) for d in b["delisted_suppliers"]},
            {nm(x) for x in b.get("suppliers") or []},
            b.get("framework"))

    if not by_url:
        return

    bad = []
    for label, doc in (("data/frameworks.json", fwdoc),
                       ("data/supplier-seed.json", seed),
                       ("data/supplier-index.json", index)):
        if not isinstance(doc, dict):
            continue
        if label == "data/frameworks.json":
            for f in (doc.get("frameworks") or []) + (doc.get("expired") or []):
                if not isinstance(f, dict):
                    continue
                hit = by_url.get(str(f.get("url") or "").rstrip("/"))
                if not hit:
                    continue
                delisted, _awarded, _fw = hit
                for sup in f.get("suppliers") or []:
                    if nm(sup) in delisted:
                        bad.append("%s: %s listed as ON %s"
                                   % (label, sup, f.get("name")))
            continue
        for sup in doc.get("suppliers") or []:
            if not isinstance(sup, dict):
                continue
            names = {nm(sup.get("name"))} | {nm(a) for a in sup.get("aliases") or []}
            names.discard("")
            for f in sup.get("frameworks") or []:
                if not isinstance(f, dict):
                    continue
                hit = by_url.get(str(f.get("url") or "").rstrip("/"))
                if not hit:
                    continue
                delisted, awarded, fwname = hit
                if names & awarded:
                    continue
                if names & delisted:
                    bad.append("%s: %s shown as ON %s"
                               % (label, sup.get("name"), fwname))

    if bad:
        FAIL("delisting", "%d row(s) present a supplier as being ON a framework that "
                          "framework's own NHS Supply Chain launch brief names them as "
                          "DELISTED from. A member reading this would brief a competitor "
                          "as an incumbent. Remove the framework row and record it under "
                          "`delistedFrom` instead. %s"
             % (len(bad), "; ".join(bad[:8])))


def check_compare_groups_by_ref(comptab_js):
    """The Compare tab's company picker must group on the master record.

    Lou, 07/08/2026: picking "GBUK Group" offered Vascular access and nothing
    else, for a company on 20 NHS Supply Chain frameworks. The picker matched
    `s.co` exactly, so a firm written four ways in compare-suppliers.json became
    four companies each holding a quarter of its footprint. Nineteen companies
    were split this way and the tool looked like it was working.

    A comment is a memory and a memory is what the last person edited past, so
    this is a check. Two things have to hold, and both are cheap to break by
    accident while editing something else nearby:

      1. coKey() still reads `ref` before falling back to `co`. Drop the `ref`
         arm and every merge silently reverts.
      2. Nothing compares `.co` directly against the picker's value again. That
         is the exact line that caused this, and it read perfectly sensibly.

    Reading `s.co` is still legal and necessary — it is what the table prints,
    and what allCompanies() lists as the alternative spellings. Only comparing
    it against the selection is banned.
    """
    if not comptab_js:
        return
    src = _js_scan(comptab_js)[0]          # comments blanked, so this note is safe

    if not re.search(r"function\s+coKey\s*\([^)]*\)\s*\{[^}]*\.\s*ref\b", src):
        FAIL("compare-ref", "app/comptab.js has no coKey() resolving `ref` before `co`. "
                            "Without it the company picker groups on the raw `co` string and "
                            "one firm becomes as many companies as it has spellings — GBUK "
                            "showed 1 speciality of 7 on 07/08/2026. See refRule in "
                            "data/compare-suppliers.json.")
        return

    # `s.co === me` / `s.co === onlyCo` and the reverse. Comparing the display
    # string against the picker's value is the bug itself.
    bad = re.search(r"\.\s*co\s*={2,3}\s*(me|onlyCo)\b|\b(me|onlyCo)\s*={2,3}\s*\w+\s*\.\s*co\b", src)
    if bad:
        FAIL("compare-ref", "app/comptab.js compares `.co` against the picker's value at "
                            "offset %d. Use coKey(), which resolves `ref` first — comparing the "
                            "display spelling is what made GBUK four separate companies. "
                            "Printing `.co` in the table is fine; matching on it is not."
             % bad.start())


def check_curated_test_matches(comptab_js):
    """The renderer and the gate must agree on what "curated" means.

    Found live 07/08/2026. `verify.py` judges an item curated with
    `not autoDetected or use.strip()`. `app/comptab.js` printed its red
    "NEW — auto-detected, verify at source" banner on `it.autoDetected` ALONE —
    and that flag records how an item ARRIVED, so it never goes false. The result
    was 12 curated items on Med Sales Tools telling a paying member not to trust
    the tactical line written directly beneath them, in the house's own warning
    colour.

    THE PUBLISH GATE COULD NOT SEE IT, because nothing in it read the renderer.
    It reported success on the commit that made it worse. That is the actual
    lesson: a gate over the data alone cannot catch a data/renderer disagreement,
    and this is the class of bug that produces.

    So this checks the renderer's own test, not the output. The banner must be
    guarded by BOTH `autoDetected` and an emptiness test on `use`.
    """
    if not comptab_js:
        return
    src = _js_scan(comptab_js)[0]          # comments blanked
    # Find the banner, then walk BACK to the `if (` that governs it, counting
    # parentheses. The first version used a regex with `[^)]*?` for the guard and
    # silently failed the moment the guard contained a nested paren — which is
    # exactly what the fix introduced: `!((it.use||'').trim())`. It degraded to
    # the "cannot read it" WARN rather than passing, which is why it was caught,
    # but a check that cannot read the thing it checks is not a check.
    at = src.find("auto-detected, verify at source")
    if at < 0:
        return                                  # banner gone entirely; nothing to guard
    head = src[:at]
    open_at = head.rfind("if")
    guard = None
    while open_at >= 0:
        j = src.find("(", open_at)
        if j < 0 or j > at:
            break
        depth, k = 0, j
        while k < at:
            if src[k] == "(":
                depth += 1
            elif src[k] == ")":
                depth -= 1
                if depth == 0:
                    break
            k += 1
        if depth == 0 and k < at and src[k + 1:at].count("{") >= 1:
            guard = src[j + 1:k]
            break
        open_at = head.rfind("if", 0, open_at)
    if guard is None:
        WARN("curated", "app/comptab.js still prints the auto-detected banner but the `if` "
                        "governing it could not be read, so it was NOT checked. Look at it by "
                        "hand — this check is not protecting anything until it parses.")
        return
    if "autoDetected" not in guard:
        FAIL("curated", "app/comptab.js prints the auto-detected banner without testing "
                        "`autoDetected` at all: guard is %r." % guard[:90])
        return
    if not re.search(r"!\s*\(?\s*\(?\s*\w*\.?use\b", guard):
        FAIL("curated", "app/comptab.js prints “NEW — auto-detected, verify at source” on "
                        "`autoDetected` alone (guard: %r). That flag records how an item "
                        "ARRIVED and never goes false, so every curated item wears a warning "
                        "telling the reader not to trust the tactical line beneath it. "
                        "verify.py treats an item as curated when `use` is non-empty — the "
                        "renderer must use the same test." % guard[:90])


def check_ref_present(sup):
    """A row whose `co` resolves to a master record must carry that `ref`.

    coKey() falls back to `co` when `ref` is absent, which is right for the 69
    names that reach no master — they stay visible as themselves. But it means a
    MISSING ref is indistinguishable from an unresolvable one at render time,
    and it fails silently: the row simply becomes its own company in the picker
    again.

    Caught while building the patient-handling set on 07/08/2026, hours after
    the fix. Eight rows were hand-written without `ref` and "GBUK Healthcare"
    split straight back out of GBUK Group into a separate one-speciality entry —
    the identical bug, reintroduced by the person who had just removed it.
    Deriving `ref` once is not enough; the invariant has to be enforced, or the
    next hand-added row does this again.
    """
    if not sup:
        return
    # Same two files and the same loader as _supplier_universe(), so this check
    # and the ratchet can never disagree about what the master holds. The seed
    # is read first and wins ties: it is the human-owned record.
    universe = {}
    for fn in ("supplier-seed.json", "supplier-index.json"):
        doc = load(fn)
        if not isinstance(doc, dict):
            continue
        for s in doc.get("suppliers") or []:
            if not isinstance(s, dict):
                continue
            nm = s.get("name")
            if not nm:
                continue
            for key in [nm] + list(s.get("aliases") or []):
                k = _norm_co(key)
                if k and k not in universe:
                    universe[k] = nm
    if not universe:
        WARN("compare-ref", "no supplier record could be read, so no `ref` was checked.")
        return

    missing, wrong = [], []
    for sk, blk in ((sup.get("specialities") or {})).items():
        for row in (blk or {}).get("suppliers") or []:
            co = (row.get("co") or "").strip()
            if not co:
                continue
            should = universe.get(_norm_co(co))
            if not should:
                continue                    # genuinely unresolved — groups as itself, correctly
            ref = row.get("ref")
            if ref is None:
                missing.append("%s: %r -> %r" % (sk, co, should))
            elif ref != should:
                wrong.append("%s: %r says ref %r, master is %r" % (sk, co, ref, should))

    if missing:
        FAIL("compare-ref", "%d Compare-tab supplier row(s) resolve to a master record but carry "
                            "no `ref`, so the company picker lists each as its own company again — "
                            "the bug fixed on 07/08/2026. Add `ref` beside `co`. %s%s"
             % (len(missing), "; ".join(missing[:6]),
                "" if len(missing) <= 6 else " (+%d more)" % (len(missing) - 6)))
    if wrong:
        FAIL("compare-ref", "%d Compare-tab supplier row(s) name a `ref` that is not the master "
                            "record their `co` resolves to. %s%s"
             % (len(wrong), "; ".join(wrong[:6]),
                "" if len(wrong) <= 6 else " (+%d more)" % (len(wrong) - 6)))


# --------------------------------------------------------------------------
# 10. HUB SEARCH INDEX — what a member can find, and what they must not be shown


# --------------------------------------------------------------------------
# 12. COMPANY LOGOS — the brand-mark layer
# --------------------------------------------------------------------------
# Added 18/08/2026, with the feature.
#
# WHY THIS CHECK EXISTS, IN ONE SENTENCE: the report's previous logo route was a
# LIVE call to logo.clearbit.com, that host stopped resolving, every report
# silently fell through to the monogram, and nobody found out for weeks. A
# dependency nobody can see break is the fault; moving the marks into this repo
# only helps if something reads them before they publish.
#
# So this refuses to publish a logo layer that would be broken on arrival:
#
#   PATHS      every recorded file must exist, be non-empty, live under
#              assets/logos/, and be a .png or .svg. A row pointing at a file
#              that is not in the commit renders as a broken image on a paid
#              page, and the row's own presence is what tells the renderer to
#              try — so a missing file is worse than no row.
#   BYTES      every file's sha256 must match the one recorded with it. A mark
#              swapped or truncated after it was checked has not been checked.
#   ORPHANS    every file under assets/logos/ must be named by a row. Bytes that
#              ship to members and are never drawn are dead weight in a repo the
#              page fetches from.
#   PROVENANCE every row carries the URL it was fetched from and the date. A
#              mark with no source cannot be defended as the company's own, and
#              a mark with no date cannot be aged.
#   NO SERVICE no source may be a favicon SERVICE. Those serve a 16px tab glyph,
#              and their own grey placeholder arrow where they hold nothing —
#              which is exactly how 13 of the 15 legacy `image` values came to
#              point at a mark that is not the company's.
#   COUNTS     every count in the header must equal the rows it summarises. A
#              header from one generation with rows from another has caused a
#              real incident in this repo; it is not a hypothetical.
#   COLOUR     every published brand colour must be valid hex, and each derived
#              shade must clear, ON RECOMPUTATION HERE, the floor for the ground
#              it is painted on. The recorded ratio is re-derived rather than
#              trusted: a ratio typed next to a colour it does not describe is a
#              claim the file makes about itself.
#   RENDERER   the source may not reach for a third-party logo host, and must
#              still carry its own contrast guard — because the OTHER colour
#              source, the 95 `brand` records in supplier-seed.json, predates
#              any contrast rule and is checked nowhere else.
#
# A missing file is a NO-OP. The feature is optional and an absent layer means
# every company draws the monogram, which is a finished design.

LOGO_DIR = os.path.join("assets", "logos")
LOGO_NAVY = (0x0b, 0x1c, 0x33)      # .mcr-mast ground
LOGO_IVORY = (0xfd, 0xfc, 0xf9)     # .mcr-report card ground
LOGO_MIN_NAVY = 3.0                 # WCAG 2.1 1.4.11, non-text
LOGO_MIN_IVORY = 3.0                # WCAG 2.1 1.4.11, non-text
LOGO_MIN_WHITE = 4.5                # WCAG 2.1 1.4.3, normal text
LOGO_SIZE_WARN = 8 * 1024 * 1024    # assets/logos/ total; see the note at the check
FAVICON_SERVICE_RE = re.compile(
    r"(?://)(?:icons?\.duckduckgo\.com|www\.google\.com/s2/favicons|"
    r"favicons?\.[^/]+|t\d\.gstatic\.com/faviconV2)", re.I)
HEX6 = re.compile(r"^#[0-9a-fA-F]{6}$")


def _rel_lum(rgb):
    def ch(v):
        v = v / 255.0
        return v / 12.92 if v <= 0.03928 else ((v + 0.055) / 1.055) ** 2.4
    r, g, b = (ch(c) for c in rgb)
    return 0.2126 * r + 0.7152 * g + 0.0722 * b


def _contrast(a, b):
    la, lb = _rel_lum(a), _rel_lum(b)
    return (max(la, lb) + 0.05) / (min(la, lb) + 0.05)


def _hex_rgb(h):
    h = str(h or "").lstrip("#")
    return tuple(int(h[i:i + 2], 16) for i in (0, 2, 4))


def check_company_logos(doc, report_js, root="."):
    if doc is None:
        return
    rows = doc.get("logos")
    refusals = doc.get("refusals")
    if not isinstance(rows, list) or not isinstance(refusals, list):
        FAIL("logos", "data/company-logos.json has no `logos` and `refusals` lists. The "
                      "refusals are half the file: without them an empty layer cannot be "
                      "told apart from a sweep that never ran.")
        return

    if not str(doc.get("rule") or "").strip():
        FAIL("logos", "data/company-logos.json states no rule. Root rule 14 — a reader has "
                      "to be able to judge how these marks were chosen without re-running "
                      "the script.")

    seen_name, seen_file, referenced = {}, {}, set()
    for i, r in enumerate(rows):
        who = r.get("name") or "row %d" % i

        for field in ("name", "file", "source", "fetched", "sha256"):
            if not str(r.get(field) or "").strip():
                FAIL("logos", "%s has no %s. Every mark carries where it came from and when "
                              "it was read, or it cannot be defended as this company's own."
                     % (who, field))
        if not r.get("file") or not r.get("name"):
            continue

        if r["name"] in seen_name:
            FAIL("logos", "%s appears twice. Two rows for one company means the renderer "
                          "draws whichever it saw last, which is not a decision anybody made."
                 % who)
        seen_name[r["name"]] = 1

        # PROVENANCE
        src = str(r.get("source") or "")
        if src and not src.lower().startswith(("http://", "https://")):
            FAIL("logos", "%s records its source as %r, which is not a URL." % (who, src[:80]))
        if FAVICON_SERVICE_RE.search(src):
            FAIL("logos", "%s was taken from a favicon SERVICE (%s). Those serve a 16px tab "
                          "glyph, and their own grey placeholder where they hold nothing — "
                          "which is how 13 legacy `image` values came to point at a mark that "
                          "is not the company's." % (who, src[:80]))
        if not as_date(r.get("fetched")):
            FAIL("logos", "%s has no readable fetch date (%r). A mark with no date cannot be "
                          "aged." % (who, r.get("fetched")))

        # PATHS
        path = str(r["file"]).replace("\\", "/")
        if not path.startswith("assets/logos/") or ".." in path:
            FAIL("logos", "%s points outside assets/logos/ (%r)." % (who, path))
            continue
        if not path.lower().endswith((".png", ".svg")):
            FAIL("logos", "%s is %r — only .png and .svg are stored." % (who, path))
            continue
        if path in seen_file:
            FAIL("logos", "%s and %s both point at %s. One file cannot be two companies' "
                          "marks." % (who, seen_file[path], path))
        seen_file[path] = who
        referenced.add(os.path.basename(path))

        full = os.path.join(root, path)
        if not os.path.exists(full):
            FAIL("logos", "%s records %s, which is not in the repo. The row is what tells the "
                          "renderer to try, so a missing file is a broken image on a paid "
                          "page — not a fallback to the monogram." % (who, path))
            continue
        blob = open(full, "rb").read()
        if not blob:
            FAIL("logos", "%s: %s is empty." % (who, path))
            continue
        got = hashlib.sha256(blob).hexdigest()
        if r.get("sha256") and got != r["sha256"]:
            FAIL("logos", "%s: %s does not match the sha256 recorded with it. A mark changed "
                          "after it was checked has not been checked." % (who, path))
        if r.get("bytes") and int(r["bytes"]) != len(blob):
            FAIL("logos", "%s: %s is %d bytes, but the file records %s."
                 % (who, path, len(blob), r["bytes"]))

        # COLOUR
        b = r.get("brand")
        if b is None:
            if not str(r.get("brandRefused") or "").strip():
                FAIL("logos", "%s carries no brand colour and does not say why. A refusal "
                              "with no reason is indistinguishable from a step that was "
                              "skipped." % who)
            continue
        for k in ("c1", "c2"):
            if not HEX6.match(str(b.get(k) or "")):
                FAIL("logos", "%s brand.%s is %r, not a six-digit hex colour."
                     % (who, k, b.get(k)))
        if not str(b.get("source") or "").strip():
            FAIL("logos", "%s publishes a brand colour with no note saying what it was "
                          "sampled from and when." % who)
        navy = b.get("accentOnNavy") or b.get("c1")
        ivory = b.get("accentOnIvory") or b.get("c2")
        if not (HEX6.match(str(navy or "")) and HEX6.match(str(ivory or ""))):
            continue
        rn = _contrast(_hex_rgb(navy), LOGO_NAVY)
        ri = _contrast(_hex_rgb(ivory), LOGO_IVORY)
        rw = _contrast(_hex_rgb(ivory), (255, 255, 255))
        if rn < LOGO_MIN_NAVY:
            FAIL("logos", "%s publishes %s on the navy masthead at %.2f:1, below the %.1f:1 "
                          "floor. An accent nobody can see is worse than the house gold."
                 % (who, navy, rn, LOGO_MIN_NAVY))
        if ri < LOGO_MIN_IVORY:
            FAIL("logos", "%s publishes %s on the ivory card ground at %.2f:1, below the "
                          "%.1f:1 floor." % (who, ivory, ri, LOGO_MIN_IVORY))
        if rw < LOGO_MIN_WHITE:
            FAIL("logos", "%s publishes %s as the shade that carries white text, at %.2f:1, "
                          "below the %.1f:1 floor." % (who, ivory, rw, LOGO_MIN_WHITE))
        # The recorded ratios are re-derived, not trusted.
        for key, want in (("contrastOnNavy", rn), ("contrastOnIvory", ri),
                          ("contrastWhiteOnC2", rw)):
            if b.get(key) is None:
                continue
            try:
                if abs(float(b[key]) - want) > 0.05:
                    FAIL("logos", "%s records %s as %s, but it recomputes to %.2f. A ratio "
                                  "printed next to a colour it does not describe is a claim "
                                  "the file makes about itself."
                         % (who, key, b[key], want))
            except (TypeError, ValueError):
                FAIL("logos", "%s records %s as %r, which is not a number."
                     % (who, key, b[key]))

    for r in refusals:
        if not str(r.get("name") or "").strip() or not str(r.get("reason") or "").strip():
            FAIL("logos", "a refusal row has no name or no reason. 'Publishing nothing' is "
                          "only the correct output when the file says what was not published "
                          "and why.")
            break

    # ORPHANS
    d = os.path.join(root, LOGO_DIR)
    if os.path.isdir(d):
        stored = {n for n in os.listdir(d) if not n.startswith(".")}
        orphans = sorted(stored - referenced)
        if orphans:
            FAIL("logos", "%d file(s) in assets/logos/ are named by no row (%s). Bytes that "
                          "ship to members and are never drawn are dead weight in a repo the "
                          "page fetches from."
                 % (len(orphans), ", ".join(orphans[:5])))
        total = sum(os.path.getsize(os.path.join(d, n)) for n in stored)
        if total > LOGO_SIZE_WARN:
            WARN("logos", "assets/logos/ is %.2f MB. The Hub page fetches from this repo, so "
                          "this is a decision for Lou, not a threshold to raise quietly."
                 % (total / 1048576.0))

    # COUNTS — the header must equal the rows it summarises.
    c = doc.get("counts") or {}
    for key, want, what in (("logos", len(rows), "logo rows"),
                            ("refusals", len(refusals), "refusal rows"),
                            ("logosWithBrandColour",
                             sum(1 for r in rows if r.get("brand")),
                             "rows carrying a brand colour")):
        if c.get(key) is not None and int(c[key]) != want:
            FAIL("logos", "counts.%s says %s, but there are %d %s. A header from one "
                          "generation with rows from another has already put wrong numbers "
                          "in front of members here." % (key, c[key], want, what))

    # RENDERER
    if report_js:
        for host in ("logo.clearbit.com", "icons.duckduckgo.com", "/s2/favicons?",
                     "faviconV2"):
            if host in report_js:
                FAIL("logos", "app/company-report.js reaches for %s. A logo fetched live "
                              "from a third party is a dependency nobody is watching on a "
                              "page members pay for — that is the fault this layer replaced, "
                              "not one to reintroduce." % host)
        if "--mcr-accent-ink" not in report_js:
            FAIL("logos", "app/company-report.js no longer publishes --mcr-accent-ink. One "
                          "accent cannot serve both the navy masthead and the ivory card "
                          "ground; collapsing them back to one makes half of every brand "
                          "colour invisible.")
        if "function safe(" not in report_js or "0.03928" not in report_js:
            FAIL("logos", "app/company-report.js has lost its contrast guard. The 95 `brand` "
                          "records in supplier-seed.json predate any contrast rule and are "
                          "checked nowhere else — without the guard an unreadable accent "
                          "reaches the page.")

# --------------------------------------------------------------------------
# Added 06/08/2026 with app/hub-search.js, and written against the two ways this
# index can be wrong in a manner nobody notices from looking at the page.
#
#   1. NAV CONTAMINATION. Every Hub page carries the same header listing every
#      section name. If the strip in build_search_index.py ever stops working,
#      every page contains every nav word, so every query matches all 65 pages
#      and search silently reverts to the "returns all random stuff" behaviour
#      this replaced. The page still looks perfect. Only an invariant catches it.
#
#   2. STALE ROTATING CONTENT. The Live Desk's panels are rewritten hourly and
#      this index rebuilds daily. If the volatile strip fails, search starts
#      pointing members at headlines that left the Hub hours ago — presented as
#      Hub content, which is the class of thing root rule 16 exists to stop.
#
# Neither is visible in the output unless something checks for it, which is the
# lesson of 24/07/2026: one line would have caught it and nobody had written it.
SEARCH_INDEX = "hub-search-index.json"

# A section's words are stored as a BAG: unique, alphabetised, stopwords gone.
# That is what stops this public file being readable as the Hub's paid content
# (see the note above MAX_WORDS in build_search_index.py). It also means neither
# check below can look for a phrase — word order does not survive — so both are
# written as set tests instead.

# Nav-only labels. Any one of these can appear in real Hub prose; SIX of them in
# one section cannot, because that is the header listing the whole site. This is
# the shape the old phrase probe had before the index stopped carrying prose.
NAV_WORDS = frozenset((
    "pathways", "briefings", "trackers", "theatres", "conferences", "podcasts",
    "icons", "careers", "glossary", "downloads", "reference", "frameworks",
))
NAV_MIN = 6

# Pages the cloud pipeline rewrites faster than this index is rebuilt. Their
# rotating rows are date-stamped ("03 AUG"), so a month abbreviation in the bag
# means a row got indexed. "may" cannot false-positive: it is a stopword and is
# dropped before the bag is built.
PIPELINE_PAGES = {675}
MONTHS = frozenset(("jan", "feb", "mar", "apr", "jun", "jul",
                    "aug", "sep", "sept", "oct", "nov", "dec"))


def _private_desks():
    """{page id: slug} of the private company desks, from the builder's own list."""
    import importlib.util
    spec = importlib.util.spec_from_file_location(
        "_build_search_index", os.path.join(os.path.dirname(os.path.abspath(__file__)),
                                            "build_search_index.py"))
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    return dict(mod.PRIVATE_DESKS)


def check_search_index(doc):
    """The Hub's own search index: is it real, is it whole, is it clean?"""
    if not doc:
        WARN("search", "data/%s is missing — Hub search on page 675 will fall back to "
                       "WordPress core search. Run build_search_index.py." % SEARCH_INDEX)
        return

    pages = doc.get("pages")
    if not isinstance(pages, list) or not pages:
        FAIL("search", "data/%s has no pages. Publishing this takes Hub search offline "
                       "for every member." % SEARCH_INDEX)
        return

    # -- shape ------------------------------------------------------------
    for p in pages:
        if not p.get("t") or not p.get("u"):
            FAIL("search", "a page in %s has no title or no URL (id %r). A result a member "
                           "cannot click is worse than no result." % (SEARCH_INDEX, p.get("id")))
            break

    # -- private company desks must never be in this PUBLIC file ----------
    # Added 18/11/2026. A desk restricted to one client's team (Meril UK 6259,
    # Medilogik 6502) was indexed, so every member's search, and anyone reading
    # the raw GitHub file, could see it exists and what it covers. The list is
    # build_search_index.PRIVATE_DESKS: add every new private desk there.
    desks = _private_desks()
    bad = []
    for p in pages:
        u = str(p.get("u") or "")
        if p.get("id") in desks or any(u.rstrip("/") + "/" == "/medical-sales-hub/%s/" % slug
                                        or u.startswith("/medical-sales-hub/%s/" % slug)
                                        for slug in desks.values()):
            bad.append("%s (id %r, %s)" % (p.get("t"), p.get("id"), u))
    for r in doc.get("records") or []:
        u = str(r.get("u") or "").split("#")[0]
        if any(u.startswith("/medical-sales-hub/%s/" % slug) for slug in desks.values()):
            bad.append("record %r (%s)" % (r.get("t"), u))
    if bad:
        FAIL("search", "%s indexes a PRIVATE company desk: %s. These pages are restricted to "
                       "one client's team and this file is public. Exclude them in "
                       "build_search_index.PRIVATE_DESKS and rebuild; do not relax this."
             % (SEARCH_INDEX, "; ".join(bad)))
        return

    # -- every link must stay on the Hub ----------------------------------
    for p in pages:
        u = str(p.get("u") or "")
        if not u.startswith("/"):
            FAIL("search", "%s indexes an absolute or off-site URL (%r). Search results must "
                           "stay on this site." % (SEARCH_INDEX, u[:80]))
            break

    # -- shrink guard -----------------------------------------------------
    # A crawl that half-fails returns a valid, small index. Without this the
    # repo would happily publish "the Hub has four pages".
    old = committed("data/" + SEARCH_INDEX)
    if old and isinstance(old.get("pages"), list):
        o, n = len(old["pages"]), len(pages)
        if o and n < o * 0.9:
            FAIL("search", "%s drops from %d pages to %d (-%.0f%%). Either the crawl failed or "
                           "pages were deleted; say which in the commit message and override "
                           "deliberately." % (SEARCH_INDEX, o, n, (1 - n / o) * 100))
        oldrec, newrec = len(old.get("records") or []), len(doc.get("records") or [])
        if oldrec and newrec < oldrec * 0.9:
            FAIL("search", "%s drops from %d records to %d. Supplier names would stop being "
                           "findable." % (SEARCH_INDEX, oldrec, newrec))

    # -- the index must not be readable as Hub content --------------------
    # The whole protection is that a section stores a bag of words rather than
    # prose. If a future edit puts running text back under another key, this
    # public file starts publishing a paywalled product again.
    allowed = {"h", "a", "w"}
    for p in pages:
        for s in p.get("sec") or []:
            extra = set(s.keys()) - allowed
            if extra:
                FAIL("search", "%s carries unexpected field(s) %s on a section of %r. Sections "
                               "hold a heading, an anchor and a bag of words and nothing else — "
                               "this repo is PUBLIC, so anything readable here republishes the "
                               "Hub. Ruled 06/08/2026."
                     % (SEARCH_INDEX, sorted(extra), p.get("t")))
                return
            words = (s.get("w") or "").split()
            if words != sorted(set(words)):
                FAIL("search", "%s has an unsorted or duplicated word bag on %r. Sorting and "
                               "de-duplication are what stop the prose being reassembled; if "
                               "the order is meaningful, the text is still in here."
                     % (SEARCH_INDEX, p.get("t")))
                return

    # -- nav contamination ------------------------------------------------
    for p in pages:
        for s in p.get("sec") or []:
            words = set((s.get("w") or "").split())
            hit = NAV_WORDS & words
            if len(hit) >= NAV_MIN:
                FAIL("search", "%s has the page header in its words (%d nav labels in one "
                               "section of %r: %s). Every page then matches every query and "
                               "search returns everything, while the page still looks perfect. "
                               "Fix the strip in build_search_index.py — do not relax this."
                     % (SEARCH_INDEX, len(hit), p.get("t"), ", ".join(sorted(hit))))
                return

    # -- rotating content that would be stale by the time it is searched ---
    for p in pages:
        if p.get("id") not in PIPELINE_PAGES:
            continue
        for s in p.get("sec") or []:
            hit = MONTHS & set((s.get("w") or "").split())
            if hit:
                FAIL("search", "%s indexes the hourly rows on page %r (month %r in the word "
                               "bag). This index rebuilds daily, so those results point at items "
                               "already gone from the page. The VOLATILE strip in "
                               "build_search_index.py has stopped working."
                     % (SEARCH_INDEX, p.get("t"), sorted(hit)[0]))
                return

    # -- records must land somewhere that resolves ------------------------
    for r in doc.get("records") or []:
        u = str(r.get("u") or "")
        if not u.startswith("/medical-sales-hub/"):
            FAIL("search", "%s has a record pointing off the Hub (%r)." % (SEARCH_INDEX, u[:80]))
            break

    if not doc.get("records"):
        WARN("search", "%s carries no dataset records, so supplier names are not findable. "
                       "build_search_index.py reads data/supplier-index.json — check it ran."
             % SEARCH_INDEX)

    # -- size, because every member downloads this ------------------------
    # The index is fetched into the browser the first time somebody uses the
    # search box. Nothing else in this repo is shipped to a member that way, so
    # nothing else has ever needed a size limit. Left unchecked, raising
    # SECTION_CHARS or MAX_SECTIONS in build_search_index.py would quietly make
    # the Hub slower for everyone, and the only symptom would be a search box
    # that feels sluggish — which nobody reports and nobody can attribute.
    path = os.path.join(DATA, SEARCH_INDEX)
    if os.path.exists(path):
        mb = os.path.getsize(path) / (1024.0 * 1024.0)
        if mb > 4:
            FAIL("search", "%s is %.1f MB. Every member downloads this on their first "
                           "search. Tighten SECTION_CHARS or MAX_SECTIONS in "
                           "build_search_index.py rather than raising this limit."
                 % (SEARCH_INDEX, mb))
        elif mb > 2:
            WARN("search", "%s is %.1f MB, which is large for a file the browser fetches. "
                           "Worth trimming SECTION_CHARS before it grows further."
                 % (SEARCH_INDEX, mb))


PRESS_URL_TYPES = {"publisher", "google-news-redirect"}

# Words that appear in a news URL's PATH because of how the site is built, not
# because of what the story says. Stripped before deciding whether a link carries
# a headline slug worth comparing (see the corroboration invariant in
# check_company_press). Keep this list to structural words only: every entry here
# is a word the check can no longer see, so a real headline word added by mistake
# would quietly weaken it.
PRESS_URL_BOILERPLATE = {
    "news", "article", "articles", "articleview", "html", "htm", "php", "aspx",
    "story", "stories", "view", "index", "idxno", "content", "print", "node",
    "post", "posts", "page", "pages", "default", "item", "items", "detail",
    "details", "feature", "featured", "topics", "topic", "section", "sections",
    "category", "categories", "tag", "tags", "archive", "latest", "breaking",
    "press", "releases", "release", "media", "read", "show", "full",
}


def check_company_press(doc, seed):
    """data/company-press.json — the supplier press feature.

    Three separate things can go wrong here and each has cost somebody real
    money or credibility already, in this repo or one like it.

    1. THE WRONG COMPANY'S STORY. Matching a news item on a company name alone
       eventually attributes somebody else's news to a Hub supplier. The rule
       that stops it is scripts/press_match.py, and this gate RE-DERIVES every
       published item against that module rather than trusting the file. If the
       file was written under a looser rule — an older script, a hand edit, a
       merge — the re-derivation disagrees and nothing publishes. Same
       arrangement as check_company_awards, same reason (root rule 14).

    2. A HEADER FROM ONE GENERATION AND ROWS FROM ANOTHER. That is exactly what
       -X theirs did to data/company-awards.json on 14/08/2026
       (NOTE-company-intelligence-rebase-merge-defect-2026-08-14.md). The counts
       are recomputed here from the rows they claim to summarise.

    3. A LINK THAT WAS NEVER RESOLVED, PRESENTED AS THOUGH IT HAD BEEN. Google
       News gives a redirect, not the publisher's article. A redirect recorded as
       urlType "publisher" is a claim the reader cannot check, so the two types
       are checked against the host they actually point at.

    An empty supplier block is NOT a failure. A supplier with lastChecked and no
    items has been checked and nothing met the bar — the honest empty state, and
    the whole reason lastChecked exists.
    """
    if doc is None:
        return                              # feature not built yet — nothing to gate

    try:
        sys.path.insert(0, "scripts")
        import press_match
    except Exception as exc:                                    # noqa: BLE001
        FAIL("company-press", "cannot import scripts/press_match.py (%s), so no published "
                              "press item can be re-derived and nothing here is checked. "
                              "Do not push." % exc)
        return

    # ---- the rule the file publishes must be the rule that ran --------------
    if doc.get("matchRule") != press_match.RULE:
        FAIL("company-press", "the matchRule printed in data/company-press.json is not the rule "
                              "scripts/press_match.py actually applies. A reader judges every "
                              "attribution by that printed rule. Re-run "
                              "scripts/refresh_company_press.py rather than editing the string.")
    for field in ("source", "corroborationRule", "rotationRule", "linkRule", "emptyStateRule"):
        if not str(doc.get(field) or "").strip():
            FAIL("company-press", "data/company-press.json carries no %s. Every derived or "
                                  "filtered claim states the rule it was made under "
                                  "(root rule 14)." % field)

    gen = as_date(doc.get("generated"))
    if gen and gen > today():
        FAIL("company-press", "data/company-press.json says it was generated on %s, which has "
                              "not happened yet." % doc.get("generated"))

    # ---- an incomplete rotation must SAY it is incomplete --------------------
    cov = doc.get("coverage") or {}
    if cov.get("complete") is False and "INCOMPLETE" not in str(cov.get("note") or "").upper():
        FAIL("company-press", "the rotation has not reached every supplier yet, and coverage.note "
                              "does not say so. A partial sweep that reads as complete is how a "
                              "member concludes a company has had no news.")

    seed_doc = seed or {"suppliers": []}
    by_name = {s.get("name"): s for s in (seed_doc.get("suppliers") or []) if s.get("name")}
    universe = press_match.alias_universe(seed_doc)

    suppliers = doc.get("suppliers") or {}
    items_seen = sources_seen = resolved_seen = redirect_seen = with_items = 0

    for name, rec in sorted(suppliers.items()):
        # ---- INVARIANT: every company named resolves to a record ------------
        if by_name and name not in by_name:
            FAIL("company-press", "data/company-press.json carries press for %r, which does not "
                                  "resolve to any supplier record in data/supplier-seed.json. "
                                  "Every company named on the Hub must open to a record." % name)
            continue
        supplier = by_name.get(name) or {"name": name}

        checked = as_date((rec or {}).get("lastChecked"))
        if not checked:
            FAIL("company-press", "the press block for %r carries no usable lastChecked date. "
                                  "Without it an empty panel cannot say when it was checked, and "
                                  "reads as broken rather than as empty." % name)
        elif checked > today():
            FAIL("company-press", "the press block for %r says it was checked on %s, which has "
                                  "not happened yet." % (name, rec.get("lastChecked")))

        rows = (rec or {}).get("items") or []
        if rows:
            with_items += 1
        for row in rows:
            items_seen += 1
            head = str(row.get("headline") or "").strip()
            if not head:
                FAIL("company-press", "a press item published against %r carries no headline."
                                      % name)

            if not as_date(row.get("date")):
                FAIL("company-press", "a press item published against %r carries no usable ISO "
                                      "date (%r). Every event carries its date."
                                      % (name, row.get("date")))
            elif as_date(row.get("date")) > today():
                FAIL("company-press", "a press item published against %r is dated %s, which has "
                                      "not happened yet." % (name, row.get("date")))

            # ---- INVARIANT: two DISTINCT publishers, with working links -----
            srcs = row.get("sources") or []
            pubs = set()
            for s in srcs:
                sources_seen += 1
                pub = str((s or {}).get("publisher") or "").strip()
                url = str((s or {}).get("url") or "").strip()
                kind = (s or {}).get("urlType")
                if pub:
                    pubs.add(pub.lower())
                else:
                    FAIL("company-press", "a source on %r's item %r carries no publisher name. "
                                          "The publisher IS the source of the claim; Google News "
                                          "is only the index." % (name, head[:60]))
                if not url.startswith("http"):
                    FAIL("company-press", "a source on %r's item %r carries no usable URL (%r). "
                                          "A claim whose link cannot be produced does not publish."
                                          % (name, head[:60], url))
                if kind not in PRESS_URL_TYPES:
                    FAIL("company-press", "a source on %r's item %r is filed as urlType %r, which "
                                          "is not one of %s." % (name, head[:60], kind,
                                                                 sorted(PRESS_URL_TYPES)))
                elif kind == "publisher":
                    resolved_seen += 1
                    if "news.google.com" in url:
                        FAIL("company-press", "a source on %r's item %r is recorded as a "
                                              "publisher link but still points at news.google.com. "
                                              "An unresolved redirect is marked as one, never "
                                              "dressed up as the publisher's own article."
                                              % (name, head[:60]))
                else:
                    redirect_seen += 1
                    if "news.google.com" not in url:
                        FAIL("company-press", "a source on %r's item %r is recorded as a Google "
                                              "News redirect but does not point at "
                                              "news.google.com." % (name, head[:60]))

            # ---- INVARIANT: rule 5 re-derived, not just counted ------------
            # Added 27/08/2026. Until today this gate could only COUNT the
            # publishers on an item. Rule 5 does not say "two publishers" — it
            # says two DISTINCT REPUTABLE publishers, and that PR wires,
            # stock-tip sites and SEO syndication never count towards the two.
            # That half of the rule lived only in the writer, so a wire carried
            # as one of the two would have published and this gate would have
            # said nothing. The vocabulary now lives in press_match beside rules
            # 1 to 4, and is re-derived here from the publisher names the file
            # itself carries — the same arrangement, and the same reason, as the
            # re-derivation of the match rule above.
            #
            # A wire is not merely uncounted here, it is REFUSED. An item whose
            # sources include one is an item written under a looser rule than the
            # one printed beside it, and the honest response to that is to
            # publish nothing (root rule 14), not to quietly drop the offending
            # source and keep the story.
            wires = sorted({str((s or {}).get("publisher") or "").strip()
                            for s in srcs
                            if press_match.wire((s or {}).get("publisher"))})
            if wires:
                FAIL("company-press", "the item %r published against %r cites %s as a source. "
                                      "Rule 5 says PR wires, stock-tip sites and SEO syndication "
                                      "never count towards corroboration, so this item was "
                                      "written under a looser rule than the one printed beside "
                                      "it. Re-run scripts/refresh_company_press.py."
                     % (head[:60], name, ", ".join(repr(w) for w in wires)))
            counted = {str((s or {}).get("publisher") or "").strip().lower()
                       for s in srcs
                       if press_match.reputable((s or {}).get("publisher"))}
            if len(counted) < 2:
                FAIL("company-press", "the item %r published against %r is presented as "
                                      "corroborated, but only %d of its sources is a publisher "
                                      "rule 5 counts (%s). Two distinct reputable publishers are "
                                      "required, and an item short of them is not published with "
                                      "a caveat."
                     % (head[:60], name, len(counted),
                        ", ".join(sorted(str((s or {}).get("publisher") or "?") for s in srcs))))

            # ---- INVARIANT: corroboration is about the STORY, not the COMPANY --
            # Added 18/08/2026 after the live file published 14 items whose
            # "two independent publishers" were carrying a DIFFERENT story about
            # the same company. refresh_company_press.cluster() grouped on headline
            # token overlap with a floor of two shared words, and a two-token
            # company name supplied both — so "Smith+Nephew ... launch centre ...
            # surgical robotics" was corroborated by Reuters and MedTech Dive
            # reporting Smith+Nephew BUYING Integrity Orthopaedics.
            #
            # The gate cannot read the corroborating articles, so it tests the
            # thing it CAN see: the lead headline must carry at least two
            # substantial words that are NOT part of the company's own name. A
            # headline that is only the company name plus filler has no topic for a
            # second publisher to have corroborated, and the claim cannot be
            # supported whatever the sources say.
            #
            # This is deliberately a check on the PUBLISHED EVIDENCE, not a
            # re-derivation of the clustering — re-running the clusterer here would
            # only re-assert the writer's own logic and would have passed the very
            # file that was wrong. Root rule 14: an invariant that fails if the
            # logic breaks, not a restatement of it.
            #
            # The gate cannot read the corroborating articles. What it CAN read is
            # each source's own URL: a publisher-resolved link usually carries the
            # article's headline as its path slug, and that slug is written by the
            # publisher, not by us. Comparing it against the lead headline is how
            # this defect was found in the first place. Sources whose URL is
            # ID-based carry no slug signal and are not assessed — absence of
            # evidence is not evidence here.
            if head and len(srcs) >= 2:
                name_toks = set()
                for form in [name] + list((supplier or {}).get("aliases") or []):
                    name_toks |= {t for t in press_match.norm(form).split() if len(t) > 3}
                topic = {t for t in press_match.norm(head).split() if len(t) > 3} - name_toks

                if len(topic) < 2:
                    FAIL("company-press",
                         "the item %r published against %r is presented as corroborated by %d "
                         "publishers, but its headline carries fewer than two substantial words "
                         "beyond the company's own name, so there is no story for a second "
                         "publisher to have corroborated." % (head[:60], name, len(srcs)))
                else:
                    agree, assessed, disagree = set(), 0, []
                    for s in srcs:
                        if (s or {}).get("urlType") != "publisher":
                            continue        # a redirect's URL is Google's, not the publisher's
                        pub = str((s or {}).get("publisher") or "").strip()
                        # PATH ONLY — the host is the publisher's name, not the story's.
                        raw_url = str((s or {}).get("url") or "")
                        path = raw_url.split("//")[-1]
                        path = path[path.find("/"):] if "/" in path else ""
                        slug = press_match.norm(re.sub(r"[-/_.?=&]", " ", path))
                        slug_toks = ({t for t in slug.split() if len(t) > 3}
                                     - name_toks - PRESS_URL_BOILERPLATE)
                        if len(slug_toks) < 3:
                            # An ID-style or section-only URL carries no headline to
                            # compare. Not assessed, in either direction: absence of
                            # evidence is not evidence. Live example that forced this
                            # (18/08/2026): koreabiomed.com/news/articleView.html?idxno
                            # scored 5 "words" — news, articleview, html, idxno and the
                            # host — none of which say anything about the story.
                            continue
                        assessed += 1
                        if topic & slug_toks:
                            agree.add(pub.lower())
                        else:
                            disagree.append((pub, str(s.get("url"))[:90]))
                    # Only judge when there is enough signal to judge on.
                    if assessed >= 2 and len(agree) < 2 and disagree:
                        FAIL("company-press",
                             "the item %r published against %r claims corroboration from %d "
                             "publishers, but %d of the resolved source links share no word with "
                             "the headline beyond the company's own name — so they appear to "
                             "carry a DIFFERENT story about the same company (e.g. %s %s). "
                             "Corroboration must be about the story, never about the company "
                             "name. This is the 18/08/2026 defect; do not loosen this check to "
                             "make a push go through."
                             % (head[:60], name, len(srcs), len(disagree),
                                disagree[0][0], disagree[0][1]))
            if len(pubs) < 2:
                FAIL("company-press", "the item %r published against %r is carried by %d distinct "
                                      "publisher(s); two are required. One outlet repeating a "
                                      "press release is not corroboration."
                                      % (head[:60], name, len(pubs)))

            # ---- INVARIANT: re-derive the match, independently --------------
            lead_pub = (srcs[0] or {}).get("publisher") if srcs else ""
            ok, why, ev = press_match.assess(supplier, row, publisher=lead_pub,
                                             universe=universe)
            if not ok:
                FAIL("company-press", "the item %r is published against %r, but re-applying the "
                                      "printed match rule to it fails: %s. The published file and "
                                      "the rule disagree, so one of them is wrong and a named "
                                      "company may be carrying somebody else's news. Re-run: "
                                      "python3 scripts/refresh_company_press.py"
                                      % (head[:60], name, why))
            else:
                claimed = (row.get("match") or {}).get("alias")
                if claimed and claimed != ev.get("alias"):
                    FAIL("company-press", "the item %r published against %r records that it "
                                          "matched on %r, but the rule matches on %r. The "
                                          "evidence shown to the reader is not the evidence that "
                                          "was used." % (head[:60], name, claimed, ev.get("alias")))

    # ---- counts must equal the rows (prose-vs-data drift) -------------------
    counts = doc.get("counts") or {}
    for label, stated, actual in (
            ("suppliers", counts.get("suppliers"), len(suppliers)),
            ("suppliersWithItems", counts.get("suppliersWithItems"), with_items),
            ("items", counts.get("items"), items_seen),
            ("sources", counts.get("sources"), sources_seen),
            ("resolvedLinks", counts.get("resolvedLinks"), resolved_seen),
            ("redirectLinks", counts.get("redirectLinks"), redirect_seen)):
        if stated is not None and stated != actual:
            FAIL("company-press", "data/company-press.json states %s = %s but holds %d. This is "
                                  "the drift that reached the gate on 14/08/2026: a counts header "
                                  "from one generation over rows from another. Regenerate the "
                                  "file; never hand-correct the header."
                                  % (label, stated, actual))




# --------------------------------------------------------------------------
# HOSPITAL PRESCRIBING (NHSBSA) — data/hospital-prescribing/ + app/hospital-prescribing.js
# --------------------------------------------------------------------------
# Items prescribed by an NHS trust in England and dispensed in a community
# pharmacy. The layer is optional: no index file means the tool is not built and
# nothing here fires. Built, it has to be whole, because every failure mode below
# looks completely normal in a diff of a machine-written file.
#
# The tests in test_verify.py drove each of these. They existed before the checks
# did, which is why the tool sat unpublished: 11 MB of member-facing prescribing
# data with a gate that could not see it.
HP_DIR = "data/hospital-prescribing"
HP_INDEX = os.path.join(HP_DIR, "index.json")
HP_JS = os.path.join("app", "hospital-prescribing.js")


def _hp_months_between(a, b):
    """Count of YYYYMM steps from a to b. Both are strings."""
    ya, ma = int(a[:4]), int(a[4:])
    yb, mb = int(b[:4]), int(b[4:])
    return (yb - ya) * 12 + (mb - ma)


def check_hospital_prescribing(doc):
    if not doc:
        return

    # 1. THE MONTHLY SERIES MUST NOT CLOSE UP OVER A MISSING MONTH.
    # NHSBSA does not publish every month on time. A month it never published is
    # carried in missingPeriods and rendered as a break in the line. If it is
    # simply dropped from periods instead, twelve months of trend quietly become
    # eleven and every rate computed across the gap is wrong, with nothing on the
    # page saying so.
    periods = [str(p) for p in (doc.get("periods") or [])]
    missing = [str(p) for p in (doc.get("missingPeriods") or [])]
    if not periods:
        FAIL("hospital-prescribing", "%s publishes no periods at all. An empty series is "
                                     "not a trend — do not publish the panel." % HP_INDEX)
    else:
        bad = [p for p in periods if not re.fullmatch(r"\d{6}", p)]
        if bad:
            FAIL("hospital-prescribing", "%s carries malformed period(s) %s — expected YYYYMM."
                                         % (HP_INDEX, ", ".join(bad[:5])))
        else:
            if sorted(periods) != periods:
                FAIL("hospital-prescribing", "%s lists its periods out of order. The panel trends "
                                             "them in file order, so the chart would read backwards "
                                             "over the jump." % HP_INDEX)
            span = _hp_months_between(periods[0], periods[-1]) + 1
            if span != len(periods):
                absent, y, m = [], int(periods[0][:4]), int(periods[0][4:])
                held = set(periods)
                for _ in range(span):
                    stamp = "%04d%02d" % (y, m)
                    if stamp not in held:
                        absent.append(stamp)
                    m += 1
                    if m == 13:
                        y, m = y + 1, 1
                FAIL("hospital-prescribing",
                     "gap in the monthly series: %s runs %s to %s, which is %d months, but holds "
                     "only %d. Absent: %s. A month NHSBSA never published keeps its slot and is "
                     "named in missingPeriods so the line breaks — it is never closed up, because "
                     "closing it up silently shortens every rate computed across it."
                     % (HP_INDEX, periods[0], periods[-1], span, len(periods),
                        ", ".join(absent[:6]) or "none identifiable"))
            stray = [p for p in missing if p not in set(periods)]
            if stray:
                FAIL("hospital-prescribing",
                     "%s names %s in missingPeriods but does not carry the slot in periods. A "
                     "missing month is a break in the series, not an absence from it."
                     % (HP_INDEX, ", ".join(stray[:5])))

    # 2. THE BRAND/GENERIC FLAG MUST AGREE WITH THE SHARD IT SUMMARISES.
    # BNF product code characters 10-11 are "AA" for the generic. The index's `g`
    # is a summary of what the chapter shard actually holds. If the two disagree
    # the panel tells a rep a molecule has no generic competition when the shard
    # in front of them lists one, which is the wrong way round for a sales call.
    subs = doc.get("substances") or []
    mismatched = 0
    shards = {}
    for row in subs:
        code, ch = str(row.get("c") or ""), str(row.get("ch") or "")
        if not code or not ch:
            continue
        if ch not in shards:
            try:
                with open(os.path.join(HP_DIR, "ch-%s.json" % ch)) as f:
                    shards[ch] = json.load(f)
            except Exception:
                shards[ch] = None
        shard = shards[ch]
        if not shard:
            continue
        rec = (shard.get("s") or {}).get(code)
        if not isinstance(rec, dict):
            continue
        prods = rec.get("p")
        if not isinstance(prods, dict) or not prods:
            continue
        has_generic = "AA" in prods
        if bool(row.get("g")) != has_generic:
            mismatched += 1
            if mismatched <= 5:
                FAIL("hospital-prescribing",
                     "the brand/generic rule has broken: %s (%s) is flagged g=%s but its chapter "
                     "%s shard %s a product under BNF segment 'AA'. The flag summarises the shard "
                     "and cannot disagree with it — a rep would be told a molecule has no generic "
                     "competition while the shard in front of them lists one."
                     % (row.get("n") or code, code, bool(row.get("g")), ch,
                        "does hold" if has_generic else "holds no"))
    if mismatched > 5:
        FAIL("hospital-prescribing", "the brand/generic rule has broken on %d further molecules "
                                     "(only the first 5 are listed)." % (mismatched - 5))

    # 3. THE PUBLISHED EVIDENCE FLOOR MUST BE THE ONE THE BUILDER APPLIED.
    # Root rule 14: the rule a claim was derived under is published with it. If
    # the file says the floor is 2 while the builder used 25, the file documents a
    # rule nothing enforced, and the reader judges the number against the wrong bar.
    stated = doc.get("minBaselineItems")
    built = None
    try:
        src = open("scripts/refresh_hospital_prescribing.py").read()
        m = re.search(r"^MIN_BASELINE_ITEMS\s*=\s*(\d+)", src, re.M)
        built = int(m.group(1)) if m else None
    except Exception:
        pass
    if built is None:
        WARN("hospital-prescribing", "could not read MIN_BASELINE_ITEMS from "
                                     "scripts/refresh_hospital_prescribing.py — the published "
                                     "evidence floor was not checked against the builder.")
    elif stated != built:
        FAIL("hospital-prescribing",
             "%s states an evidence floor of %s items, which is not the rule applied: the "
             "builder used MIN_BASELINE_ITEMS = %d. Lowering the floor on the published file "
             "does not lower it in the data — it only misdescribes it."
             % (HP_INDEX, stated, built))

    # 4. THE PANEL MUST STILL PRINT ITS REFUSAL.
    # Below the floor the tool prints "too few to trend" and no number. That
    # refusal IS the honest empty state. Silently swapping it for "n/a" or a
    # number is how thin evidence starts reading as a finding.
    if os.path.exists(HP_JS):
        try:
            js = open(HP_JS, encoding="utf-8").read()
        except Exception as exc:
            WARN("hospital-prescribing", "could not read %s (%s) — the refusal string was "
                                         "not checked." % (HP_JS, exc))
        else:
            if "too few to trend" not in js:
                FAIL("hospital-prescribing",
                     "%s no longer prints the refusal 'too few to trend'. Below the evidence "
                     "floor the panel must refuse in words and print no number." % HP_JS)

    # 5. THE INDEX MUST NOT SILENTLY SHRINK.
    # A part-completed NHSBSA download parses cleanly and produces a perfectly
    # valid file holding a fraction of the trusts. Nothing in git treats "this
    # file lost 170 trusts" as a conflict, so the gate has to.
    #
    # The guard is self-contained rather than a comparison against the last
    # commit, because the first publish of a file has nothing to compare to —
    # which is exactly when a truncated build is most likely to go out. The
    # shards are the evidence: every trust code they carry a series for must be
    # named in the index, or the index is not describing the data beside it.
    listed = set(doc.get("trusts") or {})
    referenced = set()
    for ch, shard in shards.items():
        if not shard:
            continue
        for rec in (shard.get("s") or {}).values():
            if isinstance(rec, dict) and isinstance(rec.get("t"), dict):
                referenced.update(rec["t"])
    if referenced:
        orphaned = referenced - listed
        if orphaned:
            FAIL("hospital-prescribing",
                 "Refusing a shrunken prescribing index: the chapter shards carry series for %d "
                 "trusts, but index.json names only %d of them — %d are unlisted (%s%s). A "
                 "truncated NHSBSA build parses perfectly and reads like a normal refresh, so "
                 "the shards are the check. Find out what broke; do not publish the short index."
                 % (len(referenced), len(referenced) - len(orphaned), len(orphaned),
                    ", ".join(sorted(orphaned)[:5]), " ..." if len(orphaned) > 5 else ""))

    # The relative guard still applies once there is a committed baseline: a drop
    # that keeps the index and its shards consistent (both truncated together)
    # would pass the check above and still be wrong.
    old = committed(HP_INDEX)
    if old:
        o, n = len(old.get("trusts") or {}), len(listed)
        if o and n < o * 0.9:
            FAIL("hospital-prescribing",
                 "Refusing a shrunken prescribing index: trusts drop from %d to %d (-%.0f%%). "
                 "Find out what broke, or override deliberately and say why in the commit."
                 % (o, n, (1 - n / o) * 100))


# --------------------------------------------------------------------------
# GP PRESCRIBING (NHSBSA EPD with SNOMED) — data/gp-prescribing/
# --------------------------------------------------------------------------
# Primary care prescribing aggregated to the 36 current ICBs, one shard per BNF
# section, built by scripts/refresh_gp_prescribing.py (added 29/09/2026). Optional
# like the hospital layer: no index, nothing fires. Built, it must be whole. The
# series rules are the hospital ones; the two added checks are the ones specific
# to this build: every ICB key must be a current ICB, and every shard must add up
# to the server-side section totals the builder recorded, which is what catches a
# short CSV download or a hand-edited shard.
GP_DIR = "data/gp-prescribing"
GP_INDEX = os.path.join(GP_DIR, "index.json")
GP_APPLIANCE = {"20", "21", "22", "23"}


def check_gp_prescribing(doc):
    if not doc:
        return
    periods = [str(p) for p in (doc.get("periods") or [])]
    missing = [str(p) for p in (doc.get("missingPeriods") or [])]
    if not periods or any(not re.fullmatch(r"\d{6}", p) for p in periods):
        FAIL("gp-prescribing", "%s carries no periods or malformed ones — expected YYYYMM."
                               % GP_INDEX)
        return
    if sorted(periods) != periods or (_hp_months_between(periods[0], periods[-1]) + 1
                                      != len(periods)):
        FAIL("gp-prescribing", "gap or disorder in the monthly series in %s (%s to %s, %d "
                               "slots). A month NHSBSA never published keeps its slot and is "
                               "named in missingPeriods; it is never closed up."
                               % (GP_INDEX, periods[0], periods[-1], len(periods)))
    stray = [p for p in missing if p not in set(periods)]
    if stray:
        FAIL("gp-prescribing", "%s names %s in missingPeriods without carrying the slot."
                               % (GP_INDEX, ", ".join(stray[:5])))

    # Evidence floor stated = evidence floor built.
    built = None
    try:
        m = re.search(r"^MIN_BASELINE_ITEMS\s*=\s*(\d+)",
                      open(os.path.join(REPO_DIR, "scripts", "refresh_gp_prescribing.py")).read(),
                      re.M)
        built = int(m.group(1)) if m else None
    except Exception:
        pass
    if built is None:
        WARN("gp-prescribing", "could not read MIN_BASELINE_ITEMS from "
                               "scripts/refresh_gp_prescribing.py.")
    elif doc.get("minBaselineItems") != built:
        FAIL("gp-prescribing", "%s states an evidence floor of %s items, but the builder used "
                               "MIN_BASELINE_ITEMS = %d." % (GP_INDEX, doc.get("minBaselineItems"),
                                                            built))

    icbs = set(doc.get("icbs") or {})
    bad_icb = sorted(icbs - ICB_CODES - {"-"})
    if bad_icb:
        FAIL("gp-prescribing", "%s carries ICB code(s) %s outside the 36 effective 01/04/2026. "
                               "Old-boundary months must be re-attributed to current ICBs, "
                               "never published under a dissolved code."
                               % (GP_INDEX, ", ".join(bad_icb[:6])))

    totals = doc.get("sectionTotals") or {}
    n = len(periods)
    gen_bad, recon_bad, unlisted = [], [], set()
    for sec in doc.get("sections") or []:
        path = os.path.join(GP_DIR, "s-%s.json" % sec)
        try:
            with open(path) as f:
                shard = json.load(f)
        except Exception as exc:
            FAIL("gp-prescribing", "%s is listed in sections but %s cannot be read (%s)."
                                   % (sec, path, exc))
            continue
        if shard.get("periods") != periods:
            FAIL("gp-prescribing", "%s carries different periods from %s." % (path, GP_INDEX))
            continue
        items = [0] * n
        for sub, rec in (shard.get("s") or {}).items():
            prods = rec.get("p") or {}
            want = None if sub[:2] in GP_APPLIANCE else any(k[:2] == "AA" for k in prods)
            if rec.get("g") != want:
                gen_bad.append("%s (%s)" % (sub, rec.get("n")))
            for icb, by in (rec.get("t") or {}).items():
                if icb not in icbs:
                    unlisted.add(icb)
                for arr in by.values():
                    for j in range(min(n, len(arr))):
                        items[j] += arr[j] or 0
        want_i = (totals.get(sec) or {}).get("i") or [None] * n
        for j in range(n):
            if want_i[j] is not None and items[j] != want_i[j]:
                recon_bad.append("%s %s: shard %d vs source %d"
                                 % (sec, periods[j], items[j], want_i[j]))
    if gen_bad:
        FAIL("gp-prescribing", "the brand/generic rule has broken on %d substance(s), e.g. %s. "
                               "g must be true exactly when a generic (key starting 'AA') ships, and "
                               "null for appliance chapters 20-23."
                               % (len(gen_bad), ", ".join(gen_bad[:3])))
    if unlisted:
        FAIL("gp-prescribing", "shards carry series for ICB(s) %s that %s does not name."
                               % (", ".join(sorted(unlisted)[:5]), GP_INDEX))
    if recon_bad:
        FAIL("gp-prescribing", "Refusing a GP prescribing build that does not add up: %d "
                               "section-month(s) differ from the NHSBSA server totals the "
                               "builder recorded, e.g. %s. A short download or a hand-edited "
                               "shard; rebuild it." % (len(recon_bad), "; ".join(recon_bad[:3])))

    old = committed(GP_INDEX)
    if old:
        o, nw = len(old.get("substances") or []), len(doc.get("substances") or [])
        if o and nw < o * 0.9:
            FAIL("gp-prescribing", "Refusing a shrunken GP prescribing index: substances drop "
                                   "from %d to %d (-%.0f%%)." % (o, nw, (1 - nw / o) * 100))


# --------------------------------------------------------------------------
# THE DIFFERENTIATOR — data/differentiator.json
# --------------------------------------------------------------------------
# Product-level comparison, built from the manufacturer's own site AND the NHSSC
# catalogue. Optional: no file means the layer is not built.
#
# The failure this gates is not a wrong number, it is a wrong COMPARISON. Two
# products put side by side that are not the same kind of thing produce a table
# where every row reads "n/a", and a member reads that as a product that fails on
# every measure rather than a product that was never comparable. So the category
# lock is the check: one category per product, from the vocabulary the Compare
# tab already gates, and nothing published without it.
_DIFF_UUID_NAME = re.compile(r"^[0-9a-f]{8}[- ][0-9a-f]{4}[- ][0-9a-f]{4}[- ][0-9a-f]{4}[- ][0-9a-f]{12}$", re.I)
_DIFF_LOGIN_SLOT = re.compile(r"^\s*(?:true|false)\s+/\S*(?:signin|sign-in|login|oidc)\S*", re.I)
# Same list and rule as crawl_supplier_product_detail.looks_like_site_chrome():
# five distinct whole-word country/language endonyms is a region picker.
_DIFF_PICKER_NAMES = (
    "България", "Česko", "Danmark", "Österreich", "Deutschland", "Schweiz", "Suisse",
    "Ελλάδα", "España", "Eesti", "Suomi", "France", "Hrvatska", "Magyarország", "Ísland",
    "Italia", "Lietuva", "Latvija", "Norge", "België", "Nederland", "Polska", "Portugal",
    "România", "Slovensko", "Slovenija", "Srbija", "Sverige", "Türkiye", "Україна",
    "Brasil", "México", "日本", "대한민국", "Việt Nam", "Deutsch", "Français", "Español",
    "Italiano", "Nederlands", "Português", "Svenska", "Dansk", "Norsk", "Polski",
    "Čeština", "Magyar", "Türkçe", "Русский", "中文", "日本語", "한국어",
)
_DIFF_PICKER_RE = re.compile(r"(?<!\w)(%s)(?!\w)" % "|".join(re.escape(n) for n in _DIFF_PICKER_NAMES))


def _diff_site_chrome(text):
    if _DIFF_LOGIN_SLOT.match(text or ""):
        return True
    return len(set(_DIFF_PICKER_RE.findall(text or ""))) >= 5


def check_differentiator(doc, vocab):
    if not doc:
        return

    legal = set()
    for s, v in (vocab or {}).get("specialities", {}).items():
        for t in (v.get("types") or {}):
            legal.add("%s:%s" % (s, t))

    # THE STALE VOCABULARY COPY. Added 31/08/2026.
    # differentiator-category-map.json carries its own `vocabulary` block, and it
    # is what every mapping agent is handed as the list of legal codes. It is a
    # COPY of the gated vocabulary in compare-suppliers.json, written once by the
    # seeder, and nothing was keeping the two in step. Measured on 31/08 it was
    # missing three types that had been added to the gated set since —
    # ophthalmology:optom, continence:urinal and handling:assess — so agents had
    # been holding rows for want of a code that existed. A held row looks like an
    # honest "no category fits", which is exactly why this went unnoticed: the
    # failure is silent and it looks like diligence.
    try:
        cmap = load("differentiator-category-map.json") or {}
    except Exception:
        cmap = {}
    copy = cmap.get("vocabulary")
    if copy:
        copied = set()
        for s2, ts in copy.items():
            for t2 in (ts or {}):
                copied.add("%s:%s" % (s2, t2))
        missing = sorted(legal - copied)
        extra = sorted(copied - legal)
        if missing:
            FAIL("differentiator", "differentiator-category-map.json's `vocabulary` copy is missing "
                                   "%d code(s) that ARE in the gated vocabulary: %s. Agents judge "
                                   "against that copy, so every one of these is a code they cannot "
                                   "use and will hold rows for. Re-sync it from compare-suppliers.json."
                                   % (len(missing), ", ".join(missing[:8])))
        if extra:
            FAIL("differentiator", "differentiator-category-map.json's `vocabulary` copy offers %d "
                                   "code(s) the gated vocabulary does not have: %s. Agents would map "
                                   "rows to codes that can never publish."
                                   % (len(extra), ", ".join(extra[:8])))

    prods = doc.get("products") or []
    counts = doc.get("counts") or {}

    # The Frankenstein guard. A counts header from one generation above rows from
    # another is exactly what a text-merged generated file looks like (14/08).
    if counts.get("published") is not None and counts["published"] != len(prods):
        FAIL("differentiator", "data/differentiator.json states published = %s but holds %d "
                               "product(s). The header and the rows come from different "
                               "generations — regenerate, do not reconcile by hand."
                               % (counts["published"], len(prods)))

    uncategorised = [p for p in prods if not p.get("cat")]
    if uncategorised:
        FAIL("differentiator", "%d published product(s) carry no category, starting with %s. "
                               "An uncategorised product is held, never published: it would be "
                               "comparable against everything."
                               % (len(uncategorised),
                                  ", ".join("%s / %s" % (p.get("supplier"), p.get("name"))
                                            for p in uncategorised[:3])))

    if legal:
        stray = sorted({p["cat"] for p in prods if p.get("cat") and p["cat"] not in legal})
        if stray:
            FAIL("differentiator", "%d product category/ies are not in the gated vocabulary: %s. "
                                   "A category the Compare tab cannot render is a category no "
                                   "member can filter to." % (len(stray), ", ".join(stray[:5])))

    # A RECORD ID IS NOT A PRODUCT NAME, AND SITE CHROME IS NOT A DESCRIPTION
    # (28/09/2026). 13 Convatec rows published under names like "1B845Cb1 2F05
    # 476D Bc85 E40Feb9Bb7A2" (a CMS GUID title-cased from the URL), and 27
    # carried the site's language picker ("False /oidc-signin/en-gb/ България
    # Bosna i Hercegovina ...") as the product description. The crawlers now
    # refuse both shapes (crawl_supplier_site.UUID_RE, crawl_supplier_product_
    # detail.looks_like_site_chrome); this is the gate if another route lets
    # one through.
    uuid_named = [p for p in prods if _DIFF_UUID_NAME.match((p.get("name") or "").strip())]
    if uuid_named:
        FAIL("differentiator", "%d published product(s) are named by a CMS record id, not a "
                               "product name, starting with %s. Re-crawl the range: the name is "
                               "on the product's own page, not in its URL."
                               % (len(uuid_named),
                                  ", ".join("%s / %s" % (p.get("supplier"), p.get("name"))
                                            for p in uuid_named[:3])))
    chrome = [p for p in prods if _diff_site_chrome(((p.get("detail") or {}).get("description")) or "")]
    if chrome:
        FAIL("differentiator", "%d published product(s) carry the supplier site's own header "
                               "(language picker / login slot) as their description, starting "
                               "with %s. Re-capture the detail with the fixed crawler, or drop "
                               "the description."
                               % (len(chrome),
                                  ", ".join("%s / %s" % (p.get("supplier"), p.get("name"))
                                            for p in chrome[:3])))

    sourceless = [p for p in prods if not (p.get("sources") or [])]
    if sourceless:
        FAIL("differentiator", "%d published product(s) carry no source at all, starting with "
                               "%s. Every published fact carries its source — a product with "
                               "none cannot be checked by the member reading it."
                               % (len(sourceless),
                                  ", ".join("%s / %s" % (p.get("supplier"), p.get("name"))
                                            for p in sourceless[:3])))

    nourl = [p for p in prods
             if (p.get("sources") or []) and not any(s.get("url") for s in p["sources"])]
    if nourl:
        FAIL("differentiator", "%d published product(s) name a source with no URL to reach it, "
                               "starting with %s." % (len(nourl),
                               ", ".join("%s / %s" % (p.get("supplier"), p.get("name"))
                                         for p in nourl[:3])))

    # A category holding one product is not a comparison. It may be published and
    # read, but it must never be offered as something to compare within, or the
    # member is invited into a table with a single column.
    bycat = {}
    for p in prods:
        if p.get("cat"):
            bycat[p["cat"]] = bycat.get(p["cat"], 0) + 1
    singles = sorted(c for c, n in bycat.items() if n < 2)
    stated = counts.get("comparableCategories")
    if stated is not None and stated != len([c for c, n in bycat.items() if n >= 2]):
        FAIL("differentiator", "data/differentiator.json states %s comparable categories but "
                               "%d hold two or more products. The count a member is shown must "
                               "be the count that exists."
                               % (stated, len([c for c, n in bycat.items() if n >= 2])))
    if singles:
        WARN("differentiator", "%d category/ies hold a single product (%s%s) — publishable, but "
                               "never offer them as a comparison."
                               % (len(singles), ", ".join(singles[:4]),
                                  " ..." if len(singles) > 4 else ""))




def check_coverage_ledger(doc):
    """The coverage ledger must never re-offer work that is already on record.

    data/coverage-ledger.json is what drives the Differentiator sweep: a
    framework's crawlWorklist is the list of suppliers a run will go and crawl,
    and its `actionable` counts are what "N left" means in COVERAGE-LEDGER.md.
    A misclassification there is not cosmetic — a re-crawl of an answered
    supplier is how three considered refusal records were destroyed on
    06/09/2026, and a wrongly-BLOCKED framework is dropped by the sweep for
    good.

    Three misclassifications have actually happened, all fixed in
    scripts/build_coverage_ledger.py, none of which anything was checking:

      * a recorded refusal invisible because the supplier publishes something
        somewhere, so the bucket chain never reached the refused branch
        (^o404, 270 rows across 62 suppliers on 10/09/2026)
      * a supplier captured in full but contributing neither a published nor a
        held product reported as never crawled (^o385, Swann Morton)
      * a seed record queued for a crawl whose website is already captured
        under another canonical name, filing the same range twice
        (^o322, "GB UK Ltd" beside "GBUK Group" on gbukgroup.com)

    Plus the arithmetic guard that catches the shape of a bug this check's own
    change nearly shipped: a duplicate that also has held products counted once
    under heldNeedingCategory and again under duplicateOfCapturedSupplier,
    inflating `left` on all three live cases.
    """
    if not doc:
        return
    rows = doc.get("frameworks") or []
    if not rows:
        return
    prod = load("supplier-products.json") or {}
    diff = load("differentiator.json") or {}
    try:
        sys.path.insert(0, "company-aliases")
        import company_alias as CA
        reg = CA.load_registry()
    except Exception as e:
        WARN("coverage-ledger",
             "the company alias registry would not load (%s), so the ledger's "
             "supplier joins could not be re-checked against "
             "supplier-products.json this run" % e)
        return

    def canon(n):
        st, c, _ = CA.resolve(n, reg)
        return c if st == "RESOLVED" else n

    refused = {canon(k) for k in (prod.get("refusals") or {})}
    captured, cap_by_domain = set(), {}
    for k, v in (prod.get("suppliers") or {}).items():
        key = canon(k)
        captured.add(key)
        d = (v.get("domain") or "").strip().lower()
        d = d[4:] if d.startswith("www.") else d
        if d:
            cap_by_domain.setdefault(d, set()).add(key)
    # ^o385: a supplier whose captured rows carry no source is a real capture
    # that products-counting drops entirely, so it never reaches
    # `prod["suppliers"]` above and this check missed it (Swann Morton, whose
    # 137 products sit at numeric URLs the detail crawler's slug match never
    # reaches). differentiator.json's heldBySupplier is complete regardless of
    # whether a capture counted toward a product entry — build_coverage_ledger.py
    # already reads it for exactly this reason (see its own docstring). Fixed
    # 12/09/2026 after the gate self-test found this hole with no live row to
    # demonstrate it on.
    for k, held in (diff.get("heldBySupplier") or {}).items():
        if held:
            captured.add(canon(k))

    BUCKETS = ("published", "publishedElsewhere", "heldOnly",
               "capturedNothingCounted", "notCrawled", "refused", "unknown")
    hidden, recrawl, dupqueued, arith, overlap = [], [], [], [], []
    for r in rows:
        name = r.get("framework") or "?"
        if "capturedNothingCounted" not in r:
            FAIL("coverage-ledger",
                 "data/coverage-ledger.json predates the 10/09/2026 "
                 "classification fixes (no `capturedNothingCounted` bucket on "
                 "%r), so it is still reporting captured suppliers as never "
                 "crawled. Regenerate it: python3 scripts/build_coverage_ledger.py"
                 % name)
            return
        listed = {w.get("supplier") for w in (r.get("refusedSuppliers") or [])}
        for b in BUCKETS:
            for n in (r.get(b) or []):
                if n in refused and n not in listed:
                    hidden.append((name, n, b))
        for n in (r.get("notCrawled") or []):
            if n in captured:
                recrawl.append((name, n))
        for w in (r.get("crawlWorklist") or []):
            n, d = w.get("supplier"), (w.get("domain") or "").lower()
            owners = cap_by_domain.get(d, set()) - {n}
            if d and owners:
                dupqueued.append((name, n, d, sorted(owners)[0]))
        a = r.get("actionable") or {}
        if r.get("actionableTotal") != sum(a.values()):
            arith.append((name, r.get("actionableTotal"), sum(a.values())))
        # A duplicate counted here must be one that is NOT already counted under
        # another head. Only notCrawled duplicates qualify.
        nc = set(r.get("notCrawled") or [])
        eligible = sum(1 for w in (r.get("duplicateOfCapturedSupplier") or [])
                       if w.get("supplier") in nc)
        if a.get("duplicateOfCapturedSupplier", 0) > eligible:
            overlap.append((name, a.get("duplicateOfCapturedSupplier"), eligible))

    if hidden:
        FAIL("coverage-ledger",
             "%d framework row(s) hold an awarded supplier with a recorded crawl "
             "refusal that the row's own refusedSuppliers does not list, so the "
             "framework reads as neglected when it was read and answered: %s. "
             "A refusal is a fact about the site, not about which bucket the "
             "supplier fell into (^o404)."
             % (len(hidden), "; ".join("%s / %s (in %s)" % h for h in hidden[:4])))
    if recrawl:
        FAIL("coverage-ledger",
             "%d supplier(s) are reported as notCrawled although "
             "data/supplier-products.json records a capture of their site, so a "
             "sweep would re-crawl an answered supplier and overwrite what is on "
             "record: %s. Captured is not the same as counted (^o385)."
             % (len(recrawl), "; ".join("%s / %s" % x for x in recrawl[:4])))
    if dupqueued:
        FAIL("coverage-ledger",
             "%d crawlWorklist entr(y/ies) point at a domain already captured "
             "under a different canonical name, so crawling would file the same "
             "range twice under two names: %s. That is an identity/merge "
             "decision, not crawl work (^o322)."
             % (len(dupqueued),
                "; ".join("%s / %s -> %s already captured as %s" % x
                          for x in dupqueued[:4])))
    if arith:
        FAIL("coverage-ledger",
             "%d framework row(s) have an actionableTotal that is not the sum of "
             "their `actionable` heads, so \"N left\" in COVERAGE-LEDGER.md does "
             "not describe the work named beside it: %s"
             % (len(arith), "; ".join("%s: total %s vs sum %s" % x for x in arith[:4])))
    if overlap:
        FAIL("coverage-ledger",
             "%d framework row(s) count more duplicate-of-captured suppliers as "
             "actionable than they have notCrawled duplicates, so a supplier "
             "already counted under heldNeedingCategory is being counted twice "
             "and `left` is inflated: %s"
             % (len(overlap), "; ".join("%s: counted %s, eligible %s" % x
                                        for x in overlap[:4])))

def check_awareness(doc):
    """The hand-maintained half of the calendar. Every other calendar stream is derived
    from a store that already has its own gate; this one is typed by a person, so this
    is where the source discipline has to be enforced.

    Written 21/08/2026 with the calendar. The failure it exists to stop is the one root
    rule 12 was written after: an awareness date carried forward from a previous edition,
    or lifted off an aggregator, quietly going stale and telling a member to plan a
    campaign around a week that moved."""
    if doc is None:
        return  # The calendar is not built. An absent file is not a failure.

    days = doc.get("days")
    if days is None:
        FAIL("awareness", "awareness-days.json has no `days` list.")
        return
    if doc.get("unverified") is None:
        FAIL("awareness", "awareness-days.json has no `unverified` list. A gap that is "
                          "not recorded is a gap that gets silently filled later.")

    seen = set()
    for e in days:
        eid = e.get("id") or "(no id)"
        if eid in seen:
            FAIL("awareness", "%s: duplicate id." % eid)
        seen.add(eid)

        # Attribution. Nothing publishes without an owner and that owner's own page.
        for field in ("name", "owner", "source", "verified", "dateRule", "repAction"):
            if not e.get(field):
                FAIL("awareness", "%s: missing `%s`. Every published entry names the body "
                                  "that owns the date, the page it was read from, when it "
                                  "was read, and what a rep should do about it." % (eid, field))
        src = e.get("source") or ""
        if src:
            if not src.startswith("http"):
                FAIL("awareness", "%s: `source` is not a URL." % eid)

        rule = e.get("dateRule")
        if rule == "fixed":
            if not e.get("month"):
                FAIL("awareness", "%s: dateRule 'fixed' needs `month` and `day`." % eid)
            if not e.get("day"):
                FAIL("awareness", "%s: dateRule 'fixed' needs `month` and `day`." % eid)
        elif rule == "computed":
            for field in ("rule", "month", "weekday", "ordinal"):
                if not e.get(field):
                    FAIL("awareness", "%s: dateRule 'computed' needs `%s`. A moving date is "
                                      "projected ONLY from the rule its owner publishes, "
                                      "never from last year's date." % (eid, field))
        elif rule == "announced":
            occ = e.get("occurrences") or []
            if not occ:
                FAIL("awareness", "%s: dateRule 'announced' with no occurrences. It should "
                                  "be in `unverified`, not published with no date." % eid)
            newest = ""
            for o in occ:
                start = (o.get("start") or "")
                if not re.match(r"^\d{4}-\d{2}-\d{2}$", start):
                    FAIL("awareness", "%s: occurrence start '%s' is not an ISO date."
                                      % (eid, start))
                end = (o.get("end") or "")
                if end and not re.match(r"^\d{4}-\d{2}-\d{2}$", end):
                    FAIL("awareness", "%s: occurrence end '%s' is not an ISO date."
                                      % (eid, end))
                # A multi-day occurrence (e.g. an NHS "awareness week") is judged by
                # when it ENDS, not when it starts — comparing `start` alone marked a
                # currently-running, freshly-verified week as stale on its first day
                # (Organ Donation Week 2026, 21-27 Sept, found 22/09/2026). `end`
                # falls back to `start` for a single-day entry, unchanged from before.
                last_day = end or start
                if last_day > newest:
                    newest = last_day
            # The annual-review teeth. An announced date the owner has not restated is
            # the exact thing that goes stale, so an entry whose newest stated occurrence
            # has passed must be re-read, not left sitting there looking current.
            if newest:
                if newest < datetime.date.today().isoformat():
                    FAIL("awareness", "%s: the newest occurrence its owner has stated (%s) is "
                                      "in the past. Re-read %s and add the new dates, or move "
                                      "the entry to `unverified`."
                                      % (eid, newest, e.get("source")))
        else:
            FAIL("awareness", "%s: unknown dateRule '%s'. Must be fixed, computed or "
                              "announced." % (eid, rule))

    for u in (doc.get("unverified") or []):
        if not u.get("reason"):
            FAIL("awareness", "%s: recorded as unverified with no reason. The reason is the "
                              "whole point of the list." % (u.get("id") or "(no id)"))
        if u.get("id") in seen:
            FAIL("awareness", "%s: is in BOTH `days` and `unverified`." % u.get("id"))


def check_calendar(doc, specmap_unused=None):
    """The built calendar. Derived from stores that each have their own gate, so this
    checks the JOIN rather than re-deriving the data: that every row can be attributed,
    that no row asserts a date it cannot source, and above all that no row carries a Hub
    link the calendar invented.

    A dead link on a members' page is worse than no link, and it is the failure this
    build already hit once: pages-map.json calls a speciality `therapies-physio-and-ot`
    but that page was renamed and lives at /patient-handling/, so a URL built from the
    slug 404'd. The builder now resolves permalinks from the live site; this check makes
    sure nobody quietly reintroduces the shortcut."""
    if doc is None:
        return

    entries = doc.get("entries")
    if entries is None:
        FAIL("calendar", "hub-calendar.json has no `entries` list.")
        return

    meta = doc.get("_meta") or {}
    if not meta.get("derivationRule"):
        FAIL("calendar", "hub-calendar.json states no derivation rule. Every derived "
                         "dataset carries the rule it was derived under (root rule 14).")
    if not meta.get("dataAsOf"):
        FAIL("calendar", "hub-calendar.json carries no dataAsOf stamp.")

    allowed = set(meta.get("types") or [])
    known_specs = {s.get("slug") for s in (doc.get("specialities") or [])}
    spec_urls = {s.get("url") for s in (doc.get("specialities") or [])}
    today = datetime.date.today().isoformat()
    seen = set()

    for e in entries:
        eid = e.get("id") or "(no id)"
        if eid in seen:
            FAIL("calendar", "%s: duplicate entry id." % eid)
        seen.add(eid)

        if e.get("type") not in allowed:
            FAIL("calendar", "%s: type '%s' is not one the file declares."
                             % (eid, e.get("type")))
        if not e.get("title"):
            FAIL("calendar", "%s: no title." % eid)
        if not e.get("rule"):
            FAIL("calendar", "%s: no `rule`. A member has to be able to judge how a row "
                             "was arrived at." % eid)

        date = e.get("date") or ""
        if not re.match(r"^\d{4}-\d{2}-\d{2}$", date):
            FAIL("calendar", "%s: date '%s' is not an ISO date." % (eid, date))
            continue
        end = e.get("endDate")
        if end:
            if end < date:
                FAIL("calendar", "%s: endDate %s is before date %s." % (eid, end, date))
        # A past date is dropped, not shown as expired. The single exception is a
        # framework end inside the recent-past window, and it must be flagged as past.
        # A multi-day row (endDate set) is judged by whether it has FINISHED, not by
        # whether it has STARTED — a conference running today through Sunday is not
        # "in the past" on its first morning. Fixed 12/09/2026: this fired on
        # ev-dukes-club-2026 (11-13 Sep), started but not finished, and blocked
        # calendar-build.yml's publish gate for a day.
        effective_end = end or date
        if effective_end < today:
            if e.get("type") != "framework-end":
                FAIL("calendar", "%s: date %s is in the past. Only a recently expired "
                                 "framework may appear, and only flagged as past."
                                 % (eid, date))
            elif not e.get("past"):
                FAIL("calendar", "%s: past date %s not flagged `past`." % (eid, date))

        for slug in (e.get("specialities") or []):
            if slug not in known_specs:
                FAIL("calendar", "%s: speciality '%s' is not in the file's own speciality "
                                 "list, so the page link cannot be trusted." % (eid, slug))

        links = e.get("links") or []
        if not links:
            FAIL("calendar", "%s: no links at all. Every row reaches either the Hub page "
                             "that explains it or the source it came from." % eid)
        for l in links:
            if not l.get("url"):
                FAIL("calendar", "%s: a link with no url." % eid)
                continue
            if not l.get("label"):
                FAIL("calendar", "%s: a link with no label." % eid)
            if l.get("kind") == "hub":
                url = l["url"]
                if not url.startswith("https://medsalesintelligencehub.co.uk/"):
                    FAIL("calendar", "%s: hub link '%s' is not on the Hub." % (eid, url))
                    continue
                # The anti-guessing invariant. A hub link is either a resolved
                # speciality permalink or one of the declared anchor pages. A URL
                # assembled from a slug is exactly what 404'd before.
                if url not in spec_urls:
                    if "/medical-sales-hub/" not in url:
                        FAIL("calendar", "%s: hub link '%s' is neither a resolved "
                                         "speciality permalink nor a Hub page." % (eid, url))

    if doc.get("awarenessGaps") is None:
        FAIL("calendar", "hub-calendar.json carries no awarenessGaps list. The gaps are "
                         "published deliberately so a member can see what is missing.")


# --------------------------------------------------------------------------
# 24. SUPPLIER CAREERS — the hiring signal
#
# Every check here exists because the thing it tests ALREADY WENT WRONG on
# 28/08/2026, during the build, and in each case the run finished cleanly and
# produced a believable number. That is the whole argument for this gate: none
# of the three would have been caught by asking whether the script worked. Only
# by asking whether the number could be true.
# --------------------------------------------------------------------------
CAREERS_NOISE = {"ltd", "limited", "plc", "llp", "inc", "corp", "corporation",
                 "company", "group", "holdings", "uk", "gb", "united", "kingdom",
                 "europe", "european", "international", "global", "medical",
                 "medic", "medics", "healthcare", "health", "care", "surgical",
                 "the", "and", "solutions", "systems", "services", "products",
                 "supplies", "technologies", "technology", "science", "sciences",
                 "diagnostics", "pharma", "pharmaceuticals", "labs", "laboratories"}


def _careers_cores(name, domain):
    words = re.split(r"[^a-z0-9]+", (name or "").lower())
    core = {w for w in words if len(w) >= 4 and w not in CAREERS_NOISE}
    host = re.sub(r"^www\.", "", (domain or "").lower())
    host = re.sub(r"\.(co\.uk|org\.uk|com|net|co|uk|eu|care|health|io|de|nl)$", "", host)
    for w in re.split(r"[^a-z0-9]+", host):
        if len(w) >= 4 and w not in CAREERS_NOISE:
            core.add(w)
    return core


_CAREERS_COLLECTOR = None


def _careers_uk_flag(loc):
    """The collector's own uk_flag(), loaded once. One definition of a UK place."""
    global _CAREERS_COLLECTOR
    if _CAREERS_COLLECTOR is None:
        import importlib.util
        path = os.path.join(os.path.dirname(os.path.abspath(__file__)),
                            "scripts", "refresh_supplier_careers.py")
        spec = importlib.util.spec_from_file_location("_careers_collector", path)
        _CAREERS_COLLECTOR = importlib.util.module_from_spec(spec)
        spec.loader.exec_module(_CAREERS_COLLECTOR)
    return _CAREERS_COLLECTOR.uk_flag(loc)


def check_supplier_careers(doc):
    """A no-op until data/supplier-careers.json exists.

    The file states UK open roles per supplier, read from each company's own
    careers page. Every check below is one that ALREADY FAILED during the build
    on 28/08/2026, each time in a run that finished cleanly with a believable
    number. That is the whole argument for this gate: none of them would have
    been caught by asking whether the script worked, only by asking whether the
    number could be true.
    """
    if not doc:
        return
    C = "supplier-careers"
    rows = doc.get("suppliers")
    if not isinstance(rows, list):
        FAIL(C, "data/supplier-careers.json holds no suppliers list.")
        return

    # The file must carry the rule it was derived under (root rule 14). Without
    # it a reader cannot judge what the numbers mean, and "30 roles" reads the
    # same whether it was counted, filtered or estimated. `scope` matters most:
    # these are UK roles, and a reader who takes them for worldwide roles has
    # been misled by the file rather than by any one number in it.
    for key in ("rule", "scope", "ukRule", "roleFlagRule", "generatedOn"):
        if not str(doc.get(key) or "").strip():
            FAIL(C, "the file states no %s. A derived claim must carry the rule "
                    "it was derived under." % key)

    counted = [r for r in rows if r.get("ukRoleCount") is not None]
    stated = doc.get("counts") or {}
    for key, actual in (("withCareersPage", sum(1 for r in rows if r.get("careersUrl"))),
                        ("withRoleCount", len(counted)),
                        ("ukRoles", sum(r.get("ukRoleCount") or 0 for r in counted))):
        if key in stated and stated[key] != actual:
            FAIL(C, "counts.%s states %s but the rows hold %s."
                    % (key, stated[key], actual))

    # (i) ONE ROLE, ONE SUPPLIER (Lou, 28/09/2026, ^o190; identity policy
    #     shared-careers-site-role-attribution). Four Abbott records resolve to
    #     one Abbott board, and every one of its 67 UK roles sat in this file four
    #     times — 279 "UK roles" where there were 78. A role URL is held by one
    #     record only; the others say where it is held instead of repeating it.
    by_url = {}
    for r in rows:
        for x in (r.get("roles") or []):
            if x.get("url"):
                by_url.setdefault(x["url"], []).append(r.get("name") or "(unnamed)")
    shared = {u: n for u, n in by_url.items() if len(n) > 1}
    if shared:
        u, names = sorted(shared.items())[0]
        if len(set(names)) == 1:
            # The same record holds one URL twice: a fetch that read past the
            # end of a board and got it served again (Abbott, 29/09/2026), not
            # a shared-site attribution — --reattribute would not touch it.
            FAIL(C, "%d role URL(s) are held more than once by the same supplier — "
                    "e.g. %s, %d times under %s. A board was read past its end; "
                    "re-read the supplier." % (len(shared), u, len(names), names[0]))
        else:
            FAIL(C, "%d role URL(s) are held under more than one supplier — e.g. %s "
                    "under %s. Each role is attributed once (identity policy "
                    "shared-careers-site-role-attribution); run "
                    "refresh_supplier_careers.py --reattribute."
                    % (len(shared), u, ", ".join(sorted(set(names)))))
    counted_names = {r.get("name") for r in rows if r.get("ukRoleCount") is not None}

    for r in rows:
        who = r.get("name") or "(unnamed)"

        # (j) A RECORD WHOSE ROLES ARE HELD ELSEWHERE must name a record that
        #     actually holds a count, or it is an empty state pointing at nothing.
        to = r.get("rolesAttributedTo")
        if to is not None:
            targets = [to] if isinstance(to, str) else list(to or [])
            if r.get("ukRoleCount") is not None:
                FAIL(C, "%s: states a count and also says its roles are held by %s."
                        % (who, to))
            if not targets:
                FAIL(C, "%s: rolesAttributedTo is empty." % who)
            for t in targets:
                if t not in counted_names:
                    FAIL(C, "%s: says its roles are held by %r, which states no role "
                            "count in this file." % (who, t))

        url = r.get("careersUrl")
        if url and not str(url).startswith("https://"):
            FAIL(C, "%s: careersUrl is not an absolute https URL (%r)." % (who, url))
        if not url and r.get("ukRoleCount") is not None:
            FAIL(C, "%s: states a role count with no careers page to attribute it to." % who)

        n = r.get("ukRoleCount")
        if n is None:
            # A record whose roles are counted under another record (check (j)
            # proves that record holds a count) has said why it is empty.
            if not str(r.get("refused") or "").strip() and not r.get("rolesAttributedTo"):
                FAIL(C, "%s: no role count and no reason. An empty state must say "
                        "why it is empty, or it reads as broken." % who)
            continue

        # (a) A COUNT WITHOUT A RECORD SOURCE IS AN ESTIMATE.
        if r.get("countMethod") not in ("ats", "jsonld"):
            FAIL(C, "%s: states %s UK roles by method %r. Only 'ats' and 'jsonld' read "
                    "roles as discrete records; anything else is a layout being "
                    "pattern-counted." % (who, n, r.get("countMethod")))

        # (b) THE ACUMED/MARMON FAILURE. Acumed's own careers page hands off to
        #     Workday tenant `marmon`, its parent conglomerate, returning 40 US
        #     roles. The count is only this company's where the account carries
        #     this company's identity, and the account must be recorded so this
        #     can be re-checked without re-fetching the site.
        if r.get("countMethod") == "ats":
            acct = re.sub(r"[^a-z0-9]", "", str(r.get("atsAccount") or "").lower())
            if not acct:
                FAIL(C, "%s: an ATS count with no atsAccount recorded. The "
                        "parent-group guard cannot be re-checked." % who)
            elif acct in CAREERS_NOISE or not any(
                    c in acct for c in _careers_cores(r.get("name"), r.get("domain"))):
                FAIL(C, "%s: counts %s roles from account %r, which does not carry "
                        "this company's own identity — a parent or group careers "
                        "site. Its roles are not this company's."
                        % (who, n, r.get("atsAccount")))

        # (c) THE COUNT MUST SAY WHERE IT CAME FROM. A UK figure filtered by the
        #     source's own country facet and one derived from location strings
        #     are not the same claim, and only the file can tell them apart.
        if r.get("ukCountFrom") not in ("source", "location strings published by the company"):
            FAIL(C, "%s: ukCountFrom is %r. A UK count must say whether the source "
                    "filtered it or we derived it from published locations."
                    % (who, r.get("ukCountFrom")))

        # (d) THE STRYKER FAILURE. Workday states its real total on page 1 and 0
        #     after it, so the loop halted at 40 and 1,184 roles became 40.
        #     Retrieved can never exceed the stated total, and a run claiming
        #     completeness must actually hold every row.
        got, held = r.get("rolesRetrieved"), len(r.get("roles") or [])
        if got is None:
            FAIL(C, "%s: does not state how many roles were retrieved, so a "
                    "truncated fetch is indistinguishable from a small company." % who)
        elif got > n:
            FAIL(C, "%s: retrieved %s roles but states a UK total of %s." % (who, got, n))

        if r.get("complete"):
            if got != n:
                FAIL(C, "%s: marked complete but retrieved %s of %s." % (who, got, n))
            if held != n:
                FAIL(C, "%s: marked complete, states %s roles, holds %s." % (who, n, held))
        else:
            # (e) NO PARTIAL BREAKDOWN. A breakdown over part of the list sits
            #     beside a full total and reads as the whole list.
            for f in ("commercialRoles", "clinicalRoles"):
                if f in r:
                    FAIL(C, "%s: incomplete fetch (%s of %s) but states %s. A partial "
                            "breakdown beside a full total is a wrong number wearing "
                            "a right one." % (who, got, n, f))
            if not str(r.get("breakdownWithheld") or "").strip():
                FAIL(C, "%s: incomplete fetch with no breakdownWithheld note." % who)

        # (f) THE BREAKDOWN MUST FIT INSIDE ITS OWN COUNT.
        if r.get("complete"):
            for f in ("commercialRoles", "clinicalRoles"):
                if r.get(f, 0) > n:
                    FAIL(C, "%s: %s is %s, more than the %s UK roles held."
                            % (who, f, r.get(f), n))

        # (g) A WORLDWIDE TOTAL IS CONTEXT, NEVER THE HEADLINE. If it is present
        #     it must be at least the UK figure, or one of the two is wrong.
        allloc = r.get("totalRolesAllLocations")
        if isinstance(allloc, int) and allloc < n:
            FAIL(C, "%s: states %s UK roles but only %s worldwide." % (who, n, allloc))

        # (h) EVERY ROLE HELD MUST ACTUALLY BE A UK ROLE. The file says UK, so a
        #     role that is not placed in the UK must not be sitting in it — that
        #     is how a worldwide board quietly becomes a UK count.
        for x in (r.get("roles") or []):
            if x.get("uk") is not True:
                FAIL(C, "%s: role %r is held in a UK-only file with uk=%r."
                        % (who, x.get("title"), x.get("uk")))
            # (k) ...AND ITS OWN LOCATION MUST ALLOW IT. Alcon's "Remote - New
            #     York" role sat here as uk=true from 01/09/2026: the collector's
            #     uk_flag() was fixed on 09/09 but the row was never re-checked,
            #     and (h) only asks whether the flag is true. Re-read with the
            #     collector's own uk_flag(), so the gate and the collector cannot
            #     disagree about what a UK place is. An unplaceable location
            #     ("4 Locations") is not refused: the source's country filter
            #     placed it. Only a location naming somewhere else is.
            elif _careers_uk_flag(x.get("location")) is False:
                FAIL(C, "%s: role %r is flagged uk=true but its own published "
                        "location %r names a place outside the UK."
                        % (who, x.get("title"), x.get("location")))


# --------------------------------------------------------------------------
# ABSOLUTISING LANGUAGE — the paraphrase-drift check
#
# Added 02/09/2026. DHSC's value based procurement guidance says whole life
# cost "should have a maximum weighting of 40%" and that a framework provider
# which deviates must present its rationale. That reached members as
# "whole-life cost is CAPPED at 40%" in three places, and as "the MANDATORY 60%
# VBP value weighting" in a fourth. Nobody decided to overstate it. It drifted,
# one retelling at a time, and each retelling was made by someone who had read
# a true thing.
#
# The 31/08/2026 NBE patch gap analysis caught the wording and wrote that it
# must not be copied into live reference material. It was already in live
# reference material. Writing an error down does not remove it, which is why
# this is a check and not a note.
#
# Deliberately narrow: an absolutising word AND a percentage AND a
# scoring/weighting context in the same sentence. Companies House PSC prose
# ("the only active PSC ... more than 25%") is full of absolutes about
# percentages and is quoted fact, so the scoring context is what keeps this
# gate honest. Broadening it without the context term produces 15 hits, 14 of
# them shareholdings.
# --------------------------------------------------------------------------
ABSOLUTE = re.compile(
    r"\b(capped|caps? at|capped at|hard limit|ceiling|cannot exceed|"
    r"must not exceed|fixed at|mandatory|guaranteed)\b", re.I)
SCORING = re.compile(
    r"\b(weighting|weighted|scor(?:e|es|ed|ing)|tender|evaluation|"
    r"award criteria|value domain|social value|whole[- ]life cost|"
    r"VBP|value[- ]based procurement)\b", re.I)
PERCENT = re.compile(r"\d{1,3}\s?%")

# Phrases the sources themselves use absolutely. DHSC does say social value
# "must be allocated" a minimum 10%, so an absolute there is faithful.
ABSOLUTE_OK = (
    "social value must be at least 10%",
    "10% of which must be allocated",
)


_SENTENCE_RE = re.compile(r"[^.!?\n]{0,300}[.!?]")


def _iter_prose_sentences(files_or_sentences):
    """Split prose files into sentences once and yield (path, sentence) pairs.

    Accepts either a list of file paths (splits on-demand, for direct callers
    like the in-process unit tests) or a pre-built list of (path, sentence)
    tuples (for the main() path, which passes both checks the same sentence
    list so the files are read and split exactly once).
    """
    if files_or_sentences and isinstance(files_or_sentences[0], tuple):
        yield from files_or_sentences
        return
    for path in files_or_sentences:
        try:
            text = open(path, encoding="utf-8", errors="replace").read()
        except Exception:
            continue
        for m in _SENTENCE_RE.finditer(text):
            yield path, m.group(0)


def check_absolutising_language(files_or_sentences):
    """Fail when published prose states a scoring threshold more absolutely
    than the guidance behind it does."""
    for path, s in _iter_prose_sentences(files_or_sentences):
        if not (ABSOLUTE.search(s) and SCORING.search(s) and PERCENT.search(s)):
            continue
        if any(ok.lower() in s.lower() for ok in ABSOLUTE_OK):
            continue
        word = ABSOLUTE.search(s).group(0)
        FAIL("language",
             "%s states a scoring threshold absolutely (\"%s\"): %s "
             "— check the source's own wording before publishing this. A "
             "guidance that says \"should\" is not a cap, and a member who "
             "quotes it as one in a tender meeting gets corrected in public."
             % (path, word, s.strip()[:180]))


# --------------------------------------------------------------------------
# FRAMEWORK EXPIRY vs THE PROCUREMENT CALENDAR — the cross-source check
#
# Added 02/09/2026. frameworks.json publishes Technology Enabled Care
# (2021/S 000-031857) as ending 31 August 2027, read from its launch brief.
# NHS Supply Chain's own procurement calendar gives that category's successor a
# contract go-live of 01/09/2026. Both are NHS Supply Chain's own pages; the
# brief was edited 24/08/2026 and the calendar updated 27/07/2026, so neither
# is obviously stale. The Hub had read one and published it as settled fact.
#
# Across the rest of the calendar the pattern is consistent: a successor goes
# live the day after the incumbent expires (Aids for Daily Living expires
# 31/10/2027, successor go-live 01/11/2027). So a go-live that lands BEFORE the
# incumbent's stated expiry is a contradiction, not a schedule.
#
# Absent evidence warns; an actual contradiction fails. A missing cache must
# never be able to block a push, and a real disagreement must never be able to
# pass one.
# --------------------------------------------------------------------------
# A successor may go live a day or two before the incumbent expires; that is a
# deliberate handover overlap. Anything more than a month apart is not.
HANDOVER_DAYS = 31


def _cal_key(name):
    return re.sub(r"[^a-z0-9]+", "", (name or "").lower())


def check_framework_calendar_agreement(frameworks, calendar):
    if not frameworks or not frameworks.get("frameworks"):
        return
    if not calendar or not calendar.get("rows"):
        WARN("fwcal",
             "data/nhssc-procurement-calendar.json is missing, so no framework "
             "expiry could be cross-checked against NHS Supply Chain's own "
             "procurement calendar. Run scripts/refresh_nhssc_procurement_calendar.py.")
        return

    gen = as_date((calendar.get("generated") or "")[:10])
    if gen and (today() - gen).days > 45:
        WARN("fwcal", "the cached procurement calendar was fetched %s, more than "
                      "45 days ago. Re-run the refresh script." % gen.isoformat())

    reviewed = set((load("framework-date-conflicts.json") or {}).get("frameworks", {}))

    cal = {}
    for r in calendar["rows"]:
        cal[_cal_key(r.get("framework"))] = r

    for fw in frameworks["frameworks"]:
        row = cal.get(_cal_key(fw.get("name")))
        if not row:
            continue
        ends = as_date(_uk_or_long_date(fw.get("ends")))
        golive = as_date(_uk_or_long_date(row.get("contractGoLive")))
        if not ends or not golive:
            continue
        # NHS Supply Chain routinely brings a successor live a day or two before
        # the incumbent expires — Catering ends 22/07/2029 against a go-live of
        # 21/07/2029, Textiles 19/04/2030 against 18/04/2030. That is a handover,
        # not a contradiction. A go-live that lands MONTHS before the stated
        # expiry cannot be one, and those are the rows worth stopping a push for.
        if golive <= ends and (ends - golive).days > HANDOVER_DAYS:
            if fw.get("name") in reviewed:
                WARN("fwcal",
                     "%s is a known, reviewed date conflict (brief says %s, calendar "
                     "says %s). Its expiry must not be published until the owner's "
                     "pages agree." % (fw.get("name"), fw.get("ends"),
                                       row.get("contractGoLive")))
                continue
            FAIL("fwcal",
                 "%s: the launch brief says the framework ends %s, but NHS Supply "
                 "Chain's own procurement calendar gives its successor a contract "
                 "go-live of %s. One of the two is wrong and the Hub is publishing "
                 "one of them as settled. Do not guess which — publish the "
                 "framework without an expiry until the owner's pages agree."
                 % (fw.get("name"), fw.get("ends"), row.get("contractGoLive")))


def _uk_or_long_date(s):
    """'8 June 2027', '01/11/2027' and '2027-06-08' all mean a date here."""
    if not s:
        return None
    s = str(s).strip()
    m = re.match(r"^(\d{1,2})/(\d{1,2})/(\d{4})$", s)
    if m:
        return "%s-%02d-%02d" % (m.group(3), int(m.group(2)), int(m.group(1)))
    m = re.match(r"^(\d{4})-(\d{2})-(\d{2})", s)
    if m:
        return m.group(0)
    m = re.match(r"^(\d{1,2})\s+([A-Za-z]+)\s+(\d{4})$", s)
    if m:
        months = {mn.lower(): i for i, mn in enumerate(
            ["January", "February", "March", "April", "May", "June", "July",
             "August", "September", "October", "November", "December"], 1)}
        mo = months.get(m.group(2).lower())
        if mo:
            return "%s-%02d-%02d" % (m.group(3), mo, int(m.group(1)))
    return None


# --------------------------------------------------------------------------
# FIND A TENDER NOTICE VERSIONS — the superseded-citation check
#
# Added 02/09/2026. The NBE card cited Find a Tender notice 2026/S 000-010151
# for the SBS10525 bid deadline of 27 March 2026. That notice says 13 March.
# The deadline had been extended on 03/03/2026 by notice 2026/S 000-018890, and
# Find a Tender labels 010151 "This is an old version of this notice." Pairing a
# notice number with a deadline that notice does not contain is the kind of
# error a procurement-literate member finds in thirty seconds.
#
# OCIDs are version-independent, so anything the Hub cites by OCID is already
# safe. This gate covers the other case: a bare notice identifier published
# alongside a date, with no OCID next to it to resolve it.
# --------------------------------------------------------------------------
FTS_NOTICE = re.compile(r"\b(20\d\d/S \d{3}-\d{6})\b")
# Only a notice cited AS THE AUTHORITY FOR A DEADLINE is at risk here. A
# framework reference sitting in a provenance note ("added 12/08/2026 from the
# contract launch brief for X (2023/S 000-028831)") is not a deadline claim and
# must not fire this gate — an earlier draft of it did, 2,339 times.
DEADLINE = re.compile(
    # clos(?:es|ed|ing) — inflected forms only; "closes", "closed", "closing"
    # are unambiguous deadline verbs/participles.  The bare noun/infinitive
    # "close" is deliberately excluded: it matches street addresses ending in
    # "...Close, Coventry" and fires a false positive when a notice reference
    # appears in the same 300-char sentence window (the seed JSON is a single
    # compact line, so "registeredAddress" and "frameworks[].reference" often
    # share one window).  "close date", "close on", "close by" — where "close"
    # acts as a deadline noun — are captured separately.
    r"\b(clos(?:es|ed|ing)|close\s+(?:date|on\b|by\b)|"
    r"deadline|submission date|bids? (?:due|close)|tender period)\b", re.I)


def check_identity_policy():
    """The identity/vocabulary policy table must stay well formed and honest.

    Added 20/09/2026 after the Operating Model Review found that ~44 of the 135
    open items in OUTSTANDING.md were the same four or five SHAPES of ambiguity
    escalated over and over, because nothing captured "when X shape occurs,
    apply Y". Lou ruled on the shapes on 20/09/2026.

    This gate exists because the failure mode is silent: a policy added without
    a guard, or with a guard that just restates the ruling, reads like a rule
    but constrains nothing, and the first anyone would know is a wrong merge
    already published. scripts/identity_policy.py owns the definition of valid
    so the gate and the loader can never drift apart.
    """
    try:
        sys.path.insert(0, "scripts")
        import identity_policy
    except Exception as exc:
        FAIL("policy", "cannot import scripts/identity_policy.py (%s), so the identity "
                       "and vocabulary policy cannot be checked. Every escalation path "
                       "reads it before deciding whether to ask Lou." % exc)
        return

    try:
        problems = identity_policy.validate()
    except FileNotFoundError:
        FAIL("policy", "data/identity-vocabulary-policy.json is missing. Without it every "
                       "identity question escalates to Lou again, which is the backlog "
                       "this file was created to stop.")
        return
    except Exception as exc:
        FAIL("policy", "data/identity-vocabulary-policy.json could not be read (%s)." % exc)
        return

    for m in problems:
        FAIL("policy", "identity-vocabulary-policy.json: %s" % m)


_VOCAB_STOPWORDS = frozenset((
    "and", "or", "the", "a", "an", "of", "for", "to", "in", "on", "with",
))

# Any pair of type labels in the same speciality scoring at or above this on
# normalised-token overlap reads as the same concept, not two related ones.
# Calibrated against the live vocabulary on 20/09/2026: the closest genuine
# pair anywhere in it (monitoring:gen "Non-specialist monitoring" vs
# monitoring:spec "Specialist monitoring", deliberately opposite meanings)
# scores 0.67, and the next-closest pairs (imaging:ct/mri, neuro:sns/pns) are
# lower still. 0.75 clears all of them with margin while still catching two
# labels for one concept written up twice in different words. Raise it only
# after checking it still clears every live pair — see test_verify.py.
VOCAB_DUPLICATE_THRESHOLD = 0.75


def _vocab_label_tokens(label):
    text = re.sub(r"[^a-z0-9\s]", " ", (label or "").lower())
    return {w for w in text.split() if w not in _VOCAB_STOPWORDS and len(w) > 2}


def _vocab_label_similarity(a, b):
    ta, tb = _vocab_label_tokens(a), _vocab_label_tokens(b)
    if not ta or not tb:
        return 0.0
    return len(ta & tb) / len(ta | tb)


def check_vocabulary_duplicates(vocab):
    """WARN when two gated-vocabulary types in the same speciality read as the
    same underlying concept added under different keys.

    Added 20/09/2026 (^o572), after the Xiel remap review found that two
    sessions working in parallel on 20/09 had each independently added the
    same three concepts — radiotherapy positioning, dosimetry/QA, ECG
    accessories — to the gated vocabulary under DIFFERENT keys: one session
    added oncology:posn / oncology:dosim / cardiology:ecgacc, the other added
    oncology:pos / oncology:dosqa / cardiology:cons. Nothing here would have
    caught it: check_differentiator() only proves compare-suppliers.json and
    differentiator-category-map.json agree WITH EACH OTHER, and a fork added
    consistently to both files agrees with itself perfectly while still being
    wrong. Only a cross-session chat message stopped it landing.

    This is a WARN, never a FAIL, on purpose — see check_source_links()'s own
    note (item 7 in this file's header) for the house reasoning on that
    distinction. Whether two similarly-worded labels are one concept that
    needs merging, or two real ones that only sound alike, is a policy
    judgement, not a mechanical fact: monitoring:gen "Non-specialist
    monitoring" and monitoring:spec "Specialist monitoring" share two of
    three meaningful words and mean opposite things; oncology:dosim
    "Dosimetry and QA devices" and nuclear:dosim "Personnel & environmental
    radiation dosimetry" share a key AND a word and are different equipment
    for different purposes. A hard FAIL here would either block deliberate
    near-neighbours like those or get its threshold loosened the first time
    it did, which defeats the point — same trade-off check_identity_policy()
    makes by only auto-resolving what Lou already ruled on and escalating
    everything else, rather than guessing.

    Comparison is deliberately scoped to types WITHIN the same speciality.
    The same words carry different meaning in a different clinical context
    (see the dosim/dosim example above), and the 20/09 fork happened within
    single specialities, not across them.
    """
    specialities = (vocab or {}).get("specialities") or {}
    for spec, obj in sorted(specialities.items()):
        types = sorted(((obj or {}).get("types") or {}).items())
        for i, (code_a, label_a) in enumerate(types):
            for code_b, label_b in types[i + 1:]:
                score = _vocab_label_similarity(label_a, label_b)
                if score >= VOCAB_DUPLICATE_THRESHOLD:
                    WARN("vocabulary",
                         "%s:%s %r and %s:%s %r read as the same concept "
                         "under different keys (%.0f%% word overlap once "
                         "normalised). If they are one concept, merge them "
                         "and remap whatever is mapped to the newer key; if "
                         "they are genuinely distinct, say why in this "
                         "speciality's routeNote so the next pass does not "
                         "raise this again."
                         % (spec, code_a, label_a, spec, code_b, label_b,
                            score * 100))


def check_notice_citations(files_or_sentences):
    """A bare Find a Tender notice number published next to a date, with no OCID
    beside it, cannot be checked for supersession by anyone reading it."""
    for path, s in _iter_prose_sentences(files_or_sentences):
        hit = FTS_NOTICE.search(s)
        if not hit or not DEADLINE.search(s):
            continue
        if "ocds-" in s:
            continue
        FAIL("notice",
             "%s cites Find a Tender notice %s next to a date with no OCID "
             "beside it: %s — Find a Tender supersedes notices and marks the "
             "old one, so a bare identifier cannot be checked. Cite the OCID, "
             "which is version-independent, or confirm this release is the "
             "latest and say so."
             % (path, hit.group(1), s.strip()[:170]))


def check_digital_lane(lane, company_awards, open_tenders):
    """data/digital-lane.json (20/10/2026): NHS-buyer software and IT notices in their
    own file. Every row must pass the lane rule it states, the clinical flag must be
    the stated title test and nothing else, and the CPV 33 medical feeds must carry no
    lane row (the lane was built beside them so they would not regress)."""
    for name, doc, key in (("company-awards.json", company_awards, None),
                           ("open-tenders.json", open_tenders, "notices")):
        rows = []
        if isinstance(doc, dict):
            rows = doc.get(key) if key else (doc.get("awards") or doc.get("_rows") or [])
        if any(isinstance(r, dict) and r.get("lane") == "digital" for r in rows or []):
            FAIL("digital-lane", "%s carries a row tagged lane=digital. The digital lane "
                                 "writes only data/digital-lane.json." % name)
    if lane is None:
        return
    sys.path.insert(0, os.path.join(os.path.dirname(os.path.abspath(__file__)), "scripts"))
    import digital_lane_rules as R
    if lane.get("lane") != "digital":
        FAIL("digital-lane", "digital-lane.json has no lane=digital marker.")
    for field in ("laneRule", "clinicalRule", "scopeNote"):
        if not lane.get(field):
            FAIL("digital-lane", "digital-lane.json has no `%s`: the rule travels with "
                                 "the data." % field)
    today = datetime.date.today().isoformat()
    for section in ("awards", "openNotices"):
        for r in lane.get(section) or []:
            cpvs = r.get("digitalCpv") or ([r["cpv"]] if r.get("cpv") else [])
            if r.get("lane") != "digital":
                FAIL("digital-lane", "%s row %r is not tagged lane=digital." % (section, r.get("title")))
            if not R.in_lane(r.get("buyer"), cpvs):
                FAIL("digital-lane", "%s row %r (%s, CPV %s) fails the lane rule: an NHS buyer "
                                     "AND a CPV 48 or 72." % (section, r.get("title"),
                                                               r.get("buyer"), cpvs))
            if bool(r.get("clinical")) != R.clinical(r.get("title")):
                FAIL("digital-lane", "%s row %r: clinical flag does not match the stated "
                                     "title test." % (section, r.get("title")))
    for r in lane.get("openNotices") or []:
        cd = (r.get("closingDate") or "")[:10]
        if cd and cd < today:
            WARN("digital-lane", "open notice %r closed %s and is still listed; the next "
                                 "refresh drops it." % (r.get("title"), cd))
    for r in lane.get("marketEngagement") or []:
        if r.get("lane") != "digital" or not r.get("labels"):
            FAIL("digital-lane", "market engagement row %r has no lane tag or no "
                                 "engagement label." % r.get("title"))
        if bool(r.get("clinical")) != R.clinical(r.get("title")):
            FAIL("digital-lane", "market engagement row %r: clinical flag does not match "
                                 "the stated title test." % r.get("title"))
    c = lane.get("counts") or {}
    for key, section in (("awards", "awards"), ("openNotices", "openNotices"),
                         ("marketEngagement", "marketEngagement")):
        if c.get(key) != len(lane.get(section) or []):
            FAIL("digital-lane", "counts.%s is %s but the file holds %d rows."
                 % (key, c.get(key), len(lane.get(section) or [])))


def check_company_digital_awards(doc, seed, lane, company_awards, report_js):
    """data/company-digital-awards.json (20/10/2026): digital-lane award notices
    attached to Hub companies, in their own file and their own report section.

    It is the ONLY place a lane award may reach a company. company-awards.json keeps
    its CPV 33 rule and its own ban (check_digital_lane), and this check keeps the
    two apart in the other direction: every row here must be a lane row, every
    match is re-derived with scripts/company_match.py exactly as the medical feed's
    are, and no notice may be published against the same company in both files."""
    if doc is None:
        if "company-digital-awards.json" in (report_js or ""):
            WARN("digital-awards", "app/company-report.js reads company-digital-awards.json "
                                   "but the file is not in data/. The section will say the "
                                   "index has not loaded.")
        return
    try:
        sys.path.insert(0, os.path.join(os.path.dirname(os.path.abspath(__file__)), "scripts"))
        import company_match
    except Exception as exc:
        FAIL("digital-awards", "cannot import scripts/company_match.py (%s), so no published "
                               "digital award match can be re-derived. Do not push." % exc)
        return
    if doc.get("lane") != "digital":
        FAIL("digital-awards", "company-digital-awards.json has no lane=digital marker.")
    if doc.get("matchRule") != company_match.RULE:
        FAIL("digital-awards", "the matchRule printed in company-digital-awards.json is not the "
                               "rule scripts/company_match.py applies. Re-run "
                               "scripts/refresh_company_digital_awards.py.")
    for field in ("sectionRule", "laneRule", "clinicalRule", "source"):
        if not str(doc.get(field) or "").strip():
            FAIL("digital-awards", "company-digital-awards.json carries no `%s`: the rule "
                                   "travels with the data." % field)
    gen = as_date(doc.get("generated"))
    if gen and gen > today():
        FAIL("digital-awards", "company-digital-awards.json says it was generated on %s, which "
                               "has not happened yet." % doc.get("generated"))

    seed_names = {s.get("name") for s in ((seed or {}).get("suppliers") or []) if s.get("name")}
    index = company_match.build_index(seed or {"suppliers": []})
    lane_urls = {a.get("url") for a in ((lane or {}).get("awards") or []) if a.get("url")}
    medical = set()
    for company, rows in ((company_awards or {}).get("companies") or {}).items():
        for r in rows or []:
            medical.add((company, r.get("url")))

    companies = doc.get("companies") or {}
    rows_seen, not_in_lane = 0, []
    for company, rows in sorted(companies.items()):
        if seed_names and company not in seed_names:
            FAIL("digital-awards", "company-digital-awards.json attaches award(s) to %r, which "
                                   "is not a supplier record in data/supplier-seed.json."
                                   % company)
        for row in rows or []:
            rows_seen += 1
            supplier = row.get("noticeSupplierName") or ""
            got, state, _ = company_match.resolve(supplier, index)
            if state != "confirmed" or got != company:
                FAIL("digital-awards", "the notice naming %r is published against %r, but "
                                       "re-resolving the name gives %s (%s). Re-run "
                                       "scripts/refresh_company_digital_awards.py."
                                       % (supplier, company, repr(got) if got else "no company",
                                          state))
            if row.get("lane") != "digital":
                FAIL("digital-awards", "a row published against %r (%r) is not tagged "
                                       "lane=digital." % (company, row.get("title")))
            if not any(str(c).startswith(("48", "72")) for c in row.get("digitalCpv") or []):
                FAIL("digital-awards", "a row published against %r (%r) carries no CPV 48 or 72 "
                                       "code, so it is not a software or IT notice."
                                       % (company, row.get("title")))
            url = str(row.get("url") or "")
            if not url.startswith("http"):
                FAIL("digital-awards", "a row published against %r carries no notice URL."
                                       % company)
            elif url not in lane_urls:
                not_in_lane.append(url)
            d = as_date(row.get("date"))
            if not d:
                FAIL("digital-awards", "a row published against %r carries no usable date (%r)."
                                       % (company, row.get("date")))
            elif d > today():
                FAIL("digital-awards", "a row published against %r is dated %s, which has not "
                                       "happened yet." % (company, row.get("date")))
            amount = row.get("valueAmount")
            if amount is not None and (isinstance(amount, bool)
                                       or not isinstance(amount, (int, float)) or amount == 0):
                FAIL("digital-awards", "a row published against %r carries value %r. A notice "
                                       "with no value gives null, never 0 or text."
                                       % (company, amount))
            if (company, url) in medical:
                FAIL("digital-awards", "%r is published against %r in BOTH company-awards.json "
                                       "and company-digital-awards.json, so the report would "
                                       "count one notice twice." % (url, company))
    if not_in_lane:
        # Carried forward on purpose (append-only): the lane walk has moved on. Not a
        # fault, but say how many so a collapse of the lane file is visible.
        WARN("digital-awards", "%d published digital award row(s) are no longer in "
                               "digital-lane.json and are carried forward (e.g. %s)."
                               % (len(not_in_lane), not_in_lane[0]))
    stale = []
    for row in (doc.get("unmatched") or []) + (doc.get("ambiguous") or []):
        got, state, _ = company_match.resolve(row.get("noticeSupplierName") or "", index)
        if state == "confirmed":
            stale.append((row.get("noticeSupplierName"), got))
    if stale:
        WARN("digital-awards", "%d quarantined digital award(s) now resolve to a Hub company "
                               "(e.g. %r -> %r). Run scripts/refresh_company_digital_awards.py."
                               % (len(stale), stale[0][0], stale[0][1]))
    counts = doc.get("counts") or {}
    for label, actual in (("companies", len(companies)), ("awardRows", rows_seen),
                          ("unmatched", len(doc.get("unmatched") or [])),
                          ("ambiguous", len(doc.get("ambiguous") or []))):
        if counts.get(label) != actual:
            FAIL("digital-awards", "counts.%s is %r but the file holds %d."
                 % (label, counts.get(label), actual))


def check_trust_digital_profile(doc, trust_map):
    """data/trust-digital-profile.json (20/10/2026): NHS Federated Data Platform status
    per trust, read from NHS England's own lists and joined to the ODS trust map by
    exact name. A trust code the map does not hold is a FAIL; a list length that
    disagrees with NHS England's own headline is a WARN, because both are the
    source's own words and neither is corrected here."""
    if doc is None:
        return
    for field in ("rule", "sourceUrls", "sourceUpdatedOn", "headline", "countCheck"):
        if not doc.get(field):
            FAIL("trust-digital", "trust-digital-profile.json has no `%s`." % field)
    codes = {t.get("code") for t in (trust_map or {}).get("trusts") or []}
    for t in doc.get("trusts") or []:
        if codes and t.get("code") not in codes:
            FAIL("trust-digital", "%s (%s) is not in trust-map.json." % (t.get("name"), t.get("code")))
    for chk in doc.get("countCheck") or []:
        if not chk.get("agrees"):
            WARN("trust-digital", "%s: NHS England lists %s but its headline says %s."
                 % (chk.get("list"), chk.get("listed"), chk.get("headline")))
    live = sum(1 for t in doc.get("trusts") or [] if t.get("fdpLive"))
    head = (doc.get("headline") or {}).get("trustsLive")
    if head is not None and live > head:
        FAIL("trust-digital", "%d trusts joined as live, more than NHS England's headline "
                              "of %d: a join is wrong." % (live, head))


def check_gates_watch(doc):
    """data/gates-watch.json (20/10/2026): owner page change dates for the health tech
    gates. Every row must name its owner and link the owner's own page; a date must
    be an ISO date the owner published, never blank on an ok row."""
    if doc is None:
        return
    if not doc.get("rule"):
        FAIL("gates-watch", "gates-watch.json has no `rule`.")
    for p in doc.get("pages") or []:
        if not (p.get("owner") and (p.get("url") or "").startswith("https://")):
            FAIL("gates-watch", "%s: no owner or no https source link." % p.get("id"))
        if p.get("status") == "ok" and not re.match(r"^\d{4}-\d{2}-\d{2}$", p.get("lastUpdated") or ""):
            FAIL("gates-watch", "%s: status ok but no owner date." % p.get("id"))
        if p.get("status") == "unreachable":
            WARN("gates-watch", "%s: owner page unreachable on the last run; last good reading kept."
                 % p.get("id"))


def check_planned_awards(registry, fa, medical, digital, lane):
    """A UK5 transparency notice is a planned direct award, never an award."""
    ids = set((registry or {}).get("notices") or [])
    if not ids:
        FAIL("planned-awards", "state/planned-direct-awards.json is missing or empty.")
        return
    for r in (fa or {}).get("awards") or []:
        if (r.get("noticeType") == "UK5") != (r.get("notice_id") in ids):
            FAIL("planned-awards", "framework-awards.json %s: noticeType %r disagrees with "
                                   "planned-direct-awards.json." % (r.get("notice_id"), r.get("noticeType")))
    for name, doc in (("company-awards.json", medical), ("company-digital-awards.json", digital)):
        rows = [r for v in ((doc or {}).get("companies") or {}).values() for r in v]
        for k in ("unmatched", "ambiguous", "_rows"):
            rows += (doc or {}).get(k) or []
        for r in rows:
            url = r.get("url") or ""
            if "find-tender" in url and url.rsplit("/", 1)[-1] in ids:
                FAIL("planned-awards", "%s counts UK5 notice %s as an award." % (name, url))
    for r in (lane or {}).get("awards") or []:
        url = r.get("url") or ""
        if url.rsplit("/", 1)[-1] in ids and r.get("stage") != "planned direct award":
            FAIL("planned-awards", "digital-lane.json shows UK5 notice %s as %r." % (url, r.get("stage")))


def main():
    offline = "--offline" in sys.argv
    as_json = "--json" in sys.argv

    # --root DIR runs every check against a COPY of the repo's files instead of
    # the repo itself. Added 03/09/2026 so test_verify.py can break fixtures
    # deliberately without ever writing to the live data/ directory: two test
    # runs at once used to be able to restore each other's snapshot over real
    # Hub data, and the Hub is what paying members see (one such clobber was
    # caught and put back on the morning of 02/09/2026).
    #
    # Every real run — CI, hooks/pre-push, a session landing work — passes no
    # --root and gets exactly the previous behaviour: this file's own directory.
    root = REPO_DIR
    if "--root" in sys.argv:
        i = sys.argv.index("--root")
        if i + 1 >= len(sys.argv):
            sys.exit("--root needs a directory")
        root = os.path.abspath(sys.argv[i + 1])
        if not os.path.isdir(root):
            sys.exit("--root: no such directory: %s" % root)
    os.chdir(root)

    check_no_personal_data_reintroduction()
    check_no_person_contact_details()

    optout = load("contacts-optout.json") or {}
    blocked = {n.strip().lower() for n in optout.get("names", []) if n.strip()}

    # RETENTION_MONTHS moved to msh-hub-private on 17/08/2026 along with the
    # harvester itself (commit d5ba46e) — it lives at
    # scripts/refresh_fts_contacts.py there, currently 24, matching the
    # published privacy notice. This repo only ever sees synthetic contact
    # data (see contacts-optout.json / the _synthetic marker in
    # trust-contacts.json), so retention enforcement is meaningless here and
    # is the private repo's own verify.py's job, not this one's.
    retention = None

    trust_codes = check_trust_map(load("trust-map.json"))
    check_wales_buyer_map(load("wales-buyer-map.json"), trust_codes)
    check_trust_jag(load("trust-jag.json"), trust_codes)
    check_icb_watch(load("icb-watch.json"))
    check_board_papers(load("board-papers-news.json"), "board-papers-news.json")
    check_board_papers(load("trust-board-papers-news.json"), "trust-board-papers-news.json")
    check_npm_finder(load("npm-finder.json"), load("frameworks.json"))
    n = check_contacts(load("trust-contacts.json"), trust_codes, blocked, retention) or 0
    check_tags(load("trust-contacts.json"), load("products.json"))
    check_moves(load("people-moves.json"), trust_codes, blocked,
                (load("trust-contacts.json") or {}).get("trusts", {}))
    check_privacy(n, retention, offline)
    check_trust_pressures(load("trust-pressures.json"), trust_codes)
    check_prep_speciality_units(load("prep-config.json"), load("trust-pressures.json"))
    check_js()
    check_speciality_news_freshness()
    check_product_types(load("product-types.json"))
    check_mhra_dsu(load("mhra-dsu.json"))
    check_drug_tariff_viiia(load("drug-tariff-part-viiia.json"))
    check_framework_dates_in_panels()

    suppress = set()
    sup = load("suppressed-notices.json") or {}
    for u in (sup.get("urls") or {}):
        suppress.add(u.rstrip("/"))
    try:
        comptab_js = open(os.path.join("app", "comptab.js")).read()
    except Exception:
        comptab_js = ""
        WARN("compare", "could not read app/comptab.js — cannot check that every filed "
                        "speciality is one the Compare tab can actually render.")
    check_compare(load("compare-issues.json"), suppress, comptab_js)
    check_suppliers(load("compare-suppliers.json"), load("compare-issues.json"))
    check_seed_framework_provenance(load("supplier-seed.json"))
    check_seed_product_categories(load("supplier-seed.json"))
    check_seed_people_and_partners(load("supplier-seed.json"))
    check_seed_links(load("supplier-seed.json"))
    check_migrated_prose_not_in_alerts(load("supplier-seed.json"),
                                       load("supplier-index.json"))
    check_curated_alerts_are_typed(load("supplier-index.json"))
    check_supplier_index_awards(load("supplier-index.json"))
    check_seed_index_alert_parity(load("supplier-seed.json"),
                                  load("supplier-index.json"))
    check_vocab(load("compare-suppliers.json"), load("products.json"),
                load("speciality-map.json"), load("supplier-index.json"), comptab_js)
    check_source_links(load("compare-issues.json"),
                       offline or "--no-links" in sys.argv)

    # The Company Report. Both halves are optional today — neither file exists —
    # and both are read the same way the Compare tab's data and source are.
    report_js = ""
    report_path = os.path.join("app", "company-report.js")
    if os.path.exists(report_path):
        try:
            report_js = open(report_path).read()
        except Exception as exc:
            WARN("company-report", "could not read app/company-report.js (%s) — the percentage "
                                   "and typed-count invariants were not checked." % exc)
    check_company_report(load("company-financials.json"), report_js)
    # The award index. Every published match is re-derived from the same module
    # the writer used, so the file and the rule cannot drift apart unnoticed.
    check_company_awards(load("company-awards.json"), load("supplier-seed.json"), report_js)
    check_no_uk_entity(load("supplier-seed.json"), load("company-financials.json"))
    # NHS Supply Chain framework awards public on Find a Tender but not yet on
    # NHSSC's own contract launch brief. Every match AND every supersede
    # decision is re-derived from the same module the writer used.
    check_pending_awards(load("pending-awards.json"), load("supplier-seed.json"),
                         load("frameworks.json"), report_js)
    # The supplier press index. Every published attribution is re-derived from the
    # same module the writer used, so a story cannot end up under the wrong
    # company without the gate saying so.
    check_company_press(load("company-press.json"), load("supplier-seed.json"))
    # The brand-mark layer. Optional like the two above: an absent file means
    # every company draws the monogram, which is a finished design rather than a
    # gap. Present, it must be whole — see the note above check_company_logos.
    check_company_logos(load("company-logos.json"), report_js)
    # Per-product detail captured from each supplier's own product page.
    # Each supplier's own full range. The check is whether what was captured is
    # a product range at all — see the note above check_supplier_ranges.
    check_supplier_ranges(load("supplier-products.json"))
    check_partial_reads(load("supplier-products.json"))
    check_supplier_product_detail(load("supplier-product-detail.json"), load("supplier-products.json"))
    # A Wix-sourced range must never invent a division its own JSON-LD doesn't
    # carry — see the note above check_wix_crawl_divisions.
    check_wix_crawl_divisions(load("supplier-products.json"))
    # A curated (supplier, division) mapping must still name a division the
    # supplier's current capture carries — see the note above
    # check_breadcrumb_division_stability.
    check_breadcrumb_division_stability(load("supplier-products.json"),
                                        load("differentiator-category-map.json"))
    # NHSBSA hospital prescribing. Optional like the layers above: no index means
    # the tool is not built. Built, every check below is one the tests demanded
    # before the checks existed — which is exactly why it had not shipped.
    check_hospital_prescribing(load("hospital-prescribing/index.json"))
    # NHSBSA GP prescribing by ICB. Optional; built, it must reconcile to source.
    check_gp_prescribing(load("gp-prescribing/index.json"))
    # The Differentiator. The category lock is the check — see the note above.
    check_differentiator(load("differentiator.json"), load("compare-suppliers.json"))
    check_coverage_ledger(load("coverage-ledger.json"))

    # The Calendar. Two checks: the hand-typed awareness input, where the source
    # discipline has to be enforced, and the built join, where the risk is an
    # invented Hub link.
    check_awareness(load("awareness-days.json"))
    check_digital_lane(load("digital-lane.json"), load("company-awards.json"),
                       load("open-tenders.json"))
    check_planned_awards(load(os.path.join("..", "state", "planned-direct-awards.json")), load("framework-awards.json"),
                         load("company-awards.json"), load("company-digital-awards.json"),
                         load("digital-lane.json"))
    check_company_digital_awards(load("company-digital-awards.json"), load("supplier-seed.json"),
                                 load("digital-lane.json"), load("company-awards.json"), report_js)
    check_trust_digital_profile(load("trust-digital-profile.json"), load("trust-map.json"))
    check_gates_watch(load("gates-watch.json"))
    check_calendar(load("hub-calendar.json"))
    # Supplier hiring signal, read from each company's own careers page. Optional
    # like the layers above — no file means it is not built. Built, every check
    # is one that ALREADY FAILED during the build on 28/08/2026, each time in a
    # run that finished cleanly with a believable number.
    check_supplier_careers(load("supplier-careers.json"))

    check_search_index(load(SEARCH_INDEX))

    check_shrink()
    check_notice()
    check_identity_policy()
    check_vocabulary_duplicates(load("compare-suppliers.json"))
    check_no_clusters_on_tools(comptab_js)
    check_compare_groups_by_ref(comptab_js)
    check_no_expired_frameworks(load("frameworks.json"))
    check_framework_lots(load("frameworks.json"), load("framework-lots.json"), report_js,
                         load("supplier-seed.json"))
    check_no_delisted_as_a_route(load("nhssc-launch-briefs.json"),
                                 load("frameworks.json"),
                                 load("supplier-seed.json"),
                                 load("supplier-index.json"))
    check_ref_present(load("compare-suppliers.json"))
    check_curated_test_matches(comptab_js)

    # Added 02/09/2026 after the NBE leave-behind review. Each of these three
    # caught a real error that was already live or already in a draft going to
    # print, and each replaces a rule that had been written down and then not
    # followed.
    prose = sorted(glob.glob(os.path.join("app", "*.js"))) + [
        os.path.join(DATA, n) for n in
        ("prep-config.json", "compare-issues.json", "supplier-seed.json",
         "supplier-index.json", "interview-prep.json")
        if os.path.exists(os.path.join(DATA, n))]
    prose_sentences = list(_iter_prose_sentences(prose))
    check_absolutising_language(prose_sentences)
    check_notice_citations(prose_sentences)
    check_framework_calendar_agreement(load("frameworks.json"),
                                       load("nhssc-procurement-calendar.json"))

    if as_json:
        print(json.dumps({"pass": not fails, "fails": fails, "warns": warns}, indent=1))
    else:
        for c, m in warns:
            print("WARN  [%s] %s" % (c, m))
        for c, m in fails:
            print("FAIL  [%s] %s" % (c, m))
        print()
        if fails:
            print("VERIFY FAILED — %d failure(s), %d warning(s). Do not push." % (len(fails), len(warns)))
        else:
            print("VERIFY PASSED — %d warning(s)." % len(warns))
    return 1 if fails else 0


if __name__ == "__main__":
    sys.exit(main())
