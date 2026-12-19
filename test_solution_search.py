import sqlite3
import tempfile
import unittest
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import Mock, patch

import main
from application_report import RunReport, rows_for
from career_filters import Posting, QUERIES
from company_sites import Job


class SolutionSearchTests(unittest.TestCase):
    def setUp(self):
        self.db = sqlite3.connect(":memory:")
        self.addCleanup(self.db.close)
        main.history(self.db)
        self.report = RunReport(self.db, {})
        self.options = SimpleNamespace(career_fit=True, keywords=None, list_only=False,
                                       min_base=110000, preferred_base=140000, target_comp=200000,
                                       max_travel=75, reporter=self.report, easy_apply_only=False)
        self.driver = Mock(current_url="https://www.linkedin.com/jobs/view/123/", title="LinkedIn")

    def inspect(self, title):
        details = dict(title=title, company="Example", location="Raleigh", description="")
        with patch("main.public_posting_details", return_value=details), \
             patch("main.posting_details", return_value=Posting(description="Partner with a Solutions Engineer.")):
            return main.apply_job(self.driver, self.db, "123", self.options)

    def test_query_and_title_check_before_any_apply_action(self):
        self.assertEqual(QUERIES, ['"Solutions Engineer" OR "Solution Engineer"'])
        with patch("main.search_apply") as discover:
            self.assertEqual(self.inspect("Sales Engineer"), "filtered by title")
            self.assertEqual(self.inspect(""), "title unavailable")
            discover.assert_not_called()
        self.assertEqual(rows_for(self.db, self.report.id), [])
        self.assertEqual(self.db.execute("SELECT count(*) FROM jobs").fetchone()[0], 0)

    def test_list_only_handles_tab_title_and_never_clicks_apply(self):
        self.options.list_only = True
        self.driver.title = "(2) Enterprise Solution Engineer | Example | LinkedIn"
        with patch("main.search_apply") as discover:
            self.assertEqual(self.inspect(""), "listed")
            discover.assert_not_called()
        self.assertEqual(rows_for(self.db, self.report.id)[0]["title"], "Enterprise Solution Engineer")
        self.assertEqual(self.db.execute("SELECT count(*) FROM jobs").fetchone()[0], 0)

    def test_matched_title_still_reaches_existing_application_flow(self):
        with patch("main.search_apply", return_value=("applied", None)) as discover:
            self.assertEqual(self.inspect("Senior Solutions Engineer"), "already applied")
            discover.assert_called_once()

    def test_company_only_listing_generates_report_without_browser_or_history_entries(self):
        job = Job("Solution Engineer", "Example", "NC", "https://job-boards.greenhouse.io/example/jobs/123")
        with tempfile.TemporaryDirectory() as tmp, patch("main.HOME", Path(tmp)), \
             patch("sys.argv", ["main.py", "--list-only", "--company-only", "--no-remote"]), \
             patch("main.ranked_jobs", return_value=[(2, job, [])]), \
             patch("main.start_browser") as browser, patch("main.review_employer") as review:
            main.main()
            browser.assert_not_called()
            review.assert_not_called()
            report = (Path(tmp) / "reports" / "latest.html").read_text(encoding="utf-8")
            self.assertIn("Solution Engineer", report)
            self.assertIn(job.url, report)
            with sqlite3.connect(Path(tmp) / "history.sqlite3") as db:
                self.assertEqual(db.execute("SELECT count(*) FROM jobs").fetchone()[0], 0)

    def test_no_application_modes_in_list_only(self):
        for arg in ("--auto-apply", "--submit-approved", "--prefill-review", "--unattended"):
            with patch("sys.argv", ["main.py", "--list-only", arg]), patch("sys.stderr"), \
                 self.assertRaises(SystemExit) as exc:
                main.main()
            self.assertEqual(exc.exception.code, 2)
