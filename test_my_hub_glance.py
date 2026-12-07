#!/usr/bin/env python3
"""My Hub at a glance and load fixes (07/12/2026).

"Since your last visit" (app/my-hub-logic.js visitRoll, isNewSince, sinceVisit;
drawn by app/my-hub.js) counts new stories, safety alerts, deadlines and events
from files My Hub already loads; nothing is estimated. The marker lives in this
browser only. Also checked on the source: every module fetches through the
shared, timed M.json (so a hung request ends in an honest "unavailable" and no
file is fetched twice), and no two headings share an id.

    python3 test_my_hub_glance.py
"""
import json
import os
import re
import shutil
import subprocess
import unittest

HERE = os.path.dirname(os.path.abspath(__file__))
LOGIC = os.path.join(HERE, "app", "my-hub-logic.js")
RUNNER = r"""
const L = require(process.argv[1]);
const cases = JSON.parse(require('fs').readFileSync(0, 'utf8'));
process.stdout.write(JSON.stringify(cases.map(([fn, args]) => L[fn].apply(null, args))));
"""
TODAY = "2026-12-07"
NOW = "2026-12-07T10:00:00Z"


def node(calls):
    n = shutil.which("node")
    if not n:
        raise unittest.SkipTest("node not installed")
    r = subprocess.run([n, "-e", RUNNER, LOGIC], input=json.dumps(calls), capture_output=True, text=True, timeout=60)
    if r.returncode != 0:
        raise AssertionError(r.stderr)
    return json.loads(r.stdout)


def src(*p):
    with open(os.path.join(HERE, *p), encoding="utf-8") as f:
        return f.read()


def story(spec, title, published):
    return {"it": {"title": title, "link": "https://example.org/" + title, "published": published}, "spec": spec}


class VisitMarker(unittest.TestCase):
    def test_roll(self):
        first, later, reload, bad = node([
            ["visitRoll", [None, NOW, 30]],
            ["visitRoll", [{"at": "2026-12-04T09:00:00Z", "prev": ""}, NOW, 30]],
            ["visitRoll", [{"at": "2026-12-07T09:50:00Z", "prev": "2026-12-04T09:00:00Z"}, NOW, 30]],
            ["visitRoll", [{"at": "rubbish", "prev": 3}, NOW, 30]],
        ])
        self.assertEqual(first, {"at": NOW, "prev": ""})                      # first visit: nothing to compare
        self.assertEqual(later, {"at": NOW, "prev": "2026-12-04T09:00:00Z"})  # a new visit moves the marker on
        self.assertEqual(reload["prev"], "2026-12-04T09:00:00Z")              # a reload inside 30 minutes does not
        self.assertEqual(bad, {"at": NOW, "prev": ""})

    def test_is_new_since(self):
        r = node([
            ["isNewSince", ["2026-12-05T08:00:00Z", "2026-12-04T09:00:00Z"]],
            ["isNewSince", ["2026-12-04T08:00:00Z", "2026-12-04T09:00:00Z"]],
            ["isNewSince", ["2026-12-04", "2026-12-04T09:00:00Z"]],   # date only: the visit's own day counts
            ["isNewSince", ["2026-12-03", "2026-12-04T09:00:00Z"]],
            ["isNewSince", ["2026-12-05T08:00:00Z", ""]],             # no last visit: nothing is "new"
            ["isNewSince", ["", "2026-12-04T09:00:00Z"]],
        ])
        self.assertEqual(r, [True, False, True, False, False, False])


