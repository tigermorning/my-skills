"""Record a mechanical SKILL.md edit so CI accepts it without a paid eval rerun.

Usage:
    python scripts/skill-evals/record_mechanical.py <skill-name> --reason "path typo, option name"

A mechanical edit does not change what an agent does: a wrong path, an option name, a
frontmatter line. Full evals cost agent runs and judge calls, so for these the change is
recorded instead of measured. Scale the experiment to the change: skip full evals for
mechanical fixes.

What it does:
- finds, in git history, the SKILL.md whose hash last_run.json recorded (the evaluated text)
- counts changed lines (removed + added) between that text and the current SKILL.md
- refuses when the count is over MAX_CHANGED_LINES; the edit then needs a real eval run
- writes a "mechanical" entry into last_run.json: current hash, line count, reason

The count is cumulative from the evaluated text, so a second mechanical edit is checked
together with the first. check_skills.py recounts in CI, so a hand-edited entry fails.
record_run.py rewrites last_run.json after a real eval run, which drops the entry.

Not mechanical, even when short: a changed step, condition, order or wording an agent acts
on. Those need the evals.
"""
import argparse
import difflib
import hashlib
import json
import subprocess
import sys
from datetime import date
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent.parent
MAX_CHANGED_LINES = 12


def normalized(data: bytes) -> bytes:
    return data.replace(b"\r\n", b"\n")


def sha256(data: bytes) -> str:
    return hashlib.sha256(normalized(data)).hexdigest()


def evaluated_text(repo: Path, rel_path: str, wanted_sha: str):
    """The committed SKILL.md whose hash is wanted_sha, newest first; None when history lacks it."""
    log = subprocess.run(["git", "-C", str(repo), "log", "--format=%H", "--", rel_path],
                         capture_output=True, text=True)
    if log.returncode != 0:
        return None
    for commit in log.stdout.split():
        show = subprocess.run(["git", "-C", str(repo), "show", f"{commit}:{rel_path}"], capture_output=True)
        if show.returncode == 0 and sha256(show.stdout) == wanted_sha:
            return normalized(show.stdout)
    return None


def changed_lines(old: bytes, new: bytes) -> int:
    a = old.decode("utf-8").splitlines()
    b = new.decode("utf-8").splitlines()
    return sum(1 for line in difflib.unified_diff(a, b, lineterm="", n=0)
               if line[:1] in "+-" and not line.startswith(("+++", "---")))


def check(repo: Path, skill: str, record: dict, current: bytes):
    """Problem text when the mechanical entry does not cover the current SKILL.md, else None."""
    entry = record.get("mechanical")
    if not entry:
        return "no mechanical entry"
    if entry.get("skill_sha256") != sha256(current):
        return "SKILL.md changed after the mechanical entry was recorded"
    rel_path = f".claude/skills/{skill}/SKILL.md"
    old = evaluated_text(repo, rel_path, record.get("skill_sha256"))
    if old is None:
        return ("the evaluated SKILL.md is not in git history, so the edit cannot be measured "
                "(CI needs full history: actions/checkout fetch-depth: 0)")
    n = changed_lines(old, normalized(current))
    if n > MAX_CHANGED_LINES:
        return f"{n} lines changed since the eval run (mechanical limit {MAX_CHANGED_LINES}); rerun the evals"
    if n != entry.get("changed_lines"):
        return f"entry says {entry.get('changed_lines')} changed lines, the diff has {n}; record it again"
    return None


def main():
    sys.stdout.reconfigure(encoding="utf-8")
    ap = argparse.ArgumentParser()
    ap.add_argument("skill")
    ap.add_argument("--reason", required=True, help="why the edit does not change what an agent does")
    a = ap.parse_args()
    skill_md = ROOT / ".claude" / "skills" / a.skill / "SKILL.md"
    out = ROOT / "scripts" / "skill-evals" / a.skill / "last_run.json"
    if not out.exists():
        sys.exit(f"{out.relative_to(ROOT)} missing: this skill has no eval run to compare against")
    record = json.loads(out.read_text(encoding="utf-8"))
    current = normalized(skill_md.read_bytes())
    if sha256(current) == record.get("skill_sha256"):
        sys.exit("SKILL.md matches the evaluated text; nothing to record")
    old = evaluated_text(ROOT, f".claude/skills/{a.skill}/SKILL.md", record.get("skill_sha256"))
    if old is None:
        sys.exit("the evaluated SKILL.md is not in git history; cannot measure the edit")
    n = changed_lines(old, current)
    if n > MAX_CHANGED_LINES:
        sys.exit(f"{n} lines changed since the eval run (limit {MAX_CHANGED_LINES}): not mechanical, rerun the evals")
    prior = (record.get("mechanical") or {}).get("reason", "")
    record["mechanical"] = {
        "skill_sha256": sha256(current),
        "changed_lines": n,
        "reason": f"{prior}; {a.reason}" if prior and a.reason not in prior else a.reason,
        "date": date.today().isoformat(),
    }
    out.write_text(json.dumps(record, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    print(f"recorded mechanical edit for {a.skill}: {n} changed lines (limit {MAX_CHANGED_LINES})")


if __name__ == "__main__":
    main()
