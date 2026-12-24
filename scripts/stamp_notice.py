#!/usr/bin/env python3
"""
stamp_notice.py — put the ownership notice, and this repo's data marker, inside
every data file.

WHY THIS EXISTS
---------------
These files are served straight to the Hub from a PUBLIC repository. The Hub's
page watermark rides on WordPress rendering, so it never touches them, and the
paywall never touches them either: anyone can fetch data/products.json without
logging in and without agreeing to anything.

That leaves two holes this closes.

1. NOTICE. A copy taken today carries nothing saying who owns it. Whoever takes
   it can say, truthfully, that they found an unmarked file on the internet.
   Marking it does not stop anybody, but it removes that defence, and taking a
   clearly marked work is what attracts additional damages under s.97(2) of the
   Copyright, Designs and Patents Act 1988.

2. MARKER. Each file carries a "ref" that is unique to it and is not derived
   from anything in the file. It is a one-way hash of the private salt and the
   filename, the same scheme as the Hub's page watermark, so a ref found in the
   wild decodes back to the file it came from and cannot be forged.

   THE SALT IS NOT IN THIS FILE AND MUST NEVER BE. The refs below are hash
   OUTPUTS, which give nothing away. The salt lives OUTSIDE the synced workspace,
   in ~/.eth-marker-salt (chmod 600), or in $ETH_MARKER_SALT — and in the
   password manager. It was moved there on 06/08/2026: it had been a literal in
   three files inside OneDrive, so any session that read one of them disclosed
   it. Mint a new ref with "NDA Pack/decode-marker.py", which now reads it from
   the same two places.

The notice is deliberately STABLE: no date, no run number, nothing that changes
between runs. Stamping a fresh timestamp would touch all thirteen files every
day and bury the real diffs. The dated evidence trail is the snapshot's job, not
this one's.

USAGE
    python3 scripts/stamp_notice.py            # stamp, report what changed
    python3 scripts/stamp_notice.py --check    # exit 1 if anything is unstamped

Run it AFTER any refresh script and BEFORE verify.py. build_supplier_index.py
builds its output from scratch, so it drops the notice every run; the workflows
re-stamp rather than each generator having to remember.
"""
import json
import pathlib
import sys

DATA = pathlib.Path("data")

TERMS = "https://medsalesintelligencehub.co.uk/terms/"

