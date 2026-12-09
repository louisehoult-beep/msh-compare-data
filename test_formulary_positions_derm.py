#!/usr/bin/env python3
"""Dermatology formulary directory (09/12/2026): data/formulary-positions-derm.json and
its builder, scripts/build_formulary_positions_derm.py.

Offline and stdlib only: checks the committed file against the rules stated in the
builder's docstring, and the netFormulary parser against a fixed page. Writes nothing.

  python3 test_formulary_positions_derm.py
"""
import json
import os
import re
import sys
import unittest
from datetime import date

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, os.path.join(HERE, "scripts"))
os.chdir(HERE)
import build_formulary_positions_derm as B  # noqa: E402


def load(p):
    with open(os.path.join(HERE, p), encoding="utf-8") as fh:
        return json.load(fh)


DOC = load("data/formulary-positions-derm.json")
DIAB = load("data/formulary-positions.json")
LI = load("data/speciality-local-intel.json")
ICBS = {i["code"] for i in load("data/derm-icb-context/context.json")["icbs"]}
S = DOC["schema"]
ROWS = [dict(zip(S, r)) for r in DOC["rows"]]
STATUSES = {"Current", "Past review date", "No review date printed", "Not verified",
            "Publisher abolished 01/04/2026 — document still published"}


class Shape(unittest.TestCase):
    def test_same_shape_as_the_diabetes_file(self):
        self.assertEqual(DOC["schema"], DIAB["schema"])
        for k in ("therapyArea", "dataAsOf", "method", "scope", "bodyCount", "rowCount",
                  "icbMergerSource", "rows"):
            self.assertIn(k, DOC, k)
        self.assertEqual(DOC["rowCount"], len(DOC["rows"]))
        self.assertEqual(DOC["bodyCount"], len({r["body"] for r in ROWS}))
        self.assertEqual(len(DOC["rowMeta"]), len(DOC["rows"]))
        self.assertTrue(all(len(r) == len(S) for r in DOC["rows"]))

    def test_notice_is_registered(self):
        import stamp_notice
        self.assertIn("formulary-positions-derm.json", stamp_notice.REFS)


class Rows(unittest.TestCase):
    def test_every_row_has_a_real_link_and_a_read_date(self):
        for r in ROWS:
            self.assertTrue(r["url"].startswith("https://"), r["url"])
            d = date.fromisoformat(r["verified"])
            self.assertLessEqual(d, date.today())
            self.assertLessEqual(d.isoformat(), DOC["dataAsOf"])

    def test_status_is_only_ever_derived(self):
        for r in ROWS:
            self.assertIn(r["status"], STATUSES, r["doc"])
            if r["status"] in ("Current", "Past review date"):
                parsed = B._parse_review(r["reviewDate"])
                self.assertIsNotNone(parsed, r["reviewDate"])
                want = "Past review date" if parsed < date.fromisoformat(DOC["dataAsOf"]) else "Current"
                self.assertEqual(r["status"], want, r["doc"])
            if r["status"] == "No review date printed":
                self.assertIsNone(B._parse_review(r["reviewDate"]) if r["reviewDate"] else None)

    def test_not_verified_rows_carry_no_position(self):
        for r in ROWS:
            if r["status"] == "Not verified":
                self.assertEqual(r["devices"], "", r["doc"])
                self.assertEqual(r["reviewDate"], "", r["doc"])
                self.assertTrue(r["statusNote"].startswith("Not verified."), r["doc"])

    def test_no_prices_and_no_award_claims(self):
        for r in ROWS:
            blob = " ".join(r[k] for k in ("statusNote", "devices"))
            self.assertNotIn("£", blob, r["doc"])
            self.assertIsNone(re.search(r"(?i)\bawarded\b|framework award|on the framework", blob), r["doc"])

    def test_every_row_maps_to_a_current_icb(self):
        for m in DOC["rowMeta"]:
            self.assertTrue(m["icb"], m["key"])
            for c in m["icb"]:
                self.assertIn(c, ICBS, m["key"])
        self.assertEqual(set(DOC["icbCoverage"]), ICBS)
        none = {n["code"] for n in DOC["icbsWithNoVerifiedFormulary"]}
        for c, v in DOC["icbCoverage"].items():
            self.assertEqual(c in none, v["verifiedRows"] == 0, c)


