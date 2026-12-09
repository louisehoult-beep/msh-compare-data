#!/usr/bin/env python3
"""
build_formulary_positions_ostomy.py — data/formulary-positions-ostomy.json, the
Hub's area-level formulary directory for OSTOMY (stoma appliances and
accessories) and CONTINENCE (catheters, urinary and faecal continence products).

WHY THIS FILE EXISTS
--------------------
Lou's Hub check on 09/12/2026 found the Formulary directory covered diabetes
technology only (data/formulary-positions.json, 35 bodies, data as of 07/09).
She chose to widen it to wound care, dermatology/emollients and ostomy/continence,
each built separately and merged into the member-facing Formulary tab by the main
session afterwards. This is the ostomy and continence file. It copies the
diabetes builder (scripts/build_formulary_positions.py) and its rules, because
those rules are the reason the directory can be trusted: Lou, 04/09/2026,
"Formulary needs to be trust specific with links."

Appliance formularies are mostly NOT published by ICBs. They come from
community stoma and continence services, from acute trusts' specialist nurse
teams, from Area Prescribing Committees and joint formularies, and from
medicines-optimisation teams hosting a "Chapter 15/appliances" page. Every row
names the body that ACTUALLY PUBLISHED the document, at the level it publishes
at, never forced up to "the ICB".

THE VERIFICATION RULE (root rule 14 — state the rule in the file)
-----------------------------------------------------------------
1. Every row's `url` was opened on the row's own `verified` date and returned
   HTTP 200. Nothing pattern-matched, inferred from a sibling document or taken
   from a search-result summary. Re-check with --check-links.
2. `doc`, `publisher`, `statusNote`, `reviewDate`, `position` and `devices`
   (products, exactly as the document lists them) are transcribed from the
   document. `position` is a near-verbatim phrase from the document, never our
   judgement of it: no "restrictive", "preferred" or "open" unless the
   document uses that word.
3. `status` is DERIVED and is the only derived column, by the same rule as the
   diabetes file (derive_status below): "Publisher abolished 01/04/2026" follows
   the publisher PRINTED on the document (an ICB in the ODS abolition list), not
   the geography; "Past review date" / "Current" compare the PRINTED review date
   with today; "No review date printed" is exactly that and never promoted;
   "Review dates printed per section" where the document prints them that way.
4. `category` separates "Ostomy", "Continence" and "Ostomy and continence"
   (one document covering both).
5. `partIX` is the only cross-reference, and it is computed, not researched:
   for each product the document names, the number of Drug Tariff Part IX lines
   in data/drug-tariff-part-ix.json whose product (AMP) name contains it. Part IX
   is NOT re-read here; that file is refreshed by drug-tariff.yml.
6. `bnfChecks`: appliances are not medicines. Where a document names a
   medicine, the BNF page it was checked against and the date are recorded on
   the row; the directory states nothing about the medicine beyond what the
   document says.
7. No framework award claims anywhere in this file.
8. ICB footprints where no ostomy or continence formulary could be found or
   opened are listed by name in `noFormularyFound` / `blocked`, with where we
   looked. Publishing nothing is the correct output on thin evidence.

USAGE
    python3 scripts/build_formulary_positions_ostomy.py               # rebuild the JSON
    python3 scripts/build_formulary_positions_ostomy.py --check-links # re-open every URL

Run stamp_notice.py after this, then verify.py. Scheduled: .github/workflows/formulary-ostomy.yml.
"""
import json
import pathlib
import re
import sys
from datetime import date

ROOT = pathlib.Path(__file__).resolve().parent.parent
OUT = ROOT / "data" / "formulary-positions-ostomy.json"
PART_IX = ROOT / "data" / "drug-tariff-part-ix.json"

# The day every row below was opened and read. Not today's date at run time:
# a scheduled rebuild re-derives status, it does not re-verify the documents.
VERIFIED = "2026-12-09"

BROWSER_UA = ("Mozilla/5.0 (Macintosh; Intel Mac OS X 10_15_7) "
              "AppleWebKit/537.36 (KHTML, like Gecko) Chrome/126.0 Safari/537.36")

ICB_MERGER_SOURCE = (
    "https://digital.nhs.uk/services/organisation-data-service/"
    "upcoming-code-changes/icb-mergers-2026-change-summary"
)

CATEGORIES = ("Ostomy", "Continence", "Ostomy and continence")

# Same first ten columns as formulary-positions.json, so the Formulary tab can
# render both with one renderer; four ostomy-specific columns appended.
SCHEMA = [
    "body",        # area / system, as a rep would name it
    "level",       # the level the SOURCE publishes at, not forced up to ICB
    "publisher",   # exact publishing body as printed
    "doc",         # document title, verbatim
    "status",      # derived — rule 3
    "statusNote",  # the document's own version / approval wording
    "reviewDate",  # as printed, or ""
    "devices",     # products exactly as the document lists them, or ""
    "url",         # HTTP 200 on `verified`
    "verified",
    "category",    # Ostomy | Continence | Ostomy and continence — rule 4
    "position",    # near-verbatim phrase from the document — rule 2
    "partIX",      # computed Part IX cross-reference — rule 5
    "bnfChecks",   # medicines named, with BNF page and date — rule 6
]

# The 36 ICBs live from 01/04/2026 (data/icb-watch.json), short names.
ICBS = [
    "Bath and North East Somerset, Swindon and Wiltshire", "Birmingham and Solihull",
    "Black Country", "Bristol, North Somerset and South Gloucestershire", "Central East",
    "Cheshire and Merseyside", "Cornwall and the Isles of Scilly", "Coventry and Warwickshire",
    "Derby and Derbyshire", "Devon", "Dorset", "Essex", "Gloucestershire", "Greater Manchester",
    "Hampshire and Isle of Wight", "Herefordshire and Worcestershire",
    "Humber and North Yorkshire", "Kent and Medway", "Lancashire and South Cumbria",
    "Leicester, Leicestershire and Rutland", "Lincolnshire", "Norfolk and Suffolk",
    "North East and North Cumbria", "North East London", "Northamptonshire",
    "Nottingham and Nottinghamshire", "Shropshire, Telford and Wrekin", "Somerset",
    "South East London", "South West London", "South Yorkshire",
    "Staffordshire and Stoke-on-Trent", "Surrey and Sussex", "Thames Valley",
    "West Yorkshire", "West and North London",
]