# Hash outputs, safe to publish. See the module docstring on the salt.
REFS = {
    "dspt-supplier-check.json": "ETH-D0FC9A4EE",
    "sofia-insights.json": "ETH-D63BA010E",
    "identity-vocabulary-policy.json": "ETH-DDFBF24FB",
    "atamis-opportunities-live.json":   "ETH-D8B2AAE94",
    "awareness-days.json":              "ETH-D230F035D",
    "atamis-opportunities.json":   "ETH-D629A8641",
    "ccf-reference.json":          "ETH-DD23F2D04",
    "board-papers-news.json":      "ETH-D443BA294",
    "trust-board-papers-news.json": "ETH-DC13070AA",
    "trust-board-papers-seen.json": "ETH-D75561F0C",
    "board-papers-held.json":       "ETH-DBA536861",
    "board-papers-seen.json":      "ETH-D3AD87423",
    "framework-awards.json":       "ETH-D423207D9",
    "company-digital-awards.json":                                     "ETH-D4F987882",
    "icc-catalogue.json":          "ETH-DEE6CE6C8",
    "icc-matrices.json":           "ETH-D1989FDFE",
    "company-match-overrides.json":     "ETH-DFD14F6D7",
    "open-tenders.json":        "ETH-DCEFAF9C5",
    "digital-lane.json":        "ETH-D1785F3EE",
    "trust-digital-profile.json": "ETH-D20F5DF46",
    "trust-jag.json":           "ETH-D79A42585",
    "gates-watch.json":         "ETH-DD13317EF",
    "digital-frameworks.json":  "ETH-D1AA304A7",
    "digital-sources.json":     "ETH-DA95CE0DB",
    "ai-airlock-cohorts.json":  "ETH-DB8BA56A4",
    "drug-tariff-part-ix.json": "ETH-D090550F8",
    "tender-history.json":      "ETH-D12B82708",
    "mhra-alerts.json":         "ETH-D9D253BB8",
    "private-provider-moves.json":      "ETH-DA1F71B56",
    "company-awards.json":     "ETH-D8F9201A9",
    "coverage-deferrals.json":          "ETH-DB4C1294E",
    "coverage-ledger.json":             "ETH-D1122007A",
    "company-press.json":      "ETH-D5A18D6E2",
    "company-logos.json":      "ETH-D6F85FA5F",
    "eclass-category-map.json":         "ETH-D248D746A",
    "company-financials.json": "ETH-DCC5A9B31",
    "framework-lots.json":               "ETH-D8F73B696",
    "compare-issues.json":     "ETH-D6991A2E7",
    "compare-suppliers.json":  "ETH-D21869855",
    "contacts-optout.json":    "ETH-D12682420",
    "icb-watch.json":                    "ETH-D8742806C",
    "differentiator-category-map.json": "ETH-D01E00B2A",
    "differentiator.json":          "ETH-D29A49944",
    "frameworks.json":         "ETH-DB4D6B772",
    "framework-directory-extra.json": "ETH-D332ABFEE",
    "formulary-positions.json":         "ETH-D4BDA1D46",
    "formulary-positions-derm.json":    "ETH-D424743D0",
    "formulary-positions-ostomy.json":  "ETH-DF9BFF06E",
    "hub-calendar.json":                "ETH-DB8887BA0",
    "innovator-report.json":                                           "ETH-DCC876B19",
    "hub-search-index.json":   "ETH-D50A4C4E3",
    "interview-prep.json":     "ETH-D77050906",
    "nhssc-launch-briefs.json":    "ETH-DFB1984CE",
    "nhssc-cache.json":        "ETH-D84BDB325",
    "pending-awards.json":     "ETH-DAFC37C6D",
    "people-moves.json":       "ETH-D4435AEAF",
    "prep-config.json":        "ETH-D459CF4F3",
    "products.json":           "ETH-D34736E9E",
    "speciality-label-map.json":        "ETH-DF33A4F04",
    "speciality-map.json":     "ETH-DF6043FFA",
    "product-dossiers-dermatology.json": "ETH-DDC890831",
    "product-dossiers-respiratory.json": "ETH-D85A9957F",
    "product-dossiers-wound.json":      "ETH-D31F5C656",
    "supplier-careers.json":       "ETH-D503B3895",
    "supplier-index.json":     "ETH-D773506D0",
    "supplier-product-detail.json": "ETH-D2C42E102",
    "speciality-local-intel.json":       "ETH-D4E13C0A6",
    "supplier-products.json":  "ETH-D12B91CCA",
    "supplier-seed.json":      "ETH-DBE24A96B",
    "suppressed-notices.json": "ETH-DB591E91D",
    "trust-contacts.json":     "ETH-D38ACEED2",
    "trust-map.json":          "ETH-D5BBB9C7A",
    # The Wales buyer map, added 16/11/2026. Minted with `stamp_notice.py --mint`.
    "wales-buyer-map.json":    "ETH-DAEA3A8C7",
    # Digital supplier assurance, added 16/11/2026: the DSPT reading joined to the
    # digital frameworks for /medical-sales-hub/digital-assurance/. Minted with
    # `stamp_notice.py --mint`.
    "digital-assurance.json":  "ETH-D34222CA7",
    # The NHS App partner history, added 16/11/2026: the APPEND-ONLY store that
    # lets a product falling off the owner's live list be seen at all. Nothing
    # is detectable until it holds two readings. Minted with
    # `stamp_notice.py --mint`.
    "nhs-app-partner-history.json": "ETH-D6239402B",
    # Contracts ending soon (24/12/2026). Minted with `stamp_notice.py --mint`.
    "contract-ends.json":      "ETH-DFC247EB0",
    "trust-pressures.json":    "ETH-DAE43C750",
    "nhssc-procurement-calendar.json": "ETH-DBC575194",
    "framework-date-conflicts.json":   "ETH-D2368919F",
    # Added 07/09/2026 with the eClass -> category bridge and the single
    # product-type taxonomy. Minted with `stamp_notice.py --mint`.
    "npc-eclass.json":                 "ETH-D0981028F",
    "product-types.json":              "ETH-DFC98A3A8",
    "npc-category-overrides.json":     "ETH-D2AE91809",
    # Added 30/09/2026: each product's Differentiator category, for Product
    # Comparison's suggested rival. Minted with `stamp_notice.py --mint`.
    "product-categories.json":         "ETH-D933F4DFD",
    # Added 29/09/2026 with the MHRA Drug Safety Update feed and Drug Tariff
    # Part VIIIA. Minted with `stamp_notice.py --mint`.
    "mhra-dsu.json":                   "ETH-D761DEE34",
    "drug-tariff-part-viiia.json":     "ETH-D8AEA63D7",
    # Added 16/10/2026: previous-month Drug Tariff slices for price-move alerts.
    "tariff-snapshots.json":           "ETH-DA65B1CB0",
    # Added 20/11/2026: hospitals inside each trust (NHS ODS), for the territory maps and
    # How the NHS Fits Together. Minted with `stamp_notice.py --mint`.
    "trust-sites.json":                "ETH-D712799E6",
    # Added 25/11/2026 (Tussell / HSJ gaps 2 to 5), written from the pipeline repo:
    # pipeline-notices.json (procurement-signals.yml), framework-calloffs.json
    # (procurement-signals.yml), trust-table.json (trust-table.yml), trust-spend.json
    # (trust-spend.yml). Minted with `stamp_notice.py --mint`.
    "pipeline-notices.json": "ETH-DA0F95B9E",
    "framework-calloffs.json": "ETH-DC9D93DC3",
    "trust-table.json": "ETH-D08C2C56A",
    "trust-spend.json": "ETH-D8C7EB47A",
    # Added 16/10/2026: one ref per speciality panel in data/speciality-panels/, keyed
    # "speciality-panels/<slug>.json". Hash input is the bare file name, as for every
    # other ref. A new panel needs `--mint <slug>.json` and a line here before it builds.
    "speciality-panels/audiology-and-hearing.json": "ETH-DA1E5F4DD",
    "speciality-panels/capital-estates-watch.json": "ETH-DABA246D0",
    "speciality-panels/cardiology-and-cardiac-surgery.json": "ETH-D43EFF26A",
    "speciality-panels/colorectal-gi-and-endoscopy.json": "ETH-D59274A4D",
    "speciality-panels/continence-bladder-and-bowel.json": "ETH-D33C7C635",
    "speciality-panels/critical-care.json": "ETH-D2EF32616",
    "speciality-panels/dermatology.json": "ETH-D68B0ED1F",
    "speciality-panels/diabetes-and-endocrinology.json": "ETH-D0A7C07A7",
    "speciality-panels/digital-and-medical-it.json": "ETH-DE4956F64",
    "speciality-panels/emergency-and-urgent-care.json": "ETH-D3E4E078D",
    "speciality-panels/ent-and-head-and-neck.json": "ETH-D4C321B7C",
    "speciality-panels/frailty-and-older-people.json": "ETH-D1B7FA235",
    "speciality-panels/gynaecology-and-womens-health.json": "ETH-D2A7E6594",
    "speciality-panels/haematology-and-patient-blood-management.json": "ETH-D6208544E",
    "speciality-panels/infection-prevention-and-control.json": "ETH-D4856B96A",
    "speciality-panels/interventional-radiology.json": "ETH-D24654B9A",
    "speciality-panels/maternity-and-neonatal.json": "ETH-DBD2BF2D7",
    "speciality-panels/mental-health.json": "ETH-DE7BF3EB8",
    "speciality-panels/neurology-and-neurosurgery.json": "ETH-DF83ED672",
    "speciality-panels/nutrition-and-dietetics.json": "ETH-D3DAC3412",
    "speciality-panels/obesity-and-weight-management.json": "ETH-DE2FEAFC4",
    "speciality-panels/oncology-and-sact.json": "ETH-DFA84BAB5",
    "speciality-panels/ophthalmology.json": "ETH-D7881E0A5",
    "speciality-panels/orthopaedics-and-trauma.json": "ETH-D0376970D",
    "speciality-panels/paediatrics.json": "ETH-DCAD27E55",
    "speciality-panels/pain-management.json": "ETH-D436B7DF7",
    "speciality-panels/palliative-and-end-of-life-care.json": "ETH-DE1BE9E64",
    "speciality-panels/pathology-and-laboratory-medicine.json": "ETH-DB14DE22E",
    "speciality-panels/patient-handling.json": "ETH-D5A85F5F3",
    "speciality-panels/pharmacy-and-medicines.json": "ETH-DBBD2CC77",
    "speciality-panels/plastics-burns-and-reconstruction.json": "ETH-D83B2DC51",
    "speciality-panels/primary-care-and-general-practice.json": "ETH-DE85519B2",
    "speciality-panels/radiology-and-imaging.json": "ETH-DC783D339",
    "speciality-panels/rehabilitation-prosthetics-and-orthotics.json": "ETH-DBC9DBA5A",
    "speciality-panels/renal.json": "ETH-DAEFA4BE3",
    "speciality-panels/respiratory.json": "ETH-DE93237EE",
    "speciality-panels/sepsis-and-the-deteriorating-patient.json": "ETH-D5C0DA15A",
    "speciality-panels/sterile-services.json": "ETH-D2CF868DA",
    "speciality-panels/stroke.json": "ETH-DFEBB3ED6",
    "speciality-panels/theatres-and-surgical.json": "ETH-DFD9DFDE8",
    "speciality-panels/tissue-viability-and-wound-care.json": "ETH-DCAF55138",
    # Added 09/12/2026: wound care formulary directory (build_formulary_positions_wound.py).
    "formulary-positions-wound.json": "ETH-DB088C0DB",
    "speciality-panels/urology.json": "ETH-DBA511983",
    "speciality-panels/vascular-access-and-iv-therapy.json": "ETH-D5B68A39E",
    "speciality-panels/vascular-surgery-and-pad.json": "ETH-DE417B27A",
    # Added 16/10/2026: discontinued product lines still named on formularies.
    "discontinued-on-formulary.json":  "ETH-D32716FBD",
    # Added 16/10/2026: ICB cluster watch (new minutes, changed Skin chapter pages).
    "cluster-watch.json":              "ETH-D47111DC3",
    # Added 20/10/2026: NHS Supply Chain National Pricing Matrix finder.
    "npm-finder.json":                 "ETH-DAD6FDB5B",
    # Added 22/10/2026: dermatology Key Opinion Leader finder (Build Your Network, page 1882).
    "kol-linkedin-1.json":  "ETH-D23D030F7",
    "kol-linkedin-2.json":  "ETH-DFA147300",
    "kol-linkedin-3.json":  "ETH-DC85674DE",
    "kol-finder.json":                 "ETH-DB5F39660",
}


