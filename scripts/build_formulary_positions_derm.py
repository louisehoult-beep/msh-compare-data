#!/usr/bin/env python3
"""
build_formulary_positions_derm.py: data/formulary-positions-derm.json, the Hub's
trust-and-system-level formulary directory for DERMATOLOGY AND EMOLLIENTS.

WHY THIS FILE EXISTS
--------------------
Lou's Hub check on 09/12/2026 found the Formulary tab covered diabetes technology
only (data/formulary-positions.json, built by build_formulary_positions.py). She
chose to extend it to wound care, dermatology/emollients and ostomy/continence,
each in its own file. This is the dermatology one. Same shape, same rules
(Lou, 04/09/2026: "Formulary needs to be trust specific with links"): one row per
published formulary document, naming the body that ACTUALLY published it, at the
level the source publishes at, with a link a rep can open.

HOW IT RELATES TO THE OTHER DERMATOLOGY FILES (reuse, not duplication)
---------------------------------------------------------------------
* data/speciality-local-intel.json, items with id "derm-*" in group "formulary":
  the Hub's list of emollient formulary documents, read 09/2026 to 10/2026. That
  list is the SEED for this file: SEED_IDS below names every item this file was
  built from, and test_formulary_positions_derm.py fails if an England seed item
  is neither covered here nor explained. Those items carry one rep-facing fact
  each; this file carries the document-level directory (publisher, version,
  review date, status, the products as listed) and adds the barrier (13.02.02)
  and topical corticosteroid (13.04) chapters, which the seed list does not hold.
* data/discontinued-on-formulary.json: formulary lines that still name a product
  dm+d records as discontinued. It points at speciality-local-intel items, not at
  this file, and nothing here restates a dm+d status.
* data/icb-pack/dermatology/ and data/derm-icb-context/ (icb-pack.yml): NHSBSA
  prescribing volumes, brand share, RTT and deprivation per ICB. Those say what
  IS prescribed; this file says what each formulary RECOMMENDS. Both key on the
  same 36 ICB codes (taken here from data/derm-icb-context/context.json), so the
  tab can put the two side by side. Nothing from those files is copied here.

TWO KINDS OF SOURCE
-------------------
1. LIVE: netFormulary chapter pages (chaptersSubDetails.asp). These are the
   formulary itself, and they change between versions without notice, so the
   builder RE-READS THEM ON EVERY RUN and transcribes the product names and the
   status each page prints against them ("First Choice", "Formulary", ...).
   Nothing about a live row is typed in by hand except who publishes it.
2. STATIC: PDF guidelines (and two non-netFormulary HTML formularies), read in
   full on 09/12/2026 and transcribed into STATIC below. Every run re-fetches
   them: a PDF must still return HTTP 200 with the SAME SHA-256 as the copy that
   was read; an HTML page must still contain the quoted phrase. If the bytes have
   changed, the document has been republished and our transcription may be wrong,
   so the row is withheld to "Not verified" (no position, no products) until a
   person re-reads it and updates the record. A hash change is never "fixed" by
   updating the hash alone.

THE VERIFICATION RULE (the same as build_formulary_positions.py, stated here)
----------------------------------------------------------------------------
1. Every row's `url` was fetched on that row's own `verified` date. A live row
   that cannot be re-read on a run KEEPS the content and date it was last
   actually read on (carried from the previous build), with the failure noted,
   for up to CARRY_DAYS days; after that it drops to "Not verified". A block is
   not a 404, and today's date is never stamped on a page we did not read today.
2. `doc`, `publisher`, `statusNote`, `reviewDate` and `devices` are transcribed
   from the document. `devices` holds PRODUCTS AS THE DOCUMENT LISTS THEM (the
   key name is kept from the diabetes file so the tab renders all therapy areas
   with one schema). Never a search summary, never trade coverage.
3. `status` is derived by derive_status(), the only derived field, by exactly the
   diabetes file's rule ("Publisher abolished" follows the publisher PRINTED on
   the document, never the geography).
4. A row we could not read carries status "Not verified" and NO position, NO
   products and NO review date, with the reason in statusNote.
5. MEDICINE FACTS AGAINST BNF. This file adds no medicine fact of its own. It
   transcribes what formularies print, and where a formulary prints a topical
   corticosteroid potency, the builder checks the molecule against the BNF
   potency table, read live from BNF online on each run (page and date in
   "bnfChecks"). A difference is reported on the row as a BNF note; the
   formulary's own wording is never changed. Example: BNF classes potency "solely
   on the corticosteroid component, irrespective of the formulation and
   strength", so betamethasone is "potent" in BNF, while several formularies list
   betamethasone valerate 0.025% (Betnovate RD) as "moderate".
6. No framework award claims, no prices (prices go stale), nothing published to
   WordPress or sent anywhere.

USAGE
    python3 scripts/build_formulary_positions_derm.py               # rebuild
    python3 scripts/build_formulary_positions_derm.py --check-links # re-open URLs

Run stamp_notice.py after this, then verify.py (scripts/gate.sh), then push.
"""
import hashlib
import html as htmllib
import json
import pathlib
import re
import ssl
import sys
import urllib.error
import urllib.request
from datetime import date

ROOT = pathlib.Path(__file__).resolve().parent.parent
OUT = ROOT / "data" / "formulary-positions-derm.json"
ICB_SOURCE = ROOT / "data" / "derm-icb-context" / "context.json"
SEED_SOURCE = ROOT / "data" / "speciality-local-intel.json"

TODAY = date.today().isoformat()
STATIC_READ_ON = "2026-12-09"      # the day every STATIC record below was read in full
CARRY_DAYS = 45                     # a live row not re-readable keeps its last read this long

BROWSER_UA = ("Mozilla/5.0 (Macintosh; Intel Mac OS X 10_15_7) "
              "AppleWebKit/537.36 (KHTML, like Gecko) Chrome/126.0 Safari/537.36")

ICB_MERGER_SOURCE = (
    "https://digital.nhs.uk/services/organisation-data-service/"
    "upcoming-code-changes/icb-mergers-2026-change-summary"
)
BNF_TCS = "https://bnf.nice.org.uk/treatment-summaries/topical-corticosteroids/"
BNF_EMOLLIENTS = "https://bnf.nice.org.uk/treatment-summaries/emollient-and-barrier-preparations/"

SCHEMA = ["body", "level", "publisher", "doc", "status", "statusNote",
          "reviewDate", "devices", "url", "verified"]

# netFormulary chapters read on every run. The heading is read from the page;
# these labels only name the chapter in a failure note.
CHAPTERS = [
    ("13.02.01", "Emollients"),
    ("13.02.02", "Barrier preparations"),
    ("13.04", "Topical corticosteroids"),
]

