"""Offline tests for the still-open check (fake guard, temp store, no network).

  python -I job-finder/tests/test_liveness.py
"""

import json
import sys
import tempfile
import unittest
from datetime import date
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
for sub in ("", "guard", "store", "collectors"):
    sys.path.insert(0, str(ROOT / sub))
import liveness  # noqa: E402
from db import Store  # noqa: E402
from polite import GuardRefused  # noqa: E402
from runlog import null_log  # noqa: E402

TODAY = date(2026, 11, 12)
GH = "https://job-boards.greenhouse.io/acme/jobs/{}"


class FakeGuard:
    """A Greenhouse board listing ids 1 and 2; LinkedIn postings open, closed, or removed by id."""

    def __init__(self, linkedin=None, refuse=()):
        self.linkedin, self.refuse, self.urls, self.log = linkedin or {}, refuse, [], null_log

    def fetch(self, url):
        self.urls.append(url)
        if any(r in url for r in self.refuse):
            raise GuardRefused("cap reached")
        if "greenhouse" in url:
            return 200, json.dumps({"jobs": [{"id": 1, "title": "Director of Product", "absolute_url": GH.format(1)},
                                             {"id": 2, "title": "Payroll Specialist", "absolute_url": GH.format(2)}]})
        jid = url.rsplit("/", 1)[1]
        kind = self.linkedin.get(jid, "open")
        if kind == "removed":
            return 404, ""
        closed = '<figcaption class="closed-job__flavor--closed">No longer accepting applications</figcaption>'
        return 200, f'<h2 class="top-card-layout__title">Job {jid}</h2>{closed if kind == "closed" else ""}'


