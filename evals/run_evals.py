"""Run the active dataset's golden questions (datasets/<name>/golden.json) through the agent and score them.
Usage: python -u evals/run_evals.py [--trials N] [--only id1,id2] [--check]
"""
import argparse
import json
import shutil
import re
import subprocess
import sys
import time
from collections import Counter
from datetime import datetime
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent / "scripts"))
import dataset  # noqa: E402
import db  # noqa: E402

HISTORY = Path(__file__).resolve().parent / "history"
TOOLS = "Bash(python *),Read,Write,Edit,Agent"


def expected_values(cases):
    con = db.connect()
    try:
        return {c["id"]: con.execute(c["truth_sql"]).fetchone()[0] if c.get("truth_sql") else None for c in cases}
    finally:
        con.close()


def ask_agent(question):
    start = time.time()
    out = subprocess.run([shutil.which("claude") or "claude", "-p", question, "--output-format", "json", "--allowedTools", TOOLS],
                         capture_output=True, text=True, encoding="utf-8", timeout=1800)
    seconds = round(time.time() - start, 1)
    try:
        data = json.loads(out.stdout)
    except json.JSONDecodeError:
        return {"answer": f"AGENT ERROR: {out.stderr.strip()[-300:]}", "seconds": seconds, "cost": 0}
    return {"answer": data.get("result", ""), "seconds": seconds, "cost": data.get("total_cost_usd") or 0}


def numbers(text):
    return [float(n.replace(",", "")) for n in re.findall(r"\d[\d,]*\.?\d*", text)]


def is_correct(answer, expected, tol, absent=()):
    if any(a.lower() in answer.lower() for a in absent):
        return False
    if expected is None:
        return True
    if isinstance(expected, float) and expected != expected:  # NaN
        return False
    if isinstance(expected, (int, float)):
        return any(abs(n - expected) <= tol * max(abs(expected), 1) for n in numbers(answer))
    return str(expected).lower() in answer.lower()


def run_case(case, expected, trials):
    runs = [ask_agent(case["question"]) for _ in range(trials)]
    for r in runs:
        r["ok"] = is_correct(r["answer"], expected, case.get("tolerance", 0), case.get("absent", ()))
    passed = sum(r["ok"] for r in runs)
    status = "PASS" if passed == trials else "FLAKY" if passed else "FAIL"
    return status, runs


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--trials", type=int, default=1)
    ap.add_argument("--only", default="", help="comma-separated case ids")
    ap.add_argument("--check", action="store_true", help="only print expected answers (no agent calls)")
    ap.add_argument("--with-library", action="store_true",
                    help="let the agent use examples.md (default: hidden, so answers are not recalled)")
    args = ap.parse_args()

    p = dataset.paths()
    if not p.golden.exists():
        sys.exit(f"no golden questions for dataset '{p.name}': create {p.golden}")
    cases = json.loads(p.golden.read_text(encoding="utf-8"))
    if args.only:
        cases = [c for c in cases if c["id"] in set(args.only.split(","))]
    expected = expected_values(cases)
    if args.check:
        for c in cases:
            print(f"{c['id']:<26} {expected[c['id']]}")
        return

    library = None if args.with_library else hide_library(p)
    try:
        results = run_all(cases, expected, args.trials)
    finally:
        if library is not None:
            p.examples.write_text(library, encoding="utf-8")   # restore; discards anything appended during the eval
    report(p, results, args.trials)


def hide_library(p):
    original = p.examples.read_text(encoding="utf-8") if p.examples.exists() else ""
    p.examples.write_text("# Verified Query Library\n\n(hidden during evaluation)\n", encoding="utf-8")
    return original


def run_all(cases, expected, trials):
    results = []
    for c in cases:
        status, runs = run_case(c, expected[c["id"]], trials)
        avg = sum(r["seconds"] for r in runs) / len(runs)
        print(f"{status:<5} {c['id']:<26} {c['difficulty']:<6} {sum(r['ok'] for r in runs)}/{len(runs)}"
              f"  {avg:5.0f}s  expected={expected[c['id']]}")
        if status != "PASS":
            print(f"      answer: {next(r for r in runs if not r['ok'])['answer'][:300]}")
        results.append({"id": c["id"], "difficulty": c["difficulty"], "expected": expected[c["id"]],
                        "status": status, "runs": runs})
    return results


def report(p, results, trials):
    passed = [r for r in results if r["status"] == "PASS"]
    by_level = Counter(r["difficulty"] for r in results)
    ok_level = Counter(r["difficulty"] for r in passed)
    seconds = sum(x["seconds"] for r in results for x in r["runs"])
    cost = sum(x["cost"] for r in results for x in r["runs"])
    summary = {"score": f"{len(passed)}/{len(results)}", "trials": trials,
               "by_difficulty": {k: f"{ok_level[k]}/{v}" for k, v in by_level.items()},
               "total_minutes": round(seconds / 60, 1), "cost_usd": round(cost, 2)}

    HISTORY.mkdir(exist_ok=True)
    out = HISTORY / f"{p.name}-{datetime.now():%Y%m%d-%H%M}.json"
    out.write_text(json.dumps({"summary": summary, "results": results}, indent=2, default=str), encoding="utf-8")
    print(f"\nscore {summary['score']} ({100 * len(passed) / len(results):.0f}%)  "
          f"by difficulty {summary['by_difficulty']}  {summary['total_minutes']} min  -> {out}")


if __name__ == "__main__":
    main()
