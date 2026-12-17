"""Summarize a saved run_all.sh output: totals, then for each failed script only its FAIL lines and the tail of
its last traceback (from <SCR>/out/run_<name>.log). Keeps long logs out of the context.
Usage: .venv\\Scripts\\python.exe .claude/skills/astrocut-workflow/scripts/run_summary.py <run output file> [max lines]
The log folder is taken as <dir of the run file>/out unless the run file sits inside it."""
import os
import re
import sys

sys.stdout.reconfigure(encoding="utf-8", errors="replace")

if len(sys.argv) < 2:
    sys.exit(__doc__)
run_file = sys.argv[1]
limit = int(sys.argv[2]) if len(sys.argv) > 2 else 12
text = open(run_file, encoding="utf-8", errors="replace").read()
rows = re.findall(r"^(\S+) rc=(\d+)(.*)$", text, re.M)
d = os.path.dirname(os.path.abspath(run_file))
logs = d if os.path.basename(d) == "out" else os.path.join(d, "out")
failed = [(n, int(rc), rest.strip()) for n, rc, rest in rows
          if int(rc) != 0 or re.search(r"FAILS: [1-9]", rest)]
tail = [l for l in text.splitlines() if l.startswith(("REG_", "FAILED SCRIPTS"))]
print(f"{len(rows)} scripts, {len(failed)} not passing. " + " | ".join(tail))
for name, rc, rest in failed:
    print(f"\n## {name} rc={rc} {rest}")
    log = os.path.join(logs, f"run_{name}.log")
    try:
        lines = open(log, encoding="utf-8", errors="replace").read().splitlines()
    except OSError:
        print(f"   (no log at {log})")
        continue
    fails = [l for l in lines if l.startswith("FAIL ") or l.strip().startswith("- ")]
    for l in fails[:limit]:
        print("   " + l)
    if len(fails) > limit:
        print(f"   ... {len(fails) - limit} more")
    tb = max((i for i, l in enumerate(lines) if l.startswith(("Traceback", "Fatal Python", "Windows fatal"))),
             default=None)
    if tb is not None:
        block = lines[tb:]
        for l in block[-limit:]:
            print("   | " + l)
    elif not fails:
        for l in lines[-6:]:
            print("   > " + l)