# ---------------------------------------------------------------------------
# LIVE sources: netFormulary sites. `icb` is the April 2026 ICB code the site's
# area now sits in (from data/derm-icb-context/context.json). `body` says the
# area the way a rep names it, with the legacy area where an ICB merged.
# `seed` is the speciality-local-intel item this site came from.
# `emollientRef` overrides 13.02.01 where the site files emollients elsewhere.
# ---------------------------------------------------------------------------
NETFORMULARY = [
    dict(seed="derm-gm", icb=["QOP"], body="Greater Manchester",
         level="Area formulary (GMMMG)", base="https://www.greatermanchesterformulary.nhs.uk/"),
    dict(seed="derm-hny", icb=["QOQ"], body="Humber & North Yorkshire",
         level="ICS formulary", base="https://www.humberandnorthyorkshireformulary.nhs.uk/",
         session=True),
    dict(seed="derm-nenc", icb=["QHM"], body="North East & North Cumbria",
         level="ICB formulary", base="https://www.northeastnorthcumbriaformulary.nhs.uk/"),
    dict(seed="derm-cm", icb=["QYG"], body="Cheshire & Merseyside",
         level="ICB formulary", base="https://www.cheshireandmerseysideformulary.nhs.uk/"),
    dict(seed="derm-lsc", icb=["QE1"], body="Lancashire & South Cumbria",
         level="ICB formulary", base="https://www.lancashireandsouthcumbriaformulary.nhs.uk/"),
    dict(seed="derm-leeds", icb=["QWO"], body="West Yorkshire (Leeds place)",
         level="Place formulary", base="https://www.leedsformulary.nhs.uk/"),
    dict(seed="derm-llr", icb=["QK1"], body="Leicester, Leicestershire & Rutland",
         level="ICB formulary", base="https://www.leicestershireformulary.nhs.uk/"),
    dict(seed="derm-bsol", icb=["QHL"], body="Birmingham & Solihull",
         level="Area formulary (Birmingham and surrounds)",
         base="https://www.birminghamandsurroundsformulary.nhs.uk/"),
    dict(seed="derm-bc", icb=["QUA"], body="Black Country",
         level="ICB formulary", base="https://www.blackcountryformulary.nhs.uk/"),
    dict(seed="derm-stw", icb=["QOC"], body="Shropshire, Telford & Wrekin",
         level="Joint formulary", base="https://www.shropshireandtelfordformulary.nhs.uk/"),
    dict(seed="derm-blmk", icb=["S1Y5D"], body="Central East (Bedfordshire & Luton)",
         level="Joint formulary (legacy BLMK area)", base="https://www.bedsformulary.nhs.uk/"),
    dict(seed="derm-cp", icb=["S1Y5D"], body="Central East (Cambridgeshire & Peterborough)",
         level="Joint formulary (legacy C&P area)", emollientRef="13.02",
         base="https://www.cambridgeshireandpeterboroughformulary.nhs.uk/"),
    dict(seed="derm-mse", icb=["D7T5G"], body="Essex (Mid & South Essex)",
         level="Joint formulary (legacy MSE area)", base="https://www.midandsouthessexformulary.nhs.uk/"),
    dict(seed="derm-snee", icb=["T6Y0W", "D7T5G"], body="Norfolk & Suffolk / Essex (Ipswich & East Suffolk)",
         level="Joint formulary (legacy SNEE area)", base="https://www.ipswichandeastsuffolkformulary.nhs.uk/"),
    dict(seed="derm-ncl", icb=["Z9B2Z"], body="West & North London (North Central London)",
         level="Joint formulary (legacy NCL area)", base="https://www.ncl-jointformulary.nhs.uk/"),
    dict(seed="derm-swl", icb=["QWE"], body="South West London",
         level="Joint medicines formulary", base="https://www.swljointmedicinesformulary.nhs.uk/"),
    dict(seed="derm-frimley", icb=["S0E4D", "S9B9J"], body="Thames Valley / Surrey & Sussex (Frimley)",
         level="Trust and system joint formulary (legacy Frimley area)",
         base="https://www.frimleyhealthformulary.nhs.uk/"),
    dict(seed="derm-hiow", icb=["QRL"], body="Hampshire & Isle of Wight",
         level="ICB formulary", base="https://www.hiowformulary.nhs.uk/"),
    dict(seed="derm-dorset", icb=["QVV"], body="Dorset",
         level="ICB formulary", base="https://www.dorsetformulary.nhs.uk/"),
    dict(seed="derm-bsw", icb=["QOX"], body="Bath & North East Somerset, Swindon & Wiltshire",
         level="ICB and trusts joint formulary", base="https://bswformulary.nhs.uk/"),
]

