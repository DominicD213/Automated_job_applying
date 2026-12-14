"""Regression tests with synthetic postings and forms served only on localhost."""

import json
import os
import sqlite3
import tempfile
import threading
import unittest
from contextlib import ExitStack, closing
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import patch
from urllib.parse import parse_qs, urlsplit

from selenium import webdriver

import main


class Handler(BaseHTTPRequestHandler):
    def log_message(self, *args):
        pass

    def html(self, body):
        body = ("<!doctype html><meta charset=utf-8>" + body).encode()
        self.send_response(200)
        self.send_header("Content-Type", "text/html; charset=utf-8")
        self.send_header("Content-Length", str(len(body)))
        self.end_headers()
        self.wfile.write(body)

    def do_GET(self):
        path = urlsplit(self.path).path
        if path == "/jobs/search/":
            page = parse_qs(urlsplit(self.path).query)["start"][0]
            self.server.offsets.append(page)
            ids = [1, 2, 3, 4, 5, 1] if page == "0" else [5, 6, 7]
            self.html("<div class='jobs-search-results-list'>" + "".join(
                f"<a href='/jobs/view/{i}/'>Job {i}</a> " for i in ids) + "</div>")
        elif path == "/jobs/view/1/":
            self.html("""<button class='jobs-apply-button' onclick="dlg.showModal()">Easy Apply</button>
                <dialog id=dlg class=jobs-easy-apply-modal><form action=/sent/1 method=post>
                <div id=step><button type=button onclick="step.hidden=true;review.hidden=false">Next</button></div>
                <div hidden id=review><h2>Review your application</h2><button>Submit application</button></div>
                </form></dialog>""")
        elif path.startswith("/jobs/view/"):
            job = path.split("/")[3]
            routes = {"2": "/lever/00000000-0000-0000-0000-000000000002", "3": "/greenhouse/jobs/3", "4": "/workday/4",
                      "5": "/greenhouse/jobs/5", "6": "/greenhouse/jobs/6", "7": "/lever/00000000-0000-0000-0000-000000000007/apply"}
            target = "target=_blank" if job in {"2", "5"} else ""
            self.html(f"<a class=jobs-apply-button {target} href='{routes[job]}'>Apply</a>")
        elif path == "/lever/00000000-0000-0000-0000-000000000002":
            self.html("<a class=posting-btn-submit href='/lever/00000000-0000-0000-0000-000000000002/apply'>Apply for this job</a>")
        elif path.startswith("/lever/"):
            job = str(int(path.split("/")[2][-12:]))
            self.html(f"""<form id=application-form action=/sent/{job} method=post enctype=multipart/form-data>
                <input name=name required><input name=email type=email required>
                <input name=phone value='existing phone'><input type=file name=resume required>
                <button>Submit application</button></form>""")
        elif path.startswith("/greenhouse/"):
            job = path.split("/")[3]
            question = "<input name=custom required aria-label='Custom question'>" if job == "5" else ""
            self.html(f"""<form id=application_form action=/sent/{job} method=post>
                <input id=first_name name=first required><input id=last_name name=last required>
                <input id=email name=email required>{question}<button>Submit application</button></form>""")
        else:
            self.html("<h1>Employer careers page</h1>")

    def do_POST(self):
        job = self.path.split("/")[2]
        self.server.posts[job].append(self.rfile.read(int(self.headers["Content-Length"])))
        # One employer returns an ambiguous response to a successful HTTP POST.
        self.html("<h2>Processing</h2>" if job == "6" else "<h2>Application submitted!</h2>")


class RulesTest(unittest.TestCase):
    def test_filters_and_provider_domains(self):
        query = parse_qs(urlsplit(main.search_url("C++ engineer", "Raleigh, NC", 2)).query)
        self.assertEqual(query["keywords"], ["C++ engineer"])
        self.assertEqual(query["start"], ["50"])
        self.assertNotIn("f_AL", query)
        self.assertEqual(main.provider("https://jobs.eu.lever.co/employer/role"), "Lever")
        self.assertIsNone(main.provider("https://jobs.lever.co.example.org/role"))
        self.assertIsNone(main.provider("http://jobs.lever.co/employer/role"))

    def test_job_board_index_is_not_an_application(self):
        self.assertIsNone(main.posting_id("https://jobs.lever.co/company", "Lever"))
        self.assertIsNone(main.posting_id("https://job-boards.greenhouse.io/company", "Greenhouse"))
        self.assertEqual(main.posting_id("https://boards.greenhouse.io/embed/job_app?token=12", "Greenhouse"), "12")

    def test_crash_or_second_process_cannot_resubmit(self):
        with tempfile.TemporaryDirectory() as tmp:
            path = Path(tmp) / "history.sqlite3"
            with closing(sqlite3.connect(path)) as first, closing(sqlite3.connect(path)) as second:
                main.history(first)
                self.assertTrue(main.reserve(first, "10", "job-url"))
                self.assertFalse(main.reserve(second, "10", "job-url"))
                main.record(first, "10", "skipped", "job-url")
                self.assertTrue(main.reserve(second, "10", "job-url"))
                main.record(second, "10", "submitted", "job-url")
                self.assertFalse(main.reserve(first, "10", "job-url"))


