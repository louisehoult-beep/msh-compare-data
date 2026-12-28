#!/usr/bin/env python3
"""UK5 transparency notices are planned direct awards, never awards."""
import os
import sys

sys.path.insert(0, os.path.join(os.path.dirname(os.path.abspath(__file__)), "scripts"))
import notice_type as NT  # noqa: E402
import build_speciality_panels as SP  # noqa: E402
import refresh_awards as RA  # noqa: E402
import refresh_digital_lane as DL  # noqa: E402

fails = []


def check(label, ok):
    print(("ok   " if ok else "FAIL ") + label)
    if not ok:
        fails.append(label)


def release(rid, ntype):
    # the shape of 116814-2026: tagged award, award status pending, names a supplier
    return {"id": rid, "ocid": "o1", "tag": ["award", "contract"], "date": "2026-12-09",
            "buyer": {"name": "An NHS Trust"}, "tender": {"title": "Sequencing unit"},
            "awards": [{"id": "1", "status": "pending", "suppliers": [{"name": "Acme Ltd"}],
                        "items": [{"additionalClassifications": [{"scheme": "CPV", "id": "33100000"}]}],
                        "documents": [{"id": rid, "noticeType": ntype}]}]}


uk5, uk6 = release("116814-2026", "UK5"), release("116815-2026", "UK6")
check("UK5 read from documents", NT.notice_type(uk5) == "UK5")
later = release("116816-2026", "UK6")
later["awards"].append(uk5["awards"][0])
check("an earlier UK5 document on a later release is ignored", NT.notice_type(later) == "UK6")
check("UK5 gives no award row", RA.fts_award_rows([uk5]) == [])
check("UK6 pending (standstill) is still an award", len(RA.fts_award_rows([uk6])) == 1)
check("panel stage", SP.notice_stage(uk5["tag"], "UK5") == NT.PLANNED_STAGE)
check("panel stage, UK6", SP.notice_stage(uk6["tag"], "UK6") == "award")
rows = DL.award_rows({"awards": [{"buyer": {"name": "An NHS Trust"}, "cpv": ["48000000"],
                                  "tag": ["award"], "noticeType": "UK5", "title": "x"}]})
check("digital lane stage", rows[0]["stage"] == NT.PLANNED_STAGE)
check("contracts finder url never matched",
      not NT.is_planned("https://www.contractsfinder.service.gov.uk/Notice/116814-2026", {"116814-2026"}))
sys.exit(1 if fails else 0)
