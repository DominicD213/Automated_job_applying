import sqlite3
import tempfile
import unittest
from pathlib import Path
from application_report import fit_assessment, pay_summary, RunReport, rows_for, render_report
from main import history, record

class ReportTests(unittest.TestCase):
    def test_strong_overlap(self):
        resume = "Python, React, AWS, Linux; deployed enterprise systems"
        description = "Requirements:\nPython, React, AWS, Linux.\nBenefits:\nKubernetes training"
        result = fit_assessment(resume, description)
        self.assertEqual(result["score"],100)
        self.assertEqual(result["rating"],"Strong overlap")
        self.assertNotIn("Containers / Kubernetes",result["gaps"])

    def test_stretch_and_requirements(self):
        result = fit_assessment("Python", "Python, AWS, Azure, SQL, Linux; Bachelor's degree; 7+ years experience")
        self.assertEqual(result["score"],20)
        self.assertIn("AWS",result["gaps"])
        self.assertTrue(any("degree" in x for x in result["checks"]))
        self.assertTrue(any("7+" in x for x in result["checks"]))

    def test_unknown_is_not_zero(self):
        self.assertIsNone(fit_assessment("Python","Python")["score"])
        self.assertIsNone(fit_assessment("","Python and AWS")["score"])

    def test_pay(self):
        self.assertEqual(pay_summary("", "Base salary: $110k - $150k"),"Base: $110,000–$150,000")

    def test_run_reports_and_html_safety(self):
        with tempfile.TemporaryDirectory() as directory, sqlite3.connect(":memory:") as db:
            history(db)
            resume = Path(directory)/"resume.txt"
            resume.write_text("Python, React, AWS",encoding="utf-8")
            report = RunReport(db,{"resume":str(resume)})
            report.start("1","https://example.test/job/1","LinkedIn")
            report.details("1", title="<script>alert(1)</script>", company="Example", description="Python, React, AWS")
            report.finish("1","reported submitted")
            report.start("2","https://example.test/job/2","Greenhouse",description="Python, SQL, Linux")
            report.finish("2","skipped incomplete","Missing required answer")
            report.start("3","https://example.test/job/3","Greenhouse")
            record(db,"3","unconfirmed","https://example.test/job/3")
            report.close()
            rows=rows_for(db,report.id)
            self.assertEqual({r["outcome"] for r in rows},{"reported submitted","skipped incomplete","unconfirmed"})
            path=render_report(db,directory,report.id)
            text=path.read_text(encoding="utf-8")
            self.assertIn("&lt;script&gt;",text)
            self.assertNotIn("<script>alert(1)</script>",text)
            self.assertIn("100% skill coverage",text)
            self.assertIn("Missing required answer",text)
            self.assertTrue((Path(directory)/"latest.html").exists())

if __name__ == "__main__":
    unittest.main()
