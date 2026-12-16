import json
import tempfile
import unittest
from pathlib import Path
from unittest.mock import Mock
from navigation_debug import NavigationDebug, safe_page


class NavigationTests(unittest.TestCase):
    def test_redaction(self):
        self.assertEqual(safe_page("https://example.com/private/john?email=x@example.com#token"), "example.com")
        self.assertEqual(safe_page("https://www.linkedin.com/jobs/search/?keywords=private&start=25"), "www.linkedin.com/jobs/search offset=25")
        self.assertEqual(safe_page("file:///Users/private/resume.docx"), "file:<redacted>")

    def test_dedup_and_frame_exclusion(self):
        with tempfile.TemporaryDirectory() as tmp:
            driver = Mock()
            driver.get_log.return_value = []
            driver.execute_script.return_value = None
            debug = NavigationDebug(driver, Path(tmp) / "log.txt")
            def event(loader, parent=None):
                f = {"id": "frame", "loaderId": loader, "url": "https://example.com/private?email=secret"}
                if parent:
                    f["parentId"] = parent
                return {"message": json.dumps({"webview":"tab","message":{"method":"Page.frameNavigated","params":{"frame":f}}})}
            try:
                debug.consume([event("a"), event("a"), event("b","parent"), event("c")])
                self.assertEqual(debug.counters["DOCUMENT_LOAD"], 2)
                self.assertEqual(debug.counters["SAME_URL_DOCUMENT"], 1)
                self.assertEqual(debug.counters["CONFIRMED_RELOAD"], 0)
            finally:
                debug.finish()
            log = (Path(tmp) / "log.txt").read_text()
            self.assertNotIn("secret", log)
            self.assertNotIn("/private", log)
            self.assertIn("SUMMARY", log)

    def test_timing_reload_count_once(self):
        with tempfile.TemporaryDirectory() as tmp:
            driver=Mock()
            driver.get_log.return_value=[]
            driver.current_window_handle="tab"
            driver.execute_script.return_value={"origin":1,"type":"reload","url":"https://example.com"}
            debug=NavigationDebug(driver,Path(tmp)/"log.txt")
            try:
                debug.sample()
                self.assertEqual(debug.counters["CONFIRMED_RELOAD"],1)
                driver.execute_script.return_value={"origin":2,"type":"navigate","url":"https://example.com"}
                debug.sample()
                self.assertEqual(debug.counters["CONFIRMED_RELOAD"],1)
            finally:
                debug.finish()
