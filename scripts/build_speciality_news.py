#!/usr/bin/env python3
"""build_speciality_news.py — build data/speciality-news/<slug>.json.

WHY THIS EXISTS. Found 15/09/2026: the Hub's cloud-pipeline (a separate repo,
louisehoult-beep/medical-sales-hub-pipeline) has tagged 29 trade-press RSS
sources with a speciality slug in sources.py since 18/08/2026, and its own
comments say a "publish_speciality.py" writes matched items onto each
speciality page's News band. That script does not exist, no workflow calls
it, and the fetch engine there never even carries the specialities tag
through to a stored item. Every speciality page's News content has been
100% hand-written and never refreshed since its build pass as a result.
See 02-Elevate-and-Thrive/Hub/speciality-page-news-pipeline-gap-2026-09-15.md.

THE FIX, HERE NOT THERE. Rather than repair cloud-pipeline's much larger,
already-complex engine, this script is a small, independent, stdlib-only
fetcher that lives beside the OTHER thing that already renders live content
onto a speciality page: app/speciality-panels.js, added 07/09/2026, which
reads data/speciality-panels/<slug>.json from THIS repo via a raw.githubusercontent
loader script sitting on the WordPress page. app/speciality-news.js (added with
this script) follows the exact same pattern for the same reason: it works, it
is proven live, and a WordPress page never needs re-touching once its loader
is in place.

THE SOURCE LIST. SOURCES below is a synced copy of the 29 entries in
cloud-pipeline/sources.py that carry feeds=["speciality_pages"], as read
15/09/2026. It is a COPY, not an import — the two repos are not checked out
together in CI. If a source is added, removed, or re-tagged in sources.py,
this list needs the same edit by hand. That drift risk is written down here
on purpose rather than solved with a cross-repo dependency this repo's CI
cannot resolve.

THE EVIDENCE FLOOR (root rule 14). A speciality with no source in SOURCES
gets an EMPTY list, never a guess pulled from an untagged general feed. The
renderer (app/speciality-news.js) shows an honest empty state for that case,
the same as speciality-panels.js does for a speciality with no panel rule.

THE PIPELINE MERGE (added 16/09/2026). SOURCES above is trade press: fetched,
not individually checked. The cloud-pipeline repo separately produces
data/speciality-intel.json (speciality_handoff.py, landed there as 0b487f3) —
items it has ranked and, for the cowork_intel ones, that intel-ingest verified
at source, each carrying a controlled speciality slug. Those are a HIGHER tier
of content than an RSS title, and Lou's 16/09 decision was that a sales
opportunity belongs on the speciality page as well as in the Rep's Briefing.
fetch_pipeline_intel() merges them into the same per-slug lists, tagged
verified=True so the renderer can label and badge them differently.

  * That repo is PRIVATE, so raw.githubusercontent 404s anonymously. This
    reads the GitHub Contents API with a token instead (PIPELINE_TOKEN_ENV),
    which is why the workflow passes secrets.PIPELINE_READ_TOKEN through. The
    merge happens server-side in CI; what a member's browser fetches is still
    only the PUBLIC file this script writes in this repo, so no token is ever
    exposed to a page.
  * NO TOKEN, OR A FAILED FETCH, IS NOT AN ERROR. The run continues with trade
    press alone and says so loudly in the log. That keeps local dry runs
    working with no credentials at all, and keeps one repo's outage from
    failing the other repo's daily build.

THE KEYWORD SLICE (added 29/09/2026, Lou's decision the same day). The
evidence floor above left 20 of the 43 speciality pages with no source at all,
because the only feeds that would cover them are general titles (Pulse, Nursing
in Practice, the British Journal of Nursing) that must never be tagged whole to
one page. The slice is the "tested per-item tagger" cloud-pipeline/sources.py
says those titles were waiting for:

  * Only sources named in generalSources of scripts/speciality-news-rules.json are
    sliced. Specialist feeds keep their whole-feed tagging, unchanged.
  * An item reaches a page only when its HEADLINE matches that page's rule
    (whole words; the summary can exclude but never include), after a deny list
    of routine publications. Each routed item carries match = {slice, rule,
    terms} saying exactly why it is there.
  * It is ADDITIVE and lower tier. On a page that already has tagged or merged
    items it takes at most KEYWORD_SLOTS of the ITEMS_PER_SPECIALITY places
    (more only if the tagged side cannot fill them), and a sales opportunity is
    never cut for it. Duplicates of an item already on the page are dropped.
  * Pulse and Nursing in Practice show only ten items per feed page, about
    two to three days of news, so sources marked "paged" are read page by page
    (WordPress ?paged=N) back to MAX_AGE_DAYS or MAX_PAGES, whichever is first.
  * Precision over recall. An empty list is the honest outcome; loosening a
    rule to fill a page is the mistake the Sales Triggers Desk made first.
  * A --only run skips the slice (it would rewrite every page a general item
    touched); the next full run restores it.

CADENCE AND FRESHNESS. Items older than MAX_AGE_DAYS are dropped before
writing — a "what changed this month" band should not still be citing a
six-month-old article. Each file keeps at most ITEMS_PER_SPECIALITY entries,
opportunities first, then newest first.

A ROLLING MONTH, NOT A SNAPSHOT (30/09/2026). Until today each run rebuilt
every file from only what the feeds and the handoff held THAT morning, capped
at six. A busy feed (Vascular News posts several a day) pushed a story off
within days, and a handoff row vanished the moment the pipeline stopped
ranking it. Lou, 30/09/2026: "I want to be able to see all recent news in the
last month in my speciality". So a run now reads the file it is about to
replace and carries forward every DATED item still inside MAX_AGE_DAYS that
this run did not fetch again (a fresh copy of the same link wins). Undated
items are never carried: nothing can prove they are still current. The
speciality pages still show six (app/speciality-news.js caps the render);
My Hub shows the whole month behind its "Show all".

Usage
    python3 scripts/build_speciality_news.py                # every tagged speciality
    python3 scripts/build_speciality_news.py --only ijtr_toc
    python3 scripts/build_speciality_news.py --dry-run
"""
import argparse
import datetime
import email.utils
import html
import urllib.parse
import json
import os
import re
import sys
import time
import urllib.error
import urllib.request
import xml.etree.ElementTree as ET

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from redact_personal import redact_text  # public repo: an email stays only attributed to its publisher (14/10/2026)

HERE = os.path.dirname(os.path.abspath(__file__))
ROOT = os.path.dirname(HERE)
OUT_DIR = os.path.join(ROOT, "data", "speciality-news")
sys.path.insert(0, os.path.join(ROOT, "scripts"))
import notice_type as NT  # noqa: E402

MAX_AGE_DAYS = 31
# A safety ceiling, not a display count: the speciality pages render six
# (app/speciality-news.js PAGE_ITEMS) and My Hub pages through the rest. At
# 31 days even the busiest tagged feed stays well under this.
ITEMS_PER_SPECIALITY = 100
FETCH_TIMEOUT = 20

# Keyword slice (see "THE KEYWORD SLICE" in the docstring).
RULES_PATH = os.path.join(HERE, "speciality-news-rules.json")
KEYWORD_SLOTS = 2
MAX_PAGES = 25

UA = "Mozilla/5.0 (compatible; MedSalesHub/1.0; +https://medsalesintelligencehub.co.uk)"

# --- cloud-pipeline handoff (see "THE PIPELINE MERGE" in the docstring) ------
# The Contents API, NOT raw.githubusercontent: the pipeline repo is private, and
# raw 404s for a private repo even with a token on the request. The Contents
# endpoint honours Authorization, and with Accept: application/vnd.github.raw it
# returns the file body itself rather than the base64-in-JSON wrapper.
PIPELINE_INTEL_URL = ("https://api.github.com/repos/louisehoult-beep/"
                      "medical-sales-hub-pipeline/contents/data/speciality-intel.json")
PIPELINE_TOKEN_ENV = "PIPELINE_READ_TOKEN"
# What a member sees under a merged item. Deliberately names the Hub, not the
# upstream RSS feed or the pipeline's internal source_id, because the point of
# the label is the TIER of checking, not the plumbing.
PIPELINE_LABEL = "Hub intelligence"
# A Live Desk story the pipeline placed on a speciality by a term in its
# headline (cloud-pipeline speciality_terms.py, 30/09/2026) rather than by a
# checked classification. It says where the story came from, and it is not
# marked verified: the placement is a word match, not a check.
LIVE_DESK_LABEL = "Hub Live Desk"

