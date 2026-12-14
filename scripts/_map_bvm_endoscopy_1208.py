#!/usr/bin/env python3
"""One-off, framework-coverage batch 08/12/2026, Endoscopy: BVM Medical Ltd.

bvmmedical.com prints BVM Medical Limited, company number 2403695. Product pages
read 08/12/2026 by crawl_supplier_product_detail.py; this trims each capture to
the page's own description and maps each product (mixed-division-mapping).
Run once from the repo root.
"""
import json
import re

S, TODAY = "BVM Medical Ltd", "2026-12-08"


def rewrite(path, mutate):
    raw = open(path, encoding="utf-8").read()
    doc = json.loads(raw)
    mutate(doc)
    kw = {"ensure_ascii": False}
    if raw.startswith('{\n  "'):
        kw["indent"] = 2
    elif raw.startswith('{\n "'):
        kw["indent"] = 1
    elif '": ' not in raw[:200]:
        kw["separators"] = (",", ":")
    with open(path, "w", encoding="utf-8") as f:
        json.dump(doc, f, **kw)
        if raw.endswith("\n"):
            f.write("\n")


rows = []


def detail(doc):
    for key, v in doc["products"].items():
        if not key.startswith(S + "|"):
            continue
        d = v["description"].split(" Description ", 1)[1]
        d = re.split(r" (?:Click here|Manufacture Information|EGIS-Fully|Related Listing)", d)[0]
        v["description"] = d.replace("﻿", "").strip()
        v["features"] = None
        name = v["product"]
        hub = ("gastro:energy" if "Knife" in name else
               "gastro:stent" if "Stent" in name or "EndoStay" in name else "oncology:abl")
        rows.append((name, hub, v["sourceUrl"]))


def mapping(doc):
    for name, hub, url in rows:
        doc["entries"].append({
            "supplier": S, "division": name, "products": 1, "categories": [], "examples": [name],
            "hub": hub, "notTaxonomy": False, "kind": "product-override",
            "evidence": "the product's own page, %s, read 08/12/2026" % url,
            "why": "the product's own page states what it is (mixed-division-mapping policy)",
            "decidedIn": "framework-coverage-batch, 08/12/2026, Endoscopy", "addedOn": TODAY})
    doc["counts"]["pairs"] = len(doc["entries"])


rewrite("data/supplier-product-detail.json", detail)
rewrite("data/differentiator-category-map.json", mapping)
for r in rows:
    print(r[1], r[0])
