#!/usr/bin/env python3
"""Board paper items: the source check itself, and the published data."""
import json
import pathlib
import sys
import unittest

ROOT = pathlib.Path(__file__).resolve().parent
sys.path.insert(0, str(ROOT / "scripts"))
import board_papers as bp  # noqa: E402

PAGES = ["Cover sheet", "Endoscopy waits rose and the Trust will open\na fifth procedure room in April."]


def item(**kw):
    return dict({"quote": "open a fifth procedure room in April", "page": 2}, **kw)


class Check(unittest.TestCase):
    def test_quote_on_stated_page_passes_across_a_line_break(self):
        it = item()
        self.assertTrue(bp.check(it, ("pdf", PAGES, "fetch"))[0])
        self.assertEqual(it["page"], 2)

    def test_wrong_page_is_corrected(self):
        it = item(page=1)
        self.assertTrue(bp.check(it, ("pdf", PAGES, "fetch"))[0])
        self.assertEqual(it["page"], 2)

    def test_quote_not_in_document_fails(self):
        self.assertFalse(bp.check(item(quote="close a procedure room in April"),
                                  ("pdf", PAGES, "fetch"))[0])

    def test_empty_quote_fails(self):
        self.assertFalse(bp.check(item(quote=""), ("pdf", PAGES, "fetch"))[0])

    def test_long_pack_is_marked_screened(self):
        it = item()
        bp.check(it, ("pdf", PAGES + ["x"] * bp.SCREEN_OVER_PAGES, "fetch"))
        self.assertTrue(it["screened"])


class Published(unittest.TestCase):
    def test_every_published_item_has_passed_the_check(self):
        for rel in bp.FILES:
            doc = json.loads((ROOT / rel).read_text(encoding="utf-8"))
            for it in doc["items"]:
                self.assertTrue(it.get("verifiedOn"), "%s: %s" % (rel, it.get("headline")))
                self.assertTrue(it.get("paperUrl", "").startswith("http"))
                if "trust-" in rel:
                    self.assertTrue(it.get("odsCode"), it.get("headline"))


if __name__ == "__main__":
    unittest.main()