# ---------------------------------------------------------------------------
# The records. Every one was opened and read on VERIFIED. `icb` is the current
# ICB footprint the document's area sits in (used for coverage only).
# ---------------------------------------------------------------------------
RECORDS = [{'icb': 'Bath and North East Somerset, Swindon and Wiltshire',
  'body': 'Bath & North East Somerset, Swindon & Wiltshire',
  'level': 'ICB / APC',
  'publisher': 'BSW ICB (approved by BSW APC)',
  'doc': 'Bath, North East Somerset, Swindon & Wiltshire Continence & Urology Product Formulary',
  'category': 'Continence',
  'statusNote': 'APPROVED BY BSW APC MARCH 2024; Document Review table: V1.3 March 2024 First edition; V1.4 '
                'September 2024',
  'reviewDate': '',
  'position': 'Formulary prepared to give healthcare professionals across BSW localities a workable list of '
              'appliances and devices for the management of bladder and bowel care; guidance to prescribers, '
              'not intended to restrict patient choice',
  'devices': 'Coloplast, Bard, Wellspect HealthCare (SpeediCath Compact, LoFric), Teleflex (and others '
             'listed)',
  'url': 'https://bswtogether.org.uk/medicines/wp-content/uploads/sites/3/2026/10/Continence-and-Urology-Products-Formulary.Final-1.4-Oct-2026-Qufora-disc.-.pdf'},
 {'icb': 'Bath and North East Somerset, Swindon and Wiltshire',
  'body': 'Bath & North East Somerset, Swindon & Wiltshire',
  'level': 'ICB / APC',
  'publisher': 'BSW ICB (approved by BSW APC)',
  'doc': 'BSW Guidelines for Prescribing of Stoma Appliances',
  'category': 'Ostomy',
  'statusNote': 'Approved by BSWAPC 03/2024 with minor update 06/2024',
  'reviewDate': '',
  'position': 'Stoma bags, flanges or belts need to be individually tailored and hence cannot be included in '
              'a formulary; SCNs have devised a limited formulary for stoma accessories; supply route after '
              'SCN contact: Community Pharmacy, Dispensing GP, or Dispensing Appliance Contractor',
  'devices': 'Opus Healthcare Lift Plus 360, Rhodes Pharm StoCare, CliniMed CliniPeel, Coloplast Brava, '
             'Dansac EasiSpray, Respond Healthcare PEEL, Salts Adhesive Remover Spray, ConvaTec Stomahesive '
             'Paste, Salts Flange Extender with Aloe, Respond Comfort Flange Extender, ConvaTec pouch clips '
             '(and others listed)',
  'url': 'https://bswtogether.org.uk/medicines/wp-content/uploads/sites/3/2024/06/BSW-Guidelines-for-Prescribing-of-Stoma-Appliances-June2024FINAL.pdf'},
 {'icb': 'Birmingham and Solihull',
  'body': 'Birmingham & Solihull',
  'level': 'APC',
  'publisher': 'Date Approved by BSSE APC (Birmingham, Sandwell, Solihull and environs Area Prescribing '
               'Committee); hosted on Birmingham and Solihull IMOC formulary',
  'doc': 'Urinary Incontinence Formulary for Adults',
  'category': 'Continence',
  'statusNote': 'November 2016; Date Approved by BSSE APC: January 2017',
  'reviewDate': 'January 2019',
  'position': 'Patients should be registered with the Specialist Continence Team; comprehensive continence '
              'assessment required before considering any continence appliance',
  'devices': 'Prosys Vesica Community catheterisation pack, Rusch Brilliant Aquaflate All Silicone, '
             'Coloplast Folysil X-Tra, Bard Biocath, Bard Lubri-sil Aquafil, Rusch PTFE Aquaflate, '
             'Speedicath, Lofric, Hollister VaPro, Bard Flip Flo catheter valve, Coloplast catheter valve, '
             'Jade Euro valve, Prosys leg bags (and others listed)',
  'url': 'https://www.birminghamandsurroundsformulary.nhs.uk/docs/acg/Incontinence%20appliance%20formulary%20Approved%20January%202017.pdf'},
 {'icb': 'Central East',
  'body': 'Central East (Hertfordshire)',
  'level': 'Community provider service with CCGs',
  'publisher': 'HCT Bladder and Bowel Service, in conjunction with East and North Hertfordshire CCG and '
               'Herts Valley CCG (hosted on NHS Central East ICB site)',
  'doc': 'Catheter Formulary (For use in South and West Hertfordshire and East and North Hertfordshire)',
  'category': 'Continence',
  'statusNote': 'Version 6.0 (Herts file dated Feb 2020); approved by HMMC; Version 5 approved January 2020, '
                'updated February 2020; review date removed and replaced with standard statement',
  'reviewDate': '',
  'position': 'Prescriptions must be authorised and generated by a GP practice/Independent Non-medical '
              'Prescriber (NMP) prior to any delivery of appliances to patients; requests for non-formulary '
              'items must be clinically justifiable and may be challenged',
  'devices': 'Cathejell Mono, Hydro-Caine Gel, Rusch Sympacath AquaFlate, Conveen Optima, Solution R (and '
             'others listed)',
  'url': 'https://www.centraleast.icb.nhs.uk/wp-content/uploads/2026/10/Continence-Formulary-Herts-Feb-2020.pdf'},
 {'icb': 'Central East',
  'body': 'Central East (formerly Bedfordshire, Luton & Milton Keynes)',
  'level': 'APC',
  'publisher': 'Bedfordshire, Luton and Milton Keynes Area Prescribing Committee (APC)',
  'doc': 'Continence Appliance Prescribing Guidelines',
  'category': 'Continence',
  'statusNote': 'Approved by the BLMK Area Prescribing Committee: May 2024. Review date: May 2027 (hosted on '
                'NHS Central East ICB site)',
  'reviewDate': 'May 2027',
  'position': "Guidance listed on the Central East ICB site as 'Continence Appliances - Prescribing "
              "Guidance'; covers indwelling and intermittent catheters, drainage bags, straps, valves, "
              'lubricant gels, maintenance solutions, sheaths, urinals, anal plugs and irrigation',
  'devices': 'Rusch Brilliant/PTFE/Sympacath Aquaflate, Folysil X, Speedicath Compact/Flex, Lofric '
             'Elle/Origo/Hydro, Actreen, Cathejell Mono, Optilube, Simpla (and others listed)',
  'url': 'https://www.centraleast.icb.nhs.uk/wp-content/uploads/2026/09/BLMK-Continence-Appliance-Prescribing-Guidelines-2024_FINAL.pdf'},
 {'icb': 'Central East',
  'body': 'Central East (formerly Cambridgeshire & Peterborough)',
  'level': 'ICB with community provider (CPFT)',
  'publisher': 'Cambridgeshire and Peterborough Integrated Care Board; Cambridgeshire and Peterborough NHS '
               'Foundation Trust (CPFT)',
  'doc': 'System-Wide Guidelines for the Prescribing of Continence appliances and accessories',
  'category': 'Continence',
  'statusNote': 'Ratified by Cambridgeshire and Peterborough Joint Prescribing Group; Date ratified: March '
                "2026; Version number: 5 (listed on Central East ICB site as 'Urinary Continence Formulary "
                "Adults')",
  'reviewDate': 'March 2029',
  'position': 'Products recommended should be the first choice and would be suitable for the majority of '
              'patients; overuse of items should prompt referral to the Bladder and Bowel Specialist nurse',
  'devices': 'Rusch Brilliant Aquaflate, Rusch PTFE Aquaflate, Rusch Sympacath Aquaflate, Biocath Hydrogel, '
             'Folysil open tip, Speedicath, Conveen Prep, Optilube, Suby G (and others listed)',
  'url': 'https://www.centraleast.icb.nhs.uk/wp-content/uploads/2026/09/Continence-formulary-Version-5.pdf',
  'abolished': True},
 {'icb': 'Central East',
  'body': 'Central East (formerly Hertfordshire & West Essex)',
  'level': 'ICB',
  'publisher': 'Hertfordshire and West Essex ICB',
  'doc': 'Stoma Appliance & Accessory Toolkit',
  'category': 'Ostomy',
  'statusNote': 'Version 2.0. Approved by Medicines Optimisation Clinical Leads Group. Approved October '
                '2021, updated December 2023. Superseded Version v1.0',
  'reviewDate': '',
  'position': 'This toolkit is designed for use by any suitably trained Healthcare Professional (HCP) across '
              'Primary Care, within Hertfordshire and West Essex ICS; stoma appliances should be prescribed '
              'by brand',
  'devices': '',
  'url': 'https://www.hcpa.info/wp-content/uploads/2024/04/Stoma-Appliance-Accessories-Toolkit-v2.0.pdf',
  'abolished': True},
 {'icb': 'Central East',
  'body': 'Central East (formerly Cambridgeshire & Peterborough)',
  'level': 'ICB',
  'publisher': 'Cambridgeshire and Peterborough Integrated Care Board',
  'doc': 'Guidelines for Issuing Prescriptions for Incontinence and Stoma Appliances',
  'category': 'Ostomy and continence',
  'statusNote': 'Ratified by Cambridgeshire and Peterborough Joint Prescribing Group; Date ratified: '
                'February 2024; Version number: 2',
  'reviewDate': 'February 2027',
  'position': 'Requests for prescriptions should only be accepted from a Bladder and Bowel specialist nurse, '
              'Stoma specialist nurse, hospital ward staff or district nurse; retrospective prescriptions '
              'will not be issued by the prescriber',
  'devices': '',
  'url': 'https://www.centraleast.icb.nhs.uk/wp-content/uploads/2026/09/20240322-Guidelines-for-issuing-Prescriptions-for-incontinence-and-stoma-appliances-1.pdf',
  'abolished': True},
 {'icb': 'Cheshire and Merseyside',
  'body': 'Cheshire & Merseyside',
  'level': 'ICB',
  'publisher': 'NHS Cheshire and Merseyside (ICB approval; Area Prescribing Group 06 Feb 2026)',
  'doc': 'Urinary Continence Product Formulary',
  'category': 'Continence',
  'statusNote': 'ICB approval date: 19 Feb 2026; Version 1.0',
  'reviewDate': 'February 2028',
  'position': "Formulary 'developed to provide consistent, evidence-based product choice across NHS Cheshire "
              "and Merseyside'; 1st line, 2nd line and Specialist products; 'should be used for all new "
              "patients and all current patients when a re-assessment is due'",
  'devices': 'Prosys All Silicone catheter, Libra All Silicone Foley Catheter, Brillant Plus AquaFlate, '
             'OptiTip all silicone Open Tip catheter, Folysil all silicone open-ended catheter, LINC All '
             'Silicone Open Tipped Suprapubic, Biocath Aquamatic hydrogel coated, Rusch Sympacath AquaFlate '
             'Hydrogel Coated, Instillagel, OptiFlo G citric acid catheter maintenance solution, OptiFlo R '
             '(and others listed)',
  'url': 'https://www.cheshireandmerseysideformulary.nhs.uk/docs/files/urinary_continence_products_v1.0.pdf'},
 {'icb': 'Cheshire and Merseyside',
  'body': 'Cheshire & Merseyside',
  'level': 'ICB',
  'publisher': 'NHS Cheshire and Merseyside (ICB approval; Area Prescribing Group 06 Feb 2026)',
  'doc': 'Stoma Product Formulary',
  'category': 'Ostomy',
  'statusNote': 'ICB approval date: 19 Feb 2026; Version 1.0',
  'reviewDate': 'February 2028',
  'position': "Stoma bags: 'No preferred formulary choice'; 'Stoma bags (pouches) are patient specific and "
              "should be decided by a stoma nurse in collaboration with the patient'. 1st and 2nd line "
              "choices listed for supporting products; 'should be used for all new patients' and at "
              're-assessment',
  'devices': 'StoCare Remove adhesive remover spray, Ostolift adhesive remover spray, StoCare Remove XL, '
             'Offmore adhesive remover spray, Peel adhesive remover spray, StoCare Remove wipes, Salts '
             'adhesive remover wipes, StoCare Protect barrier film spray, Medi Derma-S barrier film pump '
             'spray, Duoderm Extra thin dressing, CeraPlus ostomy skin barrier, Skin Gel protective dressing '
             'wipes, StoCare Protect barrier film wipes, Trio Pearls sachets, Absorb odour neutralising '
             'absorbent gel (and others listed)',
  'url': 'https://www.cheshireandmerseysideformulary.nhs.uk/docs/files/stoma_product_formulary_v1.0.pdf'},
 {'icb': 'Cornwall and the Isles of Scilly',
  'body': 'Cornwall & the Isles of Scilly',
  'level': 'Joint formulary',
  'publisher': 'Kernow Clinical Commissioning Group (Cornwall Joint Formulary website footer)',
  'doc': 'Cornwall Joint Formulary: ch23 Stoma appliances (12 items)',
  'category': 'Ostomy',
  'statusNote': "Chapter page; no version or date printed; page footer 'Kernow Clinical Commissioning Group "
                "2026'",
  'reviewDate': '',
  'position': "Displaying 12 Drugs; some items marked 'Order from CCOMS Direct Purchase only - not for FP10'",
  'devices': '3M Cavilon Durable Barrier Cream, 3M Cavilon Barrier Film Foam Applicator, Ostomy adhesive '
             'removers (Elite), Stoma Paste (Stomahesive Paste), Ostomy skin protectives (StoCare), Ostomy '
             'adhesive plasters (OstoMart Astoa), Ostomy adhesive removers (Lift Plus 360), Ostomy adhesive '
             'removers (Salts), Ostomy adhesive plasters (SecuPlast Hydro)',
  'url': 'https://www.eclipsesolutions.org/Cornwall/info.aspx?chapterid=20'},
 {'icb': 'Cornwall and the Isles of Scilly',
  'body': 'Cornwall & the Isles of Scilly',
  'level': 'Joint formulary',
  'publisher': 'NHS Kernow (Cornwall Joint Formulary)',
  'doc': 'JOINT STOMA FORMULARY (Developed for use across Cornwall; accessory products only, not appliances)',
  'category': 'Ostomy',
  'statusNote': 'Document date: Dec 2018; Drug Tariff Prices: November 2018; compiled by nurse practitioners '
                'and pharmacists from primary and secondary care; linked on the Cornwall Joint Formulary '
                "page as 'NHS Kernow 2019 Accessory Formulary'",
  'reviewDate': 'June 2020',
  'position': 'This Stoma Formulary is for accessory products only and not appliances',
  'devices': 'Trio elite Sting Free Adhesive Remover, SALTS Peri-prep Sensitive no-sting, CliniMed LBF No '
             'Sting Barrier Film (3820), Hollister Adapt (and others listed)',
  'url': 'https://www.eclipsesolutions.org/UploadedFiles/359_2019%20Accessory%20Formulary%20FINAL.pdf'},
 {'icb': 'Coventry and Warwickshire',
  'body': 'Coventry & Warwickshire',
  'level': 'APC / ICB (hosted on Coventry and Warwickshire Area Prescribing Committee Formulary)',
  'publisher': 'Not printed as a publisher line; PDF author metadata NHS Coventry and Warwickshire ICB; '
               'hosted at covwarkformulary.nhs.uk',
  'doc': 'Community Stoma Appliance and Accessories Prescribing Guideline for Adult Patients',
  'category': 'Ostomy',
  'statusNote': 'CG053 Published: May 2026 Version: 1.0',
  'reviewDate': '',
  'position': 'Stoma appliances and accessories should only be prescribed after recommendation from a Stoma '
              'Care Nurse Specialist; requests for prescriptions from appliance contractors without '
              'recommendation from a Specialist Stoma Care Nurse should not be accepted',
  'devices': 'Offmore Adhesive Remover Spray, Peel Adhesive Remover Spray, Salts Adhesive Remover Wipes, '
             'StoCare Remove Medical Adhesive Remover Wipes, Peel Adhesive Remover Wipes, Salts Barrier Film '
             'Wipes, Stocare Protect Barrier Film wipes, Preventox Skin Protecting film wipes, Secura '
             'Barrier Film Wipes, AproDerm Barrier Cream, Cavilon Durable Barrier Cream, LBF Barrier Cream '
             '(and others listed)',
  'url': 'https://www.covwarkformulary.nhs.uk/docs/chapter01/CG053%20Community%20Stoma%20Appliance%20and%20Accessories%20Prescribing%20guidelines.pdf'},
 {'icb': 'Derby and Derbyshire',
  'body': 'Derby & Derbyshire',
  'level': 'Community provider and ICB (joint)',
  'publisher': 'Derbyshire Community Health Services NHS Foundation Trust, Derby and Derbyshire Integrated '
               'Care Board',
  'doc': 'CONTINENCE APPLIANCE PRESCRIBING GUIDELINES (COMMUNITY GUIDELINE)',
  'category': 'Continence',
  'statusNote': 'No version, approval or date printed in the document text (PDF created 24 Apr 2026 per file '
                'metadata)',
  'reviewDate': '',
  'position': 'It is expected that prescribers will preferentially use the products listed in the guidance '
              'for routine use',
  'devices': 'iQ Cath, Rusch Belly Bag, Optilube sterile catheter lubricant, Conveen (and others listed)',
  'url': 'https://www.derbyshiremedicinesmanagement.org.uk/assets/Clinical_Guidelines/Formulary_by_BNF_chapter_prescribing_guidelines/BNF_chapter_7/Continence_PG_Community_Formulary.pdf'},
 {'icb': 'Derby and Derbyshire',
  'body': 'Derby & Derbyshire',
  'level': 'APC',
  'publisher': 'Derbyshire Joint Area Prescribing Committee (JAPC)',
  'doc': 'Guidelines for the prescribing of Stoma Accessories',
  'category': 'Ostomy',
  'statusNote': 'Produced: July 2024 Review: July 2027',
  'reviewDate': 'July 2027',
  'position': 'The Specialist Stoma Nurses have devised a limited formulary for stoma accessories; stoma '
              'bags (pouches), flanges or belts need to be individually tailored and hence cannot be '
              'included in a formulary; supply route Community Pharmacy, Dispensing GP or Dispensing '
              'Appliance Contractor (DAC)',
  'devices': 'Brava adhesive remover spray XL, Dansac EasiSpray, Lifteez non sting medical adhesive remover '
             'wipes, StoCare Remove medical adhesive remover wipes, SkinSafe Non-Sting protective film '
             'spray, Medi Derma-S non-sting spray, Brava Ostomy powder, Brava paste, Stomahesive paste, '
             'Brava Elastic Tape, Salts Flange Extenders (and others listed)',
  'url': 'https://www.derbyshiremedicinesmanagement.org.uk/assets/Clinical_Guidelines/Formulary_by_BNF_chapter_prescribing_guidelines/Appendix_5/Stoma_Guideline.pdf'},
 {'icb': 'Devon',
  'body': 'Devon',
  'level': 'Joint formulary',
  'publisher': 'Devon Formulary and Referral Website (maintained by the NHS Devon Clinical Effectiveness '
               'team)',
  'doc': 'Chapter 18: Continence Care (18.1 Sheath systems to 18.7 Anal irrigation systems)',
  'category': 'Continence',
  'statusNote': 'No version date printed on page opened',
  'reviewDate': '',
  'position': 'Continence products should not be used without assessment of bladder and bowel function by an '
              'appropriate clinician within primary or secondary care',
  'devices': '',
  'url': 'https://southwest.devonformularyguidance.nhs.uk/formulary/chapters/18-continence'},
 {'icb': 'Dorset',
  'body': 'Dorset',
  'level': 'Joint formulary',
  'publisher': 'Dorset Formulary (developed in association with NHS Dorset, Dorset County Hospital, Dorset '
               'Healthcare and University Hospitals Dorset)',
  'doc': 'Formulary Chapter 23: Urinary Management Preferred Product List',
  'category': 'Continence',
  'statusNote': 'No version or approval date printed on the page opened',
  'reviewDate': '',
  'position': 'Continence products on the preferred product list chosen by community health services with '
              'Dorset County, Royal Bournemouth and Poole hospitals; must be used for all new patients and '
              'at re-assessment; does not include intermittent catheters',
  'devices': '',
  'url': 'https://www.dorsetformulary.nhs.uk/chaptersSub.asp?FormularySectionID=23'},
 {'icb': 'Dorset',
  'body': 'Dorset',
  'level': 'Joint formulary',
  'publisher': 'Dorset Formulary (developed in association with NHS Dorset, Dorset County Hospital, Dorset '
               'Healthcare and University Hospitals Dorset)',
  'doc': 'Formulary Chapter 19: Stoma Formulary (Stoma Care Additional Preferred Product List)',
  'category': 'Ostomy',
  'statusNote': 'Review Date : March 2024 (as printed)',
  'reviewDate': 'March 2024',
  'position': 'The Specialist Stoma Nurses across Dorset have agreed a Stoma Care Additional Product '
              'Preferred Formulary; stoma products issued on a separate FP10 prescription sent to the '
              "patient's nominated dispensing organisation",
  'devices': '',
  'url': 'https://www.dorsetformulary.nhs.uk/chaptersSub.asp?FormularySectionID=19'},
 {'icb': 'Gloucestershire',
  'body': 'Gloucestershire',
  'level': 'Joint formulary',
  'publisher': 'Gloucestershire Hospitals NHS Foundation Trust (Gloucestershire Joint Formulary)',
  'doc': 'Gloucestershire Integrated Continence and Urology Products Formulary (Adults)',
  'category': 'Continence',
  'statusNote': 'Summary of changes 24/02/2026 (file Feb 2026)',
  'reviewDate': '',
  'position': 'Prepared to give healthcare professionals across Gloucestershire NHS a workable list of '
              'appliances and devices for the management of bladder and bowel care; guidance to prescribers, '
              'not intended to restrict patient choice',
  'devices': 'Manfred Sauer, Hollister, Bard Medical, Teleflex, Wellspect, Coloplast (and others listed)',
  'url': 'https://www.gloshospitals.nhs.uk/media/documents/Continence_and_Urology_Products_Formulary_Adult_final_Feb_2026.pdf'},
 {'icb': 'Gloucestershire',
  'body': 'Gloucestershire',
  'level': 'Joint formulary',
  'publisher': 'Gloucestershire Hospitals NHS Foundation Trust (Gloucestershire Joint Formulary)',
  'doc': 'Stoma Product Formulary (November 2025)',
  'category': 'Ostomy',
  'statusNote': 'November 2025',
  'reviewDate': '',
  'position': 'Prepared to give healthcare professionals across Gloucestershire NHS a workable list of '
              'appliances and devices for the management of Stoma Care; guidance to prescribers and not '
              'intended to restrict patient choice; new stoma items not added to repeat unless initiated and '
              'approved by an NHS employed stoma nurse',
  'devices': 'StoCare Remove, Salts adhesive remover, Respond Healthcare OPA50, Rhodes StoCare Protect, Opus '
             'Healthcare 6601, Coloplast elastic tape 12070, Coloplast belt 12072, Dansac x-tra strips, '
             'Salts Flange Extender, Convatec S106 (and others listed)',
  'url': 'https://www.gloshospitals.nhs.uk/media/documents/Stoma_formulary_November_2025.pdf'},
 {'icb': 'Hampshire and Isle of Wight',
  'body': 'Hampshire & Isle of Wight',
  'level': 'Community provider service',
  'publisher': 'HIOW Community Healthcare NHS Trust',
  'doc': 'HIOW Catheter and Sheath Appliance Formulary Version 3.0',
  'category': 'Continence',
  'statusNote': 'Approved: June 25; Review: June 25',
  'reviewDate': 'June 2025',
  'position': "Evidence-based continence formulary 'to provide a list of urinary products that can be used "
              "for most patients'; products tiered Preferred / 2nd line / Qualified choices",
  'devices': 'SpiritCare All Silicone catheter, SpiritCare leg bag (and others listed)',
  'url': 'https://www.hantsiow.icb.nhs.uk/application/files/7117/5976/5234/Catheter_and_sheath_formulary.pdf'},
 {'icb': 'Hampshire and Isle of Wight',
  'body': 'Hampshire & Isle of Wight',
  'level': 'Community provider service',
  'publisher': 'HIOW Community Healthcare NHS Trust',
  'doc': 'HIOW Intermittent Self-Catheter Appliance Formulary V4.0',
  'category': 'Continence',
  'statusNote': 'Approved: June 2025',
  'reviewDate': 'June 2027',
  'position': "'Intermittent Catheterisation (ISC) should be considered as first line and gold standard for "
              "bladder drainage'; tiered First/Second/Third choice",
  'devices': 'Bullens HiSlip Plus, Prosys Sensacath Aqua, Convatec GentleCath Glide, SafetyCat (and others '
             'listed)',
  'url': 'https://www.hantsiow.icb.nhs.uk/application/files/6317/5949/5207/Intermittent_Self-Catheter_Appliance_Formulary.pdf'},
 {'icb': 'Hampshire and Isle of Wight',
  'body': 'Hampshire & Isle of Wight',
  'level': 'ICB',
  'publisher': 'Hampshire and Isle of Wight Integrated Care Board (ICB)',
  'doc': 'Prescribing of Stoma Leakage Notification Systems Position Statement',
  'category': 'Ostomy',
  'statusNote': 'Version 1.0, August 25, 2025',
  'reviewDate': 'August 2027',
  'position': "'Hampshire and Isle of Wight Integrated Care Board (ICB) does not support the prescribing of "
              "stoma leakage notification systems'",
  'devices': 'Heylo (named as example)',
  'url': 'https://www.hantsiow.icb.nhs.uk/application/files/5517/6416/1265/Position_statement_Stoma_leakage_system_August_25_Final___002.pdf'},
 {'icb': 'Hampshire and Isle of Wight',
  'body': 'Hampshire & Isle of Wight',
  'level': 'Community provider service',
  'publisher': 'Solent NHS Trust Specialist Stoma Care Service (as named in document introduction)',
  'doc': 'STOMA CARE FORMULARY JUNE 2023',
  'category': 'Ostomy',
  'statusNote': 'Document dated June 2023; hosted on Hampshire and Isle of Wight ICB site',
  'reviewDate': '',
  'position': "Accessory list with quantities; 'PLEASE REFER TO snhs.enquiriesstomacare@nhs.net IF YOU WOULD "
              "LIKE US TO PROVIDE A CLINICAL AND PRODUCT REVIEW FOR YOUR PATIENTS'",
  'devices': 'Coloplast Brava tape, StoCare adhesive remover spray, Convatec System 2 Belt, Coloplast Mio '
             'Belt, AMI Medical SupportX Belt, Absorb gel, Coloplast Irrigator bag, Convatec Stomahesive '
             'Paste, Coloplast Brava Paste, Brava ostomy Powder, Salts Secuplast Aloe Rings, Hollister Adapt '
             'Rings, Salts Peri-Prep Sensitive, Comfeel barrier cream, Dansac Nova Mini Cap (and others '
             'listed)',
  'url': 'https://www.hantsiow.icb.nhs.uk/application/files/6116/8855/7681/Formulary_May_2023_GP_finaljune2023.pdf'},
 {'icb': 'Hampshire and Isle of Wight',
  'body': 'Hampshire & Isle of Wight',
  'level': 'Community provider service',
  'publisher': 'Solent NHS Trust Specialist Stoma Care Service (as named in document introduction)',
  'doc': 'Stoma Care Formulary Accessories June 2023',
  'category': 'Ostomy',
  'statusNote': "June 2023; 'reviewed on a yearly basis'",
  'reviewDate': '',
  'position': "Formulary 'to provide a list of stoma care accessories which should be selected for "
              "approximately 90% of prescribing in this area'",
  'devices': '',
  'url': 'https://www.hantsiow.icb.nhs.uk/application/files/1116/8855/7677/Long_Version_accessories_Stoma_Care_Prescribing_formulary_final_June2023.pdf'},
 {'icb': 'Herefordshire and Worcestershire',
  'body': 'Herefordshire & Worcestershire',
  'level': 'ICS / ICB-hosted (HWICS)',
  'publisher': 'HWICS (footer: HWICS Community Appliance Formulary; original approved by HW Medicines and '
               'Prescribing Committee)',
  'doc': 'Community Continence Appliance Formulary',
  'category': 'Continence',
  'statusNote': 'HWICS Community Appliance Formulary v1.2.1 Published August 2026; Original approved by HW '
                'Medicines and Prescribing Committee May 2023',
  'reviewDate': 'March 2027',
  'position': 'Prepared by the Community Bladder and Bowel health teams (i.e. continence services); provides '
              'guidance to prescribers for first and second line products only and is not intended to '
              'restrict patient choice; prescriptions must not be issued retrospectively',
  'devices': 'Prosys Vesica Community Catheterisation Pack, Bard Biocath Comprehensive Care Foley Tray, Bard '
             'Biocath Aquamatic hydrogel coated latex, Rusch Brillant AquaFlate All silicone, LoFric Origo, '
             'LoFric Sense, iQ Cath, Conveen Optima, Conveen Prep, Prosys leg bags P500L/P500S, Liberty leg '
             'bag sleeve, Uro-Tainer Twin Suby G, Optiflo G, Optiflo R (and others listed)',
  'url': 'https://www.hwics.org.uk/application/files/4317/8643/9495/HW_Continence_Appliance_Formulary_v1.2.1_11082026.pdf'},
 {'icb': 'Humber and North Yorkshire',
  'body': 'Humber & North Yorkshire',
  'level': 'APC',
  'publisher': 'Hull & East Riding Prescribing Committee',
  'doc': 'Catheter and Continence Equipment [Adults]- First Line Prescribing Formulary Guide',
  'category': 'Continence',
  'statusNote': 'Approved by HERPC: Mar 2019; Developed by Bladder & Bowel Health Specialist Service (CHCP) '
                'in conjunction with the Medicines Optimisation team',
  'reviewDate': 'March 2022',
  'position': 'Guidance on prescribing continence appliances in primary care within Hull and ERY Clinical '
              'Commissioning Groups',
  'devices': 'Optilube 6ml/11ml syringe sterile, Optilube Active CHG free, Rusch Aquaflate All PTFE, Rusch '
             'Sympacath Aquaflate, Prosys All silicone foley (Clinisupplies), Prosys Non-sterile 2 litre '
             'drainable night bag (Clinisupplies) (and others listed)',
  'url': 'https://www.hey.nhs.uk/wp/wp-content/uploads/2016/03/catheterContinenceEquipment.pdf'},
 {'icb': 'Humber and North Yorkshire',
  'body': 'Humber & North Yorkshire',
  'level': 'ICB/CCG medicines optimisation (legacy)',
  'publisher': 'North of England Commissioning Support, Medicines Optimisation (for NHS North East '
               'Lincolnshire CCG)',
  'doc': 'Guidance on prescribing continence appliances in primary care in North East Lincolnshire Clinical '
         'Commissioning Group (NEL Continence Formulary)',
  'category': 'Continence',
  'statusNote': "Version issue date 13/01/2017; Date of MO Q&G approval 20/01/2017; listed as 'expired "
                "December 2019' on the Humber and North Yorkshire formulary page that links to it",
  'reviewDate': 'December 2019',
  'position': 'To inform prescribers in North East Lincolnshire about the continence formulary',
  'devices': 'Rusch Sympacath Aquaflate Hydrogel, Rusch Sympacath Aquaflate All Silicone, Rusch Aquaflate '
             'All PTFE Coated latex foley catheter, Cathejell Lidocaine, Instillagel (and others listed)',
  'url': 'https://www.northernlincolnshireapc.nhs.uk/wp-content/uploads/2018/10/MOPP-024-V1-Continence-Formulary-NEL-2.pdf'},
 {'icb': 'Humber and North Yorkshire',
  'body': 'Humber & North Yorkshire',
  'level': 'APC',
  'publisher': 'Northern Lincolnshire Area Prescribing Committee',
  'doc': 'Guidelines for the Prescribing of Stoma Care Appliances in Primary Care',
  'category': 'Ostomy',
  'statusNote': 'VERSION 1; Date Approved 14/06/2018; Approved By Area Prescribing Committee; listed as '
                "'expired January 2020' on the Humber and North Yorkshire formulary page that links to it",
  'reviewDate': '14/06/2020',
  'position': 'New stoma products should only be prescribed on the advice of the Colorectal/ Stoma '
              'Specialist Nurse',
  'devices': 'Dansac EasiSpray adhesive remover, OstoMart OstoPEEL No Sting Medical Adhesive Remover (Apple, '
             'Blackberry, Mint), ConvaTec Orahesive Powder (and others listed)',
  'url': 'https://www.northernlincolnshireapc.nhs.uk/wp-content/uploads/2018/08/stoma-care-Northern-Lincolnshire-Area-prescribing-Committee-Guidelines-for-the-Prescribing-v1-20180614.pdf'},
 {'icb': 'Humber and North Yorkshire',
  'body': 'Humber & North Yorkshire',
  'level': 'APC',
  'publisher': 'Hull & East Riding Prescribing Committee',
  'doc': 'Guidelines for the Prescribing of Stoma Care Appliances in Primary Care',
  'category': 'Ostomy',
  'statusNote': "Approved HERPC: May 2017; listed as 'expired May2020' on the Humber and North Yorkshire "
                'formulary page that links to it',
  'reviewDate': 'May 2020',
  'position': 'to provide basic information and a resource to prescribers on cost effective stoma care '
              'prescribing; further advice from the stoma care nurse specialists',
  'devices': '',
  'url': 'https://www.hey.nhs.uk/wp/wp-content/uploads/2016/03/stomaCareAppliance.pdf'},
 {'icb': 'Kent and Medway',
  'body': 'Kent & Medway',
  'level': 'Joint formulary',
  'publisher': 'Kent and Medway (publisher not printed on document)',
  'doc': 'Kent and Medway Catheter and Accessories First Choice List',
  'category': 'Continence',
  'statusNote': "Reviewed December 2018; formulary page notes 'Please note this list is currently under "
                "review'",
  'reviewDate': '',
  'position': "First choice list of catheters and accessories; 'This list will be reviewed in 2 years from "
              "publication'",
  'devices': 'Silicone long term catheters, latex long term catheters, short term catheters, intermittent '
             'catheters, leg bags, night bags, catheter accessories (and others listed); e.g. Prosys all '
             'silicone catheter, L.In.C. all silicone catheter',
  'url': 'https://www.kentandmedwayformulary.nhs.uk/media/miifmrfa/kmicb-catheter-and-accessories-first-choice-list-december-2018.pdf'},
 {'icb': 'Kent and Medway',
  'body': 'Kent & Medway',
  'level': 'Joint formulary',
  'publisher': 'Kent and Medway Joint Medicines Formulary (Approved by: IMOC)',
  'doc': 'Kent and Medway Stoma Accessory Product Formulary',
  'category': 'Ostomy',
  'statusNote': 'Approved by: IMOC Ratified Date: April 2026',
  'reviewDate': 'April 2029',
  'position': 'Lists accessory products by category with maximum monthly quantities (e.g. adhesive remover '
              'spray maximum 3 bottles per month)',
  'devices': 'Ostolift remover spray, Stocare remove adhesive remover, Clinipeel no sting adhesive remover, '
             'Lifteez non sting medical adhesive remover, Comfort flange extenders, Ultraframe flange '
             'extenders, Clinifilm barrier spray, Stocare protect skin barrier spray, Mediderma-S medical '
             'barrier spray, Clinifilm wipes, Salts barrier film wipes, Orahesive powder, Brava ostomy '
             'powder, Adapt powder (and others listed)',
  'url': 'https://www.kentandmedwayformulary.nhs.uk/media/1vkd4hqh/km-joint-stoma-accessories-formulary.pdf'},
 {'icb': 'Kent and Medway',
  'body': 'Kent & Medway',
  'level': 'ICB',
  'publisher': 'Kent & Medway ICB (Medicines Optimisation Team, Kent & Medway Integrated Care Board)',
  'doc': 'Prescribing of Adhesive Remover Sprays/Wipes for Stoma Care Position Statement',
  'category': 'Ostomy',
  'statusNote': 'Version 1.0; Date ratified V1 August 2024, V2 September 2024',
  'reviewDate': '',
  'position': 'Kent & Medway ICB recommends 1st line StoCare Remove Medical Adhesive Remover Spray; wipes '
              'only if dexterity issues',
  'devices': 'StoCare Remove Medical Adhesive Remover Spray, Clinipeel Stoma Adhesive Remover Spray, StoCare '
             'Remove Non Sting Medical Adhesive Remover Wipes',
  'url': 'https://www.kentandmedwayformulary.nhs.uk/media/ylrgz2m5/v2-stoma-adhesive-remover-sprays-wipes-position-statement-v-01-km.pdf'},
 {'icb': 'Leicester, Leicestershire and Rutland',
  'body': 'Leicester, Leicestershire & Rutland',
  'level': 'APC',
  'publisher': 'LLR APC (Leicester, Leicestershire and Rutland Area Prescribing Committee)',
  'doc': 'LLR Continence Prescribing Formulary',
  'category': 'Continence',
  'statusNote': 'Date written/reviewed October 2023; Date of next review March 2025; Approved by LLR APC '
                '5.9.17; Version 1.9 (review date has passed; still hosted)',
  'reviewDate': 'March 2025',
  'position': 'Aim is to identify the most appropriate use of urinary and intermittent catheters, penile '
              'sheaths, urine drainage bags and associated accessories for use in the community; not '
              'intended to restrict patient choice',
  'devices': 'SpeediCath Compact, SpeediCath Flex, SensaCath hydrophilic catheter, LoFric Origo, LoFric '
             'Elle, Folysil X-Tra, Rusch PTFE Aquaflate, Bard Biocath Aquamatic, Bard Lubri-Sil Aquafil, '
             'Optiflo S, Optiflo G, Optiflo R (and others listed)',
  'url': 'https://www.areaprescribingcommitteeleicesterleicestershirerutland.nhs.uk/wp-content/uploads/2018/08/LLR-Continence-Formulary.pdf'},
 {'icb': 'Leicester, Leicestershire and Rutland',
  'body': 'Leicester, Leicestershire & Rutland',
  'level': 'APC',
  'publisher': 'Leicester, Leicestershire and Rutland Area Prescribing Committee (LLR APC) (document header: '
               'LLRAPC)',
  'doc': 'LLRAPC STOMA Appliances and accessories Formulary and Prescribing Guidance',
  'category': 'Ostomy',
  'statusNote': 'Date of preparation July 22; Date of next review July 2025; Approved by LMSG July 2022; '
                'Version 2.0 (review date has passed; still hosted)',
  'reviewDate': 'July 2025',
  'position': 'Requests for such items should only be considered if recommended by the Stoma Care Nurse; '
              'patients have a choice of dispensing appliance contractor (DAC) or community pharmacy',
  'devices': 'Clinimed adhesive remover sprays and wipes, Brava (Coloplast) lubricating gel sachets, '
             'Hollister (Adapt) lubricating gel sachets, Respond (Glide) lubricating gel sachets (and others '
             'listed)',
  'url': 'https://www.areaprescribingcommitteeleicesterleicestershirerutland.nhs.uk/wp-content/uploads/2015/05/StomaGuidelines.pdf'},
 {'icb': 'Lincolnshire',
  'body': 'Lincolnshire',
  'level': 'ICB / Lincolnshire Prescribing and Clinical Effectiveness (PACEF) site',
  'publisher': "Not printed on the document (hosted on lincolnshire-pacef.nhs.uk, 'Lincolnshire Prescribing "
               "and Clinical Effectiveness')",
  'doc': 'Stoma Appliances and Accessories Formulary',
  'category': 'Ostomy',
  'statusNote': "Version 1; Approved: June 2026 (site link text: 'Stoma Appliances Accessories Formulary May "
                "2026')",
  'reviewDate': 'June 2028',
  'position': 'abbreviated formulary developed to support prescribers by clearly identifying items that '
              'should not be prescribed and giving guidance on appropriate prescribing quantities',
  'devices': '',
  'url': 'https://lincolnshire-pacef.nhs.uk/application/files/6817/8092/6017/20260511-Stoma_Appliances__Accesories_Formulary.pdf'},
 {'icb': 'Norfolk and Suffolk',
  'body': 'Norfolk & Suffolk (formerly Norfolk & Waveney)',
  'level': 'ICB',
  'publisher': 'NHS Norfolk And Waveney ICB in collaboration with Norfolk Community Health & Care Trust, '
               'East Coast Community Health, NNUH, and JPUH',
  'doc': 'Bladder and Bowel Formulary and Prescribing Guide 2026 (Continence Formulary Norfolk and Waveney '
         'ICB)',
  'category': 'Continence',
  'statusNote': 'Version 4.1; First Line, Second Line and Specialist Recommended Choices; reviewed in '
                'collaboration with the Bladder and Bowel Health Service NCHC and ECCH teams',
  'reviewDate': 'August 2027',
  'position': 'A comprehensive continence assessment is required before considering any continence appliance',
  'devices': 'Prosys All-Silicone Catheter (foley) 2 way, Coloplast Folysil All Silicone Open Ended, Rusch '
             'drainable night bags, Prosys sterile drainage bags, CliniMed Clinisure silicone sheath, '
             'Conveen Optima, SpeediCath, Curan Lady, Peristeen System (and others listed)',
  'url': 'https://nwknowledgenow.nhs.uk/wp-content/uploads/2026/03/Continence-Formulary-March-2026.pdf',
  'abolished': True},
 {'icb': 'Norfolk and Suffolk',
  'body': 'Norfolk & Suffolk (formerly Norfolk & Waveney)',
  'level': 'ICB',
  'publisher': 'Medicines Optimisation Team Norfolk & Waveney ICB',
  'doc': 'Norfolk & Waveney Agreed Fair Usage Policy Stoma Miscellaneous Appliances',
  'category': 'Ostomy',
  'statusNote': 'Version 6; Issue date: Feb 2026; Approved by Head of Clinical Experience & Delivery; '
                'Authorised by Medicines Optimisation Programme Board',
  'reviewDate': 'February 2027',
  'position': 'New products/samples should ONLY be initiated by Hospital/Community Stoma Team; retrospective '
              '& prospective prescription requests for new items from dispensers should be declined',
  'devices': 'Ostolift, Lift Plus 360 Citrus, Lift Plus 360, CliniPeel No sting, Refresh 3 in 1, Lifteez, '
             'Salts wipes, Medicare Derma S wipes, Pelican Platinum with Vit E, Cavilon pump spray 28ml, '
             'Medi Derma-S Barrier Cream, Essenta Diamond sachets, Absorb Neutralising sachets (and others '
             'listed)',
  'url': 'https://nwknowledgenow.nhs.uk/wp-content/uploads/2026/02/StomaFUP_March2026_PPMO_Gastro.pdf',
  'abolished': True},
 {'icb': 'Norfolk and Suffolk',
  'body': 'Norfolk & Suffolk (formerly Suffolk & North East Essex)',
  'level': 'APC',
  'publisher': 'Suffolk ICB Medicines Optimisation Teams; Approved by the Suffolk and North East Essex Area '
               'Prescribing Committee',
  'doc': 'Position Statement on the Prescribing of Appliances in Suffolk',
  'category': 'Ostomy and continence',
  'statusNote': "Final. Version 2, May 2023. (printer publisher is 'Suffolk ICB'; abolished flag left false "
                'as the printed name is not one on the list)',
  'reviewDate': 'May 2024',
  'position': 'New products must only be initiated following an appliance review by a specialist clinician; '
              "repeat requests initiated by the patient, the patients' carer or their specialist clinician "
              'direct to the GP practice',
  'devices': '',
  'url': 'https://nwknowledgenow.nhs.uk/wp-content/uploads/2026/11/SNEE-Position-Statement-on-the-Prescribing-of-Appliances-May-2023.pdf'},
 {'icb': 'North East London',
  'body': 'North East London',
  'level': 'Community provider service with CCG medicines management',
  'publisher': 'Adult Integrated Continence Service (AICS) in conjunction with NHS City and Hackney Clinical '
               "Commissioning Group's medicines management team (hosted on NHS North East London primary "
               'care site)',
  'doc': 'Continence Formulary - A guide for clinicians about continence products available on prescription.',
  'category': 'Continence',
  'statusNote': "No version/date printed; document states 'This formulary will be updated annually'",
  'reviewDate': '',
  'position': 'The intention is that this formulary must be used for all new patients and for current '
              'patients when a re-assessment is due; GP Practices should not issue prescriptions '
              'retrospectively to any Dispensing Appliance Contractors (DACs)',
  'devices': 'Cath-It, Optilube sterile lubricating jelly, Instillagel, RUSCH PTFE AQUAFLATE, RUSCH '
             'SYMPACATH AQUAFLATE, RUSCH BRILLIANT AQUAFLATE, Uro-Tainer, Suby G, Solution R, Simpla G (and '
             'others listed)',
  'url': 'https://primarycare.northeastlondon.icb.nhs.uk/wp-content/uploads/2023/12/Continence-formulary.pdf'},
 {'icb': 'North East London',
  'body': 'North East London',
  'level': 'Joint document (legacy CCGs and acute trust stoma service)',
  'publisher': 'Waltham Forest CCG, Tower Hamlets CCG, Newham CCG and Barts Health stoma service (hosted on '
               'NHS North East London primary care site)',
  'doc': 'Stoma Prescribing Guidelines',
  'category': 'Ostomy',
  'statusNote': 'Produced in collaboration with Waltham forest CCG, Tower Hamlets CCG, Newham CCG and Barts '
                'Health stoma service. July 2016',
  'reviewDate': '',
  'position': 'Prescribing of these products is expected to be continued in Primary Care after discharge by '
              'the stoma service; GP prescribers will not furnish a prescription in advance of a delivery',
  'devices': 'Ostopeel Medical Adhesive Remover Spray, Easispray adhesive remover spray, Peel Easy, Brava '
             'adhesive remover spray, Lift plus citrus spray, Ostoseal protective powder, orahesive powder, '
             'Brava ostomy powder, No sting barrier film spray, LBF no sting barrier spray, Clingfilm '
             'barrier wipe, Adapt barrier rings, Secuplast mouldable seal, Ostozyme, Otomist (and others '
             'listed)',
  'url': 'https://primarycare.northeastlondon.icb.nhs.uk/wp-content/uploads/2023/12/Stoma-Prescribing-Guidelines-FINAL-TH-version.pdf'},
 {'icb': 'North East and North Cumbria',
  'body': 'North East & North Cumbria',
  'level': 'Joint formulary',
  'publisher': 'Developed in conjunction with: Newcastle upon Tyne Hospitals NHS Foundation Trust; Gateshead '
               'Health NHS Foundation Trust; Northumbria Health Care NHS Foundation Trust; North Cumbria '
               'Integrated Care NHS Foundation Trust',
  'doc': 'North of Tyne Gateshead & North Cumbria Urinary Continence Enablement Products and Devices '
         'Formulary 2024',
  'category': 'Continence',
  'statusNote': 'Version 6; Implemented: Nov 2024; Approved by: North East and North Cumbria Clinical '
                'Effectiveness and Governance Subcommittee Oct 2024',
  'reviewDate': 'July 2027',
  'position': 'Continence enablement products and devices should be prescribed following advice from the '
              'Urogynaecology /Urological department / Specialist Continence Service or General Practitioner',
  'devices': 'Clinisupplies Flofit Standard, Clinisupplies Flofit Pop-On, Clinisupplies Flofit Wide Band, BD '
             'Clear advantage Spirit Standard Style 1, BD Clear advantage Spirit Pop-On Style 2, BD Clear '
             'advantage Spirit Wide Style 3, BD Clear advantage Aloe, Clinimed Clinisure Sheath Standard, '
             'Imedicare (and others listed)',
  'url': 'https://ntag.nhs.uk/wp-content/uploads/2024/11/NoTGNC-Urinary-Continence-Enablement-Products-and-Devices-Formulary-Guideline-V6-approved-1.pdf'},
 {'icb': 'North East and North Cumbria',
  'body': 'North East & North Cumbria',
  'level': 'Joint formulary',
  'publisher': 'Developed in conjunction with: North East and North Cumbria Integrated Care Board (ICB); '
               'Newcastle upon Tyne Hospitals NHS Foundation Trust; Gateshead Health NHS Foundation Trust; '
               'Northumbria Health Care NHS Foundation Trust; North Cumbria Integrated care NHS Foundation '
               'Trust',
  'doc': 'North of Tyne, Gateshead and North Cumbria Urinary Catheter Care Product Formulary 2023',
  'category': 'Continence',
  'statusNote': 'Version 7; Implemented: 01/20240/2023 (as printed); Review date: 10/2026 (extended to '
                '10/2027) Review date as printed: “10/2026 (extended to 10/2027)”.',
  'reviewDate': 'October 2027',
  'position': 'Primary care: urinary catheters packaged in single units, prescribed x 3 initially but only 2 '
              'to be added to repeat prescription, reviewed if the patient has more than 6 catheters in a '
              'year',
  'devices': 'Clinisupplies Prosys All Silicone, Rüsch Brillant AquaFlate All-Silicone, Coloplast Folysil '
             'X-Tra prefilled syringe All Silicone, Coloplast All Silicone, BD Biocath Lubrisil Aquafil '
             'prefilled syringe All Silicone, Flexicare All Silicone, Mediplus All Silicone prefilled '
             'syringe, LINC All Silicone prefilled syringe (and others listed)',
  'url': 'https://ntag.nhs.uk/wp-content/uploads/2026/11/NoTGNC-Catheter-Formulary-2023-V7-review-date-extended.pdf'},
 {'icb': 'North East and North Cumbria',
  'body': 'North East & North Cumbria',
  'level': 'ICB',
  'publisher': 'Medicines Optimisation Team NENC ICB (approved by NENC Clinical Effectiveness & Governance '
               '(CEG) Subcommittee)',
  'doc': 'Prescribing Guideline for Management of Stoma (Colostomy, Ileostomy and Urostomy) in adult '
         'patients North East and North Cumbria',
  'category': 'Ostomy',
  'statusNote': 'Version 1; Approved by NENC Clinical Effectiveness & Governance (CEG) Subcommittee; '
                'Published 13th February 2025',
  'reviewDate': 'February 2027',
  'position': 'only those items recommended by a stoma care specialist should be prescribed; stoma bags '
              '(pouches) and flanges need to be individually tailored and hence are not included in a '
              'formulary; patients choose a Dispensing Appliance Contractor (DAC) or local community '
              'pharmacy',
  'devices': '',
  'url': 'https://ntag.nhs.uk/wp-content/uploads/2025/02/Prescribing-Guideline-for-Stoma-Care-in-Adults-NENC-approved-Feb-2025.pdf'},
 {'icb': 'Nottingham and Nottinghamshire',
  'body': 'Nottingham & Nottinghamshire',
  'level': 'APC (Countywide Continence Formulary Group)',
  'publisher': 'Nottinghamshire Area Prescribing Committee (host nottsapc.nhs.uk); document names the '
               'Countywide Continence Formulary Group and carries a Nottingham CityCare Partnership CIC '
               'copyright line',
  'doc': 'Nottingham & Nottinghamshire Continence Appliance Formulary',
  'category': 'Continence',
  'statusNote': 'V 11.0 Last reviewed: May 2026. Review date: See individual sections (e.g. intermittent '
                'urinary catheters next review February 2028)',
  'reviewDate': 'See individual sections',
  'position': 'The Continence Formulary must be used when undertaking a new patient assessment where '
              'products need to be prescribed; changes only by the Countywide Continence Formulary Group',
  'devices': 'LentisCath Hydrophilic Catheter, BD Ready-To-Use Hydrophilic Catheter, SensaCath Hydrophilic '
             'Intermittent Catheter, Speedicath (and others listed)',
  'url': 'https://www.nottsapc.nhs.uk/media/5rubuvpy/continence-formulary-and-guidance.pdf'},
 {'icb': 'Nottingham and Nottinghamshire',
  'body': 'Nottingham & Nottinghamshire',
  'level': 'APC',
  'publisher': 'Nottinghamshire Area Prescribing Committee (host nottsapc.nhs.uk; publisher not printed on '
               'the PDF)',
  'doc': 'Nottinghamshire Stoma Ancillary Items Formulary (footer: Nottingham Stoma Ancillary Formulary. '
         'Version 4)',
  'category': 'Ostomy',
  'statusNote': 'Version 4. Last reviewed: June 2025. Review date: June 2027',
  'reviewDate': 'June 2027',
  'position': 'Non-formulary products should not be routinely prescribed except on the specific '
              'recommendation of the stoma nurse; bag pouches: no preferred brand, patient-specific and '
              'decided by a stoma nurse',
  'devices': 'Stocare Remove Adhesive Remover Spray, Ostolift adhesive remover spray, Lift Plus 360 adhesive '
             'remover, Adapt No-Sting adhesive remover aerosol, Clinipeel No Sting Adhesive Remover Spray, '
             'Respond Refresh 3 in 1 Spray, Hollister Skin Gel Protective wipes, Coloplast Derma-gard Skin '
             'Wipes, AproDerm Barrier Cream, Cavilon No Sting barrier film foam applicator, Adapt Stoma '
             'Powder, Brava Ostomy Powder, Orahesive Powder, Salts Stoma Paste, Adapt paste (and others '
             'listed)',
  'url': 'https://www.nottsapc.nhs.uk/media/5owdfb1b/stoma-ancillaries-formulary.pdf'},
 {'icb': 'Shropshire, Telford and Wrekin',
  'body': 'Shropshire, Telford & Wrekin',
  'level': 'Legacy CCG guide (Shropshire CCG Primary Care Support Team / Telford CCG Medicine Management '
           'Team named as contacts)',
  'publisher': 'Not printed on cover; contacts listed as Shropshire CCG Primary Care Support Team Medicines '
               'Optimisation Team and Telford CCG Medicine Management Team',
  'doc': 'Shropshire Continence Prescribing Guide',
  'category': 'Continence',
  'statusNote': 'Version 5 December 2017',
  'reviewDate': 'December 2020',
  'position': 'Provides guidance to prescribers for first line products only and is not intended to restrict '
              'patient choice; GP Practices should not issue prescriptions retrospectively for any '
              'Dispensing Appliance Contractor (DAC)',
  'devices': 'Sympacath Aquaflate, Brillant Aquaflate, PTFE Aquaflate, Speedicath, Speedicath Compact '
             'Female, Speedicath Compact Plus Female, Speedicath Control, Simpla Catheter valve, Prosys leg '
             'bags, Dressit dressing pack (and others listed)',
  'url': 'https://www.shropshiretelfordandwrekin.nhs.uk/wp-content/uploads/shropshire-continence-prescribing-guide-12012018-3.pdf'},
 {'icb': 'Shropshire, Telford and Wrekin',
  'body': 'Shropshire, Telford & Wrekin',
  'level': 'ICB',
  'publisher': 'NHS Shropshire, Telford and Wrekin, Medicines Optimisation Team',
  'doc': 'Stoma Prescribing Guidelines and Formulary',
  'category': 'Ostomy',
  'statusNote': 'V2.0; Approved by Area Prescribing Committee February 2022. Reviewed November 2025.',
  'reviewDate': 'November 2027',
  'position': 'New appliance or accessory requests must be approved by a stoma care nurse before being '
              'prescribed; supply route may be Community Pharmacy, Dispensing GP or Dispensing Appliance '
              'Contractor (DAC)',
  'devices': 'StoCare adhesive remover spray, EasiSpray, OstoPeel, Salts adhesive remover spray, Brava '
             'adhesive remover spray, Pelican wipes, Salts wipes, OstoMart, StoCare wipes, Medi Derma-S '
             'Non-Sting, Clinishield, Pelican Protect Plus Non-Sting Spray, StoCare protect, Salts Barrier '
             'Film Wipes, Independence Absorbent Strips (and others listed)',
  'url': 'https://www.shropshiretelfordandwrekin.nhs.uk/wp-content/uploads/20251104-Stoma-Prescribing-Guidelines-and-Formulary.pdf'},
 {'icb': 'Somerset',
  'body': 'Somerset',
  'level': 'Legacy CCG medicines management team with Taunton and Somerset and Yeovil stoma nurses',
  'publisher': 'Somerset CCG Medicines Management team',
  'doc': 'STOMA SERVICE: SUGGESTED APPLIANCE QUANTITIES & PREFERRED PRODUCT LIST FOR STOMA ACCESSORIES - '
         'QUICK REFERENCE GUIDE',
  'category': 'Ostomy',
  'statusNote': 'Version 11; Prices from DT Sept 2018',
  'reviewDate': '',
  'position': 'Developed and reviewed by the Somerset CCG Medicines Management team, in liaison with the '
              'stoma nurses from Taunton and Somerset trust (TST) and Yeovil hospital (YDH)',
  'devices': 'StoCare Remove, Opus Healthcare Lift Plus 360, Salts Adhesive Remover Spray, Hollister Adapt '
             'Slim Barrier Rings, Pelican Healthcare Cohesive Slims, Respond Healthcare OstoMart Astoa '
             'Adhesive Flange Extender (and others listed)',
  'url': 'https://nhssomerset.nhs.uk/wp-content/uploads/sites/2/FINAL-preferred-list-for-Stoma-Accessories-v11.pdf'},
 {'icb': 'South East London',
  'body': 'South East London',
  'level': 'APC',
  'publisher': 'South East London Area Prescribing Committee',
  'doc': 'Prescribing Recommendations for Adhesive Removers and Wipes in Stoma Care - Position Statement '
         '(PS-019)',
  'category': 'Ostomy',
  'statusNote': 'Reference PS-019. Date of Decision: July 2019. Date of Issue: July 2019. Recommendation: '
                'Green - Restricted formulary recommended for prescribing in South East London',
  'reviewDate': '',
  'position': 'Adhesive remover sprays or wipes should be initiated by a stoma care nurse and prescribed in '
              'the recommended quantities as per NHS LPP prescribing guidelines',
  'devices': 'Medi Lifteez, StoCare, Lift Plus 360, Lift Plus 360 Citrus, EasiSpray Adhesive Remover, '
             'OstoPEEL No Sting Medical Adhesive Remover, Salts Adhesive Remover, Offmate Stoma Adhesive '
             'Remover, Elite Sting-Free Silicone Remover, Pelican Platinum Adhesive Remover Vit E (and '
             'others listed)',
  'url': 'https://www.selondonics.org/wp-content/uploads/dlm_uploads/2022/12/APADB31.pdf'},
 {'icb': 'South East London',
  'body': 'South East London',
  'level': 'APC',
  'publisher': 'South East London Area Prescribing Committee',
  'doc': 'Stoma Products that should not be routinely prescribed - Position Statement (PS-020)',
  'category': 'Ostomy',
  'statusNote': 'Reference PS-020. Date of Decision: July 2019. Date of Issue: July 2019. Recommendation: '
                'Grey - not recommended for prescribing in South East London',
  'reviewDate': '',
  'position': 'Prescribers should NOT initiate stoma products such as deodorants, lubricating products, skin '
              'cleansers, underwear, filters, bag covers, bridges and bag closures for any patient with a '
              'newly formed stoma',
  'devices': '',
  'url': 'https://www.selondonics.org/wp-content/uploads/dlm_uploads/2022/12/APA2DC1.pdf'},
 {'icb': 'South West London',
  'body': 'South West London',
  'level': 'ICB (document issued by legacy SWL CCG, hosted by SWL ICB IMO site)',
  'publisher': 'South West London Clinical Commissioning Group',
  'doc': 'South West London Initiation and Management of Stoma Appliances and Accessories Guideline',
  'category': 'Ostomy',
  'statusNote': 'Date approved: May 2021. Approved by: SWL (IMOC Interim Approval Committee)',
  'reviewDate': 'May 2023',
  'position': 'Accessories should only be issued from the SWL CCG preferred list; the guideline covers when '
              'to refer to the NHS Stoma Nurse Specialist Team and prescribing quantities of stoma '
              'appliances',
  'devices': 'Preferred stoma accessories listed in a separate excel document (not named in the PDF)',
  'url': 'https://swlimo.southwestlondon.icb.nhs.uk/wp-content/uploads/2022/10/South-West-London-Initiation-and-Management-of-Stoma-Appliances-and-Accessories-Guideline-v1-FINAL-2.pdf'},
 {'icb': 'South Yorkshire',
  'body': 'South Yorkshire',
  'level': 'APC',
  'publisher': 'Barnsley Area Prescribing Committee (SY ICB Barnsley Place)',
  'doc': 'Barnsley Continence Guide',
  'category': 'Continence',
  'statusNote': 'Reviewed and updated September 2023; endorsed by Barnsley Area Prescribing Committee on '
                '10th January 2024 (due for review January 2027)',
  'reviewDate': 'January 2027',
  'position': 'first choice products for the majority of patients; non-formulary items may be substituted at '
              'routine review by continence and community nurses to standardise prescribing across SY ICB '
              'Barnsley Place',
  'devices': 'Optilube Active catheter gel (Optimum Medical), Instillagel, Prosys 2 way Foley '
             '(Clinisupplies), FolySil 2 way Foley (Coloplast), Prosys drainage bags and valves '
             '(Clinisupplies), Lofric Hydro-Kit (Wellspect), Curan Lady (Clinimed Ltd) (and others listed)',
  'url': 'https://best.barnsleyccg.nhs.uk/media/mpod0zgu/barnsley_continence_guide.pdf'},
 {'icb': 'South Yorkshire',
  'body': 'South Yorkshire',
  'level': 'APC',
  'publisher': 'THE SHEFFIELD AREA PRESCRIBING GROUP (NHS Sheffield CCG, Sheffield Integrated Continence '
               'Service)',
  'doc': 'Sheffield Integrated Continence Service Adult Formulary',
  'category': 'Continence',
  'statusNote': 'Date approved: June 2019; Interim minor update July 2021; Review Date: June 2022. Review '
                'date extended to June 2024; Interim review for prices Feb 2023',
  'reviewDate': 'June 2024',
  'position': 'The goal is to simplify prescribing of continence prescription appliance products across NHS '
              'Sheffield CCG; most patients and GP Practices will use the Dispensing Appliance Contractors '
              '(DACs)',
  'devices': 'Teleflex Medical Rusch PTFE AquaFlate PTFE Coated Latex, Clinisupplies Prosys All-Silicone '
             'Foley, Teleflex Medical Rusch Brilliant Aquaflate All-silicone, Covidien Dover All Silicone, '
             'Coloplast Folysil X-Tra, Coloplast Folysil All Silicone catheter (open ended), LINC Medical '
             'Open Tipped, OptiLube Sterile Lubricating Jelly, OptiLube Active CHG Free, C S Bullen Hi-Slip '
             'Hydrophilic Catheter (and others listed)',
  'url': 'https://mot.southyorkshire.icb.nhs.uk/sheffield/files/Sheffield%20Formulary%20Continence.pdf'},
 {'icb': 'Staffordshire and Stoke-on-Trent',
  'body': 'Staffordshire & Stoke-on-Trent',
  'level': 'Legacy CCGs / Trusts joint document (hosted on ICS Formulary)',
  'publisher': 'North Staffordshire CCG; Stoke-on-Trent CCG; East Staffordshire CCG; Stafford & Surrounds '
               'CCG; Cannock Chase CCG; South East Staffs & Seisdon Peninsula CCG; Staffordshire and '
               'Stoke-on-Trent Partnership NHS Trust; University Hospital of North Midlands; Burton Hospital '
               'Foundation Trust',
  'doc': 'Continence Prescribing Formulary & Guidance',
  'category': 'Continence',
  'statusNote': '2016',
  'reviewDate': '',
  'position': 'Aim is to identify the most appropriate use of catheters, sheaths, drainage bags and '
              'associated appliances for use in the community; not intended to restrict patient choice',
  'devices': 'Speedicath Hydrophilic in Saline, Speedicath Compact Female, Speedicath Compact Plus, '
             'Sympacath Aquaflate, Brilliant Aquaflate, PTFE Aquaflate, Conveen Optima, Prosys leg bags, '
             'Urotainer twin Suby G, Urotainer twin Solution R, Urotainer NaCL 0.9% (and others listed)',
  'url': 'https://www.staffordshireandstokeontrentformulary.nhs.uk/Docs/misc/ContinencePrescribingFormulary2016V2.pdf'},
 {'icb': 'Staffordshire and Stoke-on-Trent',
  'body': 'Staffordshire & Stoke-on-Trent',
  'level': 'ICB',
  'publisher': 'NHS Staffordshire and Stoke-on-Trent Integrated Care Board (Lead author: Integrated Care '
               'Board - Medicines Optimisation Team)',
  'doc': 'Stoma guidance - Quantities to supply',
  'category': 'Ostomy',
  'statusNote': 'Version number 1; Date approved by Integrated Medicines Optimisation Group (IMOG): 3rd '
                'December 2025; Date ratified by Health and Care Senate: 12th February 2026',
  'reviewDate': 'February 2028',
  'position': 'Patient requests for stoma appliances and accessories should only be considered if '
              'recommended by the stoma nurse; prescription requests should not be accepted from an '
              'appliance contractor (DACS) where the order has not been made by the patient',
  'devices': '',
  'url': 'https://www.staffordshireandstokeontrentformulary.nhs.uk/docs/files/Staffordshire%20and%20Stoke%20on%20Trent%20Stoma%20guidance%20-%20Quantities%20to%20supply%20v1%20February%202026%201.pdf'},
 {'icb': 'Surrey and Sussex',
  'body': 'Surrey & Sussex (formerly Surrey Heartlands)',
  'level': 'APC',
  'publisher': 'Surrey Heartlands Integrated Care System Area Prescribing Committee',
  'doc': 'Surrey Heartlands Continence Appliance Formulary',
  'category': 'Continence',
  'statusNote': 'Approved by APC 07.05.25 (amended 06.08.25)',
  'reviewDate': 'June 2026',
  'position': "'The purpose of this evidence-based continence formulary is to provide a list of products "
              "that can be used for most patients in Primary Care'",
  'devices': 'SpiritCare All Silicone Foley Catheter, LINC All Silicone Catheter, Prosys All-Silicone Foley '
             'Catheter, Rusch Brillant AquaFlate All-Silicone, Rusch Sympacath Aquaflate, SpiritCare leg bag '
             '(and others listed)',
  'url': 'https://surrey.res.services/PAD/Content/Documents/2/PAD/Continence%20Appliance%20Formulary%20-%20amended%20Aug%2025.pdf'},
 {'icb': 'Surrey and Sussex',
  'body': 'Surrey & Sussex (formerly Surrey Heartlands)',
  'level': 'APC',
  'publisher': "Surrey Heartlands Integrated Care System Area Prescribing Committee (as printed: 'Approved "
               "by APC')",
  'doc': 'Surrey Heartlands Continence Appliance Formulary - Intermittent Urinary Catheters',
  'category': 'Continence',
  'statusNote': 'Approved by APC 01.10.25',
  'reviewDate': 'April 2026',
  'position': "'Intermittent Catheterisation (ISC) should be considered as first line for bladder drainage'; "
              "'at least 80% of patients will be able to use a first line formulary product'",
  'devices': 'Speedicath, Lofric Sense, Lofric Origo, Bullens Hi-Slip Plus, GentleCath Glide (and others '
             'listed)',
  'url': 'https://surrey.res.services/PAD/Content/Documents/2/PAD/Surrey_Heartlands_ISC_Formulary_Oct25v2.pdf'},
 {'icb': 'Surrey and Sussex',
  'body': 'Surrey & Sussex (formerly Sussex)',
  'level': 'Joint formulary',
  'publisher': 'Sussex Partner Formulary (Sussex Health and Care Partnership Area Prescribing Committee; '
               'online formulary by M.O.M. Systems)',
  'doc': 'Sussex Formulary: Appendix 3 - Continence',
  'category': 'Continence',
  'statusNote': 'Web formulary page; copyright 2026; no version or approval date printed on the page',
  'reviewDate': '',
  'position': 'Sections for catheters, catheter accessories, leg bags, night bags, sheaths, anal irrigation, '
              "adhesive removers and skin protectives; 'Product choice should be guided by assessment, "
              "patient choice and the local health economy formulary'",
  'devices': '',
  'url': 'https://www.sussexformulary.nhs.uk/therapeutic-sections/appendix-3-continence/catheters-urinary-urethral/'},
 {'icb': 'Surrey and Sussex',
  'body': 'Surrey & Sussex (formerly Surrey Heartlands)',
  'level': 'ICB',
  'publisher': 'Surrey and Sussex Integrated Care Board',
  'doc': 'STOMA ACCESSORY PRODUCT FORMULARY',
  'category': 'Ostomy',
  'statusNote': 'Produced by Stoma Accessories Working Group and Approved by Surrey Heartlands APC Sept '
                '2024. Reviewed June 2025; April 2026 (file: update Apr 26 v2.0)',
  'reviewDate': '',
  'position': "'This formulary is for accessory products only; it does not include stoma pouches or stoma "
              "seals'; 'New accessory products should only be prescribed following a written recommendation "
              "from the stoma team'",
  'devices': 'Stocare Remove adhesive remover, Lift Plus 360 Citrus adhesive remover, Adapt No-Sting '
             'adhesive remover, Easispray adhesive remover, Salts adhesive remover spray, Brava adhesive '
             'remover XL, Peel adhesive remover, Appeel Advance No Sting, LiftEez non-sting wipes (and '
             'others listed)',
  'url': 'https://surrey.res.services/PAD/Content/Documents/2/PAD/Surrey%20stoma%20accessories%20formulary%20update%20Apr%2026%20v2.0.pdf'},
 {'icb': 'Surrey and Sussex',
  'body': 'Surrey & Sussex (formerly Surrey Heartlands)',
  'level': 'APC',
  'publisher': 'Surrey Heartlands Integrated Care System Area Prescribing Committee',
  'doc': 'Surrey Heartlands Typical quantities and prescribing guidance for stoma appliances',
  'category': 'Ostomy',
  'statusNote': 'Date of preparation: February 2024; Agreed by the Surrey Heartlands Integrated Care System '
                'Area Prescribing Committee (March 2024)',
  'reviewDate': 'March 2027',
  'position': "'If quantities ordered exceed those listed, refer to stoma specialist'; changes only on "
              'recommendation of the Specialist Stoma Care Nurses',
  'devices': '',
  'url': 'https://surrey.res.services/PAD/Content/Documents/2/PAD/Surrey%20Heartlands%20Guidance%20on%20stoma%20prescribing%20quantities%20-%20Mar%2024.pdf'}]  # @@RECORDS@@

