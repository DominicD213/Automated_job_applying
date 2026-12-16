import unittest
from unittest.mock import Mock, patch
from employer_accounts import account_scope, assist_account, new_password

URL = "https://example.wd1.myworkdayjobs.com/en-US/Careers/login"

class AccountTests(unittest.TestCase):
    def test_scope(self):
        self.assertEqual(account_scope(URL), account_scope(URL.replace("login","job/Raleigh/Role/apply")))
        self.assertNotEqual(account_scope(URL), account_scope(URL.replace("Careers","Other")))
        self.assertIsNone(account_scope(URL.replace("myworkdayjobs.com","myworkdayjobs.com.example.org")))
        self.assertIsNone(account_scope("https://example.wd1.myworkdayjobs.com/login"))
    def test_password(self):
        a,b = new_password(),new_password()
        self.assertNotEqual(a,b)
        self.assertEqual(len(a),24)
        self.assertTrue(any(x.isupper() for x in a))
        self.assertTrue(any(x.islower() for x in a))
        self.assertTrue(any(x.isdigit() for x in a))
    def form(self):
        return dict(mode="create",email=Mock(),passwords=[Mock(),Mock()],
                    button=Mock(),enabled=True,occupied=False,email_value="",unchecked=False)
    def test_registration_requires_approval_and_uses_vault(self):
        driver=Mock(current_url=URL)
        form=self.form()
        final=dict(form,occupied=True,email_value="test@example.test")
        vault=Mock()
        saved={}
        vault.get_password.side_effect=lambda s,e:saved.get((s,e))
        vault.set_password.side_effect=lambda s,e,p:saved.update({(s,e):p})
        with patch("employer_accounts.challenge",return_value=False), patch("employer_accounts.account_form",side_effect=[form,form,final]):
            result=assist_account(driver,account_scope(URL),"test@example.test",lambda:vault,Mock(side_effect=["y","CREATE"]))
        self.assertIn("not yet confirmed",result)
        form["button"].click.assert_called_once()
        form["email"].send_keys.assert_called_once_with("test@example.test")
        for field in form["passwords"]:
            field.send_keys.assert_called_once_with(saved[(account_scope(URL),"test@example.test")])
        driver.get.assert_not_called()
    def test_duplicate_credential_not_overwritten(self):
        driver=Mock(current_url=URL)
        form=self.form()
        vault=Mock()
        vault.get_password.return_value="existing"
        with patch("employer_accounts.challenge",return_value=False), patch("employer_accounts.account_form",return_value=form):
            result=assist_account(driver,account_scope(URL),"test@example.test",lambda:vault,Mock(return_value="y"))
        self.assertIn("already exists",result)
        vault.set_password.assert_not_called()
        form["button"].click.assert_not_called()
    def test_terms_remain_manual(self):
        driver=Mock(current_url=URL)
        form=dict(self.form(),unchecked=True)
        vault=Mock()
        vault.get_password.side_effect=[None,"synthetic-password"]
        with patch("employer_accounts.challenge",return_value=False), patch("employer_accounts.account_form",return_value=form), patch("employer_accounts.new_password",return_value="synthetic-password"):
            result=assist_account(driver,account_scope(URL),"test@example.test",lambda:vault,Mock(return_value="y"))
        self.assertIn("terms",result)
        form["button"].click.assert_not_called()
    def test_verification_blocks_before_vault(self):
        driver=Mock(current_url=URL)
        factory=Mock()
        with patch("employer_accounts.challenge",return_value=True):
            result=assist_account(driver,account_scope(URL),"test@example.test",factory,Mock())
        self.assertIn("verification",result)
        factory.assert_not_called()
