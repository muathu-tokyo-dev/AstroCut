"""Handoff / documentation drift check for AstroCut. Prints only problems (plus one summary line).
Run from the repo root: .venv\\Scripts\\python.exe .claude/skills/astrocut-workflow/scripts/handoff_check.py
Exit code: 0 = nothing to fix, 1 = something reported. Read-only: changes nothing."""
import glob
import os
import re
import subprocess
import sys

sys.stdout.reconfigure(encoding="utf-8", errors="replace")

DOCS = ["HANDOFF.md", "TECHNICAL_MAP.md", "TEST_GUIDE.md", "CLAUDE.md",
        ".claude/skills/astrocut-workflow/SKILL.md",
        ".claude/skills/astrocut-workflow/references/session-lifecycle.md"]
NOT_IN_SUITE = {"mic_test", "shot", "run_all"}      # deliberately outside run_all.sh (see TEST_GUIDE)
EXTERNAL = {"scale_d3d11", "vpp_qsv"}               # FFmpeg filter names quoted in the docs, not our code
problems = []


def git(*args):
    r = subprocess.run(["git", *args], capture_output=True, text=True, encoding="utf-8", errors="replace")
    return r.stdout.rstrip() if r.returncode == 0 else ""


def read(p):
    try:
        with open(p, encoding="utf-8") as f:
            return f.read()
    except OSError:
        return None


# ---- git state
dirty = [l for l in git("status", "--porcelain").splitlines() if l and not l[3:].startswith(".claude/worktrees")]
if dirty:
    problems.append(f"uncommitted: {len(dirty)} path(s): " + ", ".join(l[3:] for l in dirty[:8])
                    + (" ..." if len(dirty) > 8 else ""))
ahead = git("rev-list", "--count", "@{u}..HEAD")
if ahead and ahead != "0":
    problems.append(f"unpushed commits: {ahead}")
wts = [l for l in git("worktree", "list").splitlines()[1:] if l.strip()]
if wts:
    problems.append(f"other worktrees: {len(wts)} (merged or still needed?): " + "; ".join(w.split()[-1] for w in wts))
last_doc = git("log", "-1", "--format=%h", "--", "HANDOFF.md")
if last_doc:
    since = git("rev-list", "--count", f"{last_doc}..HEAD")
    if since and int(since) > 0:
        problems.append(f"{since} commit(s) since HANDOFF.md last changed ({last_doc}): is §3/§5 still right?")

# ---- test suite vs docs
run_all = read("tests/manual/run_all.sh") or ""
m = re.search(r'ALL="([^"]+)"', run_all)
suite = m.group(1).split() if m else []
files = {os.path.splitext(os.path.basename(p))[0] for p in glob.glob("tests/manual/*.py")}
for f in sorted(files - set(suite) - NOT_IN_SUITE):
    problems.append(f"tests/manual/{f}.py is not in run_all.sh ALL")
for f in suite:
    if f not in files:
        problems.append(f"run_all.sh lists {f}, but tests/manual/{f}.py does not exist")
guide = read("TEST_GUIDE.md") or ""
catalog = guide.split("## 3.", 1)[-1]
for f in suite:
    short = f.replace("_test", "")
    if not re.search(r"(?<![\w])(" + re.escape(f) + "|" + re.escape(short) + r")(?![\w])", catalog):
        problems.append(f"TEST_GUIDE catalog has no row for {f}")
for doc in ("HANDOFF.md", "TEST_GUIDE.md"):
    for n in sorted(set(re.findall(r"(\d+)\s+(?:test|script)", read(doc) or ""))):
        if suite and int(n) != len(suite) and int(n) > 20:
            problems.append(f"{doc} says {n} tests/scripts, run_all.sh has {len(suite)}")

# ---- links
for doc in DOCS:
    t = read(doc)
    if t is None:
        problems.append(f"missing doc: {doc}")
        continue
    base = os.path.dirname(doc)
    for link in re.findall(r"\]\(([^)#\s]+)\)", t):
        if "://" not in link and not os.path.exists(os.path.join(base, link)):
            problems.append(f"{doc}: broken link {link}")

# ---- code symbols named in TECHNICAL_MAP
src = []
for p in glob.glob("editor/**/*.py", recursive=True) + glob.glob("tests/manual/*") + ["main.py"]:
    if os.path.isfile(p):
        src.append(read(p) or "")
src = "\n".join(src)
tm = read("TECHNICAL_MAP.md") or ""
missing = set()
for tok in re.findall(r"`([^`]+)`", tm):
    for path in re.findall(r"[\w/]+\.py\b", tok):
        cand = [path, os.path.join("editor", path), os.path.join("editor", "panels", path)]
        if not any(os.path.exists(c) for c in cand):
            missing.add(path)
    for name in re.findall(r"\b[A-Za-z_][A-Za-z0-9_]*\b", tok):
        if ("_" in name.strip("_") or re.search(r"[a-z][A-Z]", name)) and len(name) > 4 \
                and name not in src and name not in EXTERNAL:
            missing.add(name)
if missing:
    problems.append("TECHNICAL_MAP names not found in the code: " + ", ".join(sorted(missing)[:15]))

for p in problems:
    print("- " + p)
print(f"handoff_check: {len(problems)} item(s); branch {git('branch', '--show-current')} "
      f"@ {git('log', '-1', '--format=%h')}; {len(suite)} tests in run_all.sh")
sys.exit(1 if problems else 0)
