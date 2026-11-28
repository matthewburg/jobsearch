"""Is the fit score ranking jobs the way the person does? Read-only.

The person's marks are the ground truth: Interested / Applied (and later stages) are "yes",
Reviewed is "looked, undecided", Dismissed is "no". This compares the scores Claude gave
against those marks:

- the average score per status (interested should sit well above reviewed, and reviewed above dismissed);
- how often a "yes" job outscores a "maybe" or a "no" (1.0 = always, 0.5 = a coin flip);
- how bunched the scores are (many jobs within a few points of each other can't rank anything).

A playbook step reads this (PLAYBOOK, "The learning loop"): when the ranking is weak, Claude
studies what separates the person's yes, maybe, and no piles and writes what it learns into
targets.md ("Scoring: what your marks show"), then re-scores with the person's OK.

  python -I job-finder/calibrate.py
  python -I job-finder/calibrate.py --list    # every marked job with its score, lowest "yes" and highest "no" first
"""

from __future__ import annotations

import sys
from collections import Counter
from itertools import product
from pathlib import Path
from statistics import mean

JF = Path(__file__).resolve().parent
sys.path.insert(0, str(JF / "store"))
from db import Store  # noqa: E402

YES = {"interested", "applying", "applied", "interviewing", "offer", "rejected", "ghosted"}
MAYBE = {"reviewed"}
NO = {"dismissed"}
ENOUGH = 20  # marked jobs before the numbers mean much


def auc(pos: list[float], neg: list[float]) -> float | None:
    """Chance a random job from `pos` outscores one from `neg` (ties count half)."""
    if not pos or not neg:
        return None
    wins = sum((p > n) + 0.5 * (p == n) for p, n in product(pos, neg))
    return wins / (len(pos) * len(neg))


def report(jobs: list[dict]) -> dict:
    def scores(statuses):
        return [j["score"] for j in jobs if j["status"] in statuses]
    yes, maybe, no = scores(YES), scores(MAYBE), scores(NO)
    new = [j["score"] for j in jobs if j["status"] == "new"]
    bunch = Counter(5 * (s // 5) for s in new + yes + maybe + no)
    top_band, top_n = max(bunch.items(), key=lambda kv: kv[1]) if bunch else (None, 0)
    return {
        "counts": {"yes": len(yes), "maybe": len(maybe), "no": len(no), "new": len(new)},
        "mean": {k: round(mean(v), 1) if v else None for k, v in (("yes", yes), ("maybe", maybe), ("no", no), ("new", new))},
        "yes_over_maybe": auc(yes, maybe),
        "yes_over_no": auc(yes, no),
        "maybe_over_no": auc(maybe, no),
        "busiest_band": (top_band, top_n, sum(bunch.values())),
        "enough": len(yes) + len(maybe) + len(no) >= ENOUGH,
    }


def verdict(r: dict) -> list[str]:
    out = []
    if not r["enough"]:
        out.append(f"Only {sum(r['counts'][k] for k in ('yes', 'maybe', 'no'))} marked jobs so far; "
                   f"check again after {ENOUGH} or more.")
    for key, label, floor in (("yes_over_no", "interested over dismissed", 0.8),
                              ("yes_over_maybe", "interested over reviewed", 0.6)):
        v = r[key]
        if v is not None and v < floor:
            out.append(f"Weak ranking: {label} is {v:.2f} (aim for {floor:.1f}+). Study what separates those piles.")
    m = r["mean"]
    if m["yes"] is not None and m["maybe"] is not None and m["maybe"] >= m["yes"]:
        out.append("Reviewed jobs score as high as interested ones: the weights reward something the person doesn't care about.")
    band, n, total = r["busiest_band"]
    if total and n / total > 0.3:
        out.append(f"{n} of {total} scores sit in {band}-{band + 4}: too bunched to rank. Spread them with what the marks show.")
    return out or ["The scores rank jobs the way the person marks them. No change needed."]


def main(argv=None) -> int:
    args = argv if argv is not None else sys.argv[1:]
    jobs = []
    for j in Store().jobs():
        s = (j.get("analysis") or {}).get("score")
        if s is not None:
            jobs.append({"id": j["id"], "status": j["status"], "score": s,
                         "title": j["title"], "company": j["company"]})
    r = report(jobs)
    c, m = r["counts"], r["mean"]
    print(f"Marked: {c['yes']} yes (interested or later), {c['maybe']} reviewed, {c['no']} dismissed; {c['new']} new.")
    print("Average score: " + ", ".join(f"{k} {v}" for k, v in m.items() if v is not None))
    for key, label in (("yes_over_no", "yes beats dismissed"), ("yes_over_maybe", "yes beats reviewed"),
                       ("maybe_over_no", "reviewed beats dismissed")):
        if r[key] is not None:
            print(f"  {label}: {r[key]:.2f}")
    for line in verdict(r):
        print("- " + line)
    if "--list" in args:
        order = {"yes": 0, "maybe": 1, "no": 2}
        def pile(j):
            return "yes" if j["status"] in YES else "maybe" if j["status"] in MAYBE else "no" if j["status"] in NO else None
        marked = [j for j in jobs if pile(j)]
        for j in sorted(marked, key=lambda j: (order[pile(j)], j["score"] if pile(j) != "no" else -j["score"])):
            print(f"  [{pile(j):5}] {j['score']:3}  #{j['id']} {j['title'][:55]} @ {j['company'][:25]}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
