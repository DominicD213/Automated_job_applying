import json
import sqlite3
import tempfile
import unittest
from pathlib import Path
from autonomous import eligible_url, normalize, load_answers, unresolved, ensure_queue, enqueue, clear_queue

class AutonomousTests(unittest.TestCase):
    def row(self, **changes):
        row = dict(label="Email address", name="email", kind="email", required=True,
                   value="person@example.test", checked=False, readonly=False, invalid=False)
        row.update(changes)
        return row
    def test_exact_normalization(self):
        self.assertEqual(normalize("Are you authorized to work? *"), "are you authorized to work")
    def test_answers(self):
        with tempfile.TemporaryDirectory() as d:
            p = Path(d) / "answers.json"
            self.assertEqual(load_answers(p), {})
            p.write_text(json.dumps({"Years of experience?": "3"}))
            self.assertEqual(load_answers(p), {"years of experience": "3"})
            p.write_text(json.dumps({"Years?": 3}))
            with self.assertRaises(ValueError):
                load_answers(p)
    def test_approved_answer_storage_and_reuse(self):
        from autonomous import save_approved_answer, reusable_question
        with tempfile.TemporaryDirectory() as d:
            path = Path(d) / "answers.json"
            answers = {}
            self.assertTrue(save_approved_answer(path, answers, "Current city*", "Raleigh"))
            self.assertEqual(load_answers(path), {"current city": "Raleigh"})
            self.assertFalse(save_approved_answer(path, answers, "I certify this application", "Yes"))
            self.assertFalse(reusable_question("Why do you want to join this company?"))
            self.assertEqual(load_answers(path), answers)

    def test_learning_requires_consent(self):
        from autonomous import learn_current_answers
        from unittest.mock import patch
        row = self.row(label="Current city", kind="text", value="")
        with tempfile.TemporaryDirectory() as d:
            path = Path(d) / "answers.json"
            answers = {}
            with patch("autonomous.fields", return_value=[row]), patch("autonomous.fill_answers", return_value=1), patch("builtins.input", side_effect=["Raleigh", "n"]):
                self.assertEqual(learn_current_answers(None, None, answers, path), 1)
                self.assertFalse(path.exists())
            with patch("autonomous.fields", return_value=[row]), patch("autonomous.fill_answers", return_value=1), patch("builtins.input", side_effect=["Raleigh", "y"]):
                self.assertEqual(learn_current_answers(None, None, answers, path), 1)
                self.assertEqual(load_answers(path), {"current city": "Raleigh"})

    def test_one_time_question_not_saved_and_sensitive_stays_manual(self):
        from autonomous import learn_current_answers, choose_index
        from unittest.mock import patch
        rows = [self.row(label="Why do you want this job?",kind="textarea",value=""),
                self.row(label="Are you legally authorized to work?",kind="text",value="")]
        with tempfile.TemporaryDirectory() as d:
            path = Path(d) / "answers.json"
            with patch("autonomous.fields", return_value=rows), patch("autonomous.fill_answers",return_value=1) as fill, patch("builtins.input",side_effect=["Customer integration"]) as ask:
                self.assertEqual(learn_current_answers(None,None,{},path),1)
                self.assertFalse(path.exists())
                ask.assert_called_once()
                fill.assert_called_once()
        self.assertEqual(choose_index("2",["No","Yes"]), "Yes")
        self.assertIsNone(choose_index("Maybe",["No","Yes"]))

    def test_followup_questions_appear_after_first_answer(self):
        from autonomous import learn_current_answers
        from unittest.mock import patch
        initial = self.row(label="Describe a project", kind="text", value="")
        second = self.row(label="Which tools did you use?", kind="text", value="")
        manual = self.row(label="Confirm CJIS clearance", kind="text", value="")
        rows = [[initial], [initial, second, manual], [initial, second, manual]]
        with patch("autonomous.fields", side_effect=rows), \
             patch("autonomous.fill_answers", return_value=1) as fill, \
             patch("builtins.input", side_effect=["Example", "Tools"]) as ask:
            self.assertEqual(learn_current_answers(None, None, {}, None), 2)
            self.assertEqual(ask.call_count, 2)
            self.assertEqual(fill.call_args.args[2], {"which tools did you use": "Tools"})

    def test_required_readonly_dropdown_is_reported_for_manual_review(self):
        from autonomous import remaining_required
        from unittest.mock import patch
        row = self.row(label="Location", kind="combobox", value="", selected="", readonly=True)
        with patch("autonomous.fields", return_value=[row]):
            self.assertEqual(remaining_required(None, None), ["Location"])

    def test_saved_answers_reacquire_fields_and_keep_legal_questions_manual(self):
        from autonomous import fill_answers
        from unittest.mock import patch, Mock
        city = self.row(label="City", kind="text", element=Mock(), value="")
        old = self.row(label="State", kind="text", element=Mock(), value="", required=False)
        new = dict(old, element=Mock())
        manual = self.row(label="Citizenship", kind="text", element=Mock(), value="")
        with patch("autonomous.fields", side_effect=[[city, old], [new, manual], [manual]]):
            saved = {"city":"Example", "state":"NC", "citizenship":"Blocked"}
            self.assertEqual(fill_answers(None, None, saved), 2)
        new["element"].send_keys.assert_called_once_with("NC")
        old["element"].send_keys.assert_not_called()
        manual["element"].send_keys.assert_not_called()

    def test_identity(self):
        self.assertTrue(eligible_url("https://job-boards.greenhouse.io/example/jobs/123", "greenhouse:123"))
        self.assertFalse(eligible_url("https://job-boards.greenhouse.io/example/jobs/124", "greenhouse:123"))
        self.assertFalse(eligible_url("https://example.com/jobs/123", "greenhouse:123"))
    def test_known_fields(self):
        self.assertEqual(unresolved([self.row()]), [])
    def test_unknown_required(self):
        self.assertEqual(unresolved([self.row(value="")]), ["Email address"])
    def test_optional(self):
        self.assertEqual(unresolved([self.row(label="Website (optional)", value="", required=False)]), [])
    def test_invalid(self):
        self.assertTrue(unresolved([self.row(invalid=True)]))
    def test_custom_widget(self):
        self.assertTrue(unresolved([self.row(kind="combobox", value="")]))
    def test_consent(self):
        self.assertTrue(unresolved([self.row(label="Privacy agreement", kind="checkbox", checked=True)]))
    def test_queue(self):
        with sqlite3.connect(":memory:") as db:
            ensure_queue(db)
            enqueue(db, "id", "https://example.com/job", "first")
            enqueue(db, "id", "https://example.com/job", "updated")
            self.assertEqual(db.execute("SELECT reason FROM employer_review").fetchall(), [("updated",)])
            clear_queue(db, "id")
            self.assertEqual(db.execute("SELECT reason FROM employer_review").fetchall(), [])
if __name__ == "__main__":
    unittest.main()