class Sources(unittest.TestCase):
    def test_every_england_seed_document_is_carried_or_explained(self):
        seeds = {i["id"] for i in LI["specialities"]["dermatology"] if i.get("group") == "formulary"}
        carried = {m.get("seed") for m in DOC["rowMeta"]}
        for sid in seeds:
            self.assertTrue(sid in carried or sid in B.SEED_NOT_CARRIED, sid)

    def test_static_records_are_pinned_to_what_was_read(self):
        for r in B.STATIC:
            if r.get("unverified"):
                self.assertTrue(r.get("reason"), r["body"])
                continue
            self.assertTrue(re.fullmatch(r"[0-9a-f]{64}", r.get("sha256", "")) or r.get("mustContain"),
                            r["body"])

    def test_bnf_check_is_recorded_with_page_and_date(self):
        src = DOC["bnfChecks"]["source"]
        self.assertTrue(src["page"].startswith("https://bnf.nice.org.uk/"))
        date.fromisoformat(src["readOn"])
        self.assertIn("irrespective of the formulation and strength", src["rule"])
        keys = {m["key"] for m in DOC["rowMeta"]}
        for hit in DOC["bnfChecks"]["rowsWithDifferences"]:
            self.assertIn(hit["key"], keys)


FIXTURE = """<html><head><title>Test&nbsp;Formulary</title></head><body>
<!-- SubChapter Title Row--><tr><td>13.04&nbsp;</td><td>Topical corticosteroids.</td></tr>
<!-- End SubChapter Title v-->
<!-- Main Drug Details --><tr>
<td class="prefDrug"><span class="boldDrug">Betamethasone</span><a href="x"><img alt="BNF"></a></td>
<td class="prefDrug"><strong>First Choice</strong><img alt='All settings'></td>
<td class="prefDrug"><ul><li>Betamethasone 0.025% (Betnovate RD) - first line moderate topical steroid</li>
<li>Betamethasone 0.1% (Betnovate) - first line potent topical steroid</li></ul></td></tr>
<!-- End Main Drug Details -->
<!-- Main Drug Details --><tr>
<td><span class="boldDrug">Hydrocortisone butyrate 0.1% (Locoid\xae)</span></td>
<td><strong>Formulary</strong></td><td>first line potent steroid in primary care</td></tr>
<!-- End Main Drug Details -->
<!-- Non Formulary Section--><span class="boldDrug">Alclometasone</span>
</body></html>"""


class Parser(unittest.TestCase):
    def test_transcribes_names_and_printed_status(self):
        title, heading, items, nonf = B.parse_netformulary(FIXTURE)
        self.assertEqual(title, "Test Formulary")
        self.assertEqual(heading, "13.04 Topical corticosteroids.")
        self.assertEqual([(i["name"], i["status"]) for i in items],
                         [("Betamethasone", "First Choice"),
                          ("Hydrocortisone butyrate 0.1% (Locoid\xae)", "Formulary")])
        self.assertEqual(nonf, 1)

    def test_bnf_check_reads_the_molecule_the_line_names(self):
        bnf = dict(B.BNF_POTENCY_TABLE)
        _, _, items, _ = B.parse_netformulary(FIXTURE)
        notes = B.potency_notes(B.potencies_from_items(items, bnf), bnf)
        self.assertEqual(len(notes), 2, notes)
        self.assertIn("BNF classes betamethasone as potent", notes[0])
        self.assertIn("BNF classes hydrocortisone butyrate as moderate", notes[1])

    def test_ambiguous_lines_are_not_checked(self):
        bnf = dict(B.BNF_POTENCY_TABLE)
        items = [dict(name="Synalar", note="", chunks=["Potent steroid. Mild cases see hydrocortisone"])]
        self.assertEqual(B.potencies_from_items(items, bnf), [])


if __name__ == "__main__":
    unittest.main(verbosity=1)
