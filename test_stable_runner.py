import tempfile
import unittest
import sqlite3
from pathlib import Path
from types import SimpleNamespace
from company_sites import Job, board_jobs
from cover_letters import make_letter, save_letter, resume_lines, is_letter_field
from main import incomplete, history, review_employer, skip_reason
from unittest.mock import patch, Mock
from autonomous import ensure_queue

class StableRunnerTests(unittest.TestCase):
    def test_letter_uses_resume_evidence(self):
        job = Job("Solutions Engineer", "Example", "Raleigh", "https://example.com/job/1",
                  "Customer networking and technical integration")
        lines = ["Installed networking systems for customer deployments.",
                 "Developed Python software for robotics integration.",
                 "Invented unrelated statement which is not an experience bullet."]
        text = make_letter(job, {"first_name":"Test","last_name":"Applicant"}, lines)
        self.assertIn("Solutions Engineer position at Example", text)
        self.assertIn(lines[0], text)
        self.assertNotIn(lines[2], text)
        self.assertNotIn("salary", text)
        with tempfile.TemporaryDirectory() as d:
            for ext in ("txt","docx","pdf"):
                path = save_letter(d, job, text, ext)
                self.assertTrue(path.exists())
                self.assertGreater(path.stat().st_size, 0)
            self.assertTrue(any("Solutions Engineer" in line for line in resume_lines(save_letter(d, job, text, "docx"))))

    def test_letter_field(self):
        self.assertTrue(is_letter_field("Cover Letter (required)"))
        self.assertTrue(is_letter_field("Upload cover letter"))
        self.assertFalse(is_letter_field("Why do you want this job?"))
        self.assertFalse(is_letter_field("Resume"))

    def test_skip_keeps_reason(self):
        with sqlite3.connect(":memory:") as db:
            history(db)
            ensure_queue(db)
            result = incomplete(db,"key","https://example.com/job","Missing answer",SimpleNamespace(skip_incomplete=True))
            self.assertEqual(result,"skipped incomplete")
            self.assertEqual(db.execute("SELECT reason FROM application_skips WHERE job_id='key'").fetchone()[0],"Missing answer")
            self.assertEqual(db.execute("SELECT count(*) FROM employer_review").fetchone()[0],0)

    def test_unconfirmed_not_overwritten(self):
        with sqlite3.connect(":memory:") as db:
            history(db)
            ensure_queue(db)
            from main import record
            record(db,"key","unconfirmed","https://example.com/job")
            self.assertEqual(incomplete(db,"key","https://example.com/job","Browser error",SimpleNamespace(skip_incomplete=True)),"unconfirmed")

    def test_review_skip_checks_form_before_prompt(self):
        url = "https://job-boards.greenhouse.io/example/jobs/123"
        driver = Mock(current_url=url)
        options = SimpleNamespace(skip_incomplete=True, assist=False, review=True, profile_data={"email": "test@example.test"})
        with sqlite3.connect(":memory:") as db:
            history(db)
            with patch("main.locate_application", return_value=(Mock(), "")) as locate, \
                 patch("main.preview_required", return_value=[]) as preview, \
                 patch("builtins.input", return_value="s") as prompt:
                self.assertEqual(review_employer(driver, db, "linkedin-123", options), "skipped")
                locate.assert_called_once()
                preview.assert_called_once()
                prompt.assert_called_once()

    def test_review_skip_records_missing_required_answer(self):
        url = "https://job-boards.greenhouse.io/example/jobs/123"
        driver = Mock(current_url=url)
        options = SimpleNamespace(skip_incomplete=True, assist=False, review=True, profile_data={"email": "test@example.test"})
        with sqlite3.connect(":memory:") as db:
            history(db)
            with patch("main.locate_application", return_value=(Mock(), "")), \
                 patch("main.preview_required", return_value=["Work authorization"]), \
                 patch("builtins.input") as prompt:
                status = review_employer(driver, db, "linkedin-123", options)
                self.assertEqual(status, "skipped incomplete")
                self.assertIn("Work authorization", skip_reason(db, "linkedin-123", status))
                prompt.assert_not_called()

    def test_bad_listing_does_not_stop_board(self):
        data = {"jobs":[{}, {"title":"Solutions Engineer","location":{"name":"Raleigh, NC"},
                             "absolute_url":"https://job-boards.greenhouse.io/example/jobs/123"}]}
        jobs = list(board_jobs("greenhouse:example",lambda _:data))
        self.assertEqual(len(jobs),1)

if __name__ == "__main__":
    unittest.main()
