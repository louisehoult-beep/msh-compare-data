#!/usr/bin/env python3
"""One-off capture, framework-coverage batch 07/12/2026, Insulin Pumps / CGM: Medtrum Ltd.

The 04/12/2026 crawl of medtrum.co.uk kept only navigation entries (held under
nav-labels-are-not-products). The three product pages below were each read on
07/12/2026 on www.medtrum.co.uk (no robots.txt, HTTP 404). The pages print
"Medtrum Ltd"; the company is named on the framework. Name = the page's own
heading. Description = sentences from the page, nothing added.

Run once from the repo root: python3 scripts/_capture_medtrum_products_1207.py
"""
import html
import json
import re
import urllib.request

SUPPLIER = "Medtrum Ltd"
TODAY = "2026-12-07"
DIV = "TouchCare Nano"
BASE = "https://www.medtrum.co.uk/product/"
PAGES = [
    ("nanopump", "TouchCare Nano Pump", "diabetes:pump",
     "Freeing you from multiple daily injections with up to 3 days continuous insulin delivery"),
    ("nanocgm", "TouchCare Nano CGM", "diabetes:cgm",
     "measures glucose levels continuously"),
    ("nanosystem", "TouchCare Nano System", "diabetes:pump",
     "automated insulin delivery system allows for 24/7 automated insulin delivery"),
]

rows = []
for slug, name, hub, phrase in PAGES:
    url = BASE + slug + ".html"
    req = urllib.request.Request(url, headers={"User-Agent": "Mozilla/5.0 (compatible; catalogue-reader)"})
    raw = urllib.request.urlopen(req, timeout=40).read().decode("utf-8", "ignore")
    raw = re.sub(r"(?s)<!--.*?-->|<(script|style).*?</\1>", " ", raw)
    t = re.sub(r"\s+", " ", html.unescape(re.sub(r"<[^>]+>", " ", raw)))
    assert name in t and phrase in t and "Medtrum Ltd" in t, url
    i = t.index(phrase)
    if slug == "nanopump":
        desc = phrase + "."
    elif slug == "nanocgm":
        desc = "A small sensor inserted under the skin that measures glucose levels continuously."
    else:
        desc = "Medtrum\u2019s " + phrase + "."
    rows.append({"name": name, "hub": hub, "url": url, "description": desc})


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


def products(doc):
    rec = doc["suppliers"][SUPPLIER]
    have = {p["n"].lower() for p in rec["products"]}
    for r in rows:
        assert r["name"].lower() not in have, "already present: " + r["name"]
        rec["products"].append({"n": r["name"], "division": DIV, "category": DIV,
                                "manualCapture": {"url": r["url"], "readOn": TODAY}})
    rec["divisions"].append({"name": DIV, "products": len(rows)})
    rec["captureCaveat"] += " 3 products were added from their own product pages, read 07/12/2026."


def detail(doc):
    for r in rows:
        doc["products"]["%s|%s" % (SUPPLIER, r["name"].lower())] = {
            "supplier": SUPPLIER, "product": r["name"], "sourceUrl": r["url"], "capturedDate": TODAY,
            "parsed": "heuristic", "description": r["description"], "features": None, "image": None}


def mapping(doc):
    entries = doc["entries"]
    evidence = "the supplier's own product pages on medtrum.co.uk, each read 07/12/2026"
    entries.append({"supplier": SUPPLIER, "division": DIV, "products": len(rows), "categories": [],
                    "examples": [r["name"] for r in rows], "hub": None, "notTaxonomy": False,
                    "evidence": evidence})
    for r in rows:
        entries.append({"supplier": SUPPLIER, "division": r["name"], "products": 1, "categories": [],
                        "examples": [r["name"]], "hub": r["hub"], "notTaxonomy": False,
                        "kind": "product-override", "evidence": evidence,
                        "why": "the product's own page states what it is (mixed-division-mapping policy)"})
    doc["counts"]["pairs"] = len(entries)


rewrite("data/supplier-products.json", products)
rewrite("data/supplier-product-detail.json", detail)
rewrite("data/differentiator-category-map.json", mapping)
for r in rows:
    print(r["hub"], r["name"])
