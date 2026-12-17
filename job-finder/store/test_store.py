"""Offline tests for the store's seen-tracking and the loose title matcher.

  python -I job-finder/store/test_store.py
"""

import sys
import tempfile
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
for sub in ("store", "guard", "collectors"):
    sys.path.insert(0, str(ROOT / sub))
from datetime import datetime  # noqa: E402

from ats import title_matches  # noqa: E402
from db import Store  # noqa: E402
from runlog import null_log  # noqa: E402
from setup_state import next_cron  # noqa: E402


def card(sid, title="Director of Product", company="Acme", source="linkedin"):
    return {"source": source, "source_id": sid, "title": title, "company": company}


class SeenTests(unittest.TestCase):
    def setUp(self):
        tmp = Path(tempfile.mkdtemp())
        self.s = Store(tmp / "jobs.db", log=null_log, kit=tmp)  # never touch the real resumes/

    def test_first_time_new_second_time_seen(self):
        first = self.s.check_seen([card("1")])[0]
        self.assertIsNone(first["seen"])
        self.assertIsNone(first["job_id"])
        again = self.s.check_seen([card("1")])[0]
        self.assertEqual(again["seen"]["days_seen"], 1)
        self.assertIsNone(again["seen"]["decision"])

    def test_saved_job_is_known_on_other_sites(self):
        job_id, _ = self.s.upsert({"title": "Director of Product", "company": "Acme Inc",
                                   "sources": [{"source": "linkedin", "source_id": "1"}]})
        same_site = self.s.check_seen([card("1")])[0]
        self.assertEqual(same_site["seen"]["decision"], "saved")
        other_site = self.s.check_seen([card("z9", title="Director of Product", company="Acme",
                                             source="indeed")])[0]
        self.assertIsNone(other_site["seen"])
        self.assertEqual(other_site["job_id"], job_id)

    def test_skip_is_remembered_with_reason(self):
        self.s.check_seen([card("2", title="Pharmacist")])
        self.s.mark_seen("linkedin", "2", "skipped", "wrong field")
        seen = self.s.check_seen([card("2", title="Pharmacist")])[0]["seen"]
        self.assertEqual((seen["decision"], seen["reason"]), ("skipped", "wrong field"))

    def test_indeed_counter_ids_dont_collide(self):
        """JOBSEARCH_1 today and JOBSEARCH_1 tomorrow can be different jobs."""
        job_id, _ = self.s.upsert({"title": "Head of Product", "company": "Globex",
                                   "sources": [{"source": "indeed", "source_id": "JOBSEARCH_1"}]})
        other = self.s.check_seen([card("JOBSEARCH_1", title="Payroll Clerk", company="Zed", source="indeed")])[0]
        self.assertIsNone(other["seen"])
        self.assertIsNone(other["job_id"])
        same = self.s.check_seen([card("JOBSEARCH_7", title="Head of Product", company="GLOBEX", source="indeed")])[0]
        self.assertEqual(same["job_id"], job_id)
        self.assertEqual(same["seen"]["decision"], "saved")
        self.s.mark_seen("indeed", "JOBSEARCH_9", "skipped", "noise", title="Payroll Clerk", company="Zed")
        self.assertEqual(self.s.check_seen([card("JOBSEARCH_2", title="Payroll Clerk", company="Zed",
                                                 source="indeed")])[0]["seen"]["decision"], "skipped")

    def test_stats_count_new_listings(self):
        self.s.check_seen([card("1"), card("2"), card("3", source="dice")])
        stats = self.s.seen_stats()
        self.assertEqual(sum(stats["new_per_day"]["linkedin"].values()), 2)
        self.assertEqual(stats["totals"]["seen"], 3)
        self.assertEqual(stats["totals"]["unreviewed"], 3)