# Synced from cloud-pipeline/sources.py, feeds=["speciality_pages"] entries, 15/09/2026.
# id/name/url/specialities only — everything else in that registry (cadence, category)
# is cloud-pipeline's own concern, not needed here.
SOURCES = [
    {"id": "vascular_news", "name": "Vascular News", "url": "https://vascularnews.com/feed/",
     "specialities": ["vascular-surgery-and-pad"]},
    {"id": "cardiovascular_news", "name": "Cardiovascular News", "url": "https://cardiovascularnews.com/feed/",
     "specialities": ["cardiology-and-cardiac-surgery"]},
    {"id": "cardiac_rhythm_news", "name": "Cardiac Rhythm News", "url": "https://cardiacrhythmnews.com/feed/",
     "specialities": ["cardiology-and-cardiac-surgery"]},
    {"id": "interventional_news", "name": "Interventional News", "url": "https://interventionalnews.com/feed/",
     "specialities": ["interventional-radiology"]},
    # Added 13/10/2026, synced from cloud-pipeline/sources.py commit 234eb13 (direct /feed/, not /rss).
    {"id": "auntminnie_europe", "name": "AuntMinnieEurope", "url": "https://www.auntminnieeurope.com/feed/",
     "specialities": ["radiology-and-imaging"]},
    {"id": "jowc_toc", "name": "Journal of Wound Care (contents)",
     "url": "https://www.magonlinelibrary.com/action/showFeed?jc=jowc&type=etoc&feed=rss",
     "specialities": ["tissue-viability-and-wound-care"]},
    {"id": "bjca_toc", "name": "British Journal of Cardiac Nursing (contents)",
     "url": "https://www.magonlinelibrary.com/action/showFeed?jc=bjca&type=etoc&feed=rss",
     "specialities": ["cardiology-and-cardiac-surgery"]},
    {"id": "bjnn_toc", "name": "British Journal of Neuroscience Nursing (contents)",
     "url": "https://www.magonlinelibrary.com/action/showFeed?jc=bjnn&type=etoc&feed=rss",
     "specialities": ["neurology-and-neurosurgery", "stroke"]},
    {"id": "bjom_toc", "name": "British Journal of Midwifery (contents)",
     "url": "https://www.magonlinelibrary.com/action/showFeed?jc=bjom&type=etoc&feed=rss",
     "specialities": ["maternity-and-neonatal"]},
    {"id": "ijpn_toc", "name": "International Journal of Palliative Nursing (contents)",
     "url": "https://www.magonlinelibrary.com/action/showFeed?jc=ijpn&type=etoc&feed=rss",
     "specialities": ["palliative-and-end-of-life-care"]},
    {"id": "jpar_toc", "name": "Journal of Paramedic Practice (contents)",
     "url": "https://www.magonlinelibrary.com/action/showFeed?jc=jpar&type=etoc&feed=rss",
     "specialities": ["emergency-and-urgent-care"]},
    {"id": "nrec_toc", "name": "Nursing and Residential Care (contents)",
     "url": "https://www.magonlinelibrary.com/action/showFeed?jc=nrec&type=etoc&feed=rss",
     "specialities": ["frailty-and-older-people"]},
    {"id": "pnur_toc", "name": "Practice Nursing (contents)",
     "url": "https://www.magonlinelibrary.com/action/showFeed?jc=pnur&type=etoc&feed=rss",
     "specialities": ["primary-care-and-general-practice"]},
    {"id": "ijtr_toc", "name": "International Journal of Therapy and Rehabilitation (contents)",
     "url": "https://www.magonlinelibrary.com/action/showFeed?jc=ijtr&type=etoc&feed=rss",
     # Was also tagged to patient-handling (2913, formerly "Therapies") until
     # 16/09/2026 — dropped on the slug rename because a general therapy-and-rehab
     # ToC feed is a poor fit for a page now specifically about moving/handling
     # equipment and technique, not physio/OT research.
     "specialities": ["rehabilitation-prosthetics-and-orthotics"]},
    {"id": "wounds_uk", "name": "Wounds UK", "url": "https://wounds-uk.com/feed/",
     "specialities": ["tissue-viability-and-wound-care"]},
    {"id": "ivteam", "name": "IVTeam", "url": "https://www.ivteam.com/feed/",
     "specialities": ["vascular-access-and-iv-therapy"]},
    # Added 01/10/2026 for orthopaedics-and-trauma, the same edit as sources.py in the
    # pipeline repo. Orthopaedic Product News is published by Barker Brooks
    # Communications Ltd, Leeds (its own About and Contact pages, read 01/10/2026), so
    # it is UK trade press. ORTHOWORLD and Ortho Spine News were fetched the same day
    # and NOT added: their items are FDA clearances and US practices.
    {"id": "opnews", "name": "Orthopaedic Product News (OPNews)", "url": "https://www.opnews.com/feed/",
     "specialities": ["orthopaedics-and-trauma"]},
    {"id": "ips_infection", "name": "Infection Prevention Society", "url": "https://www.ips.uk.net/rss",
     "specialities": ["infection-prevention-and-control"]},
    {"id": "rcem_news", "name": "Royal College of Emergency Medicine", "url": "https://rcem.ac.uk/feed/",
     "specialities": ["emergency-and-urgent-care"]},
    {"id": "sepsis_trust", "name": "UK Sepsis Trust", "url": "https://sepsistrust.org/feed/",
     "specialities": ["sepsis-and-the-deteriorating-patient"]},
    {"id": "afpp_theatres", "name": "AfPP", "url": "https://www.afpp.org.uk/feed/",
     "specialities": ["theatres-and-surgical"]},
    # Added 23/10/2026 (weekly-hub-gap-audit STEP 3c): check_speciality_news_coverage.py
    # showed theatres-and-surgical THIN (2 items in 31 days) and afpp_theatres STALE (its
    # /feed/ returned HTTP 403, a Cloudflare "Attention Required" page, when fetched
    # 23/10/2026). Journal of Perioperative Practice's SAGE contents feed fetched the same
    # day: HTTP 200, 56 items, 7 inside 30 days, newest 20/10/2026, channel title read from
    # the body. Perioperative practice only, so a whole-feed tag is safe. afpp_theatres
    # stays in SOURCES (stale, reported, not deleted). Rejected the same day: rcoa.ac.uk
    # /feed and /rss.xml (403, Cloudflare challenge), anaesthetists.org/rss (404),
    # rcseng.ac.uk /rss and /news-and-events/news/rss/ (404), journals.sagepub.com
    # /connected/PPJ/rss (403 challenge). Anaesthesia (Wiley) not re-tried: rejected 14/10/2026.
    {"id": "jpp_toc", "name": "Journal of Perioperative Practice (contents)",
     "url": "https://journals.sagepub.com/action/showFeed?ui=0&mi=ehikzz&ai=2b4&jc=ppja&type=etoc&feed=rss",
     "specialities": ["theatres-and-surgical"]},
    # Added 27/10/2026 (Lou approved "go ahead"): The Biomedical Scientist (IBMS magazine) for
    # pathology-and-laboratory-medicine. INDIRECT: its own feeds are Cloudflare-blocked, so this
    # reads the Google News index of site:thebiomedicalscientist.net. The when:30d term is needed:
    # without it Google returns 60 items of which 1 is inside 30 days (mostly 2017-2020 pages);
    # with it 14 items, newest 26/10/2026 (fetched 27/10/2026). Whole feed is the IBMS magazine,
    # so a whole-feed tag is safe. Items link through news.google.com.
    {"id": "biomedical_scientist_gnews", "name": "The Biomedical Scientist (IBMS, via Google News)",
     "url": "https://news.google.com/rss/search?q=site:thebiomedicalscientist.net+when:30d&hl=en-GB&gl=GB&ceid=GB:en",
     "specialities": ["pathology-and-laboratory-medicine"]},
    {"id": "bopa_oncology", "name": "British Oncology Pharmacy Association", "url": "https://www.bopa.org.uk/feed/",
     "specialities": ["oncology-and-sact"]},
    {"id": "bapen_nutrition", "name": "BAPEN", "url": "https://www.bapen.org.uk/feed/",
     "specialities": ["nutrition-and-dietetics"]},
    {"id": "aso_obesity", "name": "Association for the Study of Obesity", "url": "https://aso.org.uk/feed/",
     "specialities": ["obesity-and-weight-management"]},
    {"id": "rcophth", "name": "Royal College of Ophthalmologists", "url": "https://www.rcophth.ac.uk/feed/",
     "specialities": ["ophthalmology"]},
    {"id": "bapo_orthotics", "name": "British Association of Prosthetists and Orthotists", "url": "https://www.bapo.com/feed/",
     "specialities": ["rehabilitation-prosthetics-and-orthotics"]},
    {"id": "diabetes_times", "name": "Diabetes Times", "url": "https://diabetestimes.co.uk/feed/",
     "specialities": ["diabetes-and-endocrinology"]},
    {"id": "htn_health_tech", "name": "HTN", "url": "https://htn.co.uk/feed/",
     "specialities": ["digital-and-medical-it"]},
    {"id": "pulse_today", "name": "Pulse Today", "url": "https://www.pulsetoday.co.uk/feed/",
     "specialities": ["primary-care-and-general-practice"], "paged": True},
    {"id": "nursing_in_practice", "name": "Nursing in Practice", "url": "https://www.nursinginpractice.com/feed/",
     "specialities": ["primary-care-and-general-practice"], "paged": True},
    {"id": "bgs_news", "name": "British Geriatrics Society", "url": "https://www.bgs.org.uk/rss.xml",
     "specialities": ["frailty-and-older-people"]},
    # Added 29/09/2026 for the keyword slice ONLY: no whole-feed speciality tag,
    # because BJN is multi-speciality (cloud-pipeline/sources.py files it under
    # "real and current but deliberately not tagged" for that reason). Its items
    # reach a page only through scripts/speciality-news-rules.json. Lou named it
    # when approving the slice, 29/09/2026.
    {"id": "bjon_toc", "name": "British Journal of Nursing (contents)",
     "url": "https://www.magonlinelibrary.com/action/showFeed?jc=bjon&type=etoc&feed=rss",
     "specialities": []},
    # Added 14/10/2026: ENT, haematology, pain and plastics/burns had held no
    # item all month — their keyword rules existed but no feed read here ever
    # carried those topics. Each feed below was fetched on 14/10/2026 and had
    # items dated inside the last week (British Journal of Pain's online-first
    # feed is slower; European Journal of Pain carries the volume). Rejected
    # the same day: ENT UK, BAHNO, BAPRAS, British Society for Haematology,
    # NHS Blood and Transplant, British Pain Society (no feed, 404 or an HTML
    # page); Faculty of Pain Medicine (403 to this user agent); Pain UK (last
    # post 10/03/2026); British Burn Association (last post 28/11/2023);
    # Anthony Nolan (feed is volunteer FAQ pages, not news).
    {"id": "clin_otolaryngology", "name": "Clinical Otolaryngology",
     "url": "https://onlinelibrary.wiley.com/feed/17494486/most-recent",
     "specialities": ["ent-and-head-and-neck"]},
    {"id": "bjoms", "name": "British Journal of Oral and Maxillofacial Surgery",
     "url": "https://www.bjoms.com/current.rss",
     "specialities": ["ent-and-head-and-neck"]},
    {"id": "shot_uk", "name": "Serious Hazards of Transfusion (SHOT)", "url": "https://www.shotuk.org/feed/",
     "specialities": ["haematology-and-patient-blood-management"]},
    {"id": "sickle_cell_society", "name": "Sickle Cell Society", "url": "https://www.sicklecellsociety.org/feed/",
     "specialities": ["haematology-and-patient-blood-management"]},
    {"id": "bjh", "name": "British Journal of Haematology",
     "url": "https://onlinelibrary.wiley.com/feed/13652141/most-recent",
     "specialities": ["haematology-and-patient-blood-management"]},
    {"id": "transfusion_medicine", "name": "Transfusion Medicine",
     "url": "https://onlinelibrary.wiley.com/feed/13653148/most-recent",
     "specialities": ["haematology-and-patient-blood-management"]},
    {"id": "bjpain_online", "name": "British Journal of Pain (online first)",
     "url": "https://journals.sagepub.com/action/showFeed?ui=0&mi=ehikzz&ai=2b4&jc=bjpa&type=axatoc&feed=rss",
     "specialities": ["pain-management"]},
    {"id": "eur_j_pain", "name": "European Journal of Pain",
     "url": "https://onlinelibrary.wiley.com/feed/15322149/most-recent",
     "specialities": ["pain-management"]},
    {"id": "jpras", "name": "Journal of Plastic, Reconstructive & Aesthetic Surgery",
     "url": "https://www.jprasurg.com/current.rss",
     "specialities": ["plastics-burns-and-reconstruction"]},
    # UK nursing news across every speciality: keyword slice only, like BJN.
    # Added 16/12/2026 (thin pages: pain, ENT, critical care, patient handling, sterile services).
    # See "non-RSS kinds" above fetch_source_items. Each fetched and parsed 16/12/2026.
    # Contracts Finder: 237 health-buyer notices in 31 days. British Pain Society news: items dated
    # 14/12 and 11/12/2026. Faculty of Pain Medicine news: newest 06/11/2026 (monthly). ENT UK news:
    # five items dated 14-15/12/2026. Anaesthesia (Association of Anaesthetists) is keyword slice
    # only: 48 papers in 31 days, 7 pain and 5 critical care headlines. BJA in press not added: 99
    # papers in 31 days, 33 to theatres alone, it would take every keyword slot.
    # Tried and not added 16/12/2026: Intensive Care Society (news pages 404), Institute of
    # Decontamination Sciences and Central Sterilising Club (no dated news on their sites), National
    # Back Exchange rss.xml (newest 26/10/2026; banner adverts and board minutes), HSE press releases
    # (industrial hoists and lifting slings would match the patient handling rule), Find a Tender
    # (HTTP 429 on page 2), Faculty of Intensive Care Medicine (see 14/10/2026 above).
    {"id": "contracts_finder", "name": "Contracts Finder (NHS buyers)", "kind": "ocds",
     "url": "https://www.contractsfinder.service.gov.uk/Published/Notices/OCDS/Search",
     "specialities": []},
    {"id": "bps_news", "name": "British Pain Society", "kind": "html",
     "url": "https://www.britishpainsociety.org/mediacentre/news/", "base": "https://www.britishpainsociety.org/",
     "item_re": r'<div class="article">\s*<h2><a href="(?P<link>[^"]+)">(?P<title>.*?)</a></h2>\s*<p class="date">(?P<date>[^<]+)</p>',
     "specialities": ["pain-management"]},
    {"id": "fpm_news", "name": "Faculty of Pain Medicine", "kind": "html",
     "url": "https://fpm.ac.uk/news", "base": "https://fpm.ac.uk/",
     "item_re": r'<a href="(?P<link>/[^"]+)" ?[^>]*>\s*<div class="field field--name-listing-title[^"]*">(?P<title>[^<]+)</div>\s*</a>(?:(?!<article).){0,400}?<time datetime="(?P<date>[^"]+)"',
     "specialities": ["pain-management"]},
    {"id": "entuk_news", "name": "ENT UK", "kind": "html",
     "url": "https://www.entuk.org/news_and_events/news/", "base": "https://www.entuk.org/",
     "item_re": r'<h3><a href="(?P<link>/news_and_events/news/\d+/[^"]+)">(?P<title>[^<]+)</a></h3>(?:(?!<h3>).){0,600}?<p class="article_listing_date">(?P<date>[^<]+)</p>',
     "specialities": ["ent-and-head-and-neck"]},
    {"id": "anaesthesia_journal", "name": "Anaesthesia (Association of Anaesthetists)",
     "url": "https://onlinelibrary.wiley.com/feed/13652044/most-recent", "specialities": []},
    {"id": "nursing_times", "name": "Nursing Times", "url": "https://www.nursingtimes.net/feed/",
     "specialities": [], "paged": True},
    # Added 14/10/2026 (second pass, Lou: "find for the 4 now"): audiology, colorectal/GI,
    # critical care and patient handling each held two items or fewer in 31 days
    # (scripts/check_speciality_news_coverage.py). Each feed fetched 14/10/2026 with items inside
    # the last month. Rejected the same day: NDCS, ACPGBI, British Society of Gastroenterology,
    # Bowel Cancer UK, Crohn's & Colitis UK, Intensive Care Society, BACCN, National Back Exchange
    # (no feed, 404); Guts UK (feed empty); ICNARC (last item 18/04/2024); Care Home Professional,
    # Homecare Insight (403 to this user agent); Alimentary Pharmacology & Therapeutics and
    # Anaesthesia/BJA (90+ items a month of international research, would bury the UK news).
    # Faculty of Intensive Care Medicine (ficm.ac.uk/rss.xml) was added and taken out the same day: its
    # items are committee vacancies, council elections and course adverts, and two carried staff email
    # addresses, which failed verify.py's personal-contact gate.
    # Patient handling has no specialist feed anywhere found: its route is MHRA below.
    {"id": "bsa_audiology", "name": "British Society of Audiology", "url": "https://www.thebsa.org.uk/feed/",
     "specialities": ["audiology-and-hearing"]},
    {"id": "baa_audiology", "name": "British Academy of Audiology", "url": "https://www.baaudiology.org/feed/",
     "specialities": ["audiology-and-hearing"]},
    {"id": "rnid", "name": "RNID", "url": "https://rnid.org.uk/feed/",
     "specialities": ["audiology-and-hearing"]},
    {"id": "tinnitus_uk", "name": "Tinnitus UK", "url": "https://tinnitus.org.uk/feed/",
     "specialities": ["audiology-and-hearing"]},
    {"id": "int_j_audiology", "name": "International Journal of Audiology",
     "url": "https://www.tandfonline.com/feed/rss/iija20",
     "specialities": ["audiology-and-hearing"]},
    {"id": "colorectal_disease", "name": "Colorectal Disease",
     "url": "https://onlinelibrary.wiley.com/feed/14631318/most-recent",
     "specialities": ["colorectal-gi-and-endoscopy"]},
    {"id": "gasn_toc", "name": "Gastrointestinal Nursing (contents)",
     "url": "https://www.magonlinelibrary.com/action/showFeed?jc=gasn&type=etoc&feed=rss",
     "specialities": ["colorectal-gi-and-endoscopy"]},
    {"id": "liver_uk", "name": "Liver UK", "url": "https://britishlivertrust.org.uk/feed/",
     "specialities": ["colorectal-gi-and-endoscopy"]},
    {"id": "jics", "name": "Journal of the Intensive Care Society (online first)",
     "url": "https://journals.sagepub.com/action/showFeed?ui=0&mi=ehikzz&ai=2b4&jc=inc&type=axatoc&feed=rss",
     "specialities": ["critical-care"]},
    {"id": "nursing_crit_care", "name": "Nursing in Critical Care",
     "url": "https://onlinelibrary.wiley.com/feed/14785153/most-recent",
     "specialities": ["critical-care"]},
    # MHRA alerts, recalls and safety information (GOV.UK atom): keyword slice only, so each alert
    # reaches only the page its headline names. Carries the 16/09/2026 National Patient Safety Alert
    # on patient hoists and slings, which no feed had put on Patient Handling.
    {"id": "mhra_alerts", "name": "MHRA alerts and recalls", "url": "https://www.gov.uk/drug-device-alerts.atom",
     "specialities": []},
    # Added 14/10/2026 for patient handling (Lou: "find the source for patient handling too"). Both are
    # UK trade sources for the moving-and-handling and community equipment market, and both are broad
    # (THIIS also covers stairlifts, wheelchairs and travel), so keyword slice only, never a whole-feed
    # tag. Fetched 14/10/2026: THIIS 70 items in 31 days, BHTA 20. Their patient-handling hits that day:
    # the MHRA hoist alert, a Community Equipment Loan Service contract award, a community equipment
    # service tender, a tilt-in-space care chair, an under-mattress safety mat, a postural care relaunch.
    # Not added: Arjo (investor-relations feed, half in Swedish), Prism Medical UK (one post a month),
    # AT Today (last post 01/10/2025), NAEP (403), Etac, Sunrise Medical, Invacare, Winncare (no feed).
    # Added 16/12/2026 (Hub news coverage check). Each feed fetched 16/12/2026.
    # renal: UK Kidney Association, the professional body (channel title read from the
    # feed), 10 items, 5 inside 31 days, newest 11/12/2026. Whole-feed tag is safe.
    # urology: Journal of Clinical Urology, the BAUS journal (SAGE contents feed, named on
    # baus.org.uk), 52 items, 6 inside 31 days, newest 09/12/2026. baus.org.uk has no feed
    # (/feed/ and /rss.xml 404); BJUI was left out (75 papers a month, mostly international).
    # NHS England news and publications and IHEEM: keyword slice only (generalSources), so
    # only a headline naming sepsis, deterioration, Martha's Rule or decontamination routes.
    # They give sepsis-and-the-deteriorating-patient and sterile-services a primary UK
    # route: the UK Sepsis Trust feed's newest post is 14/07/2026, IDSc has no feed, and
    # neither page held an item in 31 days. Rejected 16/12/2026: bad.org.uk, ukkidney.org
    # /rss.xml, rcp.ac.uk, hssib.org.uk, nhsconfed.org, rcn.org.uk (no feed or 404);
    # BJD and CED Wiley feeds (stopped 2022); Clinical Services Journal /rss (no item dates).
    {"id": "ukkidney_assoc", "name": "UK Kidney Association", "url": "https://ukkidney.org/feed/",
     "specialities": ["renal"]},
    {"id": "jcu_urology", "name": "Journal of Clinical Urology (contents)",
     "url": "https://journals.sagepub.com/action/showFeed?ui=0&mi=ehikzz&ai=2b4&jc=uroa&type=etoc&feed=rss",
     "specialities": ["urology"]},
    {"id": "nhse_news", "name": "NHS England", "url": "https://www.england.nhs.uk/feed/",
     "specialities": []},
    {"id": "nhse_publications", "name": "NHS England publications",
     "url": "https://www.england.nhs.uk/publication/feed/", "specialities": []},
    {"id": "iheem", "name": "IHEEM", "url": "https://www.iheem.org.uk/feed/",
     "specialities": []},
    # ---- Added 16/12/2026: Hub source sweep (four research passes, every feed re-fetched
    # the same day with this script's own fetch() and parse_feed(); each held 2+ items in
    # the last 31 days, except MHRA Drug Safety Update, which is monthly). Broad sources
    # (specialities: []) are keyword-slice only and listed in generalSources. Rejected
    # feeds and per-speciality gaps: the 16/12/2026 source report.
    {"id": "mhra_news_comms", "name": "MHRA news and communications", "url": "https://www.gov.uk/search/news-and-communications.atom?organisations%5B%5D=medicines-and-healthcare-products-regulatory-agency",
     "specialities": []},
    {"id": "mhra_guidance", "name": "MHRA guidance and regulation", "url": "https://www.gov.uk/search/guidance-and-regulation.atom?organisations%5B%5D=medicines-and-healthcare-products-regulatory-agency",
     "specialities": []},
    {"id": "mhra_policy", "name": "MHRA policy papers and consultations", "url": "https://www.gov.uk/search/policy-papers-and-consultations.atom?organisations%5B%5D=medicines-and-healthcare-products-regulatory-agency",
     "specialities": []},
    {"id": "mhra_medregs_blog", "name": "MHRA MedRegs blog", "url": "https://medregs.blog.gov.uk/feed/",
     "specialities": []},
    {"id": "mhra_drug_safety_update", "name": "MHRA Drug Safety Update", "url": "https://www.gov.uk/drug-safety-update.atom",
     "specialities": ["pharmacy-and-medicines"]},
    {"id": "ema_news", "name": "European Medicines Agency news", "url": "https://www.ema.europa.eu/en/news.xml",
     "specialities": []},
    {"id": "dhsc_news", "name": "DHSC news and communications", "url": "https://www.gov.uk/search/news-and-communications.atom?organisations%5B%5D=department-of-health-and-social-care",
     "specialities": []},
    {"id": "dhsc_policy", "name": "DHSC policy papers and consultations", "url": "https://www.gov.uk/search/policy-papers-and-consultations.atom?organisations%5B%5D=department-of-health-and-social-care",
     "specialities": []},
    {"id": "dhsc_guidance", "name": "DHSC guidance and regulation", "url": "https://www.gov.uk/search/guidance-and-regulation.atom?organisations%5B%5D=department-of-health-and-social-care",
     "specialities": []},
    {"id": "dhsc_stats", "name": "DHSC research and statistics", "url": "https://www.gov.uk/search/research-and-statistics.atom?organisations%5B%5D=department-of-health-and-social-care",
     "specialities": []},
    {"id": "nhse_stats", "name": "NHS England research and statistics", "url": "https://www.gov.uk/search/research-and-statistics.atom?organisations%5B%5D=nhs-england",
     "specialities": []},
    {"id": "nhse_guidance_govuk", "name": "NHS England guidance (GOV.UK)", "url": "https://www.gov.uk/search/guidance-and-regulation.atom?organisations%5B%5D=nhs-england",
     "specialities": []},
    {"id": "nhse_blog", "name": "NHS England blog", "url": "https://www.england.nhs.uk/blog/feed/",
     "specialities": []},
    {"id": "nhs_digital_pubs", "name": "NHS England data publications (digital.nhs.uk)", "url": "https://digital.nhs.uk/feed/pubfeed.xml",
     "specialities": []},
    {"id": "ukhsa_news", "name": "UKHSA news and communications", "url": "https://www.gov.uk/search/news-and-communications.atom?organisations%5B%5D=uk-health-security-agency",
     "specialities": []},
    {"id": "ukhsa_stats", "name": "UKHSA research and statistics", "url": "https://www.gov.uk/search/research-and-statistics.atom?organisations%5B%5D=uk-health-security-agency",
     "specialities": []},
    {"id": "ukhsa_blog", "name": "UKHSA blog", "url": "https://ukhsa.blog.gov.uk/feed/",
     "specialities": []},
    {"id": "ohid_stats", "name": "OHID research and statistics", "url": "https://www.gov.uk/search/research-and-statistics.atom?organisations%5B%5D=office-for-health-improvement-and-disparities",
     "specialities": []},
    {"id": "ons_health", "name": "ONS health and social care publications", "url": "https://www.ons.gov.uk/peoplepopulationandcommunity/healthandsocialcare/publications?rss",
     "specialities": []},
    {"id": "commons_library_health", "name": "House of Commons Library: health", "url": "https://commonslibrary.parliament.uk/topic/health/feed/",
     "specialities": []},
    {"id": "post_parliament", "name": "Parliamentary Office of Science and Technology", "url": "https://post.parliament.uk/feed/",
     "specialities": []},
    {"id": "nao_health", "name": "National Audit Office: health and social care", "url": "https://www.nao.org.uk/topics/health-and-social-care/feed/",
     "specialities": []},
    {"id": "uk_nsc_blog", "name": "UK National Screening Committee blog", "url": "https://nationalscreening.blog.gov.uk/feed/",
     "specialities": []},
    {"id": "public_health_wales", "name": "Public Health Wales", "url": "https://phw.nhs.wales/rss",
     "specialities": []},
    {"id": "pha_ni", "name": "HSC Public Health Agency (NI)", "url": "https://www.publichealth.hscni.net/rss.xml",
     "specialities": []},
    {"id": "his_scotland", "name": "Healthcare Improvement Scotland", "url": "https://www.healthcareimprovementscotland.scot/feed/",
     "specialities": []},
    {"id": "patient_safety_commissioner", "name": "Patient Safety Commissioner", "url": "https://www.patientsafetycommissioner.org.uk/feed/",
     "specialities": []},
    {"id": "nmc_news", "name": "Nursing and Midwifery Council", "url": "https://www.nmc.org.uk/news/news-and-updates/news-feed/?feedFormat=rss",
     "specialities": []},
    {"id": "cma_activity", "name": "Competition and Markets Authority", "url": "https://www.gov.uk/government/organisations/competition-and-markets-authority.atom",
     "specialities": []},
    {"id": "ohe", "name": "Office of Health Economics", "url": "https://www.ohe.org/feed/",
     "specialities": []},
    {"id": "girft", "name": "GIRFT", "url": "https://gettingitrightfirsttime.co.uk/feed/",
     "specialities": []},
    {"id": "hsj_news", "name": "HSJ news", "url": "https://www.hsj.co.uk/20703.rss",
     "specialities": []},
    {"id": "health_business_uk", "name": "Health Business", "url": "https://healthbusinessuk.net/rss.xml",
     "specialities": []},
    {"id": "national_health_executive", "name": "National Health Executive", "url": "https://www.nationalhealthexecutive.com/rss.xml",
     "specialities": []},
    {"id": "integrated_care_journal", "name": "Integrated Care Journal", "url": "https://integratedcarejournal.com/feed/",
     "specialities": []},
    {"id": "healthcare_management_uk", "name": "Healthcare Management", "url": "https://healthcare-management.uk/feed/",
     "specialities": []},
    {"id": "healthcare_leader_news", "name": "Healthcare Leader News", "url": "https://healthcareleadernews.com/feed/",
     "specialities": []},
    {"id": "clinical_services_journal", "name": "Clinical Services Journal", "url": "https://www.clinicalservicesjournal.com/rss",
     "specialities": []},
    {"id": "health_estate_journal", "name": "Health Estate Journal", "url": "https://www.healthestatejournal.com/rss",
     "specialities": []},
    {"id": "building_better_healthcare", "name": "Building Better Healthcare", "url": "https://www.buildingbetterhealthcare.com/rss",
     "specialities": []},
    {"id": "pharmafile", "name": "Pharmafile", "url": "https://pharmafile.com/feed/",
     "specialities": []},
    {"id": "pharmatimes", "name": "PharmaTimes", "url": "https://www.pharmatimes.com/rss",
     "specialities": []},
    {"id": "med_tech_insights", "name": "Med-Tech Insights", "url": "https://med-techinsights.com/rss/",
     "specialities": []},
    {"id": "eoe_cph", "name": "East of England Collaborative Procurement Hub", "url": "https://www.eoecph.nhs.uk/feed/",
     "specialities": []},
    {"id": "noe_cpc", "name": "NHS North of England Commercial Procurement Collaborative", "url": "https://www.noecpc.nhs.uk/feed/",
     "specialities": []},
    {"id": "medilink_midlands", "name": "Medilink Midlands", "url": "https://www.medilinkmidlands.com/feed/",
     "specialities": []},
    {"id": "businesscloud_healthtech", "name": "BusinessCloud HealthTech", "url": "https://businesscloud.co.uk/news/category/healthtech/feed/",
     "specialities": []},
    {"id": "nursing_times_policy", "name": "Nursing Times policies and guidance", "url": "https://www.nursingtimes.net/news/policies-and-guidance/feed/",
     "specialities": []},
    {"id": "nursing_times_workforce", "name": "Nursing Times workforce", "url": "https://www.nursingtimes.net/news/workforce/feed/",
     "specialities": []},
    {"id": "oag_health", "name": "Open Access Government: health", "url": "https://www.openaccessgovernment.org/category/open-access-news/health-social-care-news/feed/",
     "specialities": []},
    {"id": "bjhcm_toc", "name": "British Journal of Healthcare Management (contents)", "url": "https://www.magonlinelibrary.com/action/showFeed?jc=bjhc&type=etoc&feed=rss",
     "specialities": []},
    {"id": "independent_nurse", "name": "Independent Nurse (contents)", "url": "https://www.magonlinelibrary.com/action/showFeed?jc=indn&type=etoc&feed=rss",
     "specialities": []},
    {"id": "bjcn_toc", "name": "British Journal of Community Nursing (contents)", "url": "https://www.magonlinelibrary.com/action/showFeed?jc=bjcn&type=etoc&feed=rss",
     "specialities": []},
    {"id": "bmj_quality_safety", "name": "BMJ Quality & Safety", "url": "https://qualitysafety.bmj.com/rss/current.xml",
     "specialities": []},
    {"id": "hin_south_london", "name": "Health Innovation Network", "url": "https://healthinnovationnetwork.com/feed/",
     "specialities": []},
    {"id": "hin_kss", "name": "Health Innovation Kent Surrey Sussex", "url": "https://healthinnovation-kss.com/feed/",
     "specialities": []},
    {"id": "hin_manchester", "name": "Health Innovation Manchester", "url": "https://healthinnovationmanchester.com/feed/",
     "specialities": []},
    {"id": "uclpartners", "name": "UCLPartners", "url": "https://uclpartners.com/feed/",
     "specialities": []},
    {"id": "nhs_innovation_accelerator", "name": "NHS Innovation Accelerator", "url": "https://nhsaccelerator.com/feed/",
     "specialities": []},
    {"id": "nr_times", "name": "Neuro Rehab Times", "url": "https://www.nrtimes.co.uk/feed/",
     "specialities": []},
    {"id": "hospital_healthcare_europe", "name": "Hospital Healthcare Europe", "url": "https://www.hospitalhealthcare.com/feed/",
     "specialities": []},
    {"id": "emj_online_first", "name": "Emergency Medicine Journal (online first)", "url": "https://emj.bmj.com/rss/ahead.xml",
     "specialities": []},
    {"id": "ukhsa_guidance", "name": "UKHSA guidance and regulation", "url": "https://www.gov.uk/search/guidance-and-regulation.atom?organisations%5B%5D=uk-health-security-agency",
     "specialities": []},
    {"id": "sepsis_research", "name": "Sepsis Research FEAT", "url": "https://sepsisresearch.org.uk/feed/",
     "specialities": ["sepsis-and-the-deteriorating-patient"]},
    {"id": "acute_med_journal", "name": "Acute Medicine Journal", "url": "https://www.acutemedjournal.co.uk/feed/",
     "specialities": []},
    {"id": "resus_council_uk", "name": "Resuscitation Council UK", "url": "https://www.resus.org.uk/rss.xml",
     "specialities": ["emergency-and-urgent-care"]},
    {"id": "bad_patient_hub", "name": "British Association of Dermatologists patient hub", "url": "https://www.skinhealthinfo.org.uk/feed/",
     "specialities": ["dermatology"]},
    {"id": "bjd_advance", "name": "British Journal of Dermatology (advance access)", "url": "https://academic.oup.com/rss/site_6497/advanceAccess_4139.xml",
     "specialities": ["dermatology"]},
    {"id": "ced_advance", "name": "Clinical and Experimental Dermatology (advance access)", "url": "https://academic.oup.com/rss/site_6499/advanceAccess_4140.xml",
     "specialities": ["dermatology"]},
    {"id": "shd_advance", "name": "Skin Health and Disease (advance access)", "url": "https://academic.oup.com/rss/site_6667/advanceAccess_4199.xml",
     "specialities": ["dermatology"]},
    {"id": "jhnd", "name": "Journal of Human Nutrition and Dietetics", "url": "https://onlinelibrary.wiley.com/feed/1365277x/most-recent",
     "specialities": ["nutrition-and-dietetics"]},
    {"id": "nutrition_bulletin", "name": "Nutrition Bulletin", "url": "https://onlinelibrary.wiley.com/feed/14673010/most-recent",
     "specialities": ["nutrition-and-dietetics"]},
    {"id": "nutrition2me", "name": "Complete Nutrition (nutrition2me)", "url": "https://www.nutrition2me.com/feed/",
     "specialities": ["nutrition-and-dietetics"]},
    {"id": "journal_kidney_care", "name": "Journal of Kidney Care (contents)", "url": "https://www.magonlinelibrary.com/action/showFeed?jc=jokc&type=etoc&feed=rss",
     "specialities": ["renal"]},
    {"id": "bjui_compass", "name": "BJUI Compass", "url": "https://bjui-journals.onlinelibrary.wiley.com/feed/26884526/most-recent",
     "specialities": ["urology"]},
    {"id": "kidney_cancer_uk", "name": "Kidney Cancer UK", "url": "https://www.kcuk.org.uk/feed/",
     "specialities": ["urology"]},
    {"id": "ia_ileostomy", "name": "Ileostomy & Internal Pouch Association", "url": "https://iasupport.org/feed/",
     "specialities": ["continence-bladder-and-bowel"]},
    {"id": "bladder_bowel_community", "name": "Bladder & Bowel Community", "url": "https://www.bladderandbowel.org/feed/",
     "specialities": ["continence-bladder-and-bowel"]},
    {"id": "endometriosis_uk", "name": "Endometriosis UK", "url": "https://www.endometriosis-uk.org/rss.xml",
     "specialities": ["gynaecology-and-womens-health"]},
    {"id": "tog_rcog", "name": "The Obstetrician & Gynaecologist", "url": "https://obgyn.onlinelibrary.wiley.com/feed/17444667/most-recent",
     "specialities": ["gynaecology-and-womens-health"]},
    {"id": "bmj_srh", "name": "BMJ Sexual & Reproductive Health (online first)", "url": "https://srh.bmj.com/rss/ahead.xml",
     "specialities": ["gynaecology-and-womens-health"]},
    {"id": "mental_elf", "name": "National Elf Service: mental health", "url": "https://www.nationalelfservice.net/mental-health/feed/",
     "specialities": ["mental-health"]},
    {"id": "centre_mental_health", "name": "Centre for Mental Health", "url": "https://www.centreformentalhealth.org.uk/feed/",
     "specialities": ["mental-health"]},
    {"id": "bjmhn", "name": "British Journal of Mental Health Nursing (contents)", "url": "https://www.magonlinelibrary.com/action/showFeed?jc=bjmh&type=etoc&feed=rss",
     "specialities": ["mental-health"]},
    {"id": "bmj_spcare", "name": "BMJ Supportive & Palliative Care (online first)", "url": "https://spcare.bmj.com/rss/ahead.xml",
     "specialities": ["palliative-and-end-of-life-care"]},
    {"id": "together_short_lives", "name": "Together for Short Lives", "url": "https://www.togetherforshortlives.org.uk/feed/",
     "specialities": ["palliative-and-end-of-life-care"]},
    {"id": "frontline_gastro", "name": "Frontline Gastroenterology", "url": "https://fg.bmj.com/rss/current.xml",
     "specialities": ["colorectal-gi-and-endoscopy"]},
    {"id": "guts_uk", "name": "Guts UK", "url": "https://gutscharity.org.uk/feed/",
     "specialities": ["colorectal-gi-and-endoscopy"]},
    {"id": "bowel_research_uk", "name": "Bowel Research UK", "url": "https://www.bowelresearchuk.org/feed/",
     "specialities": ["colorectal-gi-and-endoscopy"]},
    {"id": "lymphoma_action", "name": "Lymphoma Action", "url": "https://lymphoma-action.org.uk/rss.xml",
     "specialities": ["haematology-and-patient-blood-management"]},
    {"id": "bihima", "name": "BIHIMA", "url": "https://www.bihima.com/feed/",
     "specialities": ["audiology-and-hearing"]},
    {"id": "jip", "name": "Journal of Infection Prevention (contents)", "url": "https://journals.sagepub.com/action/showFeed?ui=0&mi=ehikzz&ai=2b4&jc=bjib&type=etoc&feed=rss",
     "specialities": ["infection-prevention-and-control"]},
    {"id": "jhi", "name": "Journal of Hospital Infection (in press)", "url": "https://www.journalofhospitalinfection.com/inpress.rss",
     "specialities": ["infection-prevention-and-control"]},
    {"id": "jac_amr", "name": "JAC-Antimicrobial Resistance (advance access)", "url": "https://academic.oup.com/rss/site_6222/advanceAccess_4034.xml",
     "specialities": ["infection-prevention-and-control"]},
    {"id": "jpras_open", "name": "JPRAS Open", "url": "https://www.jprasopen.com/current.rss",
     "specialities": ["plastics-burns-and-reconstruction"]},
    {"id": "obesity_health_alliance", "name": "Obesity Health Alliance", "url": "https://obesityhealthalliance.org.uk/feed/",
     "specialities": ["obesity-and-weight-management"]},
    {"id": "bariatric_news", "name": "Bariatric News", "url": "https://www.bariatricnews.net/blog-feed.xml",
     "specialities": ["obesity-and-weight-management"]},
    {"id": "clinical_obesity", "name": "Clinical Obesity", "url": "https://onlinelibrary.wiley.com/feed/17588111/most-recent",
     "specialities": ["obesity-and-weight-management"]},
    {"id": "bhrs", "name": "British Heart Rhythm Society", "url": "https://bhrs.com/feed/",
     "specialities": ["cardiology-and-cardiac-surgery"]},
    {"id": "heart_bmj", "name": "Heart", "url": "https://heart.bmj.com/rss/current.xml",
     "specialities": ["cardiology-and-cardiac-surgery"]},
    {"id": "bjcardio", "name": "British Journal of Cardiology", "url": "https://bjcardio.co.uk/feed/",
     "specialities": ["cardiology-and-cardiac-surgery"]},
    {"id": "jvsgbi", "name": "Journal of Vascular Societies GB and Ireland", "url": "https://jvsgbi.com/feed/",
     "specialities": ["vascular-surgery-and-pad"]},
    {"id": "clinical_radiology", "name": "Clinical Radiology", "url": "https://www.clinicalradiologyonline.net/current.rss",
     "specialities": ["radiology-and-imaging"]},
    {"id": "radiography_journal", "name": "Radiography", "url": "https://www.radiographyonline.com/current.rss",
     "specialities": ["radiology-and-imaging"]},
    {"id": "axrem", "name": "AXREM", "url": "https://www.axrem.org.uk/feed/",
     "specialities": ["radiology-and-imaging"]},
    {"id": "ultrasound_bmus", "name": "Ultrasound (BMUS journal)", "url": "https://journals.sagepub.com/action/showFeed?ui=0&mi=ehikzz&ai=2b4&jc=ulta&type=etoc&feed=rss",
     "specialities": ["radiology-and-imaging"]},
    {"id": "shoulder_elbow", "name": "Shoulder & Elbow", "url": "https://journals.sagepub.com/action/showFeed?ui=0&mi=ehikzz&ai=2b4&jc=sela&type=etoc&feed=rss",
     "specialities": ["orthopaedics-and-trauma"]},
    {"id": "rcs_annals", "name": "Annals of the Royal College of Surgeons of England", "url": "https://publishing.rcseng.ac.uk/action/showFeed?type=etoc&feed=rss&jc=ann",
     "specialities": ["theatres-and-surgical"]},
    {"id": "bja_education", "name": "BJA Education", "url": "https://www.bjaed.org/current.rss",
     "specialities": ["theatres-and-surgical"]},
    {"id": "wounds_international", "name": "Wounds International", "url": "https://woundsinternational.com/feed/",
     "specialities": ["tissue-viability-and-wound-care"]},
    {"id": "trend_diabetes", "name": "Trend Diabetes", "url": "https://trenddiabetes.online/feed/",
     "specialities": ["diabetes-and-endocrinology"]},
    {"id": "diabetic_medicine", "name": "Diabetic Medicine", "url": "https://onlinelibrary.wiley.com/feed/14645491/most-recent",
     "specialities": ["diabetes-and-endocrinology"]},
    {"id": "clinical_endocrinology", "name": "Clinical Endocrinology", "url": "https://onlinelibrary.wiley.com/feed/13652265/most-recent",
     "specialities": ["diabetes-and-endocrinology"]},
    {"id": "thorax", "name": "Thorax", "url": "https://thorax.bmj.com/rss/current.xml",
     "specialities": ["respiratory"]},
    {"id": "respiratory_futures", "name": "Respiratory Futures", "url": "https://www.respiratoryfutures.org.uk/rss",
     "specialities": ["respiratory"]},
    {"id": "npj_pcrm", "name": "npj Primary Care Respiratory Medicine", "url": "https://www.nature.com/npjpcrm.rss",
     "specialities": ["respiratory"]},
    {"id": "jnnp", "name": "Journal of Neurology, Neurosurgery & Psychiatry", "url": "https://jnnp.bmj.com/rss/current.xml",
     "specialities": ["neurology-and-neurosurgery"]},
    {"id": "bjns", "name": "British Journal of Neurosurgery", "url": "https://www.tandfonline.com/feed/rss/ibjn20",
     "specialities": ["neurology-and-neurosurgery"]},
    {"id": "epilepsy_action", "name": "Epilepsy Action", "url": "https://www.epilepsy.org.uk/feed",
     "specialities": ["neurology-and-neurosurgery"]},
    {"id": "brain_tumour_charity", "name": "The Brain Tumour Charity", "url": "https://www.thebraintumourcharity.org/feed/",
     "specialities": ["neurology-and-neurosurgery"]},
    {"id": "cruk_news", "name": "Cancer Research UK news", "url": "https://news.cancerresearchuk.org/feed/",
     "specialities": ["oncology-and-sact"]},
    {"id": "clinical_oncology", "name": "Clinical Oncology", "url": "https://www.clinicaloncologyonline.net/current.rss",
     "specialities": ["oncology-and-sact"]},
    {"id": "pancreatic_cancer_uk", "name": "Pancreatic Cancer UK", "url": "https://www.pancreaticcancer.org.uk/feed/",
     "specialities": ["oncology-and-sact"]},
    {"id": "eye_rcophth", "name": "Eye (RCOphth journal)", "url": "https://www.nature.com/eye.rss",
     "specialities": ["ophthalmology"]},
    {"id": "bjo", "name": "British Journal of Ophthalmology", "url": "https://bjo.bmj.com/rss/current.xml",
     "specialities": ["ophthalmology"]},
    {"id": "locsu", "name": "LOCSU", "url": "https://www.locsu.co.uk/feed/",
     "specialities": ["ophthalmology"]},
    {"id": "rcm", "name": "Royal College of Midwives", "url": "https://rcm.org.uk/feed/",
     "specialities": ["maternity-and-neonatal"]},
    {"id": "adc_fn", "name": "Archives of Disease in Childhood: Fetal and Neonatal", "url": "https://fn.bmj.com/rss/current.xml",
     "specialities": ["maternity-and-neonatal"]},
    {"id": "npeu", "name": "National Perinatal Epidemiology Unit", "url": "https://www.npeu.ox.ac.uk/news?format=feed&type=rss",
     "specialities": ["maternity-and-neonatal"]},
    {"id": "rcpch", "name": "Royal College of Paediatrics and Child Health", "url": "https://www.rcpch.ac.uk/rss.xml",
     "specialities": ["paediatrics"]},
    {"id": "adc", "name": "Archives of Disease in Childhood", "url": "https://adc.bmj.com/rss/current.xml",
     "specialities": ["paediatrics"]},
    {"id": "dftb", "name": "Don't Forget the Bubbles", "url": "https://dontforgetthebubbles.com/feed/",
     "specialities": ["paediatrics"]},
    {"id": "emj", "name": "Emergency Medicine Journal", "url": "https://emj.bmj.com/rss/current.xml",
     "specialities": ["emergency-and-urgent-care"]},
    {"id": "aace", "name": "Association of Ambulance Chief Executives", "url": "https://aace.org.uk/feed/",
     "specialities": ["emergency-and-urgent-care"]},
    {"id": "st_emlyns", "name": "St Emlyn's", "url": "https://www.stemlynsblog.org/feed/",
     "specialities": ["emergency-and-urgent-care"]},
    {"id": "care_england", "name": "Care England", "url": "https://careengland.org.uk/feed/",
     "specialities": ["frailty-and-older-people"]},
    {"id": "care_management_matters", "name": "Care Management Matters", "url": "https://www.caremanagementmatters.co.uk/feed/",
     "specialities": ["frailty-and-older-people"]},
    {"id": "dementia_community", "name": "Journal of Dementia Care", "url": "https://journalofdementiacare.co.uk/feed",
     "specialities": ["frailty-and-older-people"]},
    {"id": "rcgp", "name": "Royal College of General Practitioners", "url": "https://www.rcgp.org.uk/rss",
     "specialities": ["primary-care-and-general-practice"]},
    {"id": "management_in_practice", "name": "Management in Practice", "url": "https://managementinpractice.com/feed/",
     "specialities": ["primary-care-and-general-practice"]},
    {"id": "pulse_pcn", "name": "Pulse PCN", "url": "https://www.pulsepcn.co.uk/feed/",
     "specialities": ["primary-care-and-general-practice"]},
    {"id": "pharmaceutical_journal", "name": "The Pharmaceutical Journal", "url": "https://pharmaceutical-journal.com/article/news/feed",
     "specialities": ["pharmacy-and-medicines"]},
    {"id": "chemist_druggist", "name": "Chemist+Druggist", "url": "https://chemistanddruggist.co.uk/arc/outboundfeeds/rss/",
     "specialities": ["pharmacy-and-medicines"]},
    {"id": "pharmacy_business", "name": "Pharmacy Business", "url": "https://www.pharmacy.biz/feeds/feed.rss",
     "specialities": ["pharmacy-and-medicines"]},
    {"id": "community_pharmacy_england", "name": "Community Pharmacy England", "url": "https://cpe.org.uk/our-news/feed/",
     "specialities": ["pharmacy-and-medicines"]},
    {"id": "hospital_pharmacy_europe", "name": "Hospital Pharmacy Europe", "url": "https://hospitalpharmacyeurope.com/feed/",
     "specialities": ["pharmacy-and-medicines"]},
    {"id": "gphc", "name": "General Pharmaceutical Council", "url": "https://www.pharmacyregulation.org/rss",
     "specialities": ["pharmacy-and-medicines"]},
    {"id": "jprp_toc", "name": "Journal of Prescribing Practice (contents)", "url": "https://www.magonlinelibrary.com/action/showFeed?jc=jprp&type=etoc&feed=rss",
     "specialities": ["pharmacy-and-medicines"]},
    {"id": "pathology_in_practice", "name": "Pathology in Practice", "url": "https://www.pathologyinpractice.com/rss",
     "specialities": ["pathology-and-laboratory-medicine"]},
    {"id": "jcp", "name": "Journal of Clinical Pathology", "url": "https://jcp.bmj.com/rss/current.xml",
     "specialities": ["pathology-and-laboratory-medicine"]},
    {"id": "health_tech_digital", "name": "Digital Health Technology News UK", "url": "https://healthtechdigital.com/feed/",
     "specialities": ["digital-and-medical-it"]},
    {"id": "digital_health_blog_govuk", "name": "GOV.UK Digital health and social care blog", "url": "https://digitalhealth.blog.gov.uk/feed/",
     "specialities": ["digital-and-medical-it"]},
    {"id": "national_data_guardian", "name": "National Data Guardian", "url": "https://www.gov.uk/government/organisations/national-data-guardian.atom",
     "specialities": ["digital-and-medical-it"]},
    {"id": "bmj_informatics", "name": "BMJ Health & Care Informatics", "url": "https://informatics.bmj.com/rss/current.xml",
     "specialities": ["digital-and-medical-it"]},
    {"id": "rcot", "name": "Royal College of Occupational Therapists", "url": "https://www.rcot.co.uk/rss.xml",
     "specialities": ["rehabilitation-prosthetics-and-orthotics"]},
    {"id": "physiotherapy_journal", "name": "Physiotherapy", "url": "https://www.physiotherapyjournal.com/current.rss",
     "specialities": ["rehabilitation-prosthetics-and-orthotics"]},
    {"id": "clinical_rehabilitation", "name": "Clinical Rehabilitation", "url": "https://journals.sagepub.com/action/showFeed?ui=0&mi=ehikzz&ai=2b4&jc=crea&type=etoc&feed=rss",
     "specialities": ["rehabilitation-prosthetics-and-orthotics"]},
    {"id": "rcslt", "name": "RCSLT", "url": "https://www.rcslt.org/feed/",
     "specialities": ["rehabilitation-prosthetics-and-orthotics"]},
    {"id": "thiis", "name": "THIIS Magazine", "url": "https://www.thiis.co.uk/feed/",
     "specialities": [], "paged": True},
    {"id": "bhta", "name": "British Healthcare Trades Association", "url": "https://www.bhta.com/feed/",
     "specialities": [], "paged": True},
]