# ---------------------------------------------------------------------------
# STATIC sources: read in full on STATIC_READ_ON. Titles, publishers, approval
# wording, review dates and product lists are transcribed from the document;
# where a document does not print a field it is "" and the note says so.
# `sha256` is the hash of the exact bytes that were read (PDFs). `mustContain`
# is a phrase the page must still carry (HTML). Products appear in `devices`
# only as the document lists them; prices are deliberately left out.
# ---------------------------------------------------------------------------
STATIC = [
    dict(seed="derm-covwarks", icb=["QWU"], body="Coventry & Warwickshire",
         level="Area prescribing formulary",
         publisher="Not printed on the document; served from the Coventry and Warwickshire formulary website (covwarkformulary.nhs.uk), chapter 5 documents",
         doc="RD005 Emollient preferred product list",
         statusNote="Printed: “RD005 Republished: April 2022 Version: 4.1”. “This is a preferred list of products to be used first line.” “Recommended products should be prescribed where possible.” Bath or shower products only on specialist advice: “the recommended first-line products would be Hydromol® Bath & Shower, QV® Gentle Wash or Aquamax® Wash.”",
         reviewDate="",
         devices="Lotions: Cetraben Lotion. Creams: Epimax Original Cream, Epimax ExCetra Cream, Aquamax Cream, QV Cream, Cetraben Cream. Ointments: Epimax Ointment, Hydromol Ointment, Cetraben Ointment. With antimicrobials: Dermol Cream, Dermol 500 Lotion. With urea: ImuDERM. Colloidal oatmeal: Epimax Oatmeal Cream (second line, if other emollients not tolerated).",
         url="https://www.covwarkformulary.nhs.uk/docs/chapter05/RD005-CW%20Emollient%20PPL.pdf",
         sha256="118dcfa5ea1cd5c94b277e230303e2c6f346116214a41794f4c4d9e7bf34618f"),
    dict(seed="derm-bob", icb=["S0E4D"], body="Thames Valley (formerly Buckinghamshire, Oxfordshire & Berkshire West)",
         level="ICB (via Area Prescribing Committee)",
         publisher="BOB ICB (author: Medicines Optimisation Pharmacist, BOB ICB); approved by BOB APC",
         doc="BOB ICB Emollient Guideline",
         statusNote="“Status: Final; Version No: 1.0; Date Approved by BOB APC: January 2024.” “Prescribing of emollients is only indicated for a diagnosed dermatological condition.” “The prescribing of bath and shower preparations is not supported.” Products marked * are printed as the most cost-effective options.",
         reviewDate="January 2027",
         devices="Light: *Epimax Original cream, ZeroAQS emollient cream, QV Skin Lotion. Medium: *Epimax Isomol gel, *Epimax ExCetra cream, Zerobase emollient cream (Zerodouble gel: 2nd line). Heavy/greasy: *Epimax ointment, Zeroderm ointment, *White soft paraffin 50%/Liquid paraffin 50%, *Emulsifying ointment, White Soft Paraffin 100% (Cetraben Ointment: not 1st line). Spray: Emollin spray. Urea: imuDERM emollient, *Hydromol intensive cream.",
         url="https://www.oxfordhealthformulary.nhs.uk/docs/BOB%20ICB%20Emollient%20Guideline.pdf",
         sha256="505a908361578166fc343ab809cc8ac52c56c9f5a9209f0874cd7ec994a6ba6f",
         abolished=True,
         abolitionNote="NHS Buckinghamshire, Oxfordshire and Berkshire West ICB was abolished on 01/04/2026; its area is now in NHS Thames Valley ICB. The guideline is still published on the Oxford Health formulary site."),
    dict(seed="derm-sheffield", icb=["QF7"], body="South Yorkshire (Sheffield place)",
         level="Place (Area Prescribing Group)",
         publisher="SYICB Sheffield; approved by the Formulary Subgroup and Area Prescribing Group",
         doc="Sheffield skin formulary choices: Abbreviated guide to emollients used in primary care",
         statusNote="“Approved by: Formulary Subgroup & Area Prescribing Group, January 2023.” “These choices and prices will be updated annually.” “Do not prescribe bath emollients or additives unless recommended by specialist dermatology services.”",
         reviewDate="January 2026",
         devices="Creams: 1st Epimax original, 2nd Epimax excetra, 3rd ZeroAQS. Ointments: 1st Fifty:50 ointment, 2nd AproDerm ointment, 3rd Zeroderm. Gels: 1st Epimax isomol gel, 2nd AproDerm gel, 3rd MyriBase gel. Lotions: 1st QV skin lotion, 2nd Cetraben lotion. Colloidal oat: 1st Epimax oatmeal cream, 2nd Miclaro oat cream, 3rd Aproderm colloidal oat cream. Alternatives are listed under each.",
         url="https://mot.southyorkshire.icb.nhs.uk/sheffield/files/Sheffield%20Formulary%20Skin%20-%20Abbreviated%20guide%20to%20emollients.pdf",
         sha256="593c30e3d0e19bff2ab05a5b6f4d2793c6282618c8d31bf236c89b10c492aa6d"),
    dict(seed="derm-barnsley", icb=["QF7"], body="South Yorkshire (Barnsley place)",
         level="Place (Area Prescribing Committee)",
         publisher="Barnsley Area Prescribing Committee",
         doc="Barnsley emollient formulary choices guidance",
         statusNote="“This guideline was ratified by the Barnsley Area Prescribing Committee on 11th October 2023. Minor Updates October 2024 (November 2024 APC) and September 2025. Review due October 2026.” Bath additives and shower emollients “should not be routinely prescribed in primary care”.",
         reviewDate="October 2026",
         devices="Ointments: 1st Fifty-50 ointment, 2nd AproDerm ointment. Creams (no line order printed): Epimax original, Epimax moisturising cream, Epimax excetra, Epimax oatmeal cream. Gels: 1st Epimax isomol gel, 2nd Aproderm gel. Lotions: 1st Miclaro oat lotion, 2nd QV skin lotion. Colloidal oat: 1st Epimax oatmeal cream, 2nd Miclaro oat cream. Alternatives are listed under each.",
         url="https://mot.southyorkshire.icb.nhs.uk/barnsley/files/Barnsley%20Guideline%20Emollient%20Formulary%20Choices.pdf",
         sha256="897650b78234c72ef73108b256a2f3d677ae0a261b4c343991018889911a7111"),
    dict(seed="derm-rotherham", icb=["QF7"], body="South Yorkshire (Rotherham place)",
         level="Place, written with the acute trust",
         publisher="TRFT and NHS SY ICB – Rotherham Place",
         doc="Rotherham Emollient Formulary",
         statusNote="“Date Updated: March 2023 (V4) – TRFT and NHS SY ICB – Rotherham Place.” No first or second line is printed; products are grouped by type. “Unless patients are diagnosed with a specific skin condition the prescribing of emollients is not supported.” Bath and shower products are not on the formulary.",
         reviewDate="March 2025",
         devices="Light: Epimax Original Cream, Epimax Isomol gel, Cetraben Lotion, Epimax Oatmeal Cream, Zeroveen. Medium: Oilatum Cream, Cetraben Cream, Epaderm Cream, Ultrabase Cream. Heavy: Emollin Spray, Emulsifying Ointment, Hydromol Ointment, White Soft Paraffin / Liquid Paraffin 50:50. Urea: Balneum Intensiv, Flexitol 10%, Flexitol 25% Heel Balm. Antimicrobial: Dermol Cream, Dermol 500 Lotion. Anti-itch: Balneum plus cream, Menthoderm cream.",
         url="https://mot.southyorkshire.icb.nhs.uk/rotherham/files/Rotherham%20Guideline%20Emollient.pdf",
         sha256="01a904a7562e6a198fe3625889e5d59c0dc3ec77bb24b74426f88a8831bb4370"),
    dict(seed="derm-nel", icb=["QMF"], body="North East London",
         level="ICB (via IMOC)",
         publisher="NEL Integrated Medicines Optimisation & Prescribing Committee (ratified); developed by the NEL Pharmacy & Medicines Optimisation Team",
         doc="North East London Emollient Prescribing Guidelines for Primary Care",
         statusNote="Version 1.1, “Date Ratified 17th December 2024”; v1.1 “Updated to reflect MHRA Drug Safety Alert July 2024 Epimax and Epimax Paraffin-Free Ointment”. “Bath emollient products are non-formulary.” “Aqueous Cream (this is not approved for prescribing).”",
         reviewDate="1st September 2026",
         devices="First line leave-on: Epimax ointment, EmulsifEss emulsifying ointment, White Soft Paraffin, WSP 50%/LP 50%, Epimax original cream, AproDerm cream, AproDerm ointment, Aquaderm hydrous ointment, Zeroderm ointment, Epimax Isomol gel, AproDerm gel, Epimax moisturising cream, Zero AQS, Zerocream. Second line: Epimax paraffin free ointment, Hydromol ointment, Cetraben Ointment, Hydromol cream (restricted), Zerodouble gel, Doublebase gel, Adex gel, Zerobase cream, QV cream. Urea first line: ImuDERM, Balneum Intensiv. Oat first line: Epimax oatmeal cream, Miclaro oat cream.",
         url="https://primarycare.northeastlondon.icb.nhs.uk/wp-content/uploads/2025/07/NHS-NEL-Emollient-Guidelines-v1.1-December-2024.pdf",
         sha256="1219ace25de31d95053a70be92a14926452c75262769a006b8962c1e989b4ee0"),
    dict(seed="derm-cwy", icb=["QWO"], body="West Yorkshire (Calderdale, Kirklees & Wakefield)",
         level="Place partnerships (three medicines groups)",
         publisher="Calderdale Cares Partnership Medicines Advisory Group; Kirklees Health and Care Partnership Medicines Strategy Group; Wakefield District Health and Care Partnership Medicines Optimisation Group",
         doc="Emollient Prescribing Guidelines",
         statusNote="Approved Calderdale 29.02.2024, Kirklees 05.06.2024, Wakefield 23.01.2024. “All bath and shower preparations should no longer be routinely prescribed for dry and pruritic skin conditions.” Products are printed as the locally agreed choices, not labelled first line.",
         reviewDate="February 2026",
         devices="Creams (mild to moderate): Epimax Original cream, Epimax ExCetra cream, AproDerm cream, Cetraben cream. Ointments (severe): Epimax ointment, Zeroderm ointment, Hydromol ointment. Paraffin-free: Epimax Paraffin-Free Ointment. Oat: Epimax Oatmeal cream. Gel: Epimax Isomol Gel. Urea: ImuDERM, Balneum Intensiv. Antimicrobial: Dermol 500 lotion, Dermol cream.",
         url="https://www.wyicsapc.co.uk/wp-content/uploads/2024/09/Emollient-Prescribing-Guidelines-July-2024-FINAL-v2.0.pdf",
         sha256="f208e607d3d686b01b0edc413a8b8f2784c0fb16d981d535eea96b3e26dc997d"),
    dict(seed="derm-notts", icb=["QT1"], body="Nottingham & Nottinghamshire",
         level="Area Prescribing Committee",
         publisher="Nottinghamshire Area Prescribing Committee (nottsapc.nhs.uk)",
         doc="Nottinghamshire Emollient Formulary",
         statusNote="“Nottinghamshire Emollient Formulary V5.2: Last reviewed: May 2024. Review date: June 2027 (minor addition Nov 2026).” The document marks “First line - Green, Second line - Blue” in colour, which a text read cannot separate, so products are listed without their line. “Bath additives should NOT be prescribed due to the lack of evidence of efficacy.”",
         reviewDate="June 2027",
         devices="Listed (first and second line together): Fifty:50, Epimax ointment, Zeroderm ointment, Emulsifying ointment, Hydromol ointment, Epimax Isomol gel, AproDerm gel, Epimax Original cream, Epimax ExCetra cream, Zerobase cream, CeraVe cream, ExoCream, Zerocream, Epimax oatmeal cream, Zeroveen cream, ImuDERM, Flexitol 10%, Balneum Plus, Emollin (restricted), Dermol 500 lotion, Dermol cream.",
         url="https://www.nottsapc.nhs.uk/media/mp0pgkls/emollient-formulary.pdf",
         sha256="ae3d5dd23ecfe044eb81d0941b60b4340d1f2e4326684c6640ebbbe19fb404a9"),
    dict(seed="derm-lincs", icb=["QJM"], body="Lincolnshire",
         level="ICB and acute trust (PACEF)",
         publisher="ULHT Dermatology Specialists and Medicines Optimisation Team, Lincolnshire Integrated Care Board; approved at PACEF",
         doc="Lincolnshire Emollient formulary",
         statusNote="“December 2022 – Review date December 2027”; approved at PACEF 18/01/2023, 19/11/25 and 15/7/26 (“Addition of CeraVe cream”). “Bath additives should not be prescribed due to the lack of evidence of efficacy.”",
         reviewDate="December 2027",
         devices="First line: Epimax Ointment (not on face), Fifty:50, Zeroderm Ointment, Emollin spray, Epimax Isomol gel, Zerodouble gel, Epimax Original cream, Epimax Excetra cream, Cetraben lotion, Epimax oatmeal cream, AproDerm Colloidal Oat cream, Dermol 500 lotion, ImuDERM, Hydromol Intensive, Dermatonics ONCE Heel Balm. Second line: Cetraben ointment, Hydromol ointment, AproDerm gel, Doublebase gel, Zerobase cream, Cetraben cream, CeraVe cream, Zerocream, Zeroveen cream, Dermol Cream, Flexitol 10%, Balneum Plus, Flexitol 25% Heel Balm.",
         url="https://lincolnshire-pacef.nhs.uk/download_file/1484/323",
         sha256="bc7f9fe390d46007f3807838c5b6e53d22c6e0d812887e187a237838154e74fe"),
    dict(seed="derm-hw", icb=["QGH"], body="Herefordshire & Worcestershire",
         level="ICB (Medicines Prescribing Committee)",
         publisher="Herefordshire and Worcestershire (printed as “HW Emollient Prescribing Guidance”; MPC approved)",
         doc="Emollient Prescribing Guidelines",
         statusNote="“HW Emollient Prescribing Guidance v2.2.1”; “MPC approved extension: August 2026. Original HWCCG document approved: August 2020.” Prescribers should “select the emollient with the lowest acquisition cost from the range available in our agreed preferred product list”. Bath additives and wash products are not on the formulary.",
         reviewDate="September 2028",
         devices="Ranked most cost-effective first. Ointments: Fifty:50, Emulsifying ointment, then Epimax ointment, Zeroderm, Epimax paraffin free, Hydromol, Cetraben, QV Intensive. Creams: Epimax Original, Epimax ExCetra, Epimax Oatmeal, ZeroAQS, AproDerm, Zerobase, Oilatum, QV cream, Ultrabase. Gels: Epimax Isomol, AproDerm gel, Zerodouble, Doublebase Dayleve. Lotions: QV skin lotion, Cetraben lotion. Spray: Emollin. Antimicrobial: Dermol 500 lotion, Dermol cream. Urea: ImuDERM, Balneum Intensiv, Flexitol 10%, Dermatonics Once heel balm.",
         url="https://www.hwics.org.uk/application/files/3117/8643/6982/HW_Emollient_Prescribing_Guidelines_v2.2.1_11082026.pdf",
         sha256="8b50bb2838af87a5959575bad3cb02e3b6a0ea61b370cd615371ad31e0bf88c3"),
    dict(seed="derm-staffs", icb=["QNC"], body="Staffordshire & Stoke-on-Trent",
         level="ICS (IMOG, ratified by the Health and Care Senate), written by an acute trust specialist",
         publisher="NHS Staffordshire and Stoke-on-Trent Integrated Care System; lead author an Advanced Specialist Pharmacist (Dermatology), University Hospitals of North Midlands NHS Trust",
         doc="Emollient Formulary Choices",
         statusNote="Version 1. “Date approved by Integrated Medicines Optimisation Group (IMOG): September 2025; Date ratified by Health and Care Senate: November 2025.” Review printed as “2 years from ratification” (no calendar date). “Do not prescribe bath and shower preparations for dry and pruritic skin conditions.”",
         reviewDate="",
         devices="First line (cost-effective, ascending cost): Aquaderm 50:50 ointment, White soft paraffin 50%/Liquid paraffin 50% ointment, Aquaderm hydrous ointment, Emulsifying ointment, Zeroderm ointment, Epimax isomol gel, Myribase gel, Epimax original cream, Myribase cream, ZeroAQS cream, Aquamax cream, Exocream, Zerocream. Second line: Emollin spray, Hydromol ointment, Cetraben ointment, Zeroguent cream, Epimax paraffin free ointment, Zerodouble gel, Zerobase cream, Cetraben cream, QV cream, E45 cream.",
         url="https://www.staffordshireandstokeontrentformulary.nhs.uk/docs/files/Emollient%20Formulary%20Choices%20Guideline%20v1%20November%202025.pdf",
         sha256="78df806c6029b2540dccb99dd639a1cbeb7f616fbc592e851e6ff755ad6c19b3"),
    dict(seed="derm-nw", icb=["T6Y0W"], body="Norfolk & Suffolk (formerly Norfolk & Waveney)",
         level="ICB",
         publisher="Norfolk and Waveney ICB Medicines Optimisation Team; approved by Norfolk & Waveney Prescribing Formulary Group; authorised by Norfolk & Waveney Medicines Optimisation Programme Board",
         doc="Norfolk and Waveney Primary Care Emollient Pathway",
         statusNote="“Version 1.4 January 2026”; “Approved by Norfolk & Waveney Prescribing Formulary Group Jan 2026”; “Authorised by Norfolk & Waveney Medicines Optimisation Programme Board March 2026”. “Bath and Shower products are non-formulary.”",
         reviewDate="March 2028",
         devices="First line simple creams: Epimax Cream, ExoCream, Zerobase; and/or simple ointments: Epimax ointment (not for the face), EmulsiFess ointment, Fifty:50. Second line humectants: Epimax Isomol Gel, Epimax ExCetra Cream, QV Cream. Antipruritic: Adex Gel, ImuDERM, Menthoderm. Oatmeal alternative: Epimax Oatmeal. Printed as do not routinely prescribe: Hydromol Cream, Diprobase Cream, E45 Cream/Lotion/Itch Relief cream, Dermol Cream, Epaderm Ointment/Cream, Balneum cream/Balneum plus.",
         url="https://nwknowledgenow.nhs.uk/wp-content/uploads/2026/03/Emollient-pathway-v1.4-March-2026.pdf",
         sha256="e1116b07a430e27f4156a1a888554efa755fdd713237b50180d4148515794657",
         abolished=True,
         abolitionNote="NHS Norfolk and Waveney ICB was abolished on 01/04/2026; its area is now in NHS Norfolk and Suffolk ICB. The pathway was authorised in March 2026, before the merger, and is still published."),
    dict(seed="derm-sel", icb=["QKK"], body="South East London",
         level="ICS (via IMOC), with named trusts",
         publisher="South East London Integrated Medicines Optimisation Committee (SEL IMOC): NHS South East London with GSTFT, KCH, SLaM, Oxleas NHS Foundation Trusts and Lewisham & Greenwich NHS Trust",
         doc="South East London Emollient Guidance for Adults and Children",
         statusNote="“Approval date: May 2023.” “Review date May 2025 (or sooner if evidence or practice changes).” Products are printed as “Preferred Product”. “Bath and shower products SHOULD NOT be routinely prescribed.”",
         reviewDate="May 2025",
         devices="Preferred. Ointments: Aproderm, Emulsifying Ointment (Ovelle), Epimax, Hydromol, LP:WSP 50/50, Zeroderm. Creams: Aproderm, Aquamax, Epimax, Epimax Oatmeal, Epimax ExCetra, ZeroAQS, Zerobase, Zerocream. Gels: Epimax isomol, Aproderm, Zerodouble. Lotions: E45, QV. Paraffin-free (exceptional): Aproderm Colloidal Oat Cream, Epimax paraffin-free Ointment.",
         url="https://www.selondonics.org/wp-content/uploads/dlm_uploads/Emollient-Guideline-SEL-FINAL-May-2023-v2.pdf",
         sha256="78a272c614aeeb654db75524c85e73539b97a59fe10d3fabad3ebd863d41688b"),
    dict(seed="derm-km", icb=["QKS"], body="Kent & Medway",
         level="ICB (via IMOC)",
         publisher="NHS Kent and Medway; approved by IMOC",
         doc="Emollient Prescribing Guidance for Adults and Children",
         statusNote="“Approved by: IMOC”, “Approval Date: October 2023”, “Version: Final”. Products are set out as most, medium and least cost-effective, with *** marking preferred. “Bath and shower products SHOULD NOT BE ROUTINELY PRESCRIBED.”",
         reviewDate="October 2025",
         devices="Most cost-effective (*** preferred): ***Epimax Original Cream, Epimax Excetra Cream, ExmaQS Cream, Aquamax Cream; ***Epimax Isomol Gel; ***Epimax Ointment, EmulsifEss Ointment, Fifty:50 Ointment; ***Epimax Oatmeal Cream; ImuDERM 5%. Medium and least cost-effective columns are in the document.",
         url="https://www.kentandmedwayformulary.nhs.uk/media/1963/km-emollient-prescribing-guidance-for-adults-children.pdf",
         sha256="1c1fa762c58db3f0a20c3997c066b529d199f359b95373f629f4bbedfe09ef0c"),
    dict(seed="derm-surrey", icb=["S9B9J"], body="Surrey & Sussex (Surrey Heartlands)",
         level="Area Prescribing Committee",
         publisher="Surrey Heartlands Area Prescribing Committee (Medicines Resources Unit)",
         doc="Emollient Prescribing Guidelines",
         statusNote="“Emollient guidance Update September 2025 – Medicines Resources Unit – Review date August 2028.” Products are set out by cost-effectiveness. “Bath and shower products should not be ROUTINELY prescribed.” “Aqueous cream – not to be prescribed.” The Surrey Heartlands APC was not abolished; NHS Surrey Heartlands ICB merged into NHS Surrey and Sussex ICB on 01/04/2026.",
         reviewDate="August 2028",
         devices="Most cost-effective: Epimax Isomol gel; Epimax Original cream, Epimax Excetra cream, ExmaQS cream; Aquamax cream; Epimax Ointment, EmulsifEss Ointment, Fifty:50 Ointment; Epimax Oatmeal cream; ImuDERM 5%. Medium and least cost-effective columns are in the document.",
         url="https://surrey.res.services/PAD/Content/Documents/2/PAD/20250909_Emollients%20full%20guideline.pdf",
         sha256="d8813bc64934983d8c2ffed1a5803b9ac250319ea87a5c58e92bdf8cd6c57426"),
    dict(seed="derm-somerset", icb=["QSL"], body="Somerset",
         level="ICB medicines management",
         publisher="NHS Somerset Medicines Management",
         doc="Dermatology Emollient Quick Reference Guide",
         statusNote="“Updated May 2024.” No first line is printed; the table is headed “Cost effective brands”, and “all other emollients remain on formulary as patient choice is an important factor”. “Bath oils / shower products should not be prescribed.” Barrier preparations: “Derma-S® and Derma Pro® - See the wound formulary for details.”",
         reviewDate="",
         devices="Cost effective brands. Creams: Epimax Original, Epimax ExCetra, Aquamax, ZeroAQS, AproDerm, ExoCream, Epimax Moisturising, Zerocream. Oatmeal: Epimax Oatmeal Cream, Miclaro Oat Cream, Miclaro Oat Lotion. Gels: Epimax Isomol, AproDerm Gel, MyriBase Gel. Ointments: Emulsifying ointment BP, Epimax ointment, White Soft Paraffin, Fifty:50, AproDerm, Epimax paraffin-free ointment, Dermipar, Zeroderm. Lotions: E45 Lotion.",
         url="https://nhssomerset.nhs.uk/wp-content/uploads/sites/2/Emollient-Guidance-May2024.pdf",
         sha256="f2fbfbf6c45e3f7dbab50c38bb346c5843643b59e54d40e22ab690d1433da5c3"),
    dict(seed="derm-cornwall", icb=["QT6"], body="Cornwall & the Isles of Scilly",
         level="ICB (Medicine Optimisation Programme Board)",
         publisher="NHS Kernow; authorised by the medicine optimisation programme board",
         doc="Emollient prescribing guidelines",
         statusNote="“Authorised by medicine optimisation programme board. Updated June 2024. Minor formatting revision April 2026. Review date: December 2027.” Footers print Version 10.2 (and 10.1 on the last page). “Do not prescribe emollient bath additives, offer an emollient soap substitute” (adults and children aged 1 or older).",
         reviewDate="December 2027",
         devices="Moderately dry: “Epimax cream is first line or Zerobase cream”. Very dry: “Epimax ointment is first line or Zeroderm Ointment”; Epimax Isogel or Doublebase gel if alternatives not effective. Formulary also lists Hydromol, Epimax Paraffin Free, WSP in LP 50:50, Emulsifying ointment, Epimax ExCetra, Zerocream, Cetraben, Epimax Oatmeal Cream, Adex gel, Hydromol Intensive, Flexitol, Dermol. Children 0 to 1: Hydromol bath and shower emollient, Zerolatum.",
         url="https://www.eclipsesolutions.org/UploadedFiles/902_Emollient%20prescribing%20guidelines%20V10.3.pdf",
         sha256="31f9be96a4b4290c795bed6f6b89193a0c39ca41ed62de1ddafaae6d710d2248"),
    dict(seed="derm-glos", icb=["QR1"], body="Gloucestershire",
         level="Acute trust website (no publishing body printed)",
         publisher="Not printed on the document; served from the Gloucestershire Hospitals NHS Foundation Trust website",
         doc="Emollient Formulary",
         statusNote="“Updated: November 2025.” No line order is printed; products are grouped light, medium and heavy. “The prescribing of bath and shower preparations is not supported.” Items marked * are “only available in tubs; therefore not suitable for use in residential care settings”.",
         reviewDate="November 2028",
         devices="Light: Epimax Original cream, ZeroAQS*. Medium: Epimax Isomol gel, Zerodouble gel, Epimax ExCetra cream, Zerobase cream. Heavy: Liquid Paraffin/White Soft Paraffin*, Aproderm ointment, Zeroderm ointment*. Spray: Emollin. Antimicrobial: Dermol 500 lotion, Dermol cream, Eczmol cream. Urea: Balneum cream, Balneum Plus cream, Hydromol intensive cream, Flexitol 10%, Flexitol Heel balm. No paraffin: Aproderm colloidal oat cream, Epimax paraffin free ointment*. Excipient-free: Diprobase ointment. Severe itching: Dermacool, Ultraveen Itch Relief cream.",
         url="https://www.gloshospitals.nhs.uk/documents/8335/Emollient_Formulary..pdf",
         sha256="48cd2854e034c60765c116dd28a12ae23aeeb2bfd0b518d07e14955ae1ad656c"),
    dict(seed=None, icb=["QPM"], body="Northamptonshire",
         level="ICB primary care formulary (copy served by the local pharmaceutical committee)",
         publisher="NHS Northamptonshire ICB (named in the PDF's author field, not printed on the page); served by Community Pharmacy BLMK & Northants",
         doc="NHS Northamptonshire ICB Formulary, BNF Chapter 13 Skin (13.2 Emollient and Barrier Preparations; 13.4 Topical Corticosteroids)",
         statusNote="The PDF prints no version or approval date; it was created 16/05/2024. Emollients: “‘Zero®’ products from Thornton and Ross provide cost effective equivalents ... These should be first choice.” Bath and shower preparations “are not recommended due to lack of evidence of efficacy”, with Balneum Plus bath oil and Dermol 600 as exceptions. Topical corticosteroids are listed by the potency the formulary prints.",
         reviewDate="",
         devices="Emollients (mild dry skin): Epimax Moisturising Cream, Zerocream, Epimax Oatmeal Cream, Zeroveen, Zeroguent. Moderately dry: Epimax Original Cream, Zerobase, Epimax Excetra, Epimax Isomol Gel, Zerodouble Gel, ImuDERM. Severe: Epimax Ointment, Zeroderm Ointment, Balneum Plus Cream, Emollin Spray. Antibacterial: Dermol 500 lotion, Dermol cream. Paraffin free: Epimax Paraffin Free Ointment. Topical corticosteroids as printed: mild hydrocortisone 1% and 0.5%; moderate betamethasone 0.025% (Betnovate RD), clobetasone butyrate 0.05% (Eumovate); potent betamethasone 0.1% (Betnovate); very potent clobetasol propionate 0.05% (Dermovate).",
         url="https://blmk-n.communitypharmacy.org.uk/wp-content/uploads/sites/102/2024/05/NHS-Northamptonshire-ICB-Formulary.pdf",
         sha256="e97e688bcd748f67bba43632e7168a365a148dcbf654e4f171b34f9f4710137b",
         potencies=[("Hydrocortisone 1% and 0.5%", "mild"),
                    ("Betamethasone 0.025% (Betnovate RD)", "moderate"),
                    ("Clobetasone butyrate 0.05% (Eumovate)", "moderate"),
                    ("Betamethasone 0.1% (Betnovate)", "potent"),
                    ("Clobetasol propionate 0.05% (Dermovate)", "very potent")]),
    dict(seed="derm-devon", icb=["QJK"], body="Devon",
         level="ICB formulary (North & East Devon section)",
         publisher="Devon Formulary and Referral Website; “Website content maintained by the NHS Devon Clinical Effectiveness team and Devon Referral Support Services”",
         doc="13.2.1 Emollients - North & East",
         statusNote="Live formulary page; no version or review date printed. The page legend marks products First Line or Second Line by colour, which a text read cannot separate, so products are listed without their line. “Prescribers should not initiate bath and shower preparations ... for any new patient.” Epimax Ointment and Epimax Paraffin-Free Ointment are printed as non-formulary.",
         reviewDate="",
         devices="Listed: Zeroderm, Hydromol, Cetraben, White soft paraffin BP, Liquid and white soft paraffin 50/50 (ointments); Epimax Isomol, Zerodouble, Doublebase, Doublebase Dayleve (gels); Epimax Original, Zerocream, Zerobase, Cetraben (creams); Epimax Oatmeal, AproDerm Colloidal Oat; imuDERM, Hydromol Intensive 10%, Flexitol 10%, Dermatonics Once Heel Balm, Flexitol 25%; Dermol Cream, Dermol 500 Lotion; E45 Lotion, Emollin.",
         url="https://northeast.devonformularyguidance.nhs.uk/formulary/chapters/13-skin/13-2-emollient-and-barrier-preparations/13-2-1-emollients",
         mustContain="Devon"),
    dict(seed="derm-sussex", icb=["S9B9J"], body="Surrey & Sussex (Sussex)",
         level="System formulary (Sussex Area Prescribing Committee)",
         publisher="Sussex Formulary",
         doc="Sussex Formulary 13.1 Dry and scaling skin disorders: Emollient prescribing guidelines and summary",
         statusNote="Live formulary page; no version or review date printed. First, second and third line are shown by colour, which a text read cannot separate, so no line order is transcribed. Printed against products: Zerodouble “Preferred alternative to Doublebase®”; Zerobase “Preferred alternative to Diprobase”; ZeroAQS “2nd line preferred option to aqueous cream”; Balneum Plus “Only for use in East Sussex. Not commissioned for use in West Sussex or Brighton & Hove.”",
         reviewDate="",
         devices="",
         url="https://www.sussexformulary.nhs.uk/therapeutic-sections/13-skin/131-dry-and-scaling-skin-disorders/",
         mustContain="Zerodouble"),
    # Unreachable (HTTP 503) on the first read of 09/12/2026; answered HTTP 200 on the
    # re-read the same afternoon and was transcribed then.
    dict(seed="derm-bnssg", icb=["QUY"], body="Bristol, North Somerset & South Gloucestershire",
         level="ICB (APMOC)", publisher="BNSSG Medicines Optimisation Team, published on Remedy",
         doc="BNSSG Formulary Emollient Products for Adults and Children (Version 2.2 FINAL)",
         statusNote="“Approved by: BNSSG APMOC Oct 2025 Review Date: Oct 2028 Version 2.2 FINAL.” Printed key: “Green – First line. Any AHP to prescribe.” “Blue – Second line. Any AHP to prescribe.” “Clinicians should use the clinically appropriate emollient with the lowest acquisition cost first line.” Bath and shower products: “Not recommended for use.” Epimax Ointment, Epimax Paraffin-Free Ointment and Epimax Original Cream are marked with the MHRA warning not to use on the face.",
         reviewDate="October 2028",
         devices="TLS Green (first line): White soft paraffin in liquid paraffin (50:50); Epimax ointment; Aproderm ointment; Epimax original cream; Epimax excetra cream; Epimax isomol gel; Cetraben lotion; Epimax oatmeal cream; Dermol 500 lotion (“ACUTE PRESCRIPTIONS ONLY”); Menthoderm; Imuderm emollient. TLS Blue (second line): Zeroderm ointment; Epimax paraffin-free ointment; Exocream; Aproderm emollient cream; Aproderm gel; Adex gel; Doublebase once gel; E45 lotion; Miclaro cream; Emollin; Allpresan diabetic intensive foam cream; Balneum Plus Cream; Hydromol intensive cream; Dermatonics once heel balm. TLS Red: Udderly smooth cream.",
         url="https://remedy.bnssg.icb.nhs.uk/media/gg3mw21j/emollients-table-2025-v22-final.pdf",
         sha256="7d1e4b5398e626f115aea417ae37fa7753c696aa023e4db0119284ca6f6bf5b8"),
    # Read and found NOT to hold a position today. Rows appear, saying so.
    dict(seed="derm-hwe", icb=["S1Y5D", "D7T5G"], body="Central East / Essex (formerly Hertfordshire & West Essex)",
         level="ICB", publisher="NHS Central East ICB (successor site)",
         doc="Hertfordshire and West Essex emollient guidance", unverified=True,
         reason="The Hertfordshire and West Essex emollient download now redirects to NHS Central East ICB's general “Prescribing Guidance and Formulary” page, which does not carry the document and says “Hertfordshire content remains under review”. No current Hertfordshire or West Essex emollient position could be opened.",
         url="https://www.centraleast.icb.nhs.uk/health-care-professionals/prescribing-guidance-policies/"),
    dict(seed=None, icb=["QJ2"], body="Derby & Derbyshire",
         level="Joint Area Prescribing Committee", publisher="Derbyshire Medicines Management (JAPC)",
         doc="Emollient prescribing; Chapter 13 Skin", unverified=True,
         reason="Both documents are published only on app.derbyshiremedicinesmanagement.nhs.uk, which on 09/12/2026 presented a TLS certificate issued to a different domain (acecadsoftware.com) that expired on 10/07/2026; plain http returns 404. The documents could not be opened from a source that proves it is Derbyshire's. The certificate fault is the site's, not a withdrawal.",
         url="https://app.derbyshiremedicinesmanagement.nhs.uk/assets/Clinical_Guidelines/Formulary_by_BNF_chapter_prescribing_guidelines/BNF_chapter_13/Emollient_prescribing.pdf"),
]

