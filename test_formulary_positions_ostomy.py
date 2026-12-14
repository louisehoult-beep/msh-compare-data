#!/usr/bin/env python3
"""Ostomy and continence formulary directory (09/12/2026): the published file
data/formulary-positions-ostomy.json against the rules in its builder,
scripts/build_formulary_positions_ostomy.py.

Stdlib only, no network, writes nothing.

  python3 test_formulary_positions_ostomy.py
"""
import json
import os
import re
import sys
import unittest

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, os.path.join(HERE, "scripts"))
import build_formulary_positions_ostomy as B  # noqa: E402

with open(os.path.join(HERE, "data", "formulary-positions-ostomy.json"), encoding="utf-8") as fh:
    DOC = json.load(fh)
with open(os.path.join(HERE, "data", "formulary-positions.json"), encoding="utf-8") as fh:
    DIABETES = json.load(fh)

ROWS = [dict(zip(DOC["schema"], r)) for r in DOC["rows"]]


class Shape(unittest.TestCase):
    def test_same_top_level_keys_as_the_diabetes_file(self):
        for k in ("therapyArea", "dataAsOf", "method", "scope", "bodyCount", "rowCount",
                  "schema", "rows", "icbMergerSource"):
            self.assertIn(k, DOC)

    def test_first_ten_columns_match_the_diabetes_schema(self):
        self.assertEqual(DOC["schema"][:len(DIABETES["schema"])], DIABETES["schema"])
        self.assertEqual(DOC["schema"], B.SCHEMA)

    def test_counts_match_rows(self):
        self.assertEqual(DOC["rowCount"], len(DOC["rows"]))
        self.assertEqual(DOC["bodyCount"], len({r["body"] for r in ROWS}))
        self.assertGreater(DOC["rowCount"], 0)

    def test_file_matches_builder(self):
        self.assertEqual(len(B.RECORDS), DOC["rowCount"])
        self.assertEqual(DOC["dataAsOf"], B.VERIFIED)


class Rows(unittest.TestCase):
    def test_category_separates_ostomy_from_continence(self):
        for r in ROWS:
            self.assertIn(r["category"], B.CATEGORIES, r["doc"])
        cats = {r["category"] for r in ROWS}
        self.assertTrue(cats & {"Ostomy", "Ostomy and continence"})
        self.assertTrue(cats & {"Continence", "Ostomy and continence"})

    def test_every_row_has_a_real_https_link_and_a_verified_date(self):
        for r in ROWS:
            self.assertRegex(r["url"], r"^https?://[^\s]+\.[a-z]{2,}", r["doc"])
            self.assertRegex(r["verified"], r"^\d{4}-\d\d-\d\d$")
            self.assertLessEqual(r["verified"], DOC["dataAsOf"])
            for k in ("body", "level", "publisher", "doc"):
                self.assertTrue(r[k].strip(), "%s empty on %s" % (k, r["url"]))

    def test_status_is_derived_never_typed(self):
        for rec, r in zip(B.RECORDS, ROWS):
            self.assertEqual(r["status"], B.derive_status(rec), r["doc"])

    def test_abolished_flag_follows_the_printed_publisher(self):
        for rec in B.RECORDS:
            if rec.get("abolished"):
                self.assertRegex(rec["publisher"], r"\bICB\b|Integrated Care Board", rec["doc"])

    def test_no_framework_award_claims(self):
        bad = re.compile(r"\bawarded\b|\bframework (award|supplier)|\bon the framework\b", re.I)
        for r in ROWS:
            for k in ("statusNote", "position", "devices"):
                self.assertNotRegex(r[k], bad, r["doc"])

    def test_no_invented_judgement_words_unless_quoted_from_the_doc(self):
        # Our own adjectives must not creep into the position phrase. A word the
        # document itself uses is allowed only when the record says so.
        judged = re.compile(r"\b(restrictive|generous|best|leading|preferred supplier)\b", re.I)
        for rec in B.RECORDS:
            if judged.search(rec.get("position", "")):
                self.assertTrue(rec.get("wordFromDoc"), rec["doc"])

    def test_medicines_named_carry_a_bnf_check(self):
        for r in ROWS:
            if r["bnfChecks"]:
                self.assertIn("bnf.nice.org.uk", r["bnfChecks"])
                self.assertRegex(r["bnfChecks"], r"\d{4}-\d\d-\d\d")

    def test_part_ix_is_a_cross_reference_only(self):
        for r in ROWS:
            if r["partIX"]:
                self.assertRegex(r["partIX"], r"\(\d+ Part IX lines?\)")
                for name in re.findall(r"([^;]+?) \(\d+ Part IX", r["partIX"]):
                    self.assertIn(name.strip().lower(), r["devices"].lower())


class Coverage(unittest.TestCase):
    def test_every_icb_is_accounted_for_by_name(self):
        covered = set(DOC["icbsCovered"])
        missing = {x["icb"] for x in DOC["noFormularyFound"]} | {x["icb"] for x in DOC["blocked"]}
        self.assertEqual(len(B.ICBS), 36)
        for icb in B.ICBS:
            self.assertTrue(icb in covered or icb in missing, icb)
        self.assertLessEqual(covered | missing, set(B.ICBS))

    def test_not_found_rows_say_where_we_looked(self):
        for x in DOC["noFormularyFound"]:
            self.assertTrue(x.get("searched", "").strip(), x["icb"])


class Rules(unittest.TestCase):
    def test_review_date_parsing(self):
        self.assertEqual(str(B._parse_review("November 2026")), "2026-11-30")
        self.assertEqual(str(B._parse_review("31/03/2027")), "2027-03-31")
        self.assertEqual(str(B._parse_review("2027")), "2027-12-31")
        self.assertIsNone(B._parse_review("annually"))

    def test_part_ix_matching_is_whole_word_and_skips_generic_words(self):
        amps = ["sensura mio convex 1-piece", "pouch drainable", "mio light"]
        self.assertEqual(B.part_ix_matches("SenSura Mio, pouch", amps), "SenSura Mio (1 Part IX line)")
        self.assertEqual(B.part_ix_matches("Mio", amps), "")
        self.assertEqual(B.part_ix_matches("Coloplast", ["coloplast brava paste"]), "")


if __name__ == "__main__":
    unittest.main(verbosity=1)