def notice_for(filename):
    """The block stamped into one file. Key order is fixed so diffs stay quiet."""
    return {
        "owner": "Elevate and Thrive Ltd, company number 17154474, England and Wales",
        "copyright": "© Elevate and Thrive Ltd 2026. All rights reserved.",
        "databaseRight": (
            "Database right asserted. Elevate and Thrive Ltd has made, and continues to make, "
            "substantial investment in obtaining, verifying and presenting these records."
        ),
        "published": (
            "Published solely to serve the Medical Sales Intelligence Hub. Public accessibility "
            "of this file is a technical consequence of how the Hub loads it and is not a licence "
            "to use it."
        ),
        "prohibited": (
            "Extraction or re-utilisation of all or a substantial part of this dataset; repeated or "
            "systematic extraction of insubstantial parts; redistribution, resale or syndication; "
            "use as training, fine-tuning, evaluation or retrieval data for any AI or machine-learning "
            "system; and use to design, build, populate, benchmark, launch, operate or improve any "
            "competing product or service."
        ),
        "terms": TERMS,
        "traceability": (
            "This file carries identifying characteristics that establish the origin of any copy. "
            "They must not be detected, altered, stripped or defeated."
        ),
        "ref": REFS[filename],
        "contact": "contact@elevateandthrive.uk",
    }