class BrowserTest(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        stack = ExitStack()
        cls.addClassCleanup(stack.close)
        cls.server = ThreadingHTTPServer(("127.0.0.1", 0), Handler)
        stack.callback(cls.server.server_close)
        thread = threading.Thread(target=cls.server.serve_forever, daemon=True)
        thread.start()
        stack.callback(cls.server.shutdown)
        cls.origin = f"http://127.0.0.1:{cls.server.server_port}"
        opts = webdriver.ChromeOptions()
        opts.add_argument("--headless=new")
        if os.getenv("CHROME_BINARY"):
            opts.binary_location = os.environ["CHROME_BINARY"]
        cls.driver = stack.enter_context(webdriver.Chrome(options=opts))

    def setUp(self):
        self.server.posts = {str(i): [] for i in range(1, 8)}
        self.server.offsets = []
        self.db = sqlite3.connect(":memory:")
        self.addCleanup(self.db.close)
        main.history(self.db)
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        resume = Path(tmp.name) / "resume.txt"
        resume.write_text("SYNTHETIC RESUME")
        profile = resume.with_name("profile.json")
        profile.write_text(json.dumps(dict(first_name="Test", last_name="Person", email="test@example.org",
                                           phone="new phone", resume=resume.name)))
        self.options = SimpleNamespace(profile_data=main.read_profile(profile), assist=False, review=False,
                                       pages=2, keywords="Engineer", location="Raleigh")
        def local_provider(url):
            path = urlsplit(url).path
            return {"lever": "Lever", "greenhouse": "Greenhouse"}.get(path.split("/")[1])
        for mock in (patch.object(main, "LINKEDIN", self.origin),
                     patch.object(main, "linkedin_url", side_effect=lambda url: urlsplit(url).path.startswith("/jobs/")),
                     patch.object(main, "provider", side_effect=local_provider),
                     patch.object(main, "sign_in")):
            mock.start()
            self.addCleanup(mock.stop)

    def test_both_tabs_pagination_forms_history_and_ambiguous_receipt(self):
        # Compress the receipt timeout only for the deliberate missing-receipt fixture.
        real_wait = main.wait
        def quick_wait(driver, condition, seconds=8):
            return real_wait(driver, condition, 1 if seconds == 12 else seconds)
        with patch.object(main, "wait", side_effect=quick_wait):
            main.run(self.driver, self.db, self.options)
            main.run(self.driver, self.db, self.options)
        self.assertEqual(self.server.offsets, ["0", "25", "0", "25"])
        self.assertEqual(len(self.driver.window_handles), 1)
        self.assertEqual(dict(self.db.execute("SELECT job_id,status FROM jobs")),
                         {"1": "submitted", "2": "submitted", "3": "submitted", "4": "skipped",
                          "5": "skipped", "6": "unconfirmed", "7": "submitted"})
        self.assertEqual({k: len(v) for k, v in self.server.posts.items()},
                         {"1": 1, "2": 1, "3": 1, "4": 0, "5": 0, "6": 1, "7": 1})
        for value in (b"SYNTHETIC RESUME", b"existing phone", b"test@example.org", b"Test Person"):
            self.assertIn(value, self.server.posts["2"][0])
        self.assertIn(b"first=Test&last=Person", self.server.posts["3"][0])

    def test_review_and_employer_handoff(self):
        self.options.review = self.options.assist = True
        for job in ("2", "4"):
            with main.job_tab(self.driver), patch("builtins.input", return_value="s") as prompt:
                self.assertEqual(main.apply_job(self.driver, self.db, job, self.options), "skipped")
                prompt.assert_called_once()
        self.assertFalse(any(self.server.posts.values()))
