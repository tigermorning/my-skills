"""Self-test for record_mechanical.py: a small edit is accepted, everything else is refused.
Run: python test_record_mechanical.py"""
import importlib.util
import json
import shutil
import subprocess
import sys
import tempfile
from pathlib import Path

HERE = Path(__file__).resolve().parent
spec = importlib.util.spec_from_file_location("record_mechanical", HERE / "record_mechanical.py")
mod = importlib.util.module_from_spec(spec)
spec.loader.exec_module(mod)

failed = []
total = 0


def check(label, ok, detail=""):
    global total
    total += 1
    if not ok:
        failed.append(f"{label} {detail}")


def git(repo, *args):
    subprocess.run(["git", "-C", str(repo), *args], check=True, capture_output=True)


BODY = "---\nname: demo\ndescription: d\n---\n" + "".join(f"step {i}\n" for i in range(30))

with tempfile.TemporaryDirectory() as tmp:
    repo = Path(tmp)
    skill_md = repo / ".claude" / "skills" / "demo" / "SKILL.md"
    skill_md.parent.mkdir(parents=True)
    evals = repo / "scripts" / "skill-evals"
    (evals / "demo").mkdir(parents=True)
    shutil.copy(HERE / "record_mechanical.py", evals / "record_mechanical.py")
    git(repo, "init", "-q")
    git(repo, "config", "user.email", "t@example.invalid")
    git(repo, "config", "user.name", "t")
    skill_md.write_bytes(BODY.replace("\n", "\r\n").encode())  # CRLF on disk must hash like LF
    git(repo, "add", "-A")
    git(repo, "commit", "-qm", "evaluated")
    evaluated_sha = mod.sha256(BODY.encode())
    base = {"skill_sha256": evaluated_sha, "passed": 9, "total": 10}
    last_run = evals / "demo" / "last_run.json"

    def run_cli(*args):
        return subprocess.run([sys.executable, str(evals / "record_mechanical.py"), "demo", *args],
                              capture_output=True, text=True, encoding="utf-8")

    # untouched SKILL.md: nothing to record
    last_run.write_text(json.dumps(base), encoding="utf-8")
    r = run_cli("--reason", "x")
    check("cli refuses when nothing changed", r.returncode != 0 and "nothing to record" in (r.stderr + r.stdout), r.stderr)

    # small edit (2 lines replaced -> 4 changed), committed later: accepted end to end
    small = BODY.replace("step 3\n", "step three\n").replace("step 7\n", "step seven\n")
    skill_md.write_text(small, encoding="utf-8")
    r = run_cli("--reason", "typo")
    check("cli records a small edit", r.returncode == 0, r.stderr)
    rec = json.loads(last_run.read_text(encoding="utf-8"))
    check("entry keeps the evaluated hash", rec["skill_sha256"] == evaluated_sha)
    check("entry counts 4 changed lines", rec["mechanical"]["changed_lines"] == 4, str(rec["mechanical"]))
    check("check accepts the recorded edit", mod.check(repo, "demo", rec, small.encode()) is None,
          str(mod.check(repo, "demo", rec, small.encode())))

    # second mechanical edit: cumulative count from the evaluated text, reasons kept
    second = small.replace("step 9\n", "step nine\n")
    skill_md.write_text(second, encoding="utf-8")
    r = run_cli("--reason", "option name")
    rec2 = json.loads(last_run.read_text(encoding="utf-8"))
    check("second edit counted cumulatively", r.returncode == 0 and rec2["mechanical"]["changed_lines"] == 6, r.stderr)
    check("reasons accumulate", rec2["mechanical"]["reason"] == "typo; option name", rec2["mechanical"]["reason"])

    # edited again after recording: refused
    p = mod.check(repo, "demo", rec, second.encode())
    check("check refuses an edit after the entry", p and "after the mechanical entry" in p, str(p))

    # hand-edited line count: refused
    forged = {**rec, "mechanical": {**rec["mechanical"], "changed_lines": 1}}
    p = mod.check(repo, "demo", forged, small.encode())
    check("check refuses a wrong line count", p and "record it again" in p, str(p))

    # big edit (7 lines replaced -> 14 changed): cli refuses, forged entry refused by check
    big = BODY
    for i in range(10, 17):
        big = big.replace(f"step {i}\n", f"STEP {i}\n")
    skill_md.write_text(big, encoding="utf-8")
    last_run.write_text(json.dumps(base), encoding="utf-8")
    r = run_cli("--reason", "big")
    check("cli refuses over the limit", r.returncode != 0 and "not mechanical" in (r.stderr + r.stdout), r.stderr)
    check("cli leaves last_run.json alone when refusing", "mechanical" not in json.loads(last_run.read_text(encoding="utf-8")))
    forged = {**base, "mechanical": {"skill_sha256": mod.sha256(big.encode()), "changed_lines": 14, "reason": "x"}}
    p = mod.check(repo, "demo", forged, big.encode())
    check("check refuses over the limit", p and "rerun the evals" in p, str(p))

    # evaluated text missing from history (shallow clone, or a hash never committed): refused
    lost = {**forged, "skill_sha256": "0" * 64}
    p = mod.check(repo, "demo", lost, big.encode())
    check("check refuses when the evaluated text is not in history", p and "fetch-depth" in p, str(p))

    # no entry at all
    check("check refuses without an entry", mod.check(repo, "demo", base, big.encode()) == "no mechanical entry")

if failed:
    print("\n".join(f"FAIL {f}" for f in failed))
    print(f"{len(failed)}/{total} failed")
    sys.exit(1)
print(f"ok: {total} checks")