# Footprints with no findable document, and where we looked.
NOT_FOUND = [{'icb': 'Black Country',
  'searched': 'blackcountryformulary.nhs.uk (chapter 01.09 page and Approved Guidelines, Policies and '
              'Position Statements library DocLib=011: opened, no stoma/continence/appliance document); '
              'blackcountry.icb.nhs.uk site-restricted search; royalwolverhampton/walsallhealthcare web '
              'results were patient leaflets/competency documents only | Ostomy and continence: '
              'blackcountryformulary.nhs.uk (chapter list has no appliance chapter, doc library 011 '
              'restricted/error, 01.09 is not stoma); blackcountry.icb.nhs.uk site search; Wolverhampton, '
              'Walsall, Sandwell borough formulary hosts did not resolve in DNS; web searches; no stoma or '
              'continence appliance document found'},
 {'icb': 'Essex',
  'searched': 'essex.icb.nhs.uk site-restricted search for stoma/continence/formulary (only medicines '
              'standards, low clinical value, shared care pages); web search for '
              'Basildon/Southend/Chelmsford stoma formulary: nothing; only Herts and West Essex material '
              'found (out of footprint, not recorded) | web searches for MSE/Essex stoma, continence, '
              'appliance formulary; essex.icb.nhs.uk ?s=stoma and ?s=continence+formulary (no appliance '
              'document returned); midandsouthessex.ics.nhs.uk publications. Only the HWE toolkit (West '
              'Essex) found, listed under Central East.'},
 {'icb': 'Greater Manchester',
  'searched': "NHS GM FOI response foi2025-1314 (29/07/2025; opened 200 today) states 'NHS Greater "
              "Manchester (NHS GM) does not have an active Ostomy (stoma) or Continence Care Formulary'; "
              'greatermanchesterformulary.nhs.uk chapters.asp opened, no stoma/appliance/continence chapter '
              'listed; gmmmg.nhs.uk homepage opened; web searches'},
 {'icb': 'Northamptonshire',
  'searched': 'Northamptonshire ICB domain guesses (northamptonshire.icb.nhs.uk, '
              'icb.northamptonshire.nhs.uk, nhsnorthamptonshire.org.uk, etc) did not resolve; '
              'northamptonformulary.nhs.uk (NGH netFormulary home and chapter 7 opened, no '
              'stoma/appliance/continence formulary document, only medicines and Catheter Patency '
              'Solutions); nhft.nhs.uk/continence (200: service page, catheter discharge referral form and '
              'Attends care-home product update, no formulary document); web searches for Northamptonshire '
              "stoma/continence formulary returned only other areas. NHFT 'Adult Catheterisation Insertion "
              "and Management Guidelines v2.1' seen in search results but is a clinical guideline, not "
              'opened/recorded. ICB Primary Care Portal is behind the intranet and not reachable.'}]  # @@NOT_FOUND@@

