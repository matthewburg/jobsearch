"""Is each open job's posting still up? Marks jobs `open` or `closed` (Store.set_live).

How each kind of listing is checked, most reliable first:
- Company boards (Greenhouse, Lever, Ashby): one request gets every posting on the
  board, so a missing id means the posting came down. Boards the collector already
  fetched today are reused (apply_board), costing nothing extra.
- LinkedIn: the guest posting page says "No longer accepting applications" once
  closed, or is gone (404/410). Only from LinkedIn requests left after collecting.
- Everything else (Indeed, ZipRecruiter, Dice, other company sites): no request.
  If a search returned the listing in the last LISTED_DAYS days, it's open. If
  not, it stays unconfirmed and the report shows when a search last returned it.

Every request goes through the guard. Closed postings aren't rechecked; jobs
the person marked come first.
"""

from __future__ import annotations

import re
from datetime import date, timedelta

import ats
import linkedin
from polite import GuardRefused

OPEN_STATUSES = ("new", "reviewed", "interested", "applying")  # nothing applied to, nothing dropped
MARKED = ("interested", "applying")
RECHECK_DAYS = 3   # an open posting is checked again after this many days
LISTED_DAYS = 2    # returned by a search this recently = still open

_ATS_URLS = (
    (re.compile(r"^https?://(?:job-boards|boards)(?:\.eu)?\.greenhouse\.io/([\w-]+)/jobs/(\d+)"), "greenhouse"),
    (re.compile(r"^https?://jobs\.lever\.co/([\w-]+)/([0-9a-f-]{36})"), "lever"),
    (re.compile(r"^https?://jobs\.ashbyhq\.com/([\w.-]+)/([0-9a-f-]{36})"), "ashby"),
)


def ats_ref(source: dict) -> tuple[str, str, str] | None:
    """(platform, board slug, posting id) for a source on a public company board, else None."""
    for pattern, platform in _ATS_URLS:
        m = pattern.match(source.get("url") or "")
        if m:
            return platform, m.group(1).lower(), m.group(2)
    return None


def linkedin_id(source: dict) -> str | None:
    sid = str(source.get("source_id") or "")
    return sid if source.get("source") == "linkedin" and sid.isdigit() else None


def _days_ago(day: str | None, today: date) -> int | None:
    return (today - date.fromisoformat(day[:10])).days if day else None


def due(store, today: date | None = None) -> list[dict]:
    """Open jobs whose posting hasn't been checked in RECHECK_DAYS, marked jobs first, then by score."""
    today = today or date.today()
    out = []
    for j in store.jobs():
        live = j.get("live") or {}
        if j["status"] not in OPEN_STATUSES or live.get("state") == "closed":
            continue
        age = _days_ago(live.get("checked"), today)
        if age is None or age >= RECHECK_DAYS:
            out.append(j)
    out.sort(key=lambda j: (j["status"] not in MARKED, -((j.get("analysis") or {}).get("score") or 0)))
    return out


def apply_board(store, platform: str, slug: str, all_ids, today: date | None = None, jobs=None) -> dict:
    """Mark every open job listed on this board open or closed, from the board's full id list."""
    today = today or date.today()
    ids, counts = {str(i) for i in all_ids}, {"open": 0, "closed": 0}
    for j in jobs if jobs is not None else store.jobs():
        if j["status"] not in OPEN_STATUSES or (j.get("live") or {}).get("state") == "closed":
            continue
        refs = [r for r in map(ats_ref, j["sources"]) if r and r[:2] == (platform, slug.lower())]
        if not refs:
            continue
        state = "open" if any(r[2] in ids for r in refs) else "closed"
        how = f"{platform} board" + ("" if state == "open" else ": no longer listed")
        store.set_live(j["id"], state, how, today.isoformat())
        counts[state] += 1
    return counts


def recheck(guard, store, log, linkedin_budget: int = 0, boards_done=(), today: date | None = None) -> dict:
    """Check open jobs that are due. boards_done: (platform, slug) pairs apply_board already handled today."""
    today = today or date.today()
    jobs = due(store, today)
    stats = {"due": len(jobs), "open": 0, "closed": 0, "boards": 0, "linkedin": 0, "unconfirmed": 0, "stopped": []}
    done = set()  # job ids settled this run

    # 1. Company boards: one request per board covers every job on it.
    boards: dict[tuple[str, str], list[dict]] = {}
    for j in jobs:
        for board in {r[:2] for r in filter(None, map(ats_ref, j["sources"]))}:  # a job can list the same board twice
            boards.setdefault(board, []).append(j)
    skip_platform = set()
    for (platform, slug), board_jobs in boards.items():
        if (platform, slug) in boards_done:
            done.update(j["id"] for j in board_jobs)  # already marked from today's collection
            continue
        if platform in skip_platform:
            continue
        try:
            board = ats.jobs(guard, platform, slug)
        except GuardRefused as e:
            skip_platform.add(platform)
            stats["stopped"].append(f"{platform}: {e}")
            continue
        stats["boards"] += 1
        if not board["found"]:
            log("warn", f"liveness: no {platform} board at {slug!r} any more")
            continue
        c = apply_board(store, platform, slug, board["all_ids"], today, board_jobs)
        stats["open"] += c["open"]
        stats["closed"] += c["closed"]
        done.update(j["id"] for j in board_jobs)

    # 2. Still showing up in searches.
    for j in jobs:
        if j["id"] in done:
            continue
        ago = _days_ago(j.get("last_listed"), today)
        if ago is not None and ago <= LISTED_DAYS:
            store.set_live(j["id"], "open", "still in search results", today.isoformat())
            stats["open"] += 1
            done.add(j["id"])

    # 3. LinkedIn postings, from whatever LinkedIn budget is left.
    for j in jobs:
        if j["id"] in done or linkedin_budget <= 0:
            continue
        lid = next(filter(None, map(linkedin_id, j["sources"])), None)
        if not lid:
            continue
        try:
            status, body = guard.fetch(linkedin.posting_url(lid))
        except GuardRefused as e:
            stats["stopped"].append(f"linkedin: {e}")
            break
        linkedin_budget -= 1
        stats["linkedin"] += 1
        if status in (404, 410):
            state, how = "closed", "LinkedIn: posting removed"
        elif status == 200:
            p = linkedin.parse_posting(lid, body)
            if p["closed"]:
                state, how = "closed", "LinkedIn: no longer accepting applications"
            elif p["title"]:
                state, how = "open", "LinkedIn posting"
            else:
                log("warn", f"liveness: LinkedIn posting {lid} had no title; layout may have changed")
                continue
        else:
            log("warn", f"liveness: LinkedIn posting {lid} returned {status}")
            continue
        store.set_live(j["id"], state, how, today.isoformat())
        stats[state] += 1
        done.add(j["id"])

    stats["unconfirmed"] = sum(1 for j in jobs if j["id"] not in done)
    return stats


def summarize(stats: dict) -> str:
    s = (f"Still-open check: {stats['due']} due, {stats['open']} open, {stats['closed']} closed, "
         f"{stats['unconfirmed']} unconfirmed ({stats['boards']} boards, {stats['linkedin']} LinkedIn postings).")
    if stats["stopped"]:
        s += " Stopped early: " + "; ".join(stats["stopped"])
    return s
