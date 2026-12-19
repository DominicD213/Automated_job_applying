import unittest
from types import SimpleNamespace
from company_sites import Job, board_jobs, identity, location_matches, parse_board, platform, ranked_jobs, title_matches

OPTIONS = SimpleNamespace(keywords=None, location="North Carolina", no_remote=False,
                          min_base=110000, preferred_base=140000, target_comp=200000, max_travel=75)

class CompanySiteTests(unittest.TestCase):
    def test_greenhouse_identity(self):
        self.assertEqual(identity("https://job-boards.greenhouse.io/verkada/jobs/123?gh_src=abc"),
                         identity("https://boards.greenhouse.io/verkada/jobs/123#app"))
    def test_lever_identity(self):
        root = "https://jobs.lever.co/palantir/12345678-1234-1234-1234-123456789abc"
        self.assertEqual(identity(root), identity(root + "/apply?utm_source=linkedin"))
    def test_workday_identity(self):
        root = "https://example.wd5.myworkdayjobs.com/en-US/Careers/job/Raleigh/Engineer_R123"
        self.assertEqual(identity(root), identity(root + "/apply"))
        self.assertEqual(platform(root), "Workday")
    def test_preserve_requisition_query(self):
        self.assertNotEqual(identity("https://example.com/job?id=1"), identity("https://example.com/job?id=2"))
    def test_invalid_url(self):
        self.assertIsNone(identity("http://example.com/job"))
        self.assertIsNone(identity("https://user:pass@example.com/job"))
    def test_board_validation(self):
        with self.assertRaises(ValueError):
            parse_board("greenhouse:../bad")
    def test_title(self):
        for title in ("Senior Solutions Engineer", "Solution Engineer II", "Field Solutions Engineer",
                      "ENTERPRISE SOLUTION ENGINEER - EAST", "Technical Solutions Engineer, AI"):
            self.assertTrue(title_matches(title), title)
        for title in ("Senior Pre-Sales Engineer", "Mission Engineer II", "Sales Engineer",
                      "Solutions Architect", "Forward Deployed Engineer", "Solutions Engineering Manager",
                      "Solutions Engineer Manager", "Customer Engineer", "Systems Engineer",
                      "Solutions Engineering Intern", "Solutions Consultant", "Accountant", "", None):
            self.assertFalse(title_matches(title), title)
        self.assertTrue(title_matches("Senior Pre-Sales Engineer", "Pre-Sales Engineer"))

    def test_only_title_matters_for_board_discovery(self):
        rows = {"jobs": [{"title":title, "content":"Work closely with a Solutions Engineer.",
                          "location":{"name":"Raleigh, NC"},
                          "absolute_url":f"https://job-boards.greenhouse.io/example/jobs/{i}"}
                         for i, title in enumerate(["Solutions Architect", "Solution Engineer",
                                                    "Sales Engineer", "Senior Solutions Engineer"])]}
        jobs = ranked_jobs(["greenhouse:example"], OPTIONS, lambda url: rows)
        self.assertEqual([job.title for _,job,_ in jobs], ["Solution Engineer", "Senior Solutions Engineer"])
    def test_location(self):
        self.assertTrue(location_matches(Job("SE","A","Raleigh, NC",""), "North Carolina", False))
        self.assertFalse(location_matches(Job("SE","A","Remote - Germany","",remote=True), "North Carolina", True))
        self.assertTrue(location_matches(Job("SE","A","Remote - United States","",remote=True), "North Carolina", True))
        self.assertFalse(location_matches(Job("SE","A","Remote - United States","",remote=True), "North Carolina", False))
    def test_greenhouse_feed(self):
        rows = {"jobs":[{"title":"Solutions Engineer","location":{"name":"Raleigh, NC"},
                         "absolute_url":"https://job-boards.greenhouse.io/verkada/jobs/123",
                         "content":"&lt;p&gt;Base salary: $150k - $170k&lt;/p&gt;"}]}
        jobs = ranked_jobs(["greenhouse:verkada"], OPTIONS, lambda url: rows)
        self.assertEqual(len(jobs), 1)
        self.assertGreaterEqual(jobs[0][0], 4)
    def test_lever_feed(self):
        rows = [{"text":"Solutions Engineer","categories":{"location":"Raleigh, NC","commitment":"Full-time"},
                 "hostedUrl":"https://jobs.lever.co/palantir/12345678-1234-1234-1234-123456789abc"}]
        self.assertEqual(len(list(board_jobs("lever:palantir", lambda url: rows))), 1)
    def test_ashby_feed(self):
        rows = {"jobs":[{"title":"Solutions Engineer","location":"Remote - United States","isRemote":True,
                         "jobUrl":"https://jobs.ashbyhq.com/example/12345678-1234-1234-1234-123456789abc",
                         "employmentType":"FullTime","descriptionPlain":"Base salary: $80k - $100k"}]}
        self.assertEqual(ranked_jobs(["ashby:example"], OPTIONS, lambda url: rows), [])
    def test_unlisted_ashby(self):
        self.assertEqual(list(board_jobs("ashby:example", lambda url: {"jobs":[{"isListed":False}]})), [])

if __name__ == "__main__":
    unittest.main()