def log(msg):
    print(msg, file=sys.stderr)


SUMMARY_MAX = 320
JOB_TITLE = re.compile(r"^\s*(job advert|vacancy)\b", re.I)


def clip_summary(s, limit=SUMMARY_MAX, published_by=None):
    """Clip, then deal with any named person's email in what is left.

    With published_by (the feed's own name: the organisation that published the
    post), an email stays and the summary ends with that attribution and the
    data protection statement; without it, the email is withheld. Clipping
    first means the note is never cut off and never names an email the clip
    already dropped."""
    if not published_by:
        return _clip(redact_text(s or ""), limit)
    return redact_text(_clip(s, limit), published_by=published_by)


def _clip(s, limit=SUMMARY_MAX):
    """Shorten a summary without cutting a word in half.

    Until 24/09/2026 every summary was sliced at a flat 220 characters, so most
    ended mid-word ("...cardiopulmonary support w") on My Hub and the
    speciality pages. Now: drop WordPress's "The post X appeared first on Y"
    footer and any trailing [...], keep the text whole if it fits, else end on
    the last full sentence, else on the last whole word plus an ellipsis.
    Several feeds hand over an excerpt already cut mid-word, under the limit,
    so a summary with no closing punctuation is tidied whatever its length."""
    s = re.sub(r"\s*The post .{0,200}? appeared first on .*$", "", s or "", flags=re.I | re.S)
    s = re.sub(r"\s*(\[(…|\.\.\.)\]|\[\s*\]|…)\s*$", "", s).strip()
    if len(s) <= limit and (not s or re.search(r"[.!?\u201d\"\u2019')\]]$", s)):
        return s
    # Too long, or the feed itself already cut it off mid-sentence.
    head = s[:limit]
    dot = max(head.rfind(". "), head.rfind("? "), head.rfind("! "))
    if dot >= 80:
        return head[:dot + 1]
    sp = head.rfind(" ")
    return (head[:sp] if sp > 40 else head).rstrip(" ,;:–-") + "…"


