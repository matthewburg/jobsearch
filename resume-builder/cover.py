"""Render a cover letter (markdown) as a one-page PDF that matches its resume's style.

The letter lives next to its resume as cover-letter.md (the PDF is named for the person, e.g. janedoe_cover_letter.pdf):
  - first block (until the first blank line): the name and contact lines. They are
    replaced by the resume's own header (from resume.json in the same folder).
  - then the date, the greeting, the body paragraphs, and the sign-off, separated
    by blank lines. Lines inside a block are kept as line breaks (the sign-off).
  - square-bracket placeholders like [WHY THIS COMPANY] stop the build.

  python -I resume-builder/cover.py resumes/12-acme-director-of-product
  python -I resume-builder/cover.py resumes/12-acme-director-of-product --style classic
"""

from __future__ import annotations

import argparse
import json
import re
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))  # python -I drops the script's folder
from build import THEMES, e, file_stem, find_browser, to_pdf  # noqa: E402

COVER_CSS = """
@page { size: Letter; margin: 0.75in 0.9in; }
@media screen { .resume { padding: 0.75in 0.9in; } }
.head { margin-bottom: 18pt; padding-bottom: 8pt; border-bottom: 1.25px solid currentColor; }
.letter { font-size: 11pt; line-height: 1.42; }
.letter p { margin: 0 0 10pt; }
.letter .date { margin-bottom: 14pt; }
.letter .sign { margin-top: 14pt; }
"""


def blocks(md: str) -> list[list[str]]:
    out, cur = [], []
    for line in md.splitlines():
        if line.strip():
            cur.append(line.strip())
        elif cur:
            out.append(cur)
            cur = []
    if cur:
        out.append(cur)
    return out


def render(folder: Path, style: str) -> str:
    md = (folder / "cover-letter.md").read_text(encoding="utf-8")
    hole = re.search(r"\[[A-Z][A-Z ]{3,}[^\]]*\]", md)
    if hole:
        sys.exit(f"Placeholder still in the letter: {hole.group(0)}")
    b = json.loads((folder / "resume.json").read_text(encoding="utf-8"))["basics"]
    loc = b.get("location") or {}
    contact = [", ".join(x for x in (loc.get("city"), loc.get("region")) if x), b.get("phone"), b.get("email"),
               (b.get("url") or "").replace("https://", "")]
    parts = blocks(md)[1:]  # drop the plain-text header block
    date, *body, sign = parts
    head = (f'<header class="head"><h1 class="name">{e(b["name"])}</h1>'
            + (f'<p class="label">{e(b["label"])}</p>' if b.get("label") else "")
            + '<p class="contact">' + '<span class="sep"> · </span>'.join(e(c) for c in contact if c) + "</p></header>")
    paras = "".join(f"<p>{e(' '.join(p))}</p>" for p in body)
    css = (THEMES / "base.css").read_text(encoding="utf-8") + (THEMES / f"{style}.css").read_text(encoding="utf-8")
    return (f'<!doctype html><html lang="en"><head><meta charset="utf-8"><title>{e(b["name"])} - Cover Letter</title>'
            f"<style>{css}{COVER_CSS}</style></head><body class=\"theme-{style}\"><main class=\"resume\">{head}"
            f'<section class="letter"><p class="date">{e(" ".join(date))}</p>{paras}'
            f'<p class="sign">{"<br>".join(e(x) for x in sign)}</p></section></main></body></html>\n')


def main() -> None:
    ap = argparse.ArgumentParser()
    ap.add_argument("folder", type=Path)
    ap.add_argument("--style", default="modern")
    args = ap.parse_args()
    page = args.folder / "cover-letter.html"
    page.write_text(render(args.folder, args.style), encoding="utf-8", newline="\n")
    browser = find_browser()
    if not browser:
        sys.exit(f"No Chrome or Edge found. Open {page} and Print > Save as PDF.")
    pdf = args.folder / f"{file_stem(json.loads((args.folder / 'resume.json').read_text(encoding='utf-8')), 'cover_letter')}.pdf"
    to_pdf(page.resolve(), pdf.resolve(), browser)
    print(pdf)


if __name__ == "__main__":
    main()
