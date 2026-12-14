#!/usr/bin/env python3
"""Every scheduled writer that retries a rejected push by rebasing onto
origin/main must rebase with --autostash.

Why (07/12/2026): company-intelligence.yml committed an explicit list of data
files, but earlier steps (stamp_notice.py, prune_calendar.py,
backfill_product_categories.py) also touch files that are NOT on that list. On
the 07/12/2026 01:05 run another writer landed first, the retry ran
`git rebase origin/main`, git refused with "cannot rebase: You have unstaged
changes", and 90 minutes of refreshed company data was thrown away. The same
bare rebase sat in six other workflows. --autostash parks the uncommitted files
for the rebase and puts them back after, so the rebase itself still fails loudly
on a real conflict and the gate still re-runs on the combined data.

Static: reads the workflow YAML only, no network.
"""
import glob, os, re, sys

HERE = os.path.dirname(os.path.abspath(__file__))
fails = []
checked = 0
for path in sorted(glob.glob(os.path.join(HERE, ".github", "workflows", "*.yml"))):
    for n, line in enumerate(open(path, encoding="utf-8"), 1):
        code = line.split("#", 1)[0]
        if re.search(r"\bgit\s+rebase\b", code) and not re.search(r"--(continue|abort|skip)\b", code):
            checked += 1
            if "--autostash" not in code:
                fails.append("%s:%d  %s" % (os.path.basename(path), n, line.strip()))
        if re.search(r"\bgit\s+pull\b.*--rebase", code):
            checked += 1
            if "--autostash" not in code:
                fails.append("%s:%d  %s" % (os.path.basename(path), n, line.strip()))

print("%d rebase step(s) checked across .github/workflows" % checked)
if checked == 0:
    print("FAIL  found no rebase steps at all - the pattern this test reads has changed")
    sys.exit(1)
for f in fails:
    print("FAIL  rebase without --autostash: " + f)
if fails:
    sys.exit(1)
print("OK — every retry rebase carries --autostash.")
