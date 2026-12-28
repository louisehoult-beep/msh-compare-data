"""Which Procurement Act notice a release is, and which notices are not awards.

UK5 is the transparency notice a buyer publishes BEFORE a direct award. The OCDS
feed tags it "award"/"contract" and names a supplier, with the award status
"pending", so a reader of tags alone calls it an award. It is a planned direct
award. Status cannot separate it: a UK6 contract award notice in its standstill
period is "pending" too. Only documents[].noticeType says which it is.

state/planned-direct-awards.json lists every UK5 notice seen, by notice id, so
that files which hold only a notice URL (stored award rows, tender history,
digital lane carry-overs) can be filtered without another fetch.
"""
import json
import os
import re

PLANNED = "UK5"
PLANNED_STAGE = "planned direct award"
ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
REGISTRY = os.path.join(ROOT, "state", "planned-direct-awards.json")
_ID = re.compile(r"(\d{6}-20\d\d)")


def notice_type(release):
    """noticeType of the document that IS this release's notice, or None (old-regime
    notices carry none). A compiled release also holds earlier notices' documents,
    so only the one whose id is the release id counts."""
    rid = release.get("id")
    for block in ("awards", "contracts", "tender", "planning"):
        node = release.get(block)
        for item in (node if isinstance(node, list) else [node or {}]):
            for doc in item.get("documents") or []:
                if doc.get("id") == rid and doc.get("noticeType"):
                    return doc["noticeType"]
    return None


def notice_id(url_or_id):
    m = _ID.search(str(url_or_id or ""))
    return m.group(1) if m else None


def planned_ids(path=None):
    path = path or REGISTRY
    if not os.path.exists(path):
        return set()
    with open(path, encoding="utf-8") as fh:
        return set(json.load(fh).get("notices") or [])


def is_planned(url_or_id, ids=None):
    ids = planned_ids() if ids is None else ids
    u = str(url_or_id or "")
    if "contractsfinder" in u:
        return False
    return notice_id(u) in ids


def register(new_ids, path=None):
    """Add notice ids to the registry. Append-only: a published notice keeps its type."""
    path = path or REGISTRY
    have = planned_ids(path)
    if not set(new_ids) - have:
        return 0
    doc = {
        "rule": ("Find a Tender UK5 transparency notices: a planned direct award, "
                 "not an award. Never counted as one."),
        "notices": sorted(have | set(new_ids)),
    }
    with open(path, "w", encoding="utf-8") as fh:
        json.dump(doc, fh, indent=1)
        fh.write("\n")
    return len(set(new_ids) - have)
