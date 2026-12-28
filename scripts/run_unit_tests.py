#!/usr/bin/env python3
"""Run the repo's standalone test files — and refuse to let a new one run nowhere.

WHY THIS EXISTS (18/09/2026)
  This repo has 25 test_*.py files at its root. Until today SIX of them ran
  anywhere: test_verify.py and five named directly in their own workflows. The
  other nineteen were written, committed, and then never executed again.

  That is not theoretical rot. On 18/09/2026 four of the nineteen were already
  red on clean main, and one of them had been red since 03/09:

    * test_company_tiers.py imported company-aliases from three levels ABOVE the
      repo. The registry was moved INTO the repo by c2d9a4c, so the test only
      ever imported on a machine that still had the old folder on disk. Fixed
      the same day.
    * test_previous_names.py asserted that Gemini Surgical UK stays a separate
      seed record until Lou ruled on rename-versus-sale. A seed merge folded it
      into Healthcare 25 Ltd anyway, and nothing noticed, because nothing ran
      it. Settled 18/09 on the Find a Tender award notice the 03/09 decision
      pack had itself nominated; the test now asserts the merge and runs here.

  The same fortnight of silence let six company-match override keys go stale and
  put a wrong company number in front of paying members (^o96, fixed 18/09).

  So this script does two jobs, and the second one is the point:

    1. It runs the tests in RUN.
    2. It REFUSES if any test_*.py at the repo root is in neither RUN nor
       KNOWN_RED. A test added tomorrow cannot quietly join the nineteen — it
       either runs, or it is listed as red with a reason and an owner.

  KNOWN_RED is not a dumping ground. Every entry names what is broken and the
  OUTSTANDING id tracking it. Moving a test into KNOWN_RED to get a push through
  is the thing root rule 13 exists to stop: if the gate and the data disagree,
  the data is wrong.

Usage:
    python3 scripts/run_unit_tests.py            # run them
    python3 scripts/run_unit_tests.py --list     # just show the split
"""
import glob
import os
import subprocess
import sys
import time

# A git hook exports GIT_DIR, GIT_INDEX_FILE, GIT_WORK_TREE and friends. Tests
# that `git init` and push inside a temp dir then act on THIS repository, not
# their own: on 09/10/2026 a pre-push run pushed fixture commits to main that
# deleted ~1,567 files the live Hub reads. Strip every GIT_* variable before any
# test (and every git call below) can see it.
for _k in [k for k in os.environ if k.startswith("GIT_")]:
    del os.environ[_k]

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))

# Run in their own workflow already — not re-run here, so this job stays short.
# NOTE: all but test_verify.py run on a DATA workflow's own schedule, not on
# every push, so they gate the run that produces their data rather than the
# commit that changes their code. Verified against .github/workflows/ 18/09/2026.
ELSEWHERE = {
    "test_verify.py":                     "verify.yml (selftest job)",
    "test_verify_careers.py":             "supplier-careers.yml",
    "test_careers_evidence.py":           "supplier-careers.yml",
    "test_icc_matrix.py":                 "icc-and-ccf.yml",
    "test_orphaned_product_categories.py": "company-intelligence.yml",
    "test_prune_calendar.py":             "calendar-prune.yml",
    "test_formulary_positions_derm.py":   "formulary-derm.yml",
    # Added 19/09/2026 with the ASCII-folding fix, and registered here the same
    # day because it arrived unregistered and stopped this job dead (three red
    # pushes, publish gate green throughout). It runs on every push in
    # verify.yml's own selftest job, which is where a check that the Hub's
    # search still finds Molnlycke belongs.
    "test_ascii_folding.py":              "verify.yml (selftest job), search-index.yml",
    "test_formulary_positions_wound.py":  "formulary-wound.yml",  # 09/12/2026
}

