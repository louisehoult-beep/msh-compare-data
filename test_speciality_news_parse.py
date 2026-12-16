"""parse_feed edge cases found in the 16/12/2026 source sweep."""
import importlib.util
import os
import unittest

HERE = os.path.dirname(os.path.abspath(__file__))
_spec = importlib.util.spec_from_file_location(
    "bsn", os.path.join(HERE, "scripts", "build_speciality_news.py"))
bsn = importlib.util.module_from_spec(_spec)
_spec.loader.exec_module(bsn)


class ParseFeed(unittest.TestCase):

    def test_blank_lines_before_xml_declaration(self):
        # AXREM, The Pharmacist and the PDA send this.
        raw = (b"\n\n<?xml version=\"1.0\"?><rss><channel><item><title>A</title>"
               b"<link>https://x.example/a</link><pubDate>Mon, 14 Dec 2026 10:00:00 +0000"
               b"</pubDate></item></channel></rss>")
        items = bsn.parse_feed(raw, "t")
        self.assertEqual(len(items), 1)
        self.assertTrue(items[0]["published"].startswith("2026-12-14"))

    def test_a10_updated_is_an_item_date(self):
        # Clinical Services Journal and Health Estate Journal date items this way only.
        raw = (b"<rss xmlns:a10=\"http://www.w3.org/2005/Atom\"><channel><item>"
               b"<title>Decontamination unit opens</title><link>https://x.example/b</link>"
               b"<a10:updated>2026-12-15T14:00:00Z</a10:updated></item></channel></rss>")
        items = bsn.parse_feed(raw, "t")
        self.assertTrue(items[0]["published"].startswith("2026-12-15"))

    def test_pubdate_still_wins_over_updated(self):
        raw = (b"<rss xmlns:a10=\"http://www.w3.org/2005/Atom\"><channel><item><title>C</title>"
               b"<link>https://x.example/c</link><pubDate>Tue, 01 Dec 2026 09:00:00 +0000</pubDate>"
               b"<a10:updated>2026-12-15T14:00:00Z</a10:updated></item></channel></rss>")
        self.assertTrue(bsn.parse_feed(raw, "t")[0]["published"].startswith("2026-12-01"))


if __name__ == "__main__":
    unittest.main()