class LivenessTests(unittest.TestCase):
    def setUp(self):
        self.store = Store(Path(tempfile.mkdtemp()) / "jobs.db", log=null_log)

    def add(self, title, sources, status="new", score=50):
        jid, _ = self.store.upsert({"title": title, "company": "Acme", "sources": sources, "analysis": {"score": score}})
        if status != "new":
            self.store.set_status(jid, status)
        return jid

    def live(self, jid):
        return next(j for j in self.store.jobs() if j["id"] == jid)["live"]

    def test_url_parsing(self):
        self.assertEqual(liveness.ats_ref({"url": GH.format(42)}), ("greenhouse", "acme", "42"))
        self.assertEqual(liveness.ats_ref({"url": "https://jobs.lever.co/Acme/0b4a1c2d-0000-4000-8000-123456789abc"}),
                         ("lever", "acme", "0b4a1c2d-0000-4000-8000-123456789abc"))
        self.assertIsNone(liveness.ats_ref({"url": "https://to.indeed.com/aa123"}))
        self.assertEqual(liveness.linkedin_id({"source": "linkedin", "source_id": "4472344974"}), "4472344974")

    def test_board_marks_open_and_closed_with_one_request(self):
        a = self.add("Director of Product", [{"source": "company", "source_id": "1", "url": GH.format(1)}])
        b = self.add("Group PM", [{"source": "ats:greenhouse", "source_id": "9", "url": GH.format(9)}])
        g = FakeGuard()
        stats = liveness.recheck(g, self.store, null_log, today=TODAY)
        self.assertEqual(len(g.urls), 1)
        self.assertEqual(self.live(a)["state"], "open")
        self.assertEqual(self.live(b)["state"], "closed")
        self.assertEqual(self.live(b)["closed_on"], "2026-11-12")
        self.assertEqual((stats["open"], stats["closed"]), (1, 1))
        self.assertIn("posting closed", next(j for j in self.store.jobs() if j["id"] == b)["events"][-1]["detail"])

    def test_boards_from_todays_collection_are_not_fetched_again(self):
        self.add("Director of Product", [{"source": "company", "source_id": "1", "url": GH.format(1)}])
        g = FakeGuard()
        liveness.recheck(g, self.store, null_log, boards_done={("greenhouse", "acme")}, today=TODAY)
        self.assertEqual(g.urls, [])

    def test_linkedin_open_closed_removed_and_budget(self):
        ids = {k: self.add(f"PM {k}", [{"source": "linkedin", "source_id": k, "url": "x"}], score=s)
               for k, s in (("101", 90), ("102", 80), ("103", 70), ("104", 60))}
        # Saving touched `seen` today; pretend no search has returned these lately.
        self.store.db.execute("UPDATE seen SET last_seen='2026-11-01'")
        g = FakeGuard({"102": "closed", "103": "removed"})
        stats = liveness.recheck(g, self.store, null_log, linkedin_budget=3, today=TODAY)
        self.assertEqual(self.live(ids["101"])["state"], "open")
        self.assertEqual(self.live(ids["102"])["how"], "LinkedIn: no longer accepting applications")
        self.assertEqual(self.live(ids["103"])["state"], "closed")
        self.assertIsNone(self.live(ids["104"]))  # out of budget: lowest score waits
        self.assertEqual(stats["unconfirmed"], 1)

    def test_recent_search_result_counts_as_open_without_a_request(self):
        jid = self.add("Head of Product", [{"source": "indeed", "source_id": "abc", "url": "https://to.indeed.com/abc"}])
        self.store.db.execute("UPDATE seen SET last_seen='2026-11-11'")
        g = FakeGuard()
        liveness.recheck(g, self.store, null_log, today=TODAY)
        self.assertEqual(self.live(jid)["how"], "still in search results")
        self.assertEqual(g.urls, [])

    def test_closed_and_applied_jobs_are_left_alone(self):
        applied = self.add("Director of Product", [{"source": "company", "source_id": "9", "url": GH.format(9)}], "applied")
        closed = self.add("Group PM", [{"source": "company", "source_id": "8", "url": GH.format(8)}])
        self.store.set_live(closed, "closed", "test", "2026-11-01")
        self.assertEqual([j["id"] for j in liveness.due(self.store, TODAY)], [])
        liveness.recheck(FakeGuard(), self.store, null_log, today=TODAY)
        self.assertIsNone(self.live(applied))
        self.assertEqual(self.live(closed)["closed_on"], "2026-11-01")

    def test_marked_jobs_come_first_and_refusal_stops_cleanly(self):
        low = self.add("PM low", [{"source": "linkedin", "source_id": "201", "url": "x"}], score=95)
        mine = self.add("PM mine", [{"source": "linkedin", "source_id": "202", "url": "x"}], "interested", score=40)
        self.assertEqual([j["id"] for j in liveness.due(self.store, TODAY)], [mine, low])
        self.store.db.execute("UPDATE seen SET last_seen='2026-11-01'")
        stats = liveness.recheck(FakeGuard(refuse=("linkedin",)), self.store, null_log, linkedin_budget=5, today=TODAY)
        self.assertTrue(stats["stopped"])
        self.assertEqual(stats["unconfirmed"], 2)

    def test_reviewed_jobs_stay_open_and_are_checked(self):
        jid = self.add("Group PM", [{"source": "company", "source_id": "1", "url": GH.format(1)}], "reviewed")
        self.assertEqual([j["id"] for j in liveness.due(self.store, TODAY)], [jid])
        liveness.recheck(FakeGuard(), self.store, null_log, today=TODAY)
        self.assertEqual(self.live(jid)["state"], "open")
        self.assertEqual(next(j for j in self.store.jobs() if j["id"] == jid)["events"][-2]["detail"], "reviewed")

    def test_research_resave_does_not_count_as_still_listed(self):
        src = [{"source": "dice", "source_id": "d1", "url": "x"}]
        jid = self.add("Head of Product", src)
        self.store.db.execute("UPDATE seen SET last_seen='2026-11-01'")
        self.store.upsert({"title": "Head of Product", "company": "Acme", "sources": src, "salary_text": "$200k"})
        self.assertEqual(next(j for j in self.store.jobs() if j["id"] == jid)["last_listed"], "2026-11-01")


if __name__ == "__main__":
    unittest.main()