# Footprints where the source exists but would not open for us (a block is not a 404).
BLOCKED = [{'icb': 'Bristol, North Somerset and South Gloucestershire',
  'detail': 'https://remedy.bnssg.icb.nhs.uk/media/li2nvhhi/stoma-guidelines-formulary-2024.pdf (503 '
            '(retried 3 times; also continence PDF '
            'https://remedy.bnssg.icb.nhs.uk/media/6577/bnssg-urology-appliance-guidelines-and-formulary-2022-update.pdf '
            '503). Search snippet only: stoma formulary 2024, approved APMOC June 2024, review June 2027, '
            'not opened)'},
 {'icb': 'Lancashire and South Cumbria',
  'detail': 'https://lancsmmg.nhs.uk/media/1935/prescription-management-of-stoma-and-continence-products-version-12-final-for-website-1.pdf '
            '(TLS certificate mismatch (cert altnames DNS:*.azureedge.net) on curl and WebFetch; not opened. '
            "Search snippet only: 'Prescription Management of Stoma and Continence Products' version 12, "
            'July 2024, review July 2027, Lancashire MMG site)'},
 {'icb': 'Thames Valley',
  'detail': 'https://icb-archive.frimley.icb.nhs.uk/policies-and-documents/medicines-optimisation/prescribing-guidelines-1/stoma/2389-stoma-prescribing-quantities-crib-sheet/file '
            '(connection timed out (curl 28, twice, 60s) - archive host unreachable from here; root URL also '
            'timed out)'},
 {'icb': 'West Yorkshire',
  'detail': 'https://nww.lhp.leedsth.nhs.uk/common/guidelines/detail.aspx?id=55 (connection timed out (60s); '
            'Leeds APC guidelines on an NHS intranet-style host, not reachable)'},
 {'icb': 'West and North London', 'detail': 'https://www.nclhealthandcare.org.uk/ (401)'}]  # @@BLOCKED@@