def is_job(title):
    """A job advert that rides in on a society feed (BAPO: "Job Advert –
    Employer – Role"). Tagged kind="job" so the pages show it as a job, not
    news; Lou, 24/09/2026."""
    return bool(JOB_TITLE.search(title or ""))


def strip_tags(s):
    s = re.sub(r"<[^>]+>", " ", s or "")
    s = html.unescape(s)
    return re.sub(r"\s+", " ", s).strip()


def parse_pubdate(raw):
    if not raw:
        return None
    raw = raw.strip()
    try:
        dt = email.utils.parsedate_to_datetime(raw)
        if dt.tzinfo is None:
            dt = dt.replace(tzinfo=datetime.timezone.utc)
        return dt.astimezone(datetime.timezone.utc)
    except (TypeError, ValueError):
        pass
    try:
        # Any ISO 8601 form, including the fractional seconds and "Z" that
        # stored items and the handoff can carry.
        dt = datetime.datetime.fromisoformat(raw.replace("Z", "+00:00"))
        if dt.tzinfo is None:
            dt = dt.replace(tzinfo=datetime.timezone.utc)
        return dt.astimezone(datetime.timezone.utc)
    except ValueError:
        pass
    for fmt in ("%Y-%m-%dT%H:%M:%S%z", "%Y-%m-%d"):
        try:
            dt = datetime.datetime.strptime(raw, fmt)
            if dt.tzinfo is None:
                dt = dt.replace(tzinfo=datetime.timezone.utc)
            return dt.astimezone(datetime.timezone.utc)
        except ValueError:
            continue
    return None


