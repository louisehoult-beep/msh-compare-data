#!/usr/bin/env python3
"""One-off, framework-coverage batch 15/12/2026, Radiotherapy Ancillary Devices.

PTW-UK Ltd's own-site capture (ptwdosimetry.com, sitemap route) is one flat
range with names derived from URL slugs, so nothing was mapped. Each product's
own page was read on 15/12/2026. Mapped to oncology:dosim ONLY where the page's
own heading names the thing outright (chamber, phantom, dosemeter/dosimetry,
electrometer, survey meter, radiation or contamination monitor, check device,
build-up cap) -- mixed-division-mapping policy. Everything else stays held.

Usage: python3 scripts/_map_ptw_dosimetry_1215.py <page-readings.json>
"""
import json, re, sys
sys.path.insert(0, "scripts")
import seed_format

TODAY = "2026-12-15"
SUP = "PTW-UK Ltd"
DETAIL, MAP = "data/supplier-product-detail.json", "data/differentiator-category-map.json"
NAMED = re.compile(r"\bchambers?\b|\bphantoms?\b|\bdosemeter\b|\bdosimetry\b|\belectrometers?\b|"
                   r"\bsurvey meters?\b|\bradiation monitoring\b|\bcontamination monitor\b|"
                   r"\bisocenter test device\b|\bradioactive check devices?\b|\bbuild-up caps?\b", re.I)

pages = json.load(open(sys.argv[1]))
det, cmap = json.load(open(DETAIL)), json.load(open(MAP))
have = {(e.get("supplier"), e.get("division")) for e in cmap["entries"] if e.get("kind") == "product-override"}
added = 0
for p in pages:
    n, h1, url, desc = p["n"], p.get("h1") or "", p.get("u"), (p.get("desc") or "").strip()
    if not (url and desc and NAMED.search(h1)) or (SUP, n) in have:
        continue
    det["products"]["%s|%s" % (SUP, n.lower())] = {
        "supplier": SUP, "product": n, "sourceUrl": url, "capturedDate": TODAY,
        "description": desc, "features": None, "image": None, "parsed": "heuristic"}
    cmap["entries"].append({"kind": "product-override", "supplier": SUP, "division": n, "products": 1,
        "categories": [], "examples": [h1], "hub": "oncology:dosim", "notTaxonomy": False,
        "evidence": "PTW's own product page %s, heading '%s', read %s." % (url, h1, TODAY),
        "why": "The product's own name identifies it as a dosimetry or QA device.",
        "decidedIn": "framework-coverage-batch, 15/12/2026, Radiotherapy Ancillary Devices",
        "addedOn": TODAY})
    added += 1
seed_format.write_like(DETAIL, det)
seed_format.write_like(MAP, cmap)
print("PTW products mapped:", added)