# Seed items deliberately not carried, with the reason (England only; the five
# devolved-nation items sit in another group and are out of this file's scope).
SEED_NOT_CARRIED = {
    "derm-bnssg-v93": "Superseded February 2023 version of the BNSSG table; the current v22 is the row carried.",
}


# ---------------------------------------------------------------------------
# Fetching
# ---------------------------------------------------------------------------
def fetch(url, timeout=60, tries=2, opener=None, referer=None):
    """(code, final_url, bytes). code is an int, or 'ERR <type>' on failure.
    Retries once (twice for BNF) on anything but 200/404, with a pause.
    `opener` carries a cookie jar for sites that need a browsing session;
    `referer` is sent as the page the request was reached from."""
    import time
    out = None
    for n in range(tries):
        hdrs = {"User-Agent": BROWSER_UA, "Accept": "*/*", "Accept-Language": "en-GB,en;q=0.9"}
        if referer:
            hdrs["Referer"] = referer
        req = urllib.request.Request(url, headers=hdrs)
        try:
            ctx = ssl.create_default_context()
            op = (lambda q: opener.open(q, timeout=timeout)) if opener else \
                 (lambda q: urllib.request.urlopen(q, timeout=timeout, context=ctx))
            with op(req) as r:
                out = (r.getcode(), r.geturl(), r.read())
        except urllib.error.HTTPError as e:
            out = (e.code, url, b"")
        except Exception as e:                       # noqa: BLE001
            out = ("ERR %s" % type(e).__name__, url, b"")
        if out[0] in (200, 404):
            return out
        if n + 1 < tries:
            time.sleep(8)
    return out


