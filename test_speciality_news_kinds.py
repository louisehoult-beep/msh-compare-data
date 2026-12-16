"""Non-RSS kinds in scripts/build_speciality_news.py (16/12/2026):
Contracts Finder OCDS notices and society news listings with no feed."""
import os, sys, unittest
sys.path.insert(0, os.path.join(os.path.dirname(os.path.abspath(__file__)), "scripts"))
import build_speciality_news as B


def rel(rid, title, buyer, cpv="33100000", date="2026-12-10T09:00:00Z", tag="award", ocid=None):
    return {"id": rid, "ocid": ocid or "ocds-x-" + rid, "date": date, "tag": [tag],
            "buyer": {"name": buyer},
            "tender": {"title": title, "classification": {"id": cpv}}}


G = "3fe21700-45fd-4f8d-9f3b-0ddccf6f3b1b"


class OcdsItems(unittest.TestCase):
    def test_health_buyer_kept_with_stage_link_and_safe_summary(self):
        [it] = B.ocds_items([rel(G + "-924831", "Hamilton Ventilators x 5 for ICU HRI",
                                 "Hull University Teaching Hospitals NHS Foundation Trust", "39714100")])
        self.assertEqual(it["title"], "Contract awarded: Hamilton Ventilators x 5 for ICU HRI")
        self.assertEqual(it["link"], "https://www.contractsfinder.service.gov.uk/Notice/" + G)
        self.assertTrue(it["published"].startswith("2026-12-10"))
        self.assertNotIn("@", it["summary"])

    def test_non_health_buyer_dropped(self):
        self.assertEqual(B.ocds_items([rel(G + "-1", "Roof Replacement & Smoke Ventilation",
                                           "Ministry of Justice", "33100000")]), [])

    def test_construction_vehicle_food_cpv_dropped(self):
        for cpv in ("45216113", "34100000", "15300000", "71221000"):
            self.assertEqual(B.ocds_items([rel(G + "-1", "Ward works", "Leeds Teaching Hospitals NHS Trust", cpv)]), [], cpv)

    def test_one_item_per_ocid_newest_release(self):
        a = rel(G + "-1", "Pressure Relieve Mattresses", "Leeds Teaching Hospitals NHS Trust",
                date="2026-11-20T09:00:00Z", tag="tender", ocid="o1")
        b = rel(G + "-2", "Pressure Relieve Mattresses", "Leeds Teaching Hospitals NHS Trust",
                date="2026-11-27T09:00:00Z", tag="award", ocid="o1")
        [it] = B.ocds_items([a, b])
        self.assertTrue(it["title"].startswith("Contract awarded:"))

    def test_tender_routes_by_headline(self):
        rules = B.load_keyword_rules()
        [it] = B.ocds_items([rel(G + "-1", "Maintenance Agreement for LOLER Hoists",
                                 "QE Health Facilities NHS", "50421000")])
        self.assertIn("patient-handling", [s for s, _ in B.keyword_matches(it, rules)])


BPS = b'''<div class="article"> <h2><a href="/mediacentre/news/help-shape/">Help Shape the Next Themed Year</a></h2> <p class="date">14th Dec 2026</p> <a class="read_more" href="/x/">Read more</a> </div>
<div class="article"> <h2><a href="/mediacentre/news/undated/">No date here</a></h2> <p class="date">soon</p></div>'''
ENT = b'''<h3><a href="/news_and_events/news/496/girft_guidance">GIRFT: National guidance</a></h3> <span class='x'>News</span> <p class="article_listing_date">14 December 2026</p>'''
FPM = b'''<span class="b-pseudo-heading-h3"><a href="/girft-chronic-pain"> <div class="field field--name-listing-title field--type-string">GIRFT release initial report for chronic pain</div> </a></span> </div><!-- /.l-listing__title --> <div class="l-listing__section l-listing__section__date"> <time datetime="06 November 2026">06 November 2026</time>'''


class HtmlListings(unittest.TestCase):
    def src(self, sid):
        return next(s for s in B.SOURCES if s["id"] == sid)

    def test_bps_dated_item_absolute_link_undated_dropped(self):
        items = B.parse_html_listing(BPS, self.src("bps_news"))
        self.assertEqual(len(items), 1)
        self.assertEqual(items[0]["link"], "https://www.britishpainsociety.org/mediacentre/news/help-shape/")
        self.assertTrue(items[0]["published"].startswith("2026-12-14"))

    def test_entuk(self):
        [it] = B.parse_html_listing(ENT, self.src("entuk_news"))
        self.assertEqual(it["title"], "GIRFT: National guidance")
        self.assertTrue(it["published"].startswith("2026-12-14"))

    def test_fpm(self):
        [it] = B.parse_html_listing(FPM, self.src("fpm_news"))
        self.assertEqual(it["link"], "https://fpm.ac.uk/girft-chronic-pain")
        self.assertTrue(it["published"].startswith("2026-11-06"))


class CriticalCareExcludes(unittest.TestCase):
    def test_airway_papers_not_critical_care(self):
        rules = B.load_keyword_rules()
        for t in ("Difficult facemask ventilation prediction: from facial phenotype to airway plan",
                  "Negative pressure ventilation during induction of general anaesthesia"):
            self.assertNotIn("critical-care", [s for s, _ in B.keyword_matches({"title": t, "summary": ""}, rules)], t)
        self.assertIn("critical-care", [s for s, _ in B.keyword_matches(
            {"title": "Contract awarded: Hamilton Ventilators x 5 for ICU HRI", "summary": ""}, rules)])


if __name__ == "__main__":
    unittest.main()