# Green on clean main, 18/09/2026. Total runtime ~45s, nearly all of it
# test_dead_company_check.py.
#
# test_identity_policy.py (added by 2d70d94) and test_vocabulary_duplicates.py
# (added by d1f18e1) arrived unregistered on 20/09/2026 and stopped this job
# dead on fourteen consecutive pushes — publish gate and gate self-test green
# throughout, so no bad data reached the Hub. Both were run against clean main
# on 20/09 (18 cases and 11 cases respectively, both green) and registered here
# the same evening. Neither runs in a workflow of its own, so RUN is where they
# belong.
#
# test_slug_name_divergence_detail.py (added by 1304073) did the same thing
# later the same day and stopped this job dead on two consecutive pushes —
# publish gate and gate self-test green throughout, so again no bad data
# reached the Hub. Run against clean main on 20/09 (green, 0.05s, leaves the
# tree clean) and registered here the same evening. It runs in no workflow of
# its own, so RUN is where it belongs.
#
# test_company_intelligence_push_retry.py (22/09/2026) is the first test here
# that checks WORKFLOW YAML rather than Python. It had to be: the 21/09 bug that
# threw away an hour of company-intelligence work lived in a shell block in
# .github/workflows/company-intelligence.yml, where not one of the other
# twenty-five tests could see it. It reads that step's `run:` script out of the
# YAML at test time and executes it against a synthetic lost push race, so it
# cannot drift from the workflow the way a copied-out snippet would. Offline,
# ~7s, nearly all of it the loop's own `sleep 5`. RUN, not ELSEWHERE — it has no
# workflow of its own.
# test_hub_tools_demo_fixes.py (30/09/2026) holds the three fixes from the
# HARTMANN demo: the "Help me prepare" company finder, the Product Comparison
# brand-line split, and the company report download stamp. Offline, under a
# second; the matcher case needs node, which ubuntu-latest has. RUN: it has no
# workflow of its own.
RUN = [
    # 07/12/2026: every push-retry rebase in .github/workflows carries --autostash
    # (company-intelligence lost a 90-minute run to "cannot rebase: unstaged changes").
    # Static, reads the YAML only.
    "test_workflow_rebase_autostash.py",
    # 07/12/2026: atamis-opportunities.yml commits the live subset it writes. Static.
    "test_workflow_commits_written_files.py",
    # 16/11/2026, the Wales buyer map: the seven Local Health Boards, NWSSP as the
    # route to market, and the Stakeholder Mapper's Wales branch. Static (reads the
    # built files and slices app/mst-logic.js), no network.
    "test_wales_buyer_map.py",
    # My Hub search modal mount in app/hub-search.js (my-hub task 9). Static, no network.
    "test_hub_search_embed.py",
    "test_search_private_desks.py",      # 18/11/2026, private company desks never in the public search index
    "test_hub_search_findability.py",    # 18/11/2026, product searches reach the framework, Compare and pages (needs node)
    "test_digital_lane.py",              # 20/10/2026, digital health lane + Federated Data Platform profile
    "test_sofia_carry.py",               # 27/11/2026, Sofia: only same-day verified items survive a refused read
    "test_open_tenders_feed.py",         # 20/11/2026, Find a Tender stages= filter dropped Procurement Act notices (107391-2026)
    "test_awards_feed.py",               # 20/11/2026, same stages= gap on the awards feed; Act award CPVs only on awards[].items (107411-2026)
    "test_company_digital_awards.py",    # 20/10/2026, digital awards layer (own file, exact-only match)
    "test_company_key_info.py",          # 22/10/2026, My Hub company briefs: sourced, no confidential wording, Ego matches the panel
    "test_digital_frameworks.py",        # 20/10/2026, GCA Technology Services 4, G-Cloud 15, coming NHS digital frameworks
    "test_board_papers.py",              # 24/12/2026, board paper quote-on-page check and every published item having passed it
    "test_trust_jag.py",                 # 16/11/2026, per-trust JAG endoscopy accreditation from the participating services register
    "test_other_body_frameworks.py",     # 22/10/2026, SBS/GCA/LPP rows on the Frameworks directory re-read at source
    "test_digital_sources.py",            # 20/10/2026, NHS App partners + Digital Maturity Assessment
    "test_ai_airlock.py",                # 20/10/2026, MHRA AI Airlock cohorts
    "test_dspt_supplier_check.py",       # 20/10/2026, DSPT status for digital-tagged suppliers
    "test_digital_assurance.py",         # 16/11/2026, the DSPT + frameworks join behind the Hub assurance page
    "test_nhs_app_history.py",           # 16/11/2026, the APPEND-ONLY NHS App partner store: overlap, de-duplication, hand-written 'use' lines survive
    "test_hub_chrome.py",                # 2026-10, nav icons and page bar; 1331 loader is ASCII
    "test_my_hub_landing.py",                # 2026-10, nav icons and page bar; 1331 loader is ASCII
    "test_nursing_register.py",          # 2026-10, Nursing Register snippet rules and page filters
    "test_clinician_signup.py",          # 2026-10, clinician programme sign-up snippet rules
    "test_colleague_pass.py",            # 02/11/2026, Colleague Day Pass snippet rules (plan 690 at £0 for one day, codes, limits)
    "test_kol_finder.py",                # 2026-10, KOL finder data gate and page filters (Build Your Network 1882)
    "test_stock_alerts.py",              # 2026-11, stapling/sutures/mesh supply-notice feed (app/stock-alerts.js)
    "test_sales_register.py",            # 2026-10, Medical Sales Register snippet rules, job typing, page filters
    # Added 30/09/2026 with scripts/refresh_icb_watch.py. Stdlib only, no network.
    "test_icb_watch.py",
    "test_cluster_watch.py",             # 16/10/2026, ICB cluster watch (minutes, Skin chapter pages)
    "test_ask_passages.py",
    "test_hub_tools_demo_fixes.py",
    "test_hub_tools_1207.py",
    "test_bnf_products.py",
    "test_breadcrumb_division.py",
    "test_robots_sitemaps.py",
    "test_crawl_range_gaps.py",          # 27/10/2026, crawler gaps: link following, UK sitemap choice, file-name leaves
    "test_careers_feed.py",              # 27/10/2026, Live Desk Careers feed (scripts/careers_feed.py)
    "test_careers_jobpages.py",
    "test_careers_rotation.py",
    "test_careers_shared_roles.py",
    "test_careers_relevance.py",
    "test_company_intelligence_push_retry.py",
    "test_company_match_overrides.py",
    "test_company_press_story_links.py",
    "test_company_tiers.py",
    "test_coverage_ledger.py",
    "test_crawl_fetch_behaviour.py",
    "test_crawl_junk_shapes.py",
    "test_crawl_site_concurrency.py",
    "test_dead_company_check.py",
    "test_differentiator_mapped_terms_first.py",
    "test_nhssc_line_credit.py",
    "test_eclass_itemclass_scope.py",
    "test_fetch_issues_icn_depth.py",
    "test_framework_lots.py",
    "test_gp_prescribing.py",            # 29/09/2026, offline, no workflow of its own
    "test_emollient_explorer.py",        # 22/10/2026, explorer data reconciles to the dermatology panel
    "test_hospital_prescribing_resources.py",
    "test_icb_pack.py",                  # 22/10/2026, offline (reconciles only if a local cache exists)
    "test_identity_policy.py",
    "test_merge_seed_on_retry.py",
    # 29/09/2026: MHRA Drug Safety Update feed + Drug Tariff Part VIIIA, and
    # their verify.py checks. Offline, stdlib only, ~0.1s, writes nothing.
    "test_mhra_dsu_and_tariff_viiia.py",
    "test_my_hub_catalogue.py",
    "test_npm_finder.py",
    "test_my_hub_css.py",
    # 16/11/2026. The panels' white cards must not inherit their text colour
    # from the host page: the navy Frameworks band paints its descendants light,
    # and a card that names no ink of its own goes out invisible. That shipped
    # twice (08/10 .sp-li, 16/11 the Sources and freshness table). Static,
    # stdlib only, no network, ~0.01s.
    "test_speciality_panel_band_contrast.py",
    "test_nhssc_card.py",
    "test_numeric_id_division.py",
    "test_numeric_slug_detail.py",
    "test_product_detail_cursor.py",
    "test_product_types.py",
    "test_push_alerts.py",
    "test_fcm_push.py",
    "test_redact_personal.py",
    "test_refresh_nhssc_cache.py",
    "test_repair_nhssc_cache_rows.py",
    "test_product_dossiers.py",
    "test_product_specs.py",
    "test_speciality_local_intel.py",
    "test_previous_names.py",
    "test_seed_domains.py",
    "test_slug_name_divergence_detail.py",
    "test_speciality_news.py",
    "test_speciality_news_pipeline_merge.py",
    "test_speciality_news_keywords.py",
    "test_speciality_news_parse.py",
    "test_speciality_news_kinds.py",
    "test_speciality_panels.py",
    "test_reviewer_account_check.py",    # 04/11/2026, App Review demo account fit for review
    "test_tariff_moves.py",              # 16/10/2026, Drug Tariff month-on-month price moves
    "test_discontinued_on_formulary.py",  # 16/10/2026, discontinued lines still named on formularies
    "test_formulary_positions_ostomy.py",  # 09/12/2026, ostomy and continence formulary directory
    "test_speciality_panels_phase2.py",  # 29/09/2026, in-memory build, writes nothing
    "test_stale_brief_rows.py",
    "test_awards_history.py",
    "test_awards_notice.py",            # 17/11/2026, refresh_awards.write() keeps the _notice block
    "test_award_keywords.py",
    "test_notice_type.py",
    "test_supplier_index_awards.py",
    "test_supplier_index_framework_dedupe.py",
    "test_tariff_bnf_filter.py",
    "test_vocabulary_duplicates.py",
    "test_whats_new.py",
    "test_weekly_briefing.py",           # 22/10/2026, offline, sends nothing
    "test_workforce_source.py",          # 25/11/2026, offline
    "test_my_hub_logic.py",
    "test_my_hub_ui.py",             # 2026-10, My Hub modules wired, copy rules
    "test_my_hub_snapshot.py",       # 22/10/2026, My Hub snapshot cards
    "test_my_hub_glance.py",         # 07/12/2026, My Hub since-your-last-visit strip
    "test_my_hub_bookmark.py",       # 2026-10, My Hub bookmark prompt shown once
    "test_my_hub_panels.py",         # 22/10/2026, pinned speciality panels and calendar export
    "test_emollient_explorer.py",    # 22/10/2026, dermatology emollient prescribing explorer data
    "test_derm_icb_context.py",      # 22/10/2026, dermatology ICB context (RTT, IMD, brand share, PCN spread)
    "test_my_hub_state.py",          # 2026-10, PHP snippet and browser client agree (php, node; skipped where absent)
    # Added by 748ae43d (^o635, 15/10/2026) with scripts/crawl_supplier_site.py's
    # tidy_capture() fix, but arrived unregistered and stopped this job dead
    # (publish gate and gate self-test green throughout, so no bad data reached
    # the Hub). Stdlib only, offline, no fetches, 0.006s. Registered here,
    # GitHub-actions-triage, 15/10/2026.
    "test_crawl_held_shapes.py",
    # Added by 892080fb (^o635 round 2, 15/10/2026) alongside the Otto Bock/
    # Optimum re-crawl fixes, but arrived unregistered and stopped this job
    # dead (publish gate and gate self-test green throughout, so no bad data
    # reached the Hub). Stdlib only, offline (every fetch is a fixture),
    # 0.076s. Registered here, GitHub-actions-triage, 15/10/2026.
    "test_crawl_round2_shapes.py",
    # Added 16/10/2026 (^o524): hand-captured products survive a re-crawl.
    "test_crawl_manual_carry.py",
    "test_supplier_holds.py",
    # 27/11/2026: pages ruled not products stay out of a re-crawl. Offline.
    "test_supplier_not_products.py",
    # 16/10/2026: framework-date guard (page 2802 contradiction). Offline.
    "test_framework_date_guard.py",
]