def decode_page(body):
    """netFormulary serves iso-8859-1/windows-1252 (the page says so); BNF serves UTF-8."""
    try:
        return body.decode("utf-8")
    except UnicodeDecodeError:
        return body.decode("cp1252", "replace")


def _txt(s):
    s = re.sub(r"(?is)<(script|style)[^>]*>.*?</\1>", " ", s)
    s = re.sub(r"(?i)<br\s*/?>", " ", s)
    s = re.sub(r"<[^>]+>", " ", s)
    s = htmllib.unescape(s).replace("\xa0", " ").replace("�", "")
    s = re.sub(r"\s+([®™])", r"\1", s)
    return re.sub(r"\s+", " ", s).strip()


def parse_netformulary(page):
    """Return (title, heading, items, nonFormularyCount) from a chaptersSubDetails page.

    Items are the formulary part of the page only, each {section, name, status,
    note}, transcribed: no word is added. The Non Formulary Items section is
    counted, not listed.
    """
    title = _txt((re.search(r"(?is)<title>(.*?)</title>", page) or [None, ""])[1])
    main, _, nonf = page.partition("<!-- Non Formulary Section-->")
    nonf_count = len(re.findall(r'class="boldDrug"', nonf))
    toks = re.split(r"(<!-- SubChapter Title Row-->|<!-- Main Drug Details -->)", main)
    heading, first_heading, items, mode = "", "", [], None
    for t in toks:
        if t in ("<!-- SubChapter Title Row-->", "<!-- Main Drug Details -->"):
            mode = t
            continue
        if mode == "<!-- SubChapter Title Row-->":
            heading = _txt(t.split("<!-- End SubChapter Title")[0])
            first_heading = first_heading or heading
        elif mode == "<!-- Main Drug Details -->":
            seg = t.split("<!-- End Main Drug Details -->")[0]
            tds = re.findall(r"(?is)<td[^>]*>(.*?)</td>", seg)
            if len(tds) >= 2:
                name = _txt(re.sub(r"(?is)<a [^>]*>\s*<img[^>]*>\s*</a>", " ", tds[0]))
                st = re.search(r"(?is)<strong>(.*?)</strong>", tds[1])
                status = _txt(st.group(1)) if st else _txt(tds[1])
                raw = tds[2] if len(tds) > 2 else ""
                chunks = [c for c in (_txt(x) for x in re.split(r"(?i)<li[^>]*>|<br\s*/?>|<p[^>]*>|</p>", raw)) if c]
                if name:
                    items.append(dict(section=heading, name=name, status=status,
                                      note=_txt(raw), chunks=chunks))
        mode = None
    return title, first_heading, items, nonf_count


