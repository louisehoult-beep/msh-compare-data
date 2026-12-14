#!/usr/bin/env python3
"""Framework-coverage batch 14/12/2026, Clinical and Sharps Waste Management.
Policy mixed-division-mapping: British Bins files 1,150 products in one flat
'Uncategorised' division, so only products whose own name says "Clinical Waste"
are mapped to infection:sharps (sharps & clinical waste containers, the same
call as Daniels Health). Everything else stays held. Run once."""
import json
P = "data/differentiator-category-map.json"
S = "British Bins Ltd"
own = json.load(open("data/supplier-products.json"))["suppliers"][S]["products"]
m = json.load(open(P))
have = {(e["supplier"], e["division"]) for e in m["entries"]}
for p in own:
    n = p["n"]
    if "clinical waste" in n.lower() and (S, n) not in have:
        m["entries"].append({"supplier": S, "division": n, "products": 1, "categories": [],
            "examples": [n], "hub": "infection:sharps", "notTaxonomy": False,
            "kind": "product-override",
            "evidence": "the product's own name on britishbins.co.uk says it is a clinical waste container (captured 09/12/2026, read 14/12/2026)"})
        print(n)
open(P, "w").write(json.dumps(m, ensure_ascii=False))