def fetch(url):
    req = urllib.request.Request(url, headers={"User-Agent": UA, "Accept": "application/rss+xml, text/xml, */*"})
    with urllib.request.urlopen(req, timeout=FETCH_TIMEOUT) as r:
        return r.read()


def _local(tag):
    """Strip a {namespace}tag down to its bare local name. RSS 1.0/RDF feeds
    (e.g. the magonlinelibrary.com journal TOCs) declare xmlns="...rss/1.0/"
    as the DEFAULT namespace, which puts every element — <item>, <title>,
    <link> — inside that namespace. A plain './/item' search finds nothing
    against that, silently, which is exactly what happened here: those nine
    feeds all came back "0 items" on the first pass despite fetching fine.
    Matching by local name instead works uniformly across RSS 2.0 (no
    namespace), RSS 1.0/RDF (default namespace) and Atom (its own namespace),
    without needing to special-case any of them."""
    return tag.rsplit("}", 1)[-1]


def _child_text(el, *names):
    """First matching child's text, by local name, trying each name in order."""
    for child in el:
        if _local(child.tag) in names:
            return (child.text or "").strip()
    return ""


def parse_feed(raw_bytes, source_name):
    """Parses RSS 2.0, RSS 1.0/RDF, or Atom — whichever the feed turns out to
    be, matched by local element name so the default-namespace RDF case
    doesn't silently return nothing. Returns a list of
    {title, link, published, summary}, published as a UTC ISO string or None."""
    items = []
    try:
        # lstrip: some feeds (AXREM, The Pharmacist, the PDA) send blank lines
        # before the XML declaration, which a strict parse rejects (16/12/2026).
        root = ET.fromstring(raw_bytes.lstrip())
    except ET.ParseError as e:
        log("  PARSE ERROR (%s): %s" % (source_name, e))
        return items

    # RSS 2.0 and RSS 1.0/RDF both use <item>; Atom uses <entry>.
    for it in root.iter():
        tag = _local(it.tag)
        if tag == "item":
            title = strip_tags(_child_text(it, "title"))
            link = _child_text(it, "link")
            # "date" catches dc:date; "updated" catches a10:updated, the only
            # date Clinical Services Journal and Health Estate Journal carry
            # on their RSS items (16/12/2026).
            pub = _child_text(it, "pubDate", "date", "updated")
            dt = parse_pubdate(pub)
            summary = strip_tags(_child_text(it, "description", "summary"))
            if title and link:
                items.append({"title": title, "link": link,
                              "published": dt.isoformat() if dt else None, "summary": clip_summary(summary, published_by=source_name)})
        elif tag == "entry":
            title = strip_tags(_child_text(it, "title"))
            link = ""
            for child in it:
                if _local(child.tag) == "link":
                    link = child.get("href") or (child.text or "").strip()
                    break
            pub = _child_text(it, "updated", "published")
            dt = parse_pubdate(pub)
            summary = strip_tags(_child_text(it, "summary", "content"))
            if title and link:
                items.append({"title": title, "link": link,
                          "published": dt.isoformat() if dt else None, "summary": clip_summary(summary, published_by=source_name)})
    return items