# ---------------------------------------------------------------------------
# BNF potency check (rule 5)
# ---------------------------------------------------------------------------
POTENCY_WORDS = [("very potent", "very potent"), ("moderately potent", "moderate"),
                 ("moderate", "moderate"), ("potent", "potent"), ("mild", "mild")]


# The BNF potency table as read from BNF online on 09/12/2026 (HTTP 200), kept so a
# run that BNF's bot challenge turns away (it answers some clients HTTP 202 with an
# AWS WAF script) still checks against a dated BNF read rather than none. A live
# read always wins; the record says which was used and its date.
BNF_POTENCY_READ_ON = "2026-12-09"
BNF_POTENCY_RULE = ("Potency of a topical corticosteroid preparation (including compound "
                    "preparations) is based solely on the corticosteroid component, "
                    "irrespective of the formulation and strength.")
BNF_POTENCY_TABLE = {
    "hydrocortisone": "mild",
    "alclometasone dipropionate": "moderate", "clobetasone butyrate": "moderate",
    "hydrocortisone butyrate": "moderate",
    "beclometasone dipropionate": "potent", "betamethasone": "potent",
    "fludroxycortide": "potent", "fluocinolone acetonide": "potent",
    "fluocinonide": "potent", "fluticasone": "potent", "mometasone furoate": "potent",
    "clobetasol propionate": "very potent",
}


def read_bnf_potency():
    """Read BNF's topical corticosteroid potency table. Returns (dict molecule->class, record)."""
    code, final, body = fetch(BNF_TCS, tries=3)
    rec = {"page": BNF_TCS, "title": "Topical corticosteroids (BNF treatment summary), table 'Topical corticosteroid potencies'"}
    text = _txt(body.decode("utf-8", "replace")) if code == 200 else ""
    m = re.search(r"Topical corticosteroid potencies\s+(Potency of.*?)Use in children", text)
    if not m:
        rec.update(readOn=BNF_POTENCY_READ_ON, rule=BNF_POTENCY_RULE,
                   potencyTable=BNF_POTENCY_TABLE, liveReadThisRun="HTTP %s on %s" % (code, TODAY),
                   result="BNF could not be read live this run; checked against the BNF read of %s" % BNF_POTENCY_READ_ON)
        return dict(BNF_POTENCY_TABLE), rec
    rec["readOn"] = TODAY
    block = m.group(1)
    rule = re.search(r"Potency of a topical corticosteroid preparation[^.]*\.", block)
    table = {}
    for tok in re.split(r"\s+(?=(?:Mild|Moderate|Potent|Very potent)\s)", " " + block):
        head = re.match(r"\s*(Very potent|Mild|Moderate|Potent)\s+(.*)", tok)
        if not head:
            continue
        cls = head.group(1).lower()
        for mol in re.findall(r"[A-Z][a-z]+(?: [a-z]+)?", head.group(2)):
            table[mol.lower()] = cls
    rec["rule"] = rule.group(0) if rule else ""
    rec["potencyTable"] = table
    rec["result"] = "read; %d molecules classed" % len(table)
    return table, rec


