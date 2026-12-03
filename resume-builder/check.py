"""Check resume content against the person's standing rules before it goes out.

Rules live in profile/resume-rules.json: phrasings that were corrected once and must not come back
(a retired figure, a tool that isn't really used, a claim worded too strongly, work listed under the
wrong role), each with why and what to write instead. A rule with "in" applies only to entries whose
label ("Company / Position", "summary", "project …", "skills") matches it. The builder runs this on
every build, and resume_draft_save returns the warnings, so every draft, old or new, is held to the
same corrections.

  python -I resume-builder/check.py                      # the base resume and every draft
  python -I resume-builder/check.py resumes/acme/resume.json
"""

from __future__ import annotations

import json
import re
import sys
from pathlib import Path

HERE = Path(__file__).resolve().parent
KIT = HERE.parent
RULES = KIT / "profile" / "resume-rules.json"


def load_rules(path: Path = RULES) -> dict:
    return json.loads(path.read_text(encoding="utf-8")) if path.exists() else {"rules": []}


def blocks(resume: dict) -> list[tuple[str, str]]:
    """(label, text) per entry, so a rule can match within one job or project but not across them."""
    def text(v) -> str:
        if isinstance(v, str):
            return v
        if isinstance(v, dict):
            return " ".join(text(x) for k, x in v.items() if not k.startswith("_"))
        if isinstance(v, list):
            return " ".join(text(x) for x in v)
        return ""
    out = [("summary", text(resume.get("basics", {})))]
    for w in resume.get("work", []):
        # A shared list spans every title at the company, so rules scoped to one title don't apply to it.
        who = "all titles (shared list)" if w.get("sharedHighlights") else w.get("position", "")
        out.append((f"{w.get('name', '')} / {who}", text(w)))
    for p in resume.get("projects", []):
        out.append((f"project {p.get('name', '')}", text(p)))
    for key in ("skills", "certificates", "education"):
        out.append((key, text(resume.get(key, []))))
    return out


STOP = set("""a an and the of to in on for with by at as from or is are was were be been it its this that
these those who which into over under per than then their his her our your my we you he she they them
not no but so if can will has have had do does did all any each every more most new one""".split())
JOBS_DB = KIT / "job-finder" / "state" / "jobs.db"
BUILDING = re.compile(r"\b(built|building|working versions?|prototyp\w*|proved|proving|hands-on)\b", re.I)
BUILDING_MAX = 2  # building bullets per role before the page stops showing the rest of the job
NEGATIVE = re.compile(r"\b(shrinking|downsized|downsizing|laid[- ]off|layoffs?|skeleton crew|after (the )?cuts)\b", re.I)


def words(s: str) -> list[str]:
    return re.findall(r"[a-z0-9$%+][a-z0-9$%+'\-]*", s.lower())


def grams(ws: list[str], n: int) -> list[tuple[str, ...]]:
    """n-word phrases with at least two real words (not just 'of the and')."""
    return [g for g in zip(*(ws[i:] for i in range(n))) if sum(w not in STOP for w in g) >= 2]


def posting_for(folder: Path | None) -> str:
    """The job posting for a draft folder named '<job id>-company-title', if the store has it."""
    m = re.match(r"(\d+)-", folder.name) if folder else None
    if not m or not JOBS_DB.exists():
        return ""
    import sqlite3
    try:
        with sqlite3.connect(f"file:{JOBS_DB.as_posix()}?mode=ro", uri=True) as db:
            row = db.execute("SELECT description FROM jobs WHERE id=?", (int(m.group(1)),)).fetchone()
    except sqlite3.Error:
        return ""
    return (row[0] or "") if row else ""