class CompletenessTests(unittest.TestCase):
    def setUp(self):
        tmp = Path(tempfile.mkdtemp())
        self.s = Store(tmp / "jobs.db", log=null_log, kit=tmp)  # never touch the real resumes/

    def save(self, **kw):
        return self.s.upsert({"title": "Group PM", "company": "Acme", **kw})[0]

    def test_gaps_listed_until_cleared(self):
        jid = self.save(description="card", gaps=[{"what": "description", "why": "card only"}],
                        analysis={"score": 50})
        self.assertEqual([g["what"] for g in self.s.incomplete()[0]["gaps"]], ["description"])
        self.save(description="the full posting, much longer than the card", gaps=[])
        job = next(j for j in self.s.jobs() if j["id"] == jid)
        self.assertEqual(job["description"], "the full posting, much longer than the card")
        self.assertEqual(self.s.incomplete(), [])

    def test_shorter_description_never_replaces(self):
        self.save(description="the full posting text")
        self.save(description="card")
        self.assertEqual(self.s.jobs()[0]["description"], "the full posting text")

    def test_overwrite_replaces_fields(self):
        self.save(location="Seattle, WA")
        self.save(location="Remote (US)", overwrite=True)
        self.assertEqual(self.s.jobs()[0]["location"], "Remote (US)")

    def test_marked_or_strong_jobs_need_a_one_pager(self):
        weak = self.s.upsert({"title": "PM", "company": "Weak Co", "analysis": {"score": 40}, "gaps": []})[0]
        self.s.upsert({"title": "PM", "company": "Strong Co", "analysis": {"score": 72}, "gaps": []})
        self.assertEqual([j["company"] for j in self.s.incomplete()], ["Strong Co"])
        self.s.set_status(weak, "interested")
        self.assertEqual([j["company"] for j in self.s.incomplete()], ["Weak Co", "Strong Co"])  # marked first
        self.s.save_company("Strong Co, Inc.", {"overview": "x"})
        self.assertEqual([j["company"] for j in self.s.incomplete()], ["Weak Co"])
        self.assertEqual(self.s.company("strong co")["overview"], "x")

    def test_dismissed_jobs_are_never_incomplete(self):
        jid = self.save(gaps=[{"what": "news"}], analysis={"score": 50})
        self.s.set_status(jid, "dismissed")
        self.assertEqual(self.s.incomplete(), [])

    def test_weak_fits_skip_backfill_unless_marked(self):
        jid = self.save(gaps=[{"what": "news"}], analysis={"score": 30})
        self.assertEqual(self.s.incomplete(), [])
        self.s.set_status(jid, "interested")
        self.assertEqual(len(self.s.incomplete()), 1)


class DraftsAndAuditTests(unittest.TestCase):
    def setUp(self):
        tmp = Path(tempfile.mkdtemp())
        self.s = Store(tmp / "jobs.db", log=null_log, kit=tmp)  # never touch the real resumes/

    def test_interested_jobs_without_a_resume_are_pending(self):
        a = self.s.upsert({"title": "PM", "company": "Acme"})[0]
        b = self.s.upsert({"title": "PM", "company": "Globex"})[0]
        self.s.upsert({"title": "PM", "company": "Initech"})  # never marked
        self.s.set_status(a, "interested")
        self.s.set_status(b, "applying")
        self.assertEqual([j["company"] for j in self.s.drafts_pending()], ["Acme", "Globex"])
        self.s.save_document(a, "resume", "resumes/1-acme-pm", "leads with platform")
        self.assertEqual([j["company"] for j in self.s.drafts_pending()], ["Globex"])
        job = next(j for j in self.s.jobs() if j["id"] == a)
        self.assertEqual(job["documents"][0]["summary"], "leads with platform")
        self.s.save_document(a, "resume", "resumes/1-acme-pm", "revised")  # a revision updates, never duplicates
        self.assertEqual(len(self.s.documents()), 1)
        self.s.set_document_status(a, "resume", "final")
        self.assertEqual(self.s.documents()[0]["status"], "final")
        self.s.set_status(a, "applied")  # applying archives what went out with it
        self.assertEqual(self.s.documents()[0]["status"], "sent")

    def test_applying_moves_the_draft_folder_to_the_archive(self):
        kit = Path(tempfile.mkdtemp())
        s = Store(kit / "jobs.db", log=null_log, kit=kit)
        a = s.upsert({"title": "PM", "company": "Acme"})[0]
        b = s.upsert({"title": "Staff PM", "company": "Acme"})[0]  # same seat posted twice, one folder
        c = s.upsert({"title": "PM", "company": "Globex"})[0]
        (kit / "resumes/1-acme-pm").mkdir(parents=True)
        (kit / "resumes/1-acme-pm/resume.json").write_text("{}")
        (kit / "resumes/3-globex-pm").mkdir(parents=True)
        for j, f in ((a, "resumes/1-acme-pm"), (b, "resumes/1-acme-pm"), (c, "resumes/3-globex-pm")):
            s.set_status(j, "interested")
            s.save_document(j, "resume", f)
        s.set_status(a, "applied")
        self.assertTrue((kit / "resumes/archive/1-acme-pm/resume.json").exists())
        self.assertFalse((kit / "resumes/1-acme-pm").exists())
        paths = {d["job_id"]: d["path"] for d in s.documents()}
        self.assertEqual(paths[a], "resumes/archive/1-acme-pm")
        self.assertEqual(paths[b], "resumes/archive/1-acme-pm")  # the shared folder's other posting follows it
        self.assertEqual(paths[c], "resumes/3-globex-pm")  # still being worked on: stays put
        s.set_status(b, "applied")  # already archived: nothing to do
        self.assertEqual(s.archive_applied(), [])
        s.set_status(c, "dismissed")  # dismissed: archived too
        self.assertEqual({d["job_id"]: d["path"] for d in s.documents()}[c], "resumes/archive/3-globex-pm")
        s.set_status(c, "interested")  # changed their mind: the draft comes back
        self.assertEqual({d["job_id"]: d["path"] for d in s.documents()}[c], "resumes/3-globex-pm")
        self.assertTrue((kit / "resumes/3-globex-pm").is_dir())
        s.save_document(c, "resume", "resumes/9-gone")  # a folder that isn't there is left alone
        s.set_status(c, "applied")
        self.assertEqual({d["job_id"]: d["path"] for d in s.documents()}[c], "resumes/9-gone")

    def test_closed_postings_are_not_drafted_and_their_drafts_say_so(self):
        a = self.s.upsert({"title": "PM", "company": "Acme"})[0]
        b = self.s.upsert({"title": "PM", "company": "Globex"})[0]
        for j in (a, b):
            self.s.set_status(j, "interested")
        self.s.save_document(b, "resume", "resumes/2-globex-pm", "draft")
        self.s.set_live(a, "closed", "test")
        self.s.set_live(b, "closed", "test")
        self.assertEqual(self.s.drafts_pending(), [])
        self.assertEqual([d["job_closed"] for d in self.s.documents()], [1])

    def test_apply_info_saved_and_missing_one_is_a_gap(self):
        a = self.s.upsert({"title": "PM", "company": "Acme"})[0]
        self.s.set_status(a, "interested")
        self.assertIn("apply_details", [g["what"] for g in self.s.incomplete()[0]["gaps"]])
        self.s.set_apply_info(a, {"cover_letter": "optional", "prepare": ["Salary expectations (required)"], "notes": []})
        job = next(j for j in self.s.jobs() if j["id"] == a)
        self.assertEqual(job["apply_info"]["cover_letter"], "optional")
        self.assertFalse(any(g["what"] == "apply_details" for i in self.s.incomplete() for g in i["gaps"]))

    def test_audit_shows_fates_and_rescue_requeues(self):
        self.s.check_seen([card("1"), card("2", title="Payroll Clerk"), card("3", title="Group PM")])
        self.s.upsert({"title": "Director of Product", "company": "Acme",
                       "sources": [{"source": "linkedin", "source_id": "1"}]})
        self.s.mark_seen("linkedin", "2", "skipped", "wrong field")
        a = self.s.audit(7)
        fates = {i["source_id"]: (i["decision"], i["job_id"]) for i in a["items"]}
        self.assertEqual(fates["1"][0], "saved")
        self.assertIsNotNone(fates["1"][1])
        self.assertEqual(fates["2"], ("skipped", None))
        self.assertEqual(a["per_day"][0]["seen"], 3)
        self.assertEqual([i["source_id"] for i in self.s.audit(7, "skipped")["items"]], ["2"])
        self.assertEqual([i["source_id"] for i in self.s.audit(7, "waiting")["items"]], ["3"])

        self.s.rescue("linkedin", "2", "payroll product roles are fine")
        q = self.s.review_queue()
        self.assertEqual(q["items"][0]["source_id"], "2")  # rescues come first
        self.assertIn("payroll product roles are fine", q["items"][0]["reason"])
        self.assertIn("wrong field", q["items"][0]["reason"])
        self.s.mark_seen("linkedin", "2", "skipped", "still wrong")  # reviewing it again settles it
        self.assertNotIn("2", [i["source_id"] for i in self.s.review_queue()["items"]])


