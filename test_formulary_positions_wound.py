#!/usr/bin/env python3
"""Tests for data/formulary-positions-wound.json (wound care formulary directory).

Runs in .github/workflows/formulary-wound.yml before the publish gate.
Offline: checks the built file against its own records and rules, never the web.

    python3 test_formulary_positions_wound.py
"""
import json
import os
import re
import sys
import unittest
from datetime import date

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, os.path.join(HERE, "scripts"))
import build_formulary_positions_wound as B  # noqa: E402

DATA = json.load(open(os.path.join(HERE, "data", "formulary-positions-wound.json"), encoding="utf-8"))
REC = B.load_records()
DIABETES = json.load(open(os.path.join(HERE, "data", "formulary-positions.json"), encoding="utf-8"))

# The 36 English ICBs from 01/04/2026, as data/trust-map.json names them.
ICBS = sorted({t["icbName"] for t in json.load(open(os.path.join(HERE, "data", "trust-map.json"),
               encoding="utf-8"))["trusts"] if t.get("nation") == "England" and t.get("icbName")})

STATUS_OK = re.compile(
    r"^(Current|Past review date|No review date printed|Expired — publisher says so|"
    r"Publisher abolished 01/04/2026 — document still published|"
    r"Publisher was a clinical commissioning group \(CCG\), replaced by ICBs from 01/07/2022 — document still published|"
    r"Link failed at the last monthly check — content as last read on \d{4}-\d{2}-\d{2})$")


def col(name):
    return DATA["schema"].index(name)


class Shape(unittest.TestCase):
    def test_same_keys_as_diabetes_file(self):
        for k in ("therapyArea", "dataAsOf", "method", "scope", "bodyCount", "rowCount", "schema", "rows"):
            self.assertIn(k, DATA)
        self.assertEqual(DATA["schema"][:len(DIABETES["schema"])], DIABETES["schema"])
        self.assertEqual(DATA["schema"][-1], "suppliers")

    def test_counts_match_rows(self):
        self.assertEqual(DATA["rowCount"], len(DATA["rows"]))
        self.assertEqual(DATA["bodyCount"], len({r[0] for r in DATA["rows"]}))
        self.assertEqual(DATA["notFoundCount"], len(DATA["notFound"]))
        self.assertGreater(DATA["rowCount"], 0)

    def test_file_matches_a_fresh_build(self):
        # Content columns only: status moves with the calendar and is re-derived
        # by every run of the builder.
        fresh = B.build(write=False)
        st = col("status")
        strip = lambda rows: [r[:st] + r[st + 1:] for r in rows]  # noqa: E731
        self.assertEqual(strip(fresh["rows"]), strip(DATA["rows"]), "data file is stale: rerun the builder")


class Rows(unittest.TestCase):
    def test_every_row_has_a_real_link_and_read_date(self):
        for r in DATA["rows"]:
            self.assertTrue(r[col("url")].startswith("https://") or r[col("url")].startswith("http://"), r)
            self.assertRegex(r[col("verified")], r"^\d{4}-\d{2}-\d{2}$")
            for k in ("body", "level", "publisher", "doc"):
                self.assertTrue(r[col(k)].strip(), (k, r[0]))

    def test_status_is_only_the_derived_vocabulary(self):
        for r in DATA["rows"]:
            self.assertRegex(r[col("status")], STATUS_OK)

    def test_status_follows_review_date(self):
        past = dict(url="u", reviewDate="March 2020")
        future = dict(url="u", reviewDate="December 2099")
        self.assertEqual(B.derive_status(past, date(2026, 12, 9)), "Past review date")
        self.assertEqual(B.derive_status(future, date(2026, 12, 9)), "Current")
        self.assertEqual(B.derive_status(dict(url="u", reviewDate="November 2026"), date(2026, 11, 1)), "Current")
        self.assertEqual(B.derive_status(dict(url="u"), date(2026, 12, 9)), "No review date printed")
        self.assertTrue(B.derive_status(dict(url="u", reviewDate="2099"), date(2026, 12, 9)) == "Current")

    def test_link_failure_keeps_read_date(self):
        st = B.derive_status(dict(url="x", verified="2026-12-09", reviewDate="2099"), failing={"x"})
        self.assertIn("2026-12-09", st)

    def test_no_url_twice(self):
        urls = [r[col("url")] for r in DATA["rows"]]
        self.assertEqual(len(urls), len(set(urls)))

    def test_no_framework_award_claims(self):
        bad = re.compile(r"\b(awarded|award notice|on (the|a) framework|framework (lot|award|supplier))\b", re.I)
        for r in DATA["rows"]:
            for v in r:
                self.assertIsNone(bad.search(v or ""), (r[0], v[:120]))


class Coverage(unittest.TestCase):
    def test_every_icb_is_accounted_for(self):
        """Every current ICB has a row, or is named in notFound with a reason."""
        text = " | ".join(r[0] for r in DATA["rows"]) + " | " + " | ".join(n["body"] for n in DATA["notFound"])
        missing = [icb for icb in ICBS if icb.lower() not in text.lower()]
        self.assertEqual(missing, [], "ICBs with neither a row nor a notFound entry")

    def test_icb_coverage_adds_up(self):
        cov = DATA["icbCoverage"]
        self.assertEqual(cov["icbCount"], len(ICBS))
        self.assertEqual(len(cov["withRows"]) + len(cov["withNone"]), len(ICBS))
        for x in cov["withNone"]:
            self.assertNotEqual(x["reason"], "No entry recorded", x["icb"])

    def test_not_found_has_reason_and_no_position(self):
        for n in DATA["notFound"]:
            self.assertTrue(n.get("reason", "").strip(), n)
            self.assertNotIn("devices", n)


class ClientFilter(unittest.TestCase):
    def test_index_only_points_at_text_that_says_so(self):
        ci = DATA["clientInterest"]
        for client in B.CLIENTS:
            for i in ci[client]["rowsBySupplier"]:
                self.assertIn(client.lower(), DATA["rows"][i][col("suppliers")].lower())
            for i, hits in ci[client]["rowsByBrandName"].items():
                dev = DATA["rows"][int(i)][col("devices")].lower()
                for b in hits:
                    self.assertIn(b.lower(), dev)
                    self.assertIn(b, ci[client]["brands"])

    def test_brand_lists_are_sourced(self):
        for client in B.CLIENTS:
            if DATA["clientInterest"][client]["brands"]:
                self.assertTrue(DATA["clientInterest"][client]["brandSource"], client)


if __name__ == "__main__":
    unittest.main(verbosity=1)
