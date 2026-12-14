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

if __name__ == "__main__":
    unittest.main()
