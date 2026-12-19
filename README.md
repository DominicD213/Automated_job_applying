# Automated Job Applying

A Windows-oriented Python/Selenium runner for discovering, filtering and preparing job applications on LinkedIn and supported employer career boards.

## Getting started

**[Read the full user guide](USER_GUIDE.md)** for installation, profile setup, daily commands, cover letters, skip behavior, application history and troubleshooting.

For an existing installation:

```powershell
cd "$env:USERPROFILE\job-applying-runner"
git fetch origin
git switch fix/assisted-autofill
git pull --ff-only
py -m pip install -r requirements.txt
py main.py --setup
```

Prefill applications from LinkedIn and company websites, answer prompts, and review the form before submitting it yourself.

```powershell
py main.py --career-fit --company-sites --pages 3 --review --prefill-review --learn-answers --cover-letters
```

Test autonomous employer application preparation without final submission:

```powershell
py main.py --auto-apply --skip-incomplete --cover-letters --auto-limit 5
```

## Documentation

- [User guide](USER_GUIDE.md)
- [Stable application runner](STABLE_RUNNER.md)
- [Autonomous mode](AUTONOMOUS.md)
- [Company websites](COMPANY_SITES.md)

Both Easy Apply and external Apply are supported without a method preference. Autonomous submission is restricted to supported employer forms and requires explicit opt-in. Verify site permissions and your applicant details before enabling it. Keep your profile, resume and approved answers local.
