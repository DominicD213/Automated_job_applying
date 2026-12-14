import unittest
from apply_discovery import classify, discover

class ApplyDiscoveryTests(unittest.TestCase):
    def test_alternate_labels(self):
        for label in ("Apply now", "Start your application", "Apply for this position", "Apply on company website"):
            self.assertEqual(classify([label]), "external")
        self.assertEqual(classify(["Easy Apply to Example"]), "Easy Apply")

    def test_reject_non_application_controls(self):
        for label in ("Submit application", "Save", "Already applied", "Apply filters", "Withdraw application"):
            self.assertIsNone(classify([label], True, False))

    def test_explicit_external_link(self):
        self.assertEqual(classify([], True, True), "external")
        self.assertIsNone(classify([], False, True))

    def test_ambiguous_candidates(self):
        class Browser:
            def execute_script(self, *args):
                return [
                    dict(element=1, labels=["Apply now"], explicit=False, href="", primary=False),
                    dict(element=2, labels=["Apply now"], explicit=False, href="", primary=False),
                ]
        self.assertIsNone(discover(Browser()))

    def test_external_link_job_id(self):
        class Browser:
            def execute_script(self, *args):
                return [
                    dict(element=1, labels=["Apply"], explicit=True, href="https://www.linkedin.com/jobs/view/externalApply/999", primary=True),
                    dict(element=2, labels=["Apply"], explicit=True, href="https://www.linkedin.com/jobs/view/externalApply/123", primary=True),
                ]
        self.assertEqual(discover(Browser(), linkedin=True, expected_job="123"), ("external", 2))

    def test_more_reliable_external_control_wins(self):
        class Browser:
            def execute_script(self, *args):
                return [
                    dict(element=1, labels=["Apply"], explicit=True, href="https://example.com/job", primary=True),
                    dict(element=2, labels=["Easy Apply for Example"], explicit=False, href="", primary=False),
                ]
        self.assertEqual(discover(Browser(), linkedin=True), ("external", 1))

    def test_easy_apply_supported_without_preference(self):
        class Browser:
            def execute_script(self, *args):
                return [dict(element=2, labels=["Easy Apply"], explicit=True, href="", primary=True)]
        self.assertEqual(discover(Browser(), linkedin=True), ("Easy Apply", 2))

    def test_equally_ranked_different_routes_are_ambiguous(self):
        class Browser:
            def execute_script(self, *args):
                return [
                    dict(element=1, labels=["Apply"], explicit=True, href="https://example.com/job", primary=True),
                    dict(element=2, labels=["Easy Apply"], explicit=True, href="", primary=True),
                ]
        self.assertIsNone(discover(Browser(), linkedin=True))

    def test_easy_only_excludes_external(self):
        class Browser:
            def execute_script(self, *args):
                return [dict(element=1, labels=["Apply"], explicit=True, href="https://example.com/job", primary=True)]
        self.assertIsNone(discover(Browser(), linkedin=True, easy_only=True))

    def test_easy_apply_search_filter(self):
        from main import search_url
        from urllib.parse import parse_qs, urlsplit
        url = search_url("Solutions Engineer", "North Carolina", 0, True, False, True)
        self.assertEqual(parse_qs(urlsplit(url).query)["f_AL"], ["true"])
        self.assertNotIn("f_AL", parse_qs(urlsplit(search_url("Engineer", "North Carolina", 0)).query))

    def test_more_easy_labels(self):
        for label in ("LinkedIn Easy Apply", "Easy Apply now", "Easy Apply for this job", "Apply to Example using Easy Apply"):
            self.assertEqual(classify([label]), "Easy Apply")

if __name__ == "__main__":
    unittest.main()