def style_warnings(resume: dict, folder: Path | None = None) -> list[str]:
    """Craft checks a phrase list can't express: the summary echoing the posting's own wording,
    the same phrase repeated, and wording that sends a negative signal. They apply to everyone;
    a person's own corrections go in resume-rules.json."""
    out = []
    basics = resume.get("basics", {})
    head = f"{basics.get('label', '')} . {basics.get('summary', '')}"
    # 1. Echo: a 4+ word run lifted from the posting reads as parroting. Show it in your own words.
    posting = posting_for(folder)
    if posting:
        theirs = set(grams(words(posting), 4))
        hw = words(head)
        hits, i = [], 0
        while i <= len(hw) - 4:
            if tuple(hw[i:i + 4]) in theirs and sum(w not in STOP for w in hw[i:i + 4]) >= 2:
                j = i + 4
                while j < len(hw) and tuple(hw[j - 3:j + 1]) in theirs:
                    j += 1
                hits.append(" ".join(hw[i:j]))
                i = j
            else:
                i += 1
        for h in hits:
            out.append(f"summary: \"{h}\" is the posting's own wording. Recruiters notice their words played back; "
                       f"show the same thing in your own words or with a result.")
    # 2. Repetition: the same phrase twice in the summary, or 4+ times on the page, reads as filler.
    sw = grams(words(basics.get("summary", "")), 3)
    for g in sorted({g for g in sw if sw.count(g) > 1}):
        out.append(f"summary: \"{' '.join(g)}\" appears twice in the summary. Say it once.")
    allw = grams(words(basics.get("summary", "")), 3)  # prose only, not names, places, or dates
    for w in resume.get("work", []):
        for t in [w.get("summary", ""), *w.get("highlights", [])]:
            allw += grams(words(t), 3)
    for p in resume.get("projects", []):
        allw += grams(words(p.get("description", "")), 3)
    seen = set()
    for g in allw:
        if g not in seen and allw.count(g) >= 4:
            seen.add(g)
            out.append(f"page: \"{' '.join(g)}\" appears {allw.count(g)} times. Vary it or cut the weaker uses.")
    # 3. Balance: a hands-on builder's resume drifts toward bullets about building. Postings for product
    #    roles mostly ask for discovery, roadmap, launches, metrics, and partnership, so building is the
    #    differentiator, not the whole page.
    for w in resume.get("work", []):
        hs = w.get("highlights", [])
        n = sum(bool(BUILDING.search(h)) for h in hs)
        if n > BUILDING_MAX:
            who = "the shared list" if w.get("sharedHighlights") else w.get("position", "")
            out.append(f"{w.get('name', '')} / {who}: {n} of {len(hs)} bullets are about building. Keep it to "
                       f"{BUILDING_MAX} unless the posting is mainly about building; use the rest for what the posting "
                       f"asks for (discovery, roadmap, launches, metrics, go-to-market, leadership).")
    # 4. Negative signals: words that point the reader at layoffs or decline instead of the work.
    prose = " ".join([basics.get("summary", "")] + [t for w in resume.get("work", []) for t in [w.get("summary", ""), *w.get("highlights", [])]])
    for m in sorted(set(x.group(0).lower() for x in NEGATIVE.finditer(prose))):
        out.append(f"page: \"{m}\" points the reader at layoffs or decline. Describe the work and its result instead "
                   f"('led the team's shift to...', not 'led a shrinking team's shift to...').")
    return out


def pdf_pages(pdf: Path) -> int | None:
    if not pdf.exists():
        return None
    counts = re.findall(rb"/Count (\d+)", pdf.read_bytes())
    return max(int(c) for c in counts) if counts else None


def check(resume: dict, folder: Path | None = None, rules: dict | None = None) -> list[str]:
    """Warnings for one resume: rule matches, plus the page limit when a rendered PDF is in `folder`."""
    rules = rules or load_rules()
    warnings = []
    for label, txt in blocks(resume):
        for r in rules.get("rules", []):
            if r.get("in") and not re.search(r["in"], label, re.I):
                continue  # rule applies only to entries whose label matches, e.g. one role
            m = re.search(r["pattern"], txt, re.I | re.S)
            if m:
                warnings.append(f"{label}: \"{m.group(0)[:60]}\": {r['why']} Instead: {r['fix']}")
    warnings += style_warnings(resume, folder)
    limit = rules.get("max_pages")
    if folder and limit:
        for pdf in sorted(folder.glob("*.pdf")):
            n = pdf_pages(pdf)
            if n and n > limit:
                warnings.append(f"{pdf.name}: {n} pages; the limit is {limit}.")
    return warnings


def main(argv=None) -> int:
    args = argv if argv is not None else sys.argv[1:]
    if hasattr(sys.stdout, "reconfigure"):  # a Windows console is cp1252; rule text has characters like ≈
        sys.stdout.reconfigure(encoding="utf-8", errors="replace")
    files = [Path(a) for a in args] or [KIT / "profile" / "resume.json", *sorted((KIT / "resumes").glob("*/resume.json"))]
    rules = load_rules()
    total = 0
    for f in files:
        folder = f.parent if f.parent.parent.name == "resumes" else None
        found = check(json.loads(f.read_text(encoding="utf-8")), folder, rules)
        total += len(found)
        print(f"{'ok  ' if not found else 'FIX '}{f.relative_to(KIT) if f.is_relative_to(KIT) else f}")
        for w in found:
            print(f"     - {w}")
    return 1 if total else 0


if __name__ == "__main__":
    sys.exit(main())
