import tempfile
import unittest
import sqlite3
from pathlib import Path
from types import SimpleNamespace
from company_sites import Job, board_jobs
from cover_letters import make_letter, save_letter, resume_lines, is_letter_field
from main import incomplete, history, review_employer, skip_reason, sign_in, same_search, open_linkedin_search, start_browser, chrome_options
from selenium.common.exceptions import TimeoutException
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

    def test_manual_skip_persists_for_linkedin_and_employer(self):
        from main import manually_skipped
        url = "https://job-boards.greenhouse.io/example/jobs/123"
        driver = Mock(current_url=url)
        options = SimpleNamespace(skip_incomplete=False, assist=True, review=True, profile_data={})
        with tempfile.TemporaryDirectory() as tmp:
            path = Path(tmp) / "history.sqlite3"
            with sqlite3.connect(path) as db:
                history(db)
                ensure_queue(db)
                from autonomous import enqueue
                enqueue(db, "greenhouse:123", url, "Old queued form")
                with patch("builtins.input", return_value="skip"):
                    self.assertEqual(review_employer(driver, db, "linkedin-123", options), "skipped")
                self.assertTrue(manually_skipped(db, "linkedin-123"))
                self.assertTrue(manually_skipped(db, "other-linkedin-id", url + "?source=LinkedIn"))
                self.assertEqual(skip_reason(db, "linkedin-123", "skipped"), "Explicitly skipped by applicant")
                self.assertEqual(db.execute("SELECT count(*) FROM employer_review").fetchone()[0], 0)
            with sqlite3.connect(path) as db:
                history(db)
                with patch("builtins.input") as prompt:
                    self.assertEqual(review_employer(driver, db, "other-linkedin-id", options), "skipped")
                    prompt.assert_not_called()
                options.retry_skipped = True
                with patch("builtins.input", return_value="s") as prompt:
                    self.assertEqual(review_employer(driver, db, "other-linkedin-id", options), "skipped")
                    prompt.assert_called_once()

    def test_automatic_failure_is_not_a_manual_skip(self):
        from main import manually_skipped
        with sqlite3.connect(":memory:") as db:
            history(db)
            ensure_queue(db)
            incomplete(db, "key", "https://example.com/job", "Missing answer",
                       SimpleNamespace(skip_incomplete=True))
            self.assertFalse(manually_skipped(db, "key"))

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

    def test_assisted_prefill_leaves_incomplete_form_open(self):
        url = "https://job-boards.greenhouse.io/example/jobs/123"
        driver = Mock(current_url=url)
        form = Mock()
        options = SimpleNamespace(skip_incomplete=False, assist=True, review=True, prefill_review=True,
                                  profile_data={"email": "test@example.test"}, approved_answers={})
        with sqlite3.connect(":memory:") as db:
            history(db)
            with patch("main.fill_open_employer_step") as fill, \
                 patch("main.locate_application") as locate, \
                 patch("builtins.input", side_effect=["f", "f", "s"]) as prompt:
                self.assertEqual(review_employer(driver, db, "linkedin-123", options), "skipped")
                self.assertEqual(fill.call_count, 3)
                locate.assert_not_called()
                driver.get.assert_not_called()
                driver.refresh.assert_not_called()
                self.assertEqual(prompt.call_count, 3)

    def test_assisted_prefill_keeps_unsupported_employer_open(self):
        url = "https://example.com/careers/123"
        driver = Mock(current_url=url)
        options = SimpleNamespace(skip_incomplete=False, assist=True, review=True, prefill_review=True,
                                  profile_data={"email": "test@example.test"})
        with sqlite3.connect(":memory:") as db:
            history(db)
            with patch("main.fill_open_employer_step", return_value=0) as fill, \
                 patch("main.locate_application") as locate, \
                 patch("builtins.input", return_value="s") as prompt:
                self.assertEqual(review_employer(driver, db, "linkedin-123", options), "skipped")
                fill.assert_called_once()
                locate.assert_not_called()
                prompt.assert_called_once()

    def test_current_step_autofill_does_not_open_apply(self):
        from main import fill_open_employer_step
        url = "https://job-boards.greenhouse.io/example/jobs/123"
        driver = Mock(current_url=url)
        options = SimpleNamespace(profile_data={"email": "test@example.test"})
        with patch("main.challenge", return_value=False), \
             patch("main.wait", side_effect=TimeoutException()), \
             patch("main.fill_current_step", return_value=1) as fill, \
             patch("main.employer_form") as employer, \
             patch("main.click_apply") as click:
            self.assertEqual(fill_open_employer_step(driver, options), 1)
            fill.assert_called_once()
            employer.assert_not_called()
            click.assert_not_called()
            driver.get.assert_not_called()
            driver.refresh.assert_not_called()

    def test_current_step_uses_existing_form(self):
        from main import fill_open_employer_step
        driver = Mock(current_url="https://job-boards.greenhouse.io/example/jobs/123")
        driver.find_elements.return_value = []
        options = SimpleNamespace(profile_data={"email": "test@example.test"})
        form = Mock()
        with patch("main.challenge", return_value=False), \
             patch("main.form_candidates", return_value=[form]), \
             patch("main.assisted_prefill", return_value=2) as fill, \
             patch("main.locate_application") as locate:
            self.assertEqual(fill_open_employer_step(driver, options), 2)
            fill.assert_called_once_with(driver, form, options, None)
            locate.assert_not_called()
            driver.get.assert_not_called()

    def test_verification_appearing_during_load_stops_prefill(self):
        from main import fill_open_employer_step
        driver = Mock(current_url="https://job-boards.greenhouse.io/example/jobs/123")
        options = SimpleNamespace(profile_data={"email": "test@example.test"})
        with patch("main.challenge", side_effect=[False, True]), \
             patch("main.wait", return_value=[Mock()]), \
             patch("main.assisted_prefill") as fill, patch("main.fill_current_step") as fallback:
            self.assertEqual(fill_open_employer_step(driver, options), 0)
            fill.assert_not_called()
            fallback.assert_not_called()

    def test_replaced_form_must_settle_before_any_input(self):
        from main import wait_for_review_forms
        from selenium.common.exceptions import StaleElementReferenceException
        first, final = Mock(), Mock()
        with patch("main.review_forms", side_effect=[[first], StaleElementReferenceException(), [final], [final]]):
            self.assertEqual(wait_for_review_forms(Mock()), [final])

    def test_unstable_form_does_not_fall_back_to_whole_page(self):
        from main import fill_open_employer_step
        driver = Mock(current_url="https://job-boards.greenhouse.io/example/jobs/123")
        options = SimpleNamespace(profile_data={"email": "test@example.test"})
        def timeout(browser, check, seconds):
            self.assertFalse(check(browser))
            raise TimeoutException()
        with patch("main.challenge", return_value=False), patch("main.review_forms", return_value=[Mock()]), \
             patch("main.wait", side_effect=timeout), patch("main.fill_current_step") as fallback:
            self.assertEqual(fill_open_employer_step(driver, options), 0)
            fallback.assert_not_called()

    def test_failed_letter_still_prompts_questions(self):
        from main import assisted_prefill
        options = SimpleNamespace(profile_data={"resume": "resume.docx"}, approved_answers={},
                                  answers=None, cover_letters=True, learn_answers=True)
        with patch("main.fill_current_step", return_value=2), \
             patch("main.fill_answers", return_value=0), \
             patch("main.fill_cover_letter", side_effect=ValueError("No evidence")), \
             patch("main.learn_current_answers", return_value=1) as learn, \
             patch("main.remaining_required", return_value=["Consent"]) as remaining:
            self.assertEqual(assisted_prefill(Mock(), Mock(), options, Mock(description="Test")), 3)
            learn.assert_called_once()
            remaining.assert_called_once()

    def test_contact_pass_reacquires_replaced_controls(self):
        from company_sites import fill_current_step
        first, replaced, current = Mock(), Mock(), Mock()
        first.get_property.return_value = current.get_property.return_value = ""
        driver = Mock()
        driver.execute_script.side_effect = [
            [("first_name", first), ("email", replaced)], [("email", current)], []]
        profile = {"first_name": "Test", "email": "test@example.test"}
        self.assertEqual(fill_current_step(driver, profile, root=Mock()), 2)
        first.send_keys.assert_called_once_with("Test")
        replaced.send_keys.assert_not_called()
        current.send_keys.assert_called_once_with("test@example.test")

    def test_chrome_startup_uses_dedicated_profile(self):
        with tempfile.TemporaryDirectory() as tmp:
            profile = Path(tmp) / "chrome"
            chrome = chrome_options(profile)
            self.assertIn(f"--user-data-dir={profile}", chrome.arguments)
            self.assertIn("--no-first-run", chrome.arguments)
            self.assertEqual(chrome.page_load_strategy, "eager")
            self.assertEqual(chrome.experimental_options["prefs"]["session.restore_on_startup"], 5)
            fake = Mock()
            with patch("main.HOME", Path(tmp)), patch("main.webdriver.Chrome", return_value=fake) as create:
                with start_browser(profile) as driver:
                    self.assertIs(driver, fake)
                    fake.set_page_load_timeout.assert_called_once_with(45)
                create.assert_called_once()
                fake.quit.assert_called_once()

    def test_missing_manual_driver_fails_before_browser(self):
        with tempfile.TemporaryDirectory() as tmp:
            with patch("main.webdriver.Chrome") as create:
                with self.assertRaises(ValueError):
                    with start_browser(Path(tmp) / "chrome", Path(tmp) / "missing.exe"):
                        pass
                create.assert_not_called()

    def test_workday_resume_route_is_narrow(self):
        from company_sites import workday_resume_step
        url = "https://litera.wd12.myworkdayjobs.com/en-US/Litera_Careers/job/Raleigh-NC/Role_R-501404/apply/autofillWithResume?source=LinkedIn"
        self.assertTrue(workday_resume_step(url))
        self.assertFalse(workday_resume_step(url.replace("autofillWithResume", "myInformation")))
        self.assertFalse(workday_resume_step(url.replace("litera.wd12.myworkdayjobs.com", "example.com")))

    def test_saved_session_opens_search_once(self):
        target = "https://www.linkedin.com/jobs/search/?keywords=Engineer&start=0"
        driver = Mock(current_url=target)
        driver.get_cookie.return_value = {"name": "li_at"}
        self.assertTrue(sign_in(driver, target))
        driver.get.assert_called_once_with(target)
        self.assertTrue(same_search(target + "&tracking=example", target))
        self.assertFalse(same_search(target.replace("start=0", "start=25"), target))

    def test_search_timeout_restores_normal_timeout(self):
        target = "https://www.linkedin.com/jobs/search/?keywords=Engineer"
        driver = Mock(current_url=target)
        driver.get.side_effect = TimeoutException()
        open_linkedin_search(driver, target)
        driver.execute_script.assert_called_once_with("window.stop()")
        self.assertEqual([c.args for c in driver.set_page_load_timeout.call_args_list], [(25,), (45,)])

    def test_repeated_search_page_stops_pagination(self):
        from main import run
        target = "https://www.linkedin.com/jobs/search/?keywords=Engineer"
        driver = Mock(current_url=target)
        options = SimpleNamespace(keywords="Engineer", location="North Carolina", career_fit=False,
                                  no_remote=True, easy_apply_only=False, pages=8, search_check=True)
        with sqlite3.connect(":memory:") as db:
            history(db)
            with patch("main.sign_in", return_value=True), \
                 patch("main.same_search", return_value=True), \
                 patch("main.open_linkedin_search") as nav, \
                 patch("main.collect_page", side_effect=[["10", "11"], ["11", "10"]]) as collect, \
                 patch("main.apply_job") as apply:
                run(driver, db, options)
                self.assertEqual(collect.call_count, 2)
                nav.assert_called_once()
                apply.assert_not_called()

    def test_skip_batch_uses_one_worker_and_one_search_load(self):
        from main import run
        from contextlib import nullcontext
        target = "https://www.linkedin.com/jobs/search/?keywords=Engineer"
        driver = Mock(current_url=target)
        options = SimpleNamespace(keywords="Engineer", location="North Carolina", career_fit=False,
                                  no_remote=True, easy_apply_only=False, pages=1, reporter=Mock())
        with sqlite3.connect(":memory:") as db:
            history(db)
            with patch("main.sign_in", return_value=True), \
                 patch("main.same_search", return_value=True), \
                 patch("main.open_linkedin_search") as nav, \
                 patch("main.collect_page", return_value=["10","11","12"]), \
                 patch("main.application_batch", side_effect=lambda d:nullcontext()) as batch, \
                 patch("main.next_application", side_effect=lambda d:nullcontext()) as step, \
                 patch("main.apply_job", return_value="skipped") as apply:
                run(driver, db, options)
                batch.assert_called_once_with(driver)
                self.assertEqual(step.call_count,3)
                self.assertEqual([c.args[2] for c in apply.call_args_list],["10","11","12"])
                nav.assert_not_called()

    def test_bad_listing_does_not_stop_board(self):
        data = {"jobs":[{}, {"title":"Solutions Engineer","location":{"name":"Raleigh, NC"},
                             "absolute_url":"https://job-boards.greenhouse.io/example/jobs/123"}]}
        jobs = list(board_jobs("greenhouse:example",lambda _:data))
        self.assertEqual(len(jobs),1)

if __name__ == "__main__":
    unittest.main()