def pipeline_entry(row):
    """One cloud-pipeline row -> this script's own item shape.

    The two sides name the same things differently (url/link, date/published)
    and the renderer only understands this side's names. `verified` and
    `opportunity` are additions, not renames: they carry WHY the item is on the
    page, which is what app/speciality-news.js badges and labels on."""
    return {
        "title": row.get("title", ""),
        "link": row.get("url", ""),
        "published": row.get("date") or None,
        "summary": clip_summary(row.get("summary") or ""),
        "source": LIVE_DESK_LABEL if row.get("matched_on") else PIPELINE_LABEL,
        "verified": not row.get("matched_on"),
        "opportunity": bool(row.get("opportunity")),
    }


class PipelineIntel(dict):
    """{slug: [entry, ...]} from a fetch that actually succeeded.

    A plain {} means "no token, fetch failed, or the body was wrong", and says
    nothing about which slugs are empty. A PipelineIntel, even an empty one,
    means the handoff was read and is authoritative for every slug it does NOT
    list: build() may then rewrite a pipeline-only file to empty. Added
    25/09/2026, see "PIPELINE-ONLY FILES" in build()."""
    ok = True


def fetch_pipeline_intel(token=None):
    """Fetch the cloud-pipeline handoff. Returns {slug: [entry, ...]}.

    Returns {} — never raises — when there is no token, the fetch fails, or the
    body is not the document we expect. A speciality page losing its merged
    rows for a day is a bad day; this repo's daily build failing outright, and
    every page's trade-press band going stale with it, is a worse one."""
    token = token if token is not None else os.environ.get(PIPELINE_TOKEN_ENV, "")
    if not token:
        log("pipeline intel: no %s in the environment — trade press only this run. "
            "(Expected locally; in CI it means the secret is missing.)" % PIPELINE_TOKEN_ENV)
        return {}

    req = urllib.request.Request(PIPELINE_INTEL_URL, headers={
        "User-Agent": UA,
        "Accept": "application/vnd.github.raw",
        "Authorization": "Bearer %s" % token,
        "X-GitHub-Api-Version": "2022-11-28",
    })
    try:
        with urllib.request.urlopen(req, timeout=FETCH_TIMEOUT) as r:
            doc = json.loads(r.read().decode("utf-8"))
    except (urllib.error.URLError, urllib.error.HTTPError, TimeoutError, OSError,
            ValueError) as e:
        log("pipeline intel: FETCH FAILED (%s) — trade press only this run. Merged "
            "items will be absent from every page until the next successful run." % e)
        return {}

    data = doc.get("specialities") if isinstance(doc, dict) else None
    if not isinstance(data, dict):
        log("pipeline intel: unexpected document shape — no 'specialities' object. "
            "Trade press only this run.")
        return {}

    out = PipelineIntel()
    for slug, rows in data.items():
        if not isinstance(rows, list):
            continue
        entries = [pipeline_entry(r) for r in rows if isinstance(r, dict)]
        entries = [e for e in entries if e["title"] and e["link"]]
        if entries:
            out[slug] = entries
    log("pipeline intel: %d row(s) across %d speciality page(s)"
        % (sum(len(v) for v in out.values()), len(out)))
    return out


def _story_key(it):
    return re.sub(r"[^a-z0-9]+", " ", (it.get("title") or "").lower()).strip()


def read_previous(slug):
    """The items in the file this run is about to replace, or [] if none."""
    path = os.path.join(OUT_DIR, "%s.json" % slug)
    try:
        with open(path, encoding="utf-8") as fh:
            doc = json.load(fh)
    except (OSError, ValueError):
        return []
    items = doc.get("items") if isinstance(doc, dict) else None
    return [i for i in (items or []) if isinstance(i, dict)]


def link_gone(url):
    """True only when the page answers 404 or 410.

    A carried story is no longer vouched for by any feed, so its link is
    re-checked before it goes back on a page (radiology-and-imaging.json's
    dead Yahoo link is exactly what carrying forward would otherwise keep
    alive). Anything short of a definite "gone" keeps the row: a timeout, a
    403 bot wall or a Wordfence 503 says nothing about the article.
    One check per link per run: the same story can sit in several files."""
    if url not in _GONE:
        req = urllib.request.Request(url, headers={"User-Agent": UA})
        try:
            with urllib.request.urlopen(req, timeout=LINK_TIMEOUT):
                _GONE[url] = False
        except urllib.error.HTTPError as e:
            _GONE[url] = e.code in (404, 410)
        except Exception:
            _GONE[url] = False
    return _GONE[url]


_GONE = {}
LINK_TIMEOUT = 8