class CronTests(unittest.TestCase):
    AT = datetime(2026, 11, 2, 13, 30)  # a Monday

    def test_daily_and_stepped(self):
        self.assertEqual(next_cron("0 12 * * *", self.AT), datetime(2026, 11, 3, 12, 0))
        self.assertEqual(next_cron("0 8-20/2 * * *", self.AT), datetime(2026, 11, 2, 14, 0))
        self.assertEqual(next_cron("0 8-20/2 * * *", datetime(2026, 11, 2, 20, 0)), datetime(2026, 11, 3, 8, 0))

    def test_weekdays_and_lists(self):
        self.assertEqual(next_cron("15 9 * * 1-5", datetime(2026, 11, 6, 10, 0)), datetime(2026, 11, 9, 9, 15))  # Fri -> Mon
        self.assertEqual(next_cron("0,30 * * * *", self.AT), datetime(2026, 11, 2, 14, 0))

    def test_bad_expressions(self):
        for bad in ("* * *", "61 * * * *", "0 25 * * *"):
            with self.assertRaises(ValueError):
                next_cron(bad, self.AT)


class TitleNetTests(unittest.TestCase):
    NET = ["product", "PM", "AI"]

    def test_variants_match(self):
        for t in ["VP, Products", "Product Director", "Director, Product Management", "Group PM",
                  "Head of Product (Remote)", "Sr. Product Manager - AI Platform", "AI Solutions Lead"]:
            self.assertTrue(title_matches(t, self.NET), t)

    def test_unrelated_and_word_fragments_dont(self):
        for t in ["Production Supervisor", "Airline Pilot", "Software Engineer", "Maintenance Aide"]:
            self.assertFalse(title_matches(t, self.NET), t)

    def test_multiword_terms(self):
        self.assertTrue(title_matches("Director - Product  Management", ["product management"]))
        self.assertFalse(title_matches("Product Marketing Manager", ["product management"]))


if __name__ == "__main__":
    unittest.main(verbosity=2)
