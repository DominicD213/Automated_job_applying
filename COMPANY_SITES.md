# Company career sites

This branch retains the career-fit preset and adds employer applications in review mode.

## Commands

- `py main.py --career-fit --company-sites --pages 3 --review`: company boards first, then LinkedIn.
- `py main.py --career-fit --company-only --review`: company boards only; no LinkedIn login needed.
- `py main.py --career-fit --company-only --no-remote --review`: North Carolina only.
- `py main.py --apply-url "https://your-employer.example/job/123" --review`: exact job URL; replace the example with a real posting.
- `py main.py --urls-file employer_urls.txt --review`: one exact employer posting URL per line.
- `py main.py --career-fit --company-only --board greenhouse:axon --board lever:palantir --review`: override the default company boards. Ashby boards use `ashby:slug`.

Default feeds: Axon, Verkada, Palantir, Bandwidth and PagerDuty. Public listings are read using GET only. The employer's hosted browser form is used for applying; no employer credentials or private submission APIs are needed.

## Review workflow

Verify the company, role and URL before entering `f` to fill recognized contact fields and resume. On multi-step sites such as Workday, advance manually in Chrome, then use `f` on the next page. If autofill cannot recognize a form, complete it manually. Do not use autofill on an unrelated page, login page or untrusted site. Never bypass verification. No employer-site submission button is clicked automatically. After seeing the employer receipt, enter `a`; use `s` if you skipped without submitting; Enter preserves an unconfirmed status to prevent automatic retry.

The existing local profile and SQLite history are reused. Known Greenhouse, Lever and Ashby posting identities are normalized; other employers use normalized URLs. Different custom URLs for the same vacancy can still evade duplicate detection. Review remote eligibility, salary and qualification requirements before submitting. Exact URLs bypass discovery filters. Site selectors and public feed schemas can change; unknown forms require manual completion. Do not automate on a site that prohibits it.

## Tests

```powershell
py -m unittest test_company_sites test_career_filters -v
```

These tests use mocked feed data and do not submit live applications.