# Every writer in this repo has its own JSON style: most use indent=1, but
# nhssc-cache.json and supplier-seed.json are single-line and use different
# separators again. Re-dumping in one house style would reformat those two
# wholesale — 54,000 changed lines on the first run, with the real change buried
# inside it. So the original style is worked out per file and reused, and the
# diff stays at the notice block.
STYLES = (
    {"indent": 1, "ensure_ascii": False},
    {"indent": 1, "ensure_ascii": True},
    {"indent": 2, "ensure_ascii": False},
    {"indent": 2, "ensure_ascii": True},
    {"separators": (", ", ": "), "ensure_ascii": True},
    {"separators": (", ", ": "), "ensure_ascii": False},
    {"separators": (",", ":"), "ensure_ascii": True},
    {"separators": (",", ":"), "ensure_ascii": False},
)


def detect_style(original_text, doc):
    """The dump settings that reproduce this file byte for byte, or None."""
    stripped = original_text.rstrip("\n")
    for style in STYLES:
        try:
            if json.dumps(doc, **style) == stripped:
                return style, original_text.endswith("\n")
        except (TypeError, ValueError):
            continue
    return None, original_text.endswith("\n")


def main():
    check_only = "--check" in sys.argv
    if not DATA.is_dir():
        sys.exit("data/ not found. Run this from the repository root.")

    changed, missing, skipped = [], [], []

    for path in sorted(DATA.glob("*.json")):
        if path.name not in REFS:
            # A new data file. It needs a ref minted from the salt in the private
            # pack, so fail loudly rather than stamping it with nothing.
            skipped.append(path.name)
            continue

        original = path.read_text(encoding="utf-8")
        try:
            doc = json.loads(original)
        except json.JSONDecodeError as exc:
            sys.exit("%s is not valid JSON (%s). Fix that before stamping." % (path, exc))

        if not isinstance(doc, dict):
            # Every file in this repo is a JSON object today. A top-level array
            # has nowhere to hold a notice, so say so instead of failing silently.
            skipped.append(path.name + " (top-level array, cannot hold a notice)")
            continue

        wanted = notice_for(path.name)
        if doc.get("_notice") == wanted:
            continue

        if check_only:
            missing.append(path.name)
            continue

        style, trailing_newline = detect_style(original, doc)
        if style is None:
            # Unknown style. Reformatting would bury the notice in a whole-file
            # diff, so refuse and let a human decide rather than doing it anyway.
            skipped.append(path.name + " (unrecognised JSON formatting, not rewritten)")
            continue

        # Rebuild with _notice first so it is the first thing anyone opening the
        # file sees, rather than buried under a megabyte of records.
        rest = {k: v for k, v in doc.items() if k != "_notice"}
        merged = {"_notice": wanted}
        merged.update(rest)
        text = json.dumps(merged, **style)
        path.write_text(text + ("\n" if trailing_newline else ""), encoding="utf-8")
        changed.append(path.name)

    # Panels are generated by build_speciality_panels.py, which writes the notice itself;
    # this keeps the committed files current without rebuilding their content.
    for path in sorted((DATA / "speciality-panels").glob("*.json")):
        key = "speciality-panels/" + path.name
        if key not in REFS:
            skipped.append(key)
            continue
        original = path.read_text(encoding="utf-8")
        doc = json.loads(original)
        wanted = notice_for(key)
        if doc.get("_notice") == wanted:
            continue
        if check_only:
            missing.append(key)
            continue
        style, trailing_newline = detect_style(original, doc)
        if style is None:
            skipped.append(key + " (unrecognised JSON formatting, not rewritten)")
            continue
        merged = {"_notice": wanted}
        merged.update({k: v for k, v in doc.items() if k != "_notice"})
        path.write_text(json.dumps(merged, **style) + ("\n" if trailing_newline else ""),
                        encoding="utf-8")
        changed.append(key)

    if skipped:
        print("NOT STAMPED, needs a ref minting from the private salt:")
        for name in skipped:
            print("  - %s" % name)

    if check_only:
        if missing:
            print("UNSTAMPED (%d):" % len(missing))
            for name in missing:
                print("  - %s" % name)
            return 1
        if skipped:
            return 1
        print("All %d data files carry the current notice." % len(REFS))
        return 0

    print("stamped %d, already current %d" % (len(changed), len(REFS) - len(changed) - len(skipped)))
    for name in changed:
        print("  + %s" % name)
    return 1 if skipped else 0