def carry_forward(fresh, previous, cutoff, check=None):
    """Fresh items plus every previous item still inside the window.

    See "A ROLLING MONTH" in the docstring. A previous item is carried only if
    it is dated, inside the window, and this run did not already bring the
    same link or the same headline. Fresh copies win, so a corrected title or
    summary replaces the old one."""
    out = list(fresh)
    seen_links = {i.get("link") for i in fresh if i.get("link")}
    seen_titles = {_story_key(i) for i in fresh if _story_key(i)}
    for it in previous:
        if not it.get("title") or not it.get("link"):
            continue
        dt = parse_pubdate(it.get("published")) if it.get("published") else None
        if dt is None or dt < cutoff:
            continue
        if it["link"] in seen_links or _story_key(it) in seen_titles:
            continue
        if check and check(it["link"]):
            log("  dropped carried item, link gone: %s" % it["link"])
            continue
        seen_links.add(it["link"])
        seen_titles.add(_story_key(it))
        out.append(it)
    return out



# --- keyword slice ------------------------------------------------------------

def _wrap(pattern):
    # Whole words only: a hyphen counts as part of a word, so "burns" never
    # matches inside "Burnham" and "falls" never matches "pitfalls".
    return re.compile(r"(?<![\w-])(?:%s)(?![\w-])" % pattern, re.I)


def load_keyword_rules(path=None):
    """Read and compile scripts/speciality-news-rules.json.

    Returns {"general": set(source ids), "deny": [re], "denyWhole": [re],
    "rules": {slug: {"include": [(pattern, re)], "exclude": [re]}}}. A missing
    or unreadable file returns None and the slice is skipped with a loud log
    line: the tagged feeds must still publish."""
    path = path or RULES_PATH
    try:
        with open(path, encoding="utf-8") as fh:
            doc = json.load(fh)
    except (OSError, ValueError) as e:
        log("keyword rules: UNREADABLE (%s) — keyword slice skipped this run" % e)
        return None
    rules = {}
    for slug, r in (doc.get("rules") or {}).items():
        rules[slug] = {
            "include": [(p, _wrap(p)) for p in r.get("include", [])],
            "exclude": [_wrap(p) for p in r.get("exclude", [])],
        }
    return {
        "general": set(doc.get("generalSources") or []),
        "deny": [_wrap(p) for p in doc.get("denyTitle", [])],
        "denyWhole": [re.compile(p, re.I) for p in doc.get("denyTitleWhole", [])],
        "rules": rules,
    }


def denied(title, compiled):
    """True when a headline is a routine publication, whatever its topic."""
    t = (title or "").strip()
    if any(rx.search(t) for rx in compiled["denyWhole"]):
        return True
    return any(rx.search(t) for rx in compiled["deny"])


def keyword_matches(item, compiled):
    """[(slug, [matched text, ...]), ...] for every rule the HEADLINE matches.

    Include patterns are tested on the title only. Exclude patterns are tested
    on title and summary together, so the summary can only ever remove."""
    title = item.get("title") or ""
    if not title or denied(title, compiled) or is_job(title):
        return []
    both = title + " " + (item.get("summary") or "")
    out = []
    for slug, rule in compiled["rules"].items():
        hits = []
        for _pat, rx in rule["include"]:
            m = rx.search(title)
            if m and m.group(0) not in hits:
                hits.append(m.group(0))
        if not hits:
            continue
        if any(rx.search(both) for rx in rule["exclude"]):
            continue
        out.append((slug, hits))
    return out


def _dedupe_key(it):
    link = (it.get("link") or "").split("#", 1)[0].split("?", 1)[0].rstrip("/").lower()
    return link, re.sub(r"\W+", " ", (it.get("title") or "").lower()).strip()


def _sort_key(it):
    dt = parse_pubdate(it["published"]) if it.get("published") else None
    return dt or datetime.datetime.min.replace(tzinfo=datetime.timezone.utc)


def combine(primary, keyword, cap=None, slots=None):
    """Final list for one page: tagged + merged items (primary) with the
    keyword slice added on top, deduplicated, capped.

    primary keeps the long-standing order (newest first, opportunities first)
    and never loses an opportunity. keyword items take at most `slots` places
    unless primary cannot fill the page, in which case they take the rest."""
    cap = ITEMS_PER_SPECIALITY if cap is None else cap
    slots = KEYWORD_SLOTS if slots is None else slots
    primary = sorted(primary, key=_sort_key, reverse=True)
    primary.sort(key=lambda it: 0 if it.get("opportunity") else 1)

    seen = set()
    for it in primary:
        seen.update(k for k in _dedupe_key(it) if k)
    kw = []
    for it in sorted(keyword, key=_sort_key, reverse=True):
        keys = [k for k in _dedupe_key(it) if k]
        if any(k in seen for k in keys):
            continue
        seen.update(keys)
        kw.append(it)

    opps = sum(1 for it in primary if it.get("opportunity"))
    kw_take = min(len(kw), max(slots, cap - len(primary)))
    primary_take = max(cap - kw_take, min(opps, cap))
    kw_take = max(0, min(kw_take, cap - primary_take))
    out = primary[:primary_take] + kw[:kw_take]
    out.sort(key=_sort_key, reverse=True)
    out.sort(key=lambda it: 0 if it.get("opportunity") else 1)
    return out[:cap]


# ---------------------------------------------------------------- non-RSS kinds
# Added 16/12/2026 (Lou, via the Hub news coverage check: "find news for the
# pages still empty or thin; plain RSS is used up, go wider"). Two kinds:
#
#   kind "ocds": Contracts Finder's OCDS search, every notice published inside
#     MAX_AGE_DAYS, walked by links.next. Only notices whose BUYER is a health
#     body (HEALTH_BUYER) and whose main CPV is not construction, vehicles,
#     food, design or waste (OCDS_SKIP_CPV) are kept, one per ocid (the newest
#     release). Fetched 16/12/2026: 2,882 notices in 31 days, 237 from health
#     buyers; routed by headline that day to critical care (Hamilton ventilators
#     for ICU, Hull), pain (pain clinic generator, West Suffolk), ENT (ENT
#     microscope service, Lincolnshire), patient handling (bariatric equipment
#     hire, Norwich; pressure-relieving mattresses, Leeds) and 20 more pages.
#     Without the buyer and CPV filters the same rules matched a prison roof,
#     smoke ventilation and ambulance vehicles. The source is keyword slice only.
#     Summary is the buyer and the notice stage only: notice descriptions carry
#     named contacts and emails, which verify.py's personal-contact gate refuses.
#     Find a Tender is not read here: it answers a second page with HTTP 429,
#     and the pipeline already walks it (awards_fetch.py) for the Live Desk.
#   kind "html": a society news listing with no feed. src["item_re"] has named
#     groups link, title and date; src["base"] makes a relative link absolute.
#     Dates are "14th Dec 2026" or "15 December 2026". An item without a
#     readable date is dropped: a listing page cannot prove an undated item new.
OCDS_MAX_PAGES = 20
OCDS_PAUSE = 1.5
CF_NOTICE = "https://www.contractsfinder.service.gov.uk/Notice/%s"
HEALTH_BUYER = re.compile(
    r"\bNHS\b|Hospital|\bHealth\b|Healthcare|Integrated Care|Ambulance|"
    r"Foundation Trust|Clinical Commissioning|Department of Health", re.I)
OCDS_SKIP_CPV = ("03", "09", "15", "34", "44", "45", "60", "70", "71", "77", "90")
OCDS_STAGE = {"tender": "Tender", "planning": "Planned tender",
              "award": "Contract awarded", "contract": "Contract awarded"}


OCDS_TIMEOUT = 60


def _get_json(url, tries=3):
    """One OCDS page. Waits out 429/502/503 (Retry-After, capped) and retries
    a timeout; Contracts Finder's first page of a month can take 20s+."""
    for attempt in range(tries):
        try:
            req = urllib.request.Request(url, headers={"User-Agent": UA, "Accept": "application/json"})
            with urllib.request.urlopen(req, timeout=OCDS_TIMEOUT) as r:
                return json.loads(r.read().decode("utf-8"))
        except urllib.error.HTTPError as e:
            if e.code in (429, 502, 503) and attempt < tries - 1:
                wait = int(e.headers.get("Retry-After", "10") or "10")
                time.sleep(min(max(wait, 2), 150))
                continue
            raise
        except (TimeoutError, urllib.error.URLError, OSError):
            if attempt < tries - 1:
                time.sleep(5)
                continue
            raise


def ocds_items(releases):
    """Contracts Finder OCDS releases -> feed items, health buyers only, one
    per ocid. Title: "<stage>: <notice title>". Summary: buyer and stage."""
    best = {}
    for r in releases:
        t = r.get("tender") or {}
        title = (t.get("title") or "").strip()
        buyer = ((r.get("buyer") or {}).get("name") or "").strip()
        cpv = str(((t.get("classification") or {}).get("id")) or "")
        if not title or not HEALTH_BUYER.search(buyer) or cpv[:2] in OCDS_SKIP_CPV:
            continue
        rid = r.get("id") or ""
        guid = rid.rsplit("-", 1)[0] if rid.count("-") >= 5 else rid
        if not guid:
            continue
        key = r.get("ocid") or guid
        if key in best and (best[key].get("date") or "") >= (r.get("date") or ""):
            continue
        r = dict(r, _guid=guid, _title=title, _buyer=buyer)
        best[key] = r
    items = []
    for r in best.values():
        tags = r.get("tag") or []
        stage = next((OCDS_STAGE[x] for x in tags if x in OCDS_STAGE), "Notice")
        dt = parse_pubdate(r.get("date"))
        items.append({"title": "%s: %s" % (stage, r["_title"]),
                      "link": CF_NOTICE % r["_guid"],
                      "published": dt.isoformat() if dt else None,
                      "summary": "%s. %s on Contracts Finder." % (r["_buyer"], stage)})
    return items


OCDS_WINDOW_DAYS = 7   # Contracts Finder stops issuing `next` after page 20 (pipeline
                       # awards_fetch.py, 29/09/2026); a week is about 7 pages.


def fetch_ocds(src, cutoff, pause=OCDS_PAUSE, now=None):
    """Every notice published since cutoff, walked in OCDS_WINDOW_DAYS windows
    with publishedFrom AND publishedTo, as the pipeline does (the feed ignores
    a lone publishedFrom). Page 1 of the first window failing raises; any
    later failure keeps what was read and says so."""
    now = now or datetime.datetime.now(datetime.timezone.utc)
    releases, pages = [], 0
    frm = cutoff
    while frm < now:
        to = min(frm + datetime.timedelta(days=OCDS_WINDOW_DAYS), now)
        url = "%s?publishedFrom=%s&publishedTo=%s&limit=100" % (
            src["url"], frm.strftime("%Y-%m-%dT%H:%M:%S"), to.strftime("%Y-%m-%dT%H:%M:%S"))
        wpages = 0
        while url and wpages < OCDS_MAX_PAGES:
            try:
                doc = _get_json(url)
            except (urllib.error.URLError, TimeoutError, OSError, ValueError) as e:
                if not pages:
                    raise
                log("  page failed (%s) — keeping %d notice(s) read" % (e, len(releases)))
                url = None
                break
            pages += 1
            wpages += 1
            releases.extend(doc.get("releases") or [])
            url = (doc.get("links") or {}).get("next")
            time.sleep(pause)
        frm = to
    log("  %d page(s), %d notice(s)" % (pages, len(releases)))
    return ocds_items(releases)


_MONTHS = {m: i for i, m in enumerate(
    ["jan", "feb", "mar", "apr", "may", "jun", "jul", "aug", "sep", "oct", "nov", "dec"], 1)}
_LISTING_DATE = re.compile(r"(\d{1,2})(?:st|nd|rd|th)?\s+([A-Za-z]{3})[a-z]*\.?\s+(\d{4})")


def listing_date(raw):
    m = _LISTING_DATE.search(raw or "")
    if not m or m.group(2).lower() not in _MONTHS:
        return None
    try:
        return datetime.datetime(int(m.group(3)), _MONTHS[m.group(2).lower()], int(m.group(1)),
                                 tzinfo=datetime.timezone.utc)
    except ValueError:
        return None