def bnf_molecule(text, bnf):
    """The BNF molecule a piece of formulary text names: the longest BNF name found,
    so 'hydrocortisone butyrate' is never read as 'hydrocortisone'. A BNF name with a
    salt ('mometasone furoate') also matches its bare molecule ('mometasone')."""
    t = text.lower()
    full = [k for k in bnf if re.search(r"\b%s\b" % re.escape(k), t)]
    if full:
        return max(full, key=len)
    bare = [k for k in bnf if " " in k and re.search(r"\b%s\b" % re.escape(k.split()[0]), t)
            and k.split()[0] not in bnf]
    return max(bare, key=len) if bare else None


def potency_notes(pairs, bnf):
    """pairs: [(text naming a corticosteroid, class as the formulary prints it)]."""
    out = []
    for text, printed in pairs:
        mol = bnf_molecule(text, bnf)
        b = bnf.get(mol) if mol else None
        if b and b != printed:
            out.append("%s is printed as %s; BNF classes %s as %s (potency is set by the "
                       "corticosteroid alone, irrespective of formulation and strength)." % (
                           text.strip().rstrip(".")[:90], printed, mol, b))
    return out


def potencies_from_items(items, bnf):
    """(text, class) pairs where a formulary entry prints a potency word against a
    corticosteroid it unambiguously names. Deliberately strict: a wrong "BNF says
    otherwise" note is worse than none. A pair is taken only when one line of the
    entry (a list item or line of its note) carries exactly one potency word and the
    word "steroid", and that line names exactly one BNF molecule, or names none while
    the entry title names exactly one and the entry has just that one line."""
    pairs = []
    for it in items:
        chunks = it.get("chunks") or ([it["note"]] if it["note"] else [])
        for ch in chunks:
            low = ch.lower()
            if "steroid" not in low:
                continue
            words = {cls for w, cls in POTENCY_WORDS
                     if re.search(r"\b%s\b" % w, low) and not (w == "potent" and "very potent" in low
                                                                and low.count("potent") == 1)}
            if "very potent" in low:
                words.discard("potent") if low.count("potent") == low.count("very potent") else None
            if "moderately potent" in low:
                words.discard("potent") if low.count("potent") == low.count("moderately potent") else None
            if len(words) != 1:
                continue
            in_chunk = [k for k in bnf if re.search(r"\b%s\b" % re.escape(k.split()[0]), low)]
            if len(in_chunk) == 0 and len(chunks) == 1:
                in_name = [k for k in bnf if re.search(r"\b%s\b" % re.escape(k.split()[0]), it["name"].lower())]
                if len({k.split()[0] for k in in_name}) == 1:
                    pairs.append((it["name"], words.pop()))
            elif len({k.split()[0] for k in in_chunk}) == 1:
                pairs.append((ch, words.pop()))
    return pairs


# ---------------------------------------------------------------------------
# Status (the only derived field): the diabetes file's rule, unchanged
# ---------------------------------------------------------------------------
MONTHS = {m: i for i, m in enumerate(
    ["january", "february", "march", "april", "may", "june", "july",
     "august", "september", "october", "november", "december"], start=1)}


def _parse_review(s):
    s = re.sub(r"(\d+)(st|nd|rd|th)\b", r"\1", s.strip())
    if "/" in s:
        try:
            d, m, y = (int(x) for x in s.split("/"))
            return date(y, m, d)
        except (ValueError, TypeError):
            return None
    parts = s.split()
    if len(parts) == 3 and parts[1].lower() in MONTHS:
        try:
            return date(int(parts[2]), MONTHS[parts[1].lower()], int(parts[0]))
        except ValueError:
            return None
    if len(parts) == 2 and parts[0].lower() in MONTHS:
        m, y = MONTHS[parts[0].lower()], int(parts[1])
        nxt = date(y + 1, 1, 1) if m == 12 else date(y, m + 1, 1)
        return date.fromordinal(nxt.toordinal() - 1)
    return None


def derive_status(r):
    if r.get("unverified"):
        return "Not verified"
    if r.get("abolished"):
        return "Publisher abolished 01/04/2026 — document still published"
    rd = (r.get("reviewDate") or "").strip()
    parsed = _parse_review(rd) if rd else None
    if parsed is None:
        return "No review date printed"
    return "Past review date" if parsed < date.today() else "Current"


# ---------------------------------------------------------------------------
# Building
# ---------------------------------------------------------------------------
def load_previous():
    if not OUT.exists():
        return {}
    try:
        prev = json.loads(OUT.read_text(encoding="utf-8"))
    except json.JSONDecodeError:
        return {}
    meta = prev.get("rowMeta") or []
    return {m["key"]: (row, m) for row, m in zip(prev.get("rows") or [], meta)}


def _days_since(iso):
    try:
        return (date.today() - date.fromisoformat(iso)).days
    except (TypeError, ValueError):
        return 10 ** 6


def not_verified_row(r, reason):
    return dict(body=r["body"], level=r["level"], publisher=r["publisher"], doc=r["doc"],
                unverified=True, statusNote="Not verified. " + reason[:1].upper() + reason[1:], reviewDate="",
                devices="", url=r["url"], verified=TODAY)


def carry_or_drop(key, base, prev, reason):
    """A live/static row we could not read this run (rule 1)."""
    old = prev.get(key)
    if old:
        row, meta = old
        rec = dict(zip(SCHEMA, row))
        if rec["status"] != "Not verified" and _days_since(rec["verified"]) <= CARRY_DAYS:
            note = rec["statusNote"].split(" [Re-check")[0]
            rec["statusNote"] = "%s [Re-check on %s failed: %s. Content is as read on %s.]" % (
                note, TODAY, reason, rec["verified"])
            return rec, dict(meta, carried=True)
    return not_verified_row(base, reason), None


def summarise_items(items, cap=45):
    groups = {}
    for it in items:
        groups.setdefault(it["status"] or "(no status printed)", []).append(it["name"])
    parts = []
    for st in sorted(groups, key=lambda s: (s != "First Choice", s != "Formulary", s)):
        names = groups[st]
        shown = names[:cap]
        more = len(names) - len(shown)
        parts.append("%s: %s%s" % (st, "; ".join(shown),
                                   (" (and %d more on the page)" % more) if more else ""))
    return ". ".join(parts) + ("." if parts else "")


def build_live(prev, bnf, bnf_hits):
    rows = []
    for s in NETFORMULARY:
        opener = referer = None
        if s.get("session"):
            # This site answers a chapter page only inside a browsing session reached
            # through its own menus (home, chapter list, chapter 13); a cold request is
            # redirected to error.asp. Walk the menus once, keeping the cookies.
            import http.cookiejar
            opener = urllib.request.build_opener(
                urllib.request.HTTPCookieProcessor(http.cookiejar.CookieJar()),
                urllib.request.HTTPSHandler(context=ssl.create_default_context()))
            prev_page = None
            for step in ("", "chapters.asp", "chaptersSub.asp?FormularySectionID=13"):
                fetch(s["base"] + step, opener=opener, referer=prev_page)
                prev_page = s["base"] + step
            referer = prev_page
        for ref, label in CHAPTERS:
            if ref == "13.02.01" and s.get("emollientRef"):
                ref = s["emollientRef"]
            url = "%schaptersSubDetails.asp?FormularySectionID=13&SubSectionRef=%s&SubSectionID=A100" % (
                s["base"], ref.replace(".", "%2E") if s.get("session") else ref)
            key = "%s|%s" % (s["seed"], ref)
            base = dict(body=s["body"], level=s["level"] + " — netFormulary chapter " + ref,
                        publisher=s["base"].split("//")[1].strip("/"),
                        doc="%s (chapter %s)" % (label, ref), url=url)
            code, final, body = fetch(url, opener=opener, referer=referer)
            meta = dict(key=key, icb=s["icb"], seed=s["seed"], kind="live", chapter=ref)
            page = decode_page(body) if body else ""
            if code != 200 or "error.asp" in final or "SubChapter Title Row" not in page:
                reason = ("HTTP %s" % code) if code != 200 else (
                    "the page redirected to the site's error page" if "error.asp" in final
                    else "the page carried no formulary entries")
                rec, cmeta = carry_or_drop(key, base, prev, reason)
                rows.append((rec, cmeta or meta))
                continue
            title, heading, items, nonf = parse_netformulary(page)
            if not items:
                # The page opened and is the chapter, but lists nothing as formulary.
                # That is a reading, not a failure: say exactly that.
                rows.append((dict(body=s["body"], level=base["level"],
                                  publisher=title or base["publisher"],
                                  doc="%s — %s" % (title or base["publisher"], heading or label),
                                  statusNote="Live formulary page “%s”, read %s. The page lists no formulary entries in this chapter%s." % (
                                      heading or label, TODAY,
                                      ("; %d under Non Formulary Items" % nonf) if nonf else ""),
                                  reviewDate="", devices="", url=url, verified=TODAY), meta))
                continue
            counts = {}
            for it in items:
                counts[it["status"]] = counts.get(it["status"], 0) + 1
            note = "Live formulary page “%s”, read %s. Entries by the status the page prints: %s%s." % (
                heading or label, TODAY,
                ", ".join("%s %d" % (k or "no status printed", v) for k, v in sorted(counts.items())),
                ("; %d under Non Formulary Items" % nonf) if nonf else "")
            if ref == "13.04" and bnf:
                diffs = potency_notes(potencies_from_items(items, bnf), bnf)
                uniq = sorted(set(diffs))
                if uniq:
                    bnf_hits.append(dict(key=key, notes=uniq))
                    note += " BNF check: " + " ".join(uniq)
            rows.append((dict(body=s["body"], level=base["level"],
                              publisher=title or base["publisher"],
                              doc="%s — %s" % (title or base["publisher"], heading or label),
                              statusNote=note, reviewDate="", devices=summarise_items(items),
                              url=url, verified=TODAY), meta))
    return rows