# Footprints that DO have a row but where one category (stoma or continence) could
# not be found or opened — named so a rep knows the gap is ours to state, not theirs.
CATEGORY_GAPS = [{'icb': 'Birmingham and Solihull',
  'note': 'Ostomy: BSol IMOC formulary site (birminghamandsurroundsformulary.nhs.uk) chapters and site '
          "search for 'stoma'; birminghamsolihull.icb.nhs.uk prescribing pages; web searches; no stoma "
          'document found'},
 {'icb': 'Central East',
  'note': 'Old BLMK URL BLMK-Stoma-Appliances-formulary-and-Fair-Usage-Guideline.pdf (2025/07) redirects to '
          'centraleast.icb.nhs.uk prescribing-guidance page (HTML, not the PDF); Central East '
          'bladder-and-continence and gastrointestinal-system categories list no stoma formulary. Not '
          'recorded.'},
 {'icb': 'Cornwall and the Isles of Scilly',
  'note': 'eclipsesolutions.org/Cornwall chapter 22 Incontinence appliances page (chapterid=19) opened: 0 '
          'items, no continence formulary file; cios.icb.nhs.uk document search results are FOI responses '
          'saying continence formulary under review | Web searches (stoma/continence/Kernow) found nothing '
          'openable; cornwall.icb.nhs.uk did not resolve; kernowccg.nhs.uk only a web archive; a search '
          'snippet mentioned a 2019 Kernow accessory formulary but it could not be opened'},
 {'icb': 'Coventry and Warwickshire',
  'note': 'Continence: covwarkformulary.nhs.uk chapters and web searches; no continence appliance/catheter '
          'document found (stoma guideline CG053 recorded)'},
 {'icb': 'Devon',
  'note': 'Devon formulary site chapters list (southwest/northeast.devonformularyguidance.nhs.uk) has no '
          'stoma chapter; web searches found no Devon stoma appliance guideline (continence chapter 18 '
          'recorded)'},
 {'icb': 'Dorset', 'note': 'Only formulary chapters 19 and 23 found'},
 {'icb': 'Herefordshire and Worcestershire',
  'note': 'Ostomy: herefordshireandworcestershire.icb.nhs.uk clinical and prescribing policies page '
          '(continence section only); HWICS V2.1 Feb 2025 stoma guidance is cited by the Coventry guideline '
          'but was not located or opened'},
 {'icb': 'Humber and North Yorkshire',
  'note': 'humberandnorthyorkshireformulary.nhs.uk chapter 1.6.3 links opened: only expired legacy Hull/ERY '
          'and Northern Lincolnshire documents (recorded); no current Humber-wide stoma or continence '
          'formulary and nothing for York/North Yorkshire | web searches only; no ICB or legacy CCG '
          'stoma/continence formulary found (a legacy Hull and East Riding continence appliance document '
          'appeared in a snippet but was not opened)'},
 {'icb': 'Lincolnshire',
  'note': 'lincolnshire-pacef.nhs.uk clinical-guidelines page (200; only BNF Chpt23 Stoma Appliances listed, '
          'no continence/catheter formulary), site search, lincolnshire.icb.nhs.uk and '
          'lincolnshirecommunityhealthservices.nhs.uk homepages (200, not searched in depth), web searches; '
          'no Lincolnshire continence formulary found. Only North/North East Lincolnshire (Humber footprint, '
          'out of scope) items surfaced.'},
 {'icb': 'Norfolk and Suffolk',
  'note': 'suffolkandnortheastessex.icb.nhs.uk appliances/formularies pages and Suffolk-Formulary-card.pdf '
          'now return 404 (redirected to norfolkandsuffolk.icb.nhs.uk); norfolkandsuffolk.icb.nhs.uk '
          'professionals page points to an NHS SharePoint hub (99F_PrimaryCareResourceHub), not opened. APMS '
          'page (Coloplast continence ordering service) opened but is a patient service page, not a '
          'formulary. | web searches for Norfolk and Waveney stoma fair usage policy; document not found '
          'online (only cited in a BLMK doc).'},
 {'icb': 'North East and North Cumbria',
  'note': "NENC FOI response ICB-25-171 (opened 200 today): 'The NENC ICB does not currently have a "
          "dedicated stoma product formulary in place' (clinical guidance for stoma care via Northern "
          "Treatment Advisory Group, NTAG, not opened/located; continence: 'localised continence formularies "
          "in some places'); web searches. NTAG guideline and local continence formularies not opened"},
 {'icb': 'Shropshire, Telford and Wrekin',
  'note': 'no gap beyond Dec 2017 continence guide being past its printed review date; no newer continence '
          'document found on shropshiretelfordandwrekin.nhs.uk by web search'},
 {'icb': 'Somerset',
  'note': 'nhssomerset.nhs.uk prescribing page and web searches; no continence appliance formulary opened'},
 {'icb': 'South East London',
  'note': 'selondonics.org ?s=continence+formulary, SEL IMOC formulary recommendations page, web searches: '
          'no continence appliance document; only stoma position statements PS-019/PS-020.'},
 {'icb': 'South Yorkshire',
  'note': 'mot.southyorkshire.icb.nhs.uk home (JS app, file list not readable) plus site-restricted web '
          'searches for stoma/ostomy/continence; only Sheffield continence formulary and Barnsley Continence '
          'Guide found (recorded). No stoma appliance guideline for any SY place; Doncaster nothing; '
          'Rotherham only a Rotherham FT service page (not a formulary, not recorded); '
          "southyorkshire.icb.nhs.uk 'stoma product ordering' is a service page | web searches; only found "
          'SY ICB stoma product ordering line pages (service, not formulary) and FOI mention that continence '
          'is provided per Place via community providers; no formulary document opened'},
 {'icb': 'Surrey and Sussex',
  'note': 'Sussex Formulary (sussexformulary.nhs.uk) site search and position statements page: no stoma '
          'section or stoma document found (only Appendix 3 Continence); web searches for Sussex ICB / '
          'Sussex Community stoma formulary returned only other areas'},
 {'icb': 'Derby and Derbyshire',
  'note': 'Blocked: https://www.derbyshiremedicinesmanagement.nhs.uk/ (TLS certificate expired (curl 60) on '
          'the .nhs.uk domain; same files opened OK on derbyshiremedicinesmanagement.org.uk)'},
 {'icb': 'Lincolnshire',
  'note': 'Blocked: https://www.lincolnshireccg.nhs.uk/ (connection timed out (legacy CCG site))'},
 {'icb': 'Shropshire, Telford and Wrekin',
  'note': 'Blocked: https://www.shropscommunityhealth.nhs.uk/content/doclib/12090.pdf (redirect loop (302, '
          '50 redirects))'}]  # @@GAPS@@

