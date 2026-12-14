#!/usr/bin/env python3
"""Hub sales tools, 07/12/2026: load order, phone layout, contrast, cross-links.

1. LOAD ORDER. supplier-search.js and comptab.js used to fetch the ~36 MB
   supplier-products.json FIRST and queue the index behind it; company-report.js
   and comparison.js held their pickers until ~80 MB of report-only files had
   parsed. The heavy files now load off the critical path, and a report or
   comparison asked for early WAITS for them (never renders with sections
   missing, which would read as "none held").
2. PHONE. icb-pack.js pickers/tables and supplier-search.js inputs no longer
   push a 390px page sideways.
3. CONTRAST. Comparison form labels are no longer #9a958a (2.7:1).
4. CROSS-LINKS. Supplier card -> Company report (?company=); Meeting Prep rivals
   -> their Company report; Meeting Prep "Copy brief as text".
5. Footer links go straight to /tender-history/ instead of via a 301.

Stdlib only; the parse check needs node and is skipped loudly without it.
"""
import os
import re
import shutil
import subprocess
import unittest

HERE = os.path.dirname(os.path.abspath(__file__))


def read(rel):
    with open(os.path.join(HERE, rel), encoding="utf-8") as f:
        return f.read()


class LoadOrder(unittest.TestCase):
    def test_supplier_search_index_not_behind_range(self):
        js = read("app/supplier-search.js")
        self.assertIn("Promise.all([loadSpec(), fetch(DATA_URL", js)
        self.assertNotIn("loadRange()\n    .then(function(){return fetch(DATA_URL", js)
        self.assertNotIn("cache:'no-store'})", js)
        self.assertIn("redraw=function()", js)

    def test_comptab_range_in_background(self):
        js = read("app/comptab.js")
        self.assertNotIn("fetch(RANGE_URL,{cache:'no-store'})", js)
        # suppliers still merge BEFORE the issues feed is returned
        self.assertIn("return sup.then(function(s){if(s){mergeSuppliers(s);}return feed;});", js)

    def test_company_report_two_stage(self):
        js = read("app/company-report.js")
        self.assertIn("loading: !!later", js)
        self.assertIn("if (s && ctx.loading) {", js)
        m = re.search(r"Promise\.all\(\[\s*fetch\(IDX\)(.*?)\]\)\.then", js, re.S)
        self.assertTrue(m, "stage-1 Promise.all not found")
        for heavy in ("DIFF", "AWARDS", "NHSSC", "FIN"):
            self.assertNotIn(heavy, m.group(1), heavy + " must not block the picker")
        # the test hook still boots with everything at once
        self.assertIn("P.awards, P.logos, P.differentiator, P.pending, P.digitalAwards);", js)

    def test_comparison_waits_for_detail(self):
        js = read("app/comparison.js")
        self.assertIn("if (!PDETAIL_READY){", js)
        self.assertIn("Promise.resolve(null), /* PDETAIL", js)
        self.assertNotIn("PDETAIL = (res[5]", js)


class Layout(unittest.TestCase):
    def test_icb_pack_phone(self):
        js = read("app/icb-pack.js")
        self.assertIn(".icbp .pick>div{min-width:0;max-width:100%}", js)
        self.assertIn("@media (max-width:640px)", js)

    def test_supplier_search_inputs_border_box(self):
        js = read("app/supplier-search.js")
        self.assertEqual(js.count("max-width:520px;box-sizing:border-box;"), 2)

    def test_comparison_labels_contrast(self):
        js = read("app/comparison.js")
        self.assertNotIn("letter-spacing:1px;color:#9a958a;', esc(label)", js)


class CrossLinks(unittest.TestCase):
    def test_supplier_card_links_company_report(self):
        js = read("app/supplier-search.js")
        self.assertIn("/medical-sales-hub/company-report/?company='+encodeURIComponent(s.name)", js)
        self.assertIn("color:#ffffff !important", js)  # white text on navy

    def test_meeting_prep_rivals_and_copy(self):
        js = read("app/meeting-prep.js")
        self.assertIn("company-report/?company=' + encodeURIComponent(c.s.name)", js)
        self.assertIn("Copy brief as text", js)
        self.assertIn("function briefText()", js)

    def test_meeting_prep_memory_and_alert_split(self):
        js = read("app/meeting-prep.js")
        self.assertIn("mshPrepLast", js)
        self.assertLess(js.index("function restoreLast()"), js.index("    applyHandoff();\n"))
        self.assertIn("canonIds([a.speciality])", js)
        self.assertIn("Elsewhere in your company:", js)

    def test_icb_pack_copy_link(self):
        self.assertIn('id="icbp-link"', read("app/icb-pack.js"))

    def test_kol_trust_opens_meeting_prep(self):
        kol, prep = read("app/kol-finder.js"), read("app/meeting-prep.js")
        self.assertIn("'/medical-sales-hub/med-sales-tools/?prep_trust='", kol)
        self.assertIn("encodeURIComponent(p.trustCode) + '#view-prep", kol)
        self.assertIn("get('prep_trust')", prep)
        # the live page only opens #view-* anchors
        for f in ("app/hub-search.js", "build_search_index.py"):
            self.assertNotIn("#tool-prep", read(f), f)

    def test_low_contrast_greys_gone(self):
        for f in ("app/meeting-prep.js", "app/comparison.js", "app/comptab.js", "data/whos-who.html"):
            for c in ("color:#8a8778", "color:#8a94a0", "color:#9a958a", "color:#75808d"):
                self.assertNotIn(c, read(f), f)

    def test_no_redirecting_footer_links(self):
        for f in ("app/supplier-search.js", "app/company-report.js"):
            js = read(f)
            self.assertNotIn('href="/medical-sales-hub/awards/"', js, f)
            self.assertNotIn('href="/medical-sales-hub/frameworks/"', js, f)


@unittest.skipUnless(shutil.which("node"), "node not installed; parse check skipped")
class Parses(unittest.TestCase):
    def test_changed_files_parse(self):
        for f in ("supplier-search", "comptab", "company-report", "comparison",
                  "icb-pack", "meeting-prep", "hub-search", "kol-finder"):
            r = subprocess.run(["node", "-e", "new Function(require('fs').readFileSync(process.argv[1],'utf8'))",
                                os.path.join(HERE, "app", f + ".js")], capture_output=True, text=True)
            self.assertEqual(r.returncode, 0, f + ": " + r.stderr[:300])


if __name__ == "__main__":
    unittest.main()