def build_static(prev, bnf, bnf_hits):
    rows = []
    for r in STATIC:
        key = "%s|static" % (r["seed"] or r["body"])
        meta = dict(key=key, icb=r["icb"], seed=r["seed"], kind="static")
        if r.get("unverified"):
            rows.append((not_verified_row(r, r["reason"]), meta))
            continue
        code, _, body = fetch(r["url"])
        problem = None
        if code != 200:
            problem = "HTTP %s" % code
        elif r.get("sha256") and hashlib.sha256(body).hexdigest() != r["sha256"]:
            problem = ("the document's bytes differ from the copy read on %s, so it has been "
                       "republished and must be re-read before its position is shown" % STATIC_READ_ON)
        elif r.get("mustContain") and r["mustContain"].encode() not in body:
            problem = "the page no longer carries the text this row was transcribed from"
        if problem and "republished" in problem:
            rows.append((not_verified_row(r, "Re-check on %s: %s." % (TODAY, problem)), meta))
            continue
        if problem:
            rec, cmeta = carry_or_drop(key, r, prev, problem)
            rows.append((rec, cmeta or meta))
            continue
        rec = {k: r.get(k, "") for k in SCHEMA}
        rec["abolished"] = r.get("abolished")
        meta["abolished"] = bool(r.get("abolished"))
        if r.get("abolitionNote"):
            rec["statusNote"] = rec["statusNote"].rstrip() + " " + r["abolitionNote"]
        if r.get("potencies") and bnf:
            diffs = potency_notes(r["potencies"], bnf)
            if diffs:
                bnf_hits.append(dict(key=key, notes=diffs))
                rec["statusNote"] += " BNF check: " + " ".join(diffs)
        # The transcription was read on STATIC_READ_ON; a re-check proves the same
        # bytes are still served, so the row is verified as of today.
        rec["verified"] = TODAY
        rows.append((rec, meta))
    return rows


def load_icbs():
    doc = json.loads(ICB_SOURCE.read_text(encoding="utf-8"))
    return [(i["code"], i["name"]) for i in doc["icbs"]]


def build():
    prev = load_previous()
    bnf_hits = []
    bnf, bnf_rec = read_bnf_potency()
    live = build_live(prev, bnf, bnf_hits)
    static = build_static(prev, bnf, bnf_hits)

    rows, metas = [], []
    for rec, meta in live + static:
        rec = dict(rec)
        rec["abolished"] = rec.get("abolished") or meta.get("abolished")
        rec["status"] = derive_status(rec)
        rows.append([rec.get(k, "") or "" for k in SCHEMA])
        metas.append(meta)

    icbs = load_icbs()
    st = SCHEMA.index("status")
    coverage, none_found = {}, []
    for code, name in icbs:
        idx = [i for i, m in enumerate(metas) if code in m["icb"]]
        ok = [i for i in idx if rows[i][st] != "Not verified"]
        coverage[code] = {"name": name, "rows": idx, "verifiedRows": len(ok)}
        if not ok:
            reasons = sorted({rows[i][SCHEMA.index("statusNote")] for i in idx})
            none_found.append({"code": code, "name": name,
                               "why": reasons or ["No dermatology formulary document could be found or opened at source."]})

    bodies = sorted({r[0] for r in rows})
    doc = {
        "dataAsOf": TODAY,
        "therapyArea": "Dermatology and emollients — emollients (13.2.1), barrier preparations (13.2.2) and topical corticosteroids (13.4)",
        "icbMergerSource": ICB_MERGER_SOURCE,
        "method": (
            "One row per published formulary document or live formulary chapter, naming the body that "
            "published it at the level it publishes at. netFormulary chapter pages are re-read on every "
            "run and their product names and printed statuses transcribed by the builder; PDF guidelines "
            "were read in full on %s and transcribed, and every run re-fetches them and withholds a row "
            "to 'Not verified' if the document's bytes have changed. 'status' is the only derived field, "
            "from the review date printed on the document; a row we could not read carries no position, "
            "no products and no date. Products are listed as the document lists them; prices are left "
            "out. Where a formulary prints a topical corticosteroid potency, it is checked against the "
            "BNF potency table read the same day, and any difference is noted on the row without "
            "changing the formulary's wording." % STATIC_READ_ON),
        "scope": (
            "Dermatology and emollients in England, by the 36 ICBs of April 2026: emollients, barrier "
            "preparations and topical corticosteroids. Other dermatology chapters (acne, psoriasis "
            "specialist treatments, antimicrobials) are not covered, and nor are Scotland, Wales "
            "and Northern Ireland."),
        "relatedFiles": {
            "data/speciality-local-intel.json": "Seed list of emollient formulary documents (items derm-*); this file is built from it and adds chapters 13.2.2 and 13.4.",
            "data/discontinued-on-formulary.json": "Formulary lines naming dm+d-discontinued products; points at speciality-local-intel items, not repeated here.",
            "data/icb-pack/dermatology/ and data/derm-icb-context/context.json": "What is prescribed (NHSBSA items, brand share, RTT, deprivation) by the same 36 ICB codes; this file is what formularies recommend.",
        },
        "bnfChecks": {"source": bnf_rec, "rowsWithDifferences": bnf_hits,
                      "emollientsSummary": {"page": BNF_EMOLLIENTS, "use": "Reference for chapter naming (emollient and barrier preparations); no fact from it is restated."}},
        "bodyCount": len(bodies),
        "rowCount": len(rows),
        "verifiedRowCount": sum(1 for r in rows if r[st] != "Not verified"),
        "icbCoverage": coverage,
        "icbsWithNoVerifiedFormulary": none_found,
        "schema": SCHEMA,
        "rows": rows,
        "rowMeta": metas,
    }
    OUT.parent.mkdir(parents=True, exist_ok=True)
    OUT.write_text(json.dumps(doc, ensure_ascii=False, indent=1), encoding="utf-8")
    print("wrote %s: %d rows across %d bodies, %d verified; ICBs with no verified formulary: %d" % (
        OUT.relative_to(ROOT), len(rows), len(bodies), doc["verifiedRowCount"], len(none_found)))
    for s in sorted({r[st] for r in rows}):
        print("  %-58s %d" % (s, sum(1 for r in rows if r[st] == s)))
    for n in none_found:
        print("  no verified formulary: %s" % n["name"])
    return doc


def check_links():
    bad = 0
    targets = [(s["body"], "%schaptersSubDetails.asp?FormularySectionID=13&SubSectionRef=%s&SubSectionID=A100" % (
        s["base"], (s.get("emollientRef") if ref == "13.02.01" and s.get("emollientRef") else ref)))
        for s in NETFORMULARY for ref, _ in CHAPTERS]
    targets += [(r["body"], r["url"]) for r in STATIC]
    for body, url in targets:
        code, final, _ = fetch(url)
        ok = code == 200 and "error.asp" not in final
        bad += 0 if ok else 1
        print("%-10s %s  %s" % (code, body, url))
    print("\n%d link(s) not opening" % bad)
    return 1 if bad else 0


if __name__ == "__main__":
    if "--check-links" in sys.argv:
        sys.exit(check_links())
    build()