def parse_html_listing(raw_bytes, src):
    text = raw_bytes.decode("utf-8", "replace")
    items, seen = [], set()
    for m in re.finditer(src["item_re"], text, re.S):
        link = urllib.parse.urljoin(src["base"], html.unescape(m.group("link").strip()))
        title = strip_tags(m.group("title"))
        dt = listing_date(strip_tags(m.group("date")))
        if not title or not dt or link in seen:
            continue
        seen.add(link)
        items.append({"title": title, "link": link, "published": dt.isoformat(),
                      "summary": ""})
    return items


def fetch_source_items(src, cutoff, pause=0.6):
    """All parsed items for one source. A source marked "paged" is read page
    by page (WordPress ?paged=N) until a page's oldest dated item predates the
    cutoff, a page is empty or fails, or MAX_PAGES is reached. Page 1 failing
    raises, exactly as a single fetch always has; a later page failing just
    stops paging."""
    if src.get("kind") == "ocds":
        return fetch_ocds(src, cutoff)
    if src.get("kind") == "html":
        return parse_html_listing(fetch(src["url"]), src)
    items = parse_feed(fetch(src["url"]), src["name"])
    if not src.get("paged"):
        return items
    sep = "&" if "?" in src["url"] else "?"
    page = 1
    while page < MAX_PAGES:
        dated = [parse_pubdate(i["published"]) for i in items if i.get("published")]
        dated = [d for d in dated if d]
        if not dated or min(dated) < cutoff:
            break
        page += 1
        time.sleep(pause)
        try:
            more = parse_feed(fetch("%s%spaged=%d" % (src["url"], sep, page)), src["name"])
        except (urllib.error.URLError, urllib.error.HTTPError, TimeoutError, OSError) as e:
            log("  page %d failed (%s) — stopping paging" % (page, e))
            break
        known = {i["link"] for i in items}
        new = [i for i in more if i["link"] not in known]
        if not new:
            break
        items.extend(new)
    log("  %d page(s) read" % page)
    return items


# ---------------------------------------------------------------- final polish
# Hub Analysts live test, 19/11/2026 (Marcus), fixed 20/11/2026. Applied to every
# file as the last step, so it holds whichever route an item came in by.
FDA_API = re.compile(r"^https?://api\.fda\.gov/+(K\d{6})\b", re.I)
FDA_PMN = "https://www.accessdata.fda.gov/scripts/cdrh/cfdocs/cfpmn/pmn.cfm?ID=%s"
# A journal contents feed re-lists papers in a print issue long after they were
# first published: JoWC's November 2026 issue carried DOIs from 2022 to 2025.
DOI_YEAR = re.compile(r"/10\.\d{4,9}/[a-z]+\.(\d{4})\.", re.I)
LOW_VALUE = re.compile(
    r"children(?:'|’)?s book|\bauthor launches\b|"
    r"\b(?:art|photography|photo|poetry|writing|drawing)\b[^.]{0,30}\b(?:competition|contest|prize)s?\b|"
    r"\bannounces winners\b|\bcolouring\b", re.I)


def fda_link(url):
    m = FDA_API.match(url or "")
    return FDA_PMN % m.group(1).upper() if m else url


def old_paper(it):
    """True for a journal paper whose DOI year is before the year it was listed."""
    m = DOI_YEAR.search(it.get("link") or "")
    dt = parse_pubdate(it["published"]) if it.get("published") else None
    if not m or not dt:
        return False
    year = int(m.group(1))
    # Allow the turn of the year: a December paper in a January issue.
    return year < dt.year - (1 if dt.month <= 2 else 0)


def award_label(it):
    """Find a Tender award rows arrive titled "Award: X". Most are one trust's
    contract (100951-2026, Insulin Pumps: a £25,664 three-month Cambridge
    contract), so say which it is: a framework only when the notice text says so."""
    t = it.get("title") or ""
    m = re.match(r"^\s*Award:\s*(.+)$", t)
    if not m:
        return t
    text = t + " " + (it.get("summary") or "")
    if re.search(r"\bframework\b", text, re.I) and not re.search(r"\bcall(?:ed)?[- ]off\b", text, re.I):
        return "Framework award: " + m.group(1)
    return "Contract award: " + m.group(1)


def polish(items):
    out, seen = [], set()
    for it in items:
        if LOW_VALUE.search(it.get("title") or "") or old_paper(it):
            continue
        it = dict(it)
        it["link"] = fda_link(it.get("link"))
        it["title"] = award_label(it)
        key = (it.get("link") or "").split("?af=", 1)[0].rstrip("/").lower()
        if key and key in seen:
            continue
        seen.add(key)
        out.append(it)
    return out


def build(only_id=None, dry_run=False, pause=0.6):
    now = datetime.datetime.now(datetime.timezone.utc)
    cutoff = now - datetime.timedelta(days=MAX_AGE_DAYS)

    by_speciality = {}   # slug -> list of {title, link, published, summary, source}
    by_keyword = {}      # slug -> keyword-slice items (see "THE KEYWORD SLICE")
    fetch_errors = []
    compiled = None if only_id else load_keyword_rules()
    general = compiled["general"] if compiled else set()

    for src in SOURCES:
        if only_id and src["id"] != only_id:
            continue
        log("fetching %s (%s)" % (src["id"], src["url"]))
        try:
            items = fetch_source_items(src, cutoff, pause=pause)
        except (urllib.error.URLError, urllib.error.HTTPError, TimeoutError, OSError) as e:
            log("  FETCH ERROR: %s" % e)
            fetch_errors.append({"id": src["id"], "error": str(e)})
            time.sleep(pause)
            continue

        kept = 0
        sliced = 0
        for it in items:
            dt = parse_pubdate(it["published"]) if it["published"] else None
            # An item with no parseable date is kept (some journal TOC feeds
            # carry no pubDate at all) but never used to push an OLDER, dated
            # item off the cap — it sorts after every dated item.
            if dt is not None and dt < cutoff:
                continue
            entry = dict(it)
            entry["source"] = src["name"]
            if is_job(entry.get("title")):
                entry["kind"] = "job"
            for slug in src["specialities"]:
                by_speciality.setdefault(slug, []).append(entry)
            if src["id"] in general:
                for slug, terms in keyword_matches(entry, compiled):
                    if slug in src["specialities"]:
                        continue      # already on that page by whole-feed tag
                    kw = dict(entry)
                    kw["match"] = {"slice": "keyword", "rule": slug, "terms": terms}
                    by_keyword.setdefault(slug, []).append(kw)
                    sliced += 1
            kept += 1
        log("  %d item(s) within %dd%s" % (kept, MAX_AGE_DAYS,
            ", %d keyword routing(s)" % sliced if src["id"] in general else ""))
        time.sleep(pause)

    # Merge the cloud-pipeline handoff on top of the trade press. Done for an
    # --only run too: that run rewrites its source's slug files, and skipping
    # the merge there would silently strip those pages' verified rows until the
    # next full run.
    pipeline = fetch_pipeline_intel()
    for slug, entries in pipeline.items():
        by_speciality.setdefault(slug, []).extend(entries)

    if only_id:
        # Partial run for one source — do not touch every other speciality's
        # file. Note the pipeline's own slugs deliberately do NOT widen this
        # set: writing a slug this run never fetched RSS for would rewrite its
        # file with merged rows only, wiping its trade-press items.
        touched = set()
        for src in SOURCES:
            if src["id"] == only_id:
                touched.update(src["specialities"])
        slugs = touched
    else:
        slugs = {s for src in SOURCES for s in src["specialities"]}
        slugs |= set(pipeline)
        # PIPELINE-ONLY FILES (25/09/2026). A slug with no RSS source gets its
        # file ONLY from the pipeline, so when the pipeline stops listing it the
        # file used to be left as it was, still carrying the old rows.
        # radiology-and-imaging.json kept a dead Yahoo link that way. After a
        # SUCCESSFUL pipeline read, every existing file for a slug no RSS source
        # covers is rewritten, to empty if the pipeline has nothing for it.
        # Never on a failed read (that would wipe verified rows over an outage)
        # and never widened to RSS-tagged slugs: a failed RSS fetch must keep
        # that slug's file, which is the fetch_errors path below.
        rss_slugs = {s for src in SOURCES for s in src["specialities"]}
        if compiled:
            # Every speciality with a rule gets a file, empty if nothing
            # matched: an honest empty state rather than no file at all.
            slugs |= set(compiled["rules"])
            if not getattr(pipeline, "ok", False):
                # The slice now rewrites files for slugs no RSS source covers.
                # On a FAILED pipeline read those files hold verified rows this
                # run could not refresh; carry them forward rather than wipe
                # them over an outage (the rule the 25/09 block below keeps).
                for slug in set(compiled["rules"]) - rss_slugs:
                    if slug in by_speciality:
                        continue
                    path = os.path.join(OUT_DIR, "%s.json" % slug)
                    try:
                        with open(path, encoding="utf-8") as fh:
                            prev = json.load(fh).get("items") or []
                    except (OSError, ValueError, AttributeError):
                        continue
                    keep = [i for i in prev if isinstance(i, dict) and not i.get("match")]
                    if keep:
                        by_speciality[slug] = keep
        if getattr(pipeline, "ok", False):
            if os.path.isdir(OUT_DIR):
                for name in os.listdir(OUT_DIR):
                    if name.endswith(".json"):
                        slug = name[:-len(".json")]
                        if slug not in rss_slugs:
                            slugs.add(slug)

    if dry_run:
        for slug in sorted(slugs):
            got = combine(by_speciality.get(slug, []), by_keyword.get(slug, []))
            log("--- %s: %d item(s) (%d merged, %d opportunity, %d keyword of %d matched)"
                % (slug, len(got),
                   sum(1 for i in got if i.get("verified")),
                   sum(1 for i in got if i.get("opportunity")),
                   sum(1 for i in got if i.get("match")),
                   len(by_keyword.get(slug, []))))
            for i in got:
                if i.get("match"):
                    log("      [kw %s] %s (%s)" % (",".join(i["match"]["terms"]), i["title"], i["source"]))
        return 0

    os.makedirs(OUT_DIR, exist_ok=True)
    for slug in sorted(slugs):
        # The handoff keeps its own, longer window; hold every row to this one.
        fresh = [i for i in by_speciality.get(slug, [])
                 if not (i.get("published") and parse_pubdate(i["published"])
                         and parse_pubdate(i["published"]) < cutoff)]
        # Rolling month (30/09/2026) first: fresh tagged/merged rows plus every
        # carried row still inside the window. Then combine() adds the keyword
        # slice and keeps the long-standing ordering: newest first, then a
        # STABLE sort putting anything flagged as a sales opportunity on top
        # (Lou, 16/09/2026) before the cap, so an opportunity can never be cut.
        primary = carry_forward(fresh, read_previous(slug), cutoff, check=link_gone)
        # A UK5 notice is a planned direct award. News written about one says
        # "award", so it is left out altogether.
        planned = NT.planned_ids()
        primary = [i for i in primary if not NT.is_planned(i.get("link"), planned)]
        keyword = [i for i in by_keyword.get(slug, []) if not NT.is_planned(i.get("link"), planned)]
        items = polish(combine(primary, keyword))
        doc = {
            "speciality": slug,
            "generatedAt": now.strftime("%Y-%m-%dT%H:%M:%SZ"),
            "maxAgeDays": MAX_AGE_DAYS,
            "items": items,
        }
        path = os.path.join(OUT_DIR, "%s.json" % slug)
        with open(path, "w", encoding="utf-8") as fh:
            json.dump(doc, fh, indent=2, ensure_ascii=False)
            fh.write("\n")
        log("wrote %s (%d item(s))" % (path, len(items)))

    if fetch_errors:
        log("%d source(s) failed to fetch this run — their specialities keep " % len(fetch_errors)
            + "whatever this run already gathered from any OTHER source tagged to the same slug, "
            + "or an empty list if that was the only one:")
        for e in fetch_errors:
            log("  %s: %s" % (e["id"], e["error"]))

    return 0


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--only", help="run a single source id, e.g. ijtr_toc")
    ap.add_argument("--dry-run", action="store_true")
    args = ap.parse_args()
    return build(only_id=args.only, dry_run=args.dry_run)


if __name__ == "__main__":
    sys.exit(main())