class SinceVisit(unittest.TestCase):
    NEWS = [story("urology", "a", "2026-12-06T10:00:00Z"), story("urology", "b", "2026-12-01T10:00:00Z"),
            story("dermatology", "c", "2026-12-06T10:00:00Z"), story("urology", "d", "2027-01-10"),
            {"it": {"title": "Job advert - Nurse", "link": "https://x/j", "published": "2026-12-06T10:00:00Z", "kind": "job"}, "spec": "urology"}]
    ALERTS = [{"issuedDate": "2026-12-04"}, {"issuedDate": "2026-12-03"}, {"issuedDate": "2026-12-06"}]
    CAL = [
        {"type": "contract-expiry", "date": "2026-12-10", "specialities": ["urology"]},
        {"type": "framework-end", "date": "2026-12-30", "specialities": ["urology"]},
        {"type": "action-deadline", "date": "2026-12-12", "specialities": ["dermatology"]},
        {"type": "event", "date": "2026-12-15", "specialities": ["urology"]},
        {"type": "awareness", "date": "2026-12-01", "endDate": "2026-12-08", "specialities": ["urology"]},
    ]

    def run_it(self, since, narrowed=True, **over):
        o = {"since": since, "today": TODAY, "nowIso": NOW, "days": 14, "news": self.NEWS, "alerts": self.ALERTS,
             "cal": self.CAL, "mine": {"urology": 1}, "narrowed": narrowed}
        o.update(over)
        return node([["sinceVisit", [o]]])[0]

    def test_counts_since_visit(self):
        g = self.run_it("2026-12-04T09:00:00Z")
        self.assertEqual(g["fromDay"], "2026-12-04")
        self.assertEqual(g["news"], 1)        # a; not b (older), c (not mine), d (future), the job
        self.assertEqual(g["alerts"], 2)      # every speciality, from the visit's own day
        self.assertEqual(g["deadlines"], 1)   # the 10 Dec contract; 30 Dec is past 14 days; 12 Dec not mine
        self.assertEqual(g["events"], 2)      # the event and the awareness week still running

    def test_everything_scope(self):
        g = self.run_it("2026-12-04T09:00:00Z", narrowed=False)
        self.assertEqual((g["news"], g["deadlines"]), (2, 2))

    def test_first_visit_uses_last_14_days(self):
        g = self.run_it("")
        self.assertEqual((g["since"], g["fromDay"]), ("", "2026-11-23"))
        self.assertEqual(g["news"], 2)

    def test_loading_and_failed_feeds_pass_through(self):
        g = self.run_it("2026-12-04T09:00:00Z", news=None, alerts=False, cal=None)
        self.assertIsNone(g["news"])
        self.assertIs(g["alerts"], False)
        self.assertIsNone(g["deadlines"])
        self.assertIsNone(g["events"])


class Wiring(unittest.TestCase):
    def test_glance_is_drawn_and_repainted(self):
        s = src("app", "my-hub.js")
        self.assertIn('<div id="mx-glance"></div>', s)
        self.assertEqual(s.count("setHtml('mx-glance', glanceHtml())"), 2)   # refresh and every feed paint
        self.assertIn("msh_my_hub_visit_v1", s)

    def test_one_timed_loader(self):
        s = src("app", "my-hub.js")
        self.assertIn("M.json = function (path)", s)
        self.assertRegex(s, r"JSON_CACHE\[path\] = timed\(")
        for f in ("my-hub-feeds.js", "my-hub-snapshot.js", "my-hub-panels.js", "my-hub-company.js"):
            body = src("app", f)
            self.assertNotIn("fetch(", body, f + " fetches on its own: use M.json")
            self.assertIn("return M.json(path)", body, f)

    def test_heading_ids_unique(self):
        ids = []
        for f in os.listdir(os.path.join(HERE, "app")):
            if f.startswith("my-hub") and f.endswith(".js"):
                ids += sorted(set(re.findall(r'<h[1-4] id="(mx-[a-z-]+)"', src("app", f))))   # one file's alternatives draw one at a time
        dup = sorted({i for i in ids if ids.count(i) > 1})
        self.assertEqual(dup, [], "headings share an id, so aria-labelledby names the wrong one")

    def test_new_tag_and_phone_tiles(self):
        css = src("app", "my-hub.css")
        self.assertIn(".mx-new{", css)
        self.assertIn(".gl-row{display:grid;grid-template-columns:repeat(4,minmax(0,1fr))", css)
        self.assertNotIn("#33608F", css)   # image fallbacks are dark enough for white text


if __name__ == "__main__":
    unittest.main()