# BNF pages opened on BNF_CHECKED for medicines a row's own text names (rule 6).
# Pattern -> (medicine, BNF page). Nothing about the medicine is stated beyond
# the document's own wording; the page is recorded so a reader can check it.
BNF_CHECKED = "2026-12-09"
BNF_PAGES = [
    (r"instillagel|cathejell|lidocaine|lignocaine", "lidocaine", "https://bnf.nice.org.uk/drugs/lidocaine-hydrochloride/"),
    (r"chlorhexidine|instillagel", "chlorhexidine", "https://bnf.nice.org.uk/drugs/chlorhexidine/"),
    (r"loperamide", "loperamide", "https://bnf.nice.org.uk/drugs/loperamide-hydrochloride/"),
    (r"codeine", "codeine phosphate", "https://bnf.nice.org.uk/drugs/codeine-phosphate/"),
    (r"sodium chloride|\bsaline\b|\bnacl\b", "sodium chloride", "https://bnf.nice.org.uk/drugs/sodium-chloride/"),
]


def bnf_checks(text):
    t = (text or "").lower()
    out = ["%s: BNF %s opened %s" % (name, url, BNF_CHECKED)
           for pat, name, url in BNF_PAGES if re.search(pat, t)]
    return "; ".join(out)


def derive_status(r):
    """The ONLY place status is set. Same rule as build_formulary_positions.py."""
    if r.get("unverified"):
        return "Not verified"
    if r.get("expired"):
        return "Expired — publisher says it is still the current version"
    if r.get("abolished"):
        return "Publisher abolished 01/04/2026 — document still published"
    printed = (r.get("reviewDate") or "").strip()
    parsed = _parse_review(printed)
    if parsed is None:
        # A printed review wording that is not one date ("See individual
        # sections") is not "no review date printed": say what it is.
        return "Review dates printed per section — see document" if printed else "No review date printed"
    return "Past review date" if parsed < date.today() else "Current"