# A test that is red for a reason that is its own decision goes HERE, not out of
# the runner: tracked, with the decision named, and moved back up into RUN in the
# same change that fixes the cause. Empty is the correct steady state.
#
# Emptied 18/09/2026. test_previous_names.py was the last entry — it forbade the
# Gemini Surgical UK / Healthcare 25 Ltd merge until rename-versus-sale was
# settled. Find a Tender 2025/S 000-077817 settled it (one supplier party, legal
# name Healthcare 25 Ltd, contact tender-contact@example.invalid, awarded after the
# rename), Lou confirmed, and the test was rewritten to assert the merge and
# moved into RUN (^o535). The Lowenstein/Löwenstein duplicate it also caught was
# merged the same day.
KNOWN_RED = {}


# Tests that REBUILD repo data as a side effect of running. They are legitimate
# — test_speciality_panels.py has to rebuild the panels to assert on them — but
# this runner also fires from hooks/pre-push, and leaving a working tree dirty
# mid-push is how a stray generated file ends up committed by accident. So the
# runner puts back exactly what such a test rebuilt.
#
# It CANNOT protect an uncommitted edit of its own: the test overwrites those
# files the moment it runs, before anything here sees them. Tried and measured
# 18/09/2026 — a hand-edited dermatology.json was destroyed by the rebuild, and
# skipping the restore for it only left the rebuilt version sitting there
# instead. So the honest behaviour is to REFUSE up front when the test's own
# output paths are already dirty, and say what to do, rather than quietly
# destroy work.
DIRTIES_TREE = {
    "test_speciality_panels.py": ["data/speciality-panels"],
}