def mint(filenames):
    """Print the marker ref for one or more NEW data files, to be pasted into REFS.

    ADDED 07/09/2026. Until now there was no supported way to bring a new
    data/*.json file into this scheme: `check_notice()` in verify.py fails the
    publish for any unreferenced file, REFS holds only hash OUTPUTS, and the
    minting scheme lived solely in "NDA Pack/decode-marker.py" as a side effect
    of the DECODE path. So adding a data file meant either hand-porting the
    hash scheme into a throwaway script or reading the salt inline — and a
    session that reads the salt has disclosed it, which is exactly what moving
    it out of the workspace on 06/08/2026 was meant to stop.

    This reads the salt the same way decode-marker.py does, uses it, and prints
    ONLY the hash output. The salt itself is never printed, logged or returned.
    Same scheme, same "d" kind as every existing data ref, so refs minted here
    decode with the existing tool and nothing about the format changes.
    """
    import hashlib
    import os
    salt = os.environ.get("ETH_MARKER_SALT")
    if salt:
        salt = salt.strip()
    else:
        f = pathlib.Path(os.path.expanduser("~/.eth-marker-salt"))
        if not f.is_file():
            print("No salt. Set ETH_MARKER_SALT, or restore ~/.eth-marker-salt from "
                  "the password manager. Without it a ref cannot be minted.")
            return 1
        salt = f.read_text().strip()
    for name in filenames:
        name = pathlib.Path(name).name
        ref = "ETH-D" + hashlib.sha256((salt + "d" + name).encode()).hexdigest()[:8].upper()
        print('    "%s": "%s",' % (name, ref))
    print("\nPaste the line(s) above into REFS in this file, then run "
          "`python3 scripts/stamp_notice.py` to stamp, and `python3 verify.py`.")
    return 0


if __name__ == "__main__":
    # `--mint FILE...` prints refs for new data files; everything else is the
    # existing stamp/check behaviour, untouched.
    if len(sys.argv) > 2 and sys.argv[1] == "--mint":
        sys.exit(mint(sys.argv[2:]))
    sys.exit(main())
