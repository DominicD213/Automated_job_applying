# Autonomous employer application mode

The existing Selenium/Chrome, applicant profile, career-fit filters and SQLite history are reused. No AI API key is required. The existing interactive company-site and LinkedIn modes are unchanged.

## Start here

```powershell
py main.py --setup
py main.py --auto-apply --auto-limit 5
py main.py --review-queue
```

The first autonomous run is a preparation-only run. It opens supported employer forms, tries to fill them, and records unresolved or prepared jobs in the review queue. Browser tabs close after processing; form contents are not guaranteed to persist.

Once you have tested the form behavior and verified your profile and saved answers, you can explicitly enable submission on supported complete forms:

```powershell
py main.py --auto-apply --submit-approved --retry-queued --auto-limit 5
```

Do not enable submission on websites that prohibit automated applications. Without the opt-in flag no final submit button is clicked in autonomous mode. Submission is limited to uniquely identified Greenhouse, Lever and Ashby applications with a verified applicant email, resume attachment, and no detected unresolved fields. Workday, iCIMS, login walls, CAPTCHA, custom dropdowns, checkboxes, consent and unclear forms go to review. No authentication or verification bypass. The engine is conservative and may queue many legitimate forms.

## Local answers

Create `$env:USERPROFILE\.job-applying\answers.json` yourself, with exact question labels and truthful answers as JSON strings. Example structure (replace placeholders with your own answers):

```json
{
  "What is your preferred work location?": "REPLACE WITH YOUR ACTUAL ANSWER"
}
```

Do not copy example placeholders into a real run. Never commit your personal profile, resume, saved answers or browser profile. Answers stay local. Questions are matched by normalized exact label; unfamiliar questions are not invented. Only native text and select controls are supported by the answer bank.

## Queue and history

```powershell
py main.py --review-queue
py main.py --history
py main.py --apply-url "EXACT_QUEUED_URL" --review
```

New runs skip queued jobs by default; use `--retry-queued` to reprocess after adding answers. A submission without a receipt is marked unconfirmed and never automatically retried. Duplicate detection is limited to recognized posting identities.

## Tests

```powershell
py -m unittest test_autonomous test_company_sites test_career_filters -v
```

The tests use synthetic data and do not submit applications. Live browser compatibility requires local testing.