def _dirty_paths():
    """Paths git currently reports as changed. Empty on any git failure — this
    is a convenience, and it must never be the reason a test run fails."""
    try:
        out = subprocess.run(["git", "status", "--porcelain"],
                             capture_output=True, text=True, cwd=ROOT)
        if out.returncode != 0:
            return None
        return {line[3:].strip() for line in out.stdout.splitlines() if line.strip()}
    except Exception:
        return None


def _restore(before, after, roots):
    """git checkout -- the generated files this test rebuilt.

    Only reached once the clash check above has established that nothing under
    `roots` was dirty beforehand, so everything new here is the test's own
    output and safe to throw away.
    """
    if before is None or after is None:
        return []
    new = sorted(p for p in (after - before)
                 if any(p.startswith(r.rstrip("/") + "/") or p == r for r in roots))
    if new:
        subprocess.run(["git", "checkout", "--"] + new, cwd=ROOT,
                       capture_output=True, text=True)
    return new


def main():
    os.chdir(ROOT)
    found = set(os.path.basename(p) for p in glob.glob(os.path.join(ROOT, "test_*.py")))
    accounted = set(RUN) | set(KNOWN_RED) | set(ELSEWHERE)

    unaccounted = sorted(found - accounted)
    if unaccounted:
        print("REFUSING: test file(s) in neither RUN nor KNOWN_RED nor ELSEWHERE.")
        print("A test nothing runs is a test that rots. Add it to RUN in")
        print("scripts/run_unit_tests.py, or to KNOWN_RED with a reason and an")
        print("OUTSTANDING id:")
        for t in unaccounted:
            print("    %s" % t)
        return 1

    missing = sorted(accounted - found)
    if missing:
        print("REFUSING: listed test file(s) do not exist — the list has gone stale:")
        for t in missing:
            print("    %s" % t)
        return 1

    if "--list" in sys.argv:
        print("RUN (%d):" % len(RUN))
        for t in RUN:
            print("    %s" % t)
        print("KNOWN_RED (%d):" % len(KNOWN_RED))
        for t, why in sorted(KNOWN_RED.items()):
            print("    %s\n        %s" % (t, why))
        print("ELSEWHERE (%d):" % len(ELSEWHERE))
        for t, where in sorted(ELSEWHERE.items()):
            print("    %-40s %s" % (t, where))
        return 0

    print("%d test file(s) to run; %d known-red and tracked; %d run in their own "
          "workflow." % (len(RUN), len(KNOWN_RED), len(ELSEWHERE)))
    failed = []
    for t in RUN:
        roots = DIRTIES_TREE.get(t)
        before = _dirty_paths() if roots else None
        if roots and before is not None:
            clash = sorted(p for p in before
                           if any(p.startswith(r.rstrip("/") + "/") or p == r for r in roots))
            if clash:
                print("%-42s %6s  REFUSED" % (t, "-"))
                print("    %s rebuilds %s, which would destroy these uncommitted "
                      "changes:" % (t, ", ".join(roots)))
                for c in clash[:10]:
                    print("        %s" % c)
                if len(clash) > 10:
                    print("        ... and %d more" % (len(clash) - 10))
                print("    Commit or stash them, then run again.")
                failed.append((t, "refused: uncommitted changes under %s" % ", ".join(roots)))
                continue
        started = time.time()
        p = subprocess.run([sys.executable, t], capture_output=True, text=True)
        took = time.time() - started
        restored = _restore(before, _dirty_paths(), roots) if roots else []
        note = "" if not restored else "  (put back %d rebuilt file(s))" % len(restored)
        print("%-42s %6.1fs  %s%s" % (t, took, "ok" if p.returncode == 0 else "FAILED", note))
        if p.returncode != 0:
            failed.append((t, (p.stdout or "") + (p.stderr or "")))
        sys.stdout.flush()

    if not failed:
        print("\nAll %d passed." % len(RUN))
        return 0

    for t, out in failed:
        print("\n" + "=" * 70)
        print("FAILED: %s" % t)
        print("=" * 70)
        print(out[-4000:])
    print("\n%d of %d FAILED." % (len(failed), len(RUN)))
    return 1


if __name__ == "__main__":
    sys.exit(main())