MONTHS = {m: i for i, m in enumerate(
    ["january", "february", "march", "april", "may", "june", "july",
     "august", "september", "october", "november", "december"], start=1)}


def _parse_review(s):
    """'November 2026', '31/03/2029' or '2027' -> a date. Anything else -> None.

    Month-only dates read as the LAST day of the month; a bare year as 31 December.
    """
    if not s:
        return None
    if "/" in s:
        try:
            d, m, y = (int(x) for x in s.split("/"))
            return date(y, m, d)
        except (ValueError, TypeError):
            return None
    parts = s.split()
    if len(parts) == 2 and parts[0].lower() in MONTHS and parts[1].isdigit():
        m, y = MONTHS[parts[0].lower()], int(parts[1])
        nxt = date(y + 1, 1, 1) if m == 12 else date(y, m + 1, 1)
        return date.fromordinal(nxt.toordinal() - 1)
    if len(parts) == 1 and re.fullmatch(r"20\d\d", s):
        return date(int(s), 12, 31)
    return None


def _part_ix_index():
    """AMP names from the Part IX file already in this repo (rule 5)."""
    try:
        d = json.loads(PART_IX.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return None, []
    i = d["schema"].index("amp")
    return d.get("effectiveMonth"), [str(r[i]).lower() for r in d["rows"]]


def part_ix_matches(products, amps):
    """'SenSura Mio (212 Part IX lines); ...' for products named in Part IX AMPs.

    Only names of 4+ characters are matched, whole-word, so 'Mio' alone or a
    generic word like 'pouch' cannot claim lines it does not own.
    """
    if not products or not amps:
        return ""
    out = []
    for name in [p.strip() for p in products.split(",")]:
        name = re.sub(r"\s*\(and others listed\)\s*$", "", name).strip()
        if len(name) < 4 or name.lower() in GENERIC:
            continue
        pat = re.compile(r"(?<![a-z0-9])" + re.escape(name.lower()) + r"(?![a-z0-9])")
        n = sum(1 for a in amps if pat.search(a))
        if n:
            out.append("%s (%d Part IX line%s)" % (name, n, "" if n == 1 else "s"))
    return "; ".join(out)


GENERIC = {"pouch", "pouches", "bag", "bags", "catheter", "catheters", "seal", "seals",
           "wipes", "spray", "paste", "powder", "belt", "drainable", "closed", "urostomy",
           "ileostomy", "colostomy", "leg bag", "night bag", "sheath", "sheaths", "valve",
           # Bare manufacturer names: Part IX AMP names rarely carry them, so a count
           # against one would be a misleading fraction of that maker's lines.
           "coloplast", "bard", "hollister", "teleflex", "convatec", "dansac", "salts",
           "wellspect", "wellspect healthcare", "b braun", "braun", "clinimed", "welland",
           "oakmed", "manfred sauer", "pelican", "eakin", "trio", "opus", "bullen", "fittleworth"}


def build():
    month, amps = _part_ix_index()
    rows = []
    for r in RECORDS:
        r = dict(r)
        assert r["category"] in CATEGORIES, r["doc"]
        r["status"] = derive_status(r)
        r["verified"] = r.get("verifiedOn") or VERIFIED
        if r["status"] == "Not verified":
            r["devices"] = r["position"] = r["reviewDate"] = ""
        r["partIX"] = part_ix_matches(r.get("devices", ""), amps)
        r["bnfChecks"] = bnf_checks(r.get("devices", "") + " " + r.get("position", ""))
        rows.append([r.get(k, "") for k in SCHEMA])

    covered = sorted({r["icb"] for r in RECORDS})
    bodies = sorted({row[0] for row in rows})
    cat_i = SCHEMA.index("category")
    doc = {
        "dataAsOf": VERIFIED,
        "therapyArea": "Ostomy and continence — stoma appliances and accessories, catheters, "
                       "urinary and faecal continence products",
        "icbMergerSource": ICB_MERGER_SOURCE,
        "method": (
            "Every row's source URL was opened and returned HTTP 200 on that row's 'verified' "
            "date. Titles, publishers, versions, approval wording, review dates, the position "
            "phrase and product names are transcribed from the document itself, never from a "
            "search summary, trade coverage or a manufacturer. 'level' records the level the "
            "source actually publishes at — a community stoma or continence service, an acute "
            "trust, an Area Prescribing Committee, a joint formulary or an ICB — and is never "
            "forced up to 'ICB'. 'status' is the only derived field: it compares the review "
            "date PRINTED on the document with today and is never promoted to 'Current' because "
            "a document looks recent; 'Publisher abolished' follows the publisher printed on "
            "the document. 'partIX' counts Drug Tariff Part IX lines (data/drug-tariff-part-ix.json, "
            "effective month %s) whose product name contains a product the document names; it "
            "is a cross-reference, not a statement that the formulary lists every one of those "
            "lines. ICB footprints with no findable or openable document are named in "
            "noFormularyFound and blocked." % (month or "unavailable")
        ),
        "scope": (
            "Ostomy and continence appliance formularies only. Not a national multi-therapy-area "
            "directory and not a statement of any national framework or contract position."
        ),
        "partIXSource": "data/drug-tariff-part-ix.json",
        "partIXEffectiveMonth": month or "",
        "bodyCount": len(bodies),
        "rowCount": len(rows),
        "ostomyRowCount": sum(1 for row in rows if row[cat_i] in ("Ostomy", "Ostomy and continence")),
        "continenceRowCount": sum(1 for row in rows if row[cat_i] in ("Continence", "Ostomy and continence")),
        "icbCount": len(ICBS),
        "icbsCovered": covered,
        "noFormularyFound": NOT_FOUND,
        "blocked": BLOCKED,
        "categoryGaps": CATEGORY_GAPS,
        "bnfChecked": BNF_CHECKED,
        "schema": SCHEMA,
        "rows": rows,
    }
    old_notice = None
    if OUT.exists():
        try:
            old_notice = json.loads(OUT.read_text(encoding="utf-8")).get("_notice")
        except ValueError:
            old_notice = None
    if old_notice:
        doc = {"_notice": old_notice, **doc}
    OUT.parent.mkdir(parents=True, exist_ok=True)
    OUT.write_text(json.dumps(doc, ensure_ascii=False, indent=1) + "\n", encoding="utf-8")
    print("wrote %s — %d documents across %d bodies, %d of %d ICB footprints covered"
          % (OUT.relative_to(ROOT), len(rows), len(bodies), len(covered), len(ICBS)))
    st_i = SCHEMA.index("status")
    for st in sorted({row[st_i] for row in rows}):
        print("  %-58s %d" % (st, sum(1 for row in rows if row[st_i] == st)))


def check_links():
    """Re-open every URL. Exit 1 if any does not return 200."""
    import urllib.request
    import urllib.error
    bad = 0
    for r in RECORDS:
        url = r.get("url") or ""
        req = urllib.request.Request(url, headers={"User-Agent": BROWSER_UA})
        try:
            with urllib.request.urlopen(req, timeout=40) as resp:
                code = resp.getcode()
        except urllib.error.HTTPError as e:
            code = e.code
        except Exception as e:                      # noqa: BLE001
            code = "ERR %s" % type(e).__name__
        bad += 0 if code == 200 else 1
        print("%-10s %s  %s" % (code, r["body"], url))
    print("\n%d link(s) not returning 200" % bad)
    return 1 if bad else 0


if __name__ == "__main__":
    if "--check-links" in sys.argv:
        sys.exit(check_links())
    build()
