# Automated Job Application App — User Guide

Windows setup, daily commands, application modes, cover letters, and troubleshooting.

## 1. Install or update

Requirements: Windows, Python 3.10+, Git, Google Chrome, and an internet connection.

If you already have the repository in your home directory, open PowerShell:

```powershell
cd "$env:USERPROFILE\job-applying-runner"
git fetch origin
git switch fix/assisted-autofill
git pull --ff-only
py -m pip install -r requirements.txt
```

For a new installation, clone the repository first (GitHub authentication may be necessary):

```powershell
cd "$env:USERPROFILE"
git clone --branch fix/assisted-autofill https://github.com/DominicD213/Automated_job_applying.git job-applying-runner
cd job-applying-runner
py -m pip install -r requirements.txt
```

Do not clone again if the folder already exists. Run subsequent commands from inside the repository.

## 2. Configure your applicant profile

```powershell
py main.py --setup
```

Enter your first name, last name, email address, phone number and full local resume path. Press Enter to retain an existing value. For example, if the updated resume is in Downloads, provide its full path when prompted.

The profile is saved locally at `%USERPROFILE%\.job-applying\profile.json`. Keep your profile, resume, browser data and answers out of Git. Update setup whenever your personal information or resume changes.

## 3. Choose an application mode

### Browse matching jobs

```powershell
py main.py --list-only --company-sites --location "North Carolina" --no-remote --pages 3
Invoke-Item "$env:USERPROFILE\.job-applying\reports\latest.html"
```

This searches LinkedIn and the configured employer boards. The report includes posting links and the available fit information. Listing a job leaves application history unchanged. The runner does not click Apply, fill forms or submit applications in this mode. Use `--company-only` in place of `--company-sites` to browse employer feeds without launching Chrome.

### LinkedIn and company websites (recommended for assisted review)

```powershell
py main.py --career-fit --company-sites --pages 3 --review
```

Searches LinkedIn first, then configured employer boards. Both LinkedIn Easy Apply and standard Apply are supported; neither receives a ranking preference. Review and submit applications yourself. Sign in through the Chrome window when requested.

### LinkedIn only, both application methods

```powershell
py main.py --career-fit --pages 3 --review
```

Add `--skip-incomplete` if you want to avoid manual handoffs for incomplete LinkedIn forms.

### Company websites only (assisted)

```powershell
py main.py --career-fit --company-only --review
```

No LinkedIn login is needed. The default boards are Axon, Verkada, Palantir, Bandwidth and PagerDuty. Other Greenhouse, Lever and Ashby boards can be configured using repeatable `--board` arguments.

**Important:** Omit `--skip-incomplete` to keep applications with required manual answers or unsupported employer forms open. For faster assisted review use `--prefill-review`; it fills recognized fields on verified forms and pauses for you. Use autonomous mode for automatic preparation with strict skip behavior.

### Easy Apply only (optional)

```powershell
py main.py --career-fit --easy-apply-only --pages 3 --review
```

This restricts LinkedIn searches to Easy Apply and verifies the actual button. It is not the default and cannot be combined with company-board or autonomous modes.

### North Carolina only

Add `--no-remote` to a career-fit or autonomous command to omit the additional remote search. For example:

```powershell
py main.py --career-fit --company-sites --no-remote --pages 3 --review
```

### Custom job search

```powershell
py main.py --career-fit --keywords "Solutions Engineer" --location "North Carolina" --pages 3 --review
```

### Specific employer posting

```powershell
py main.py --apply-url "PASTE_REAL_EMPLOYER_JOB_URL_HERE" --review
```

Replace the placeholder with an actual employer job URL. This opens the exact posting. Adding `--career-fit` or `--list-only` checks its title. Multiple URLs can be supplied with repeatable `--apply-url` flags or a text file using `--urls-file employer_urls.txt`.

## 4. Autonomous employer applications

Start with a preparation-only test:

```powershell
py main.py --auto-apply --skip-incomplete --cover-letters --auto-limit 5
```

This attempts up to five matching direct employer-board jobs, fills recognized fields, generates cover letters if requested and records the outcome. It does not click final Submit. Prepared forms may not persist after browser tabs close.

Inspect the results and cover letters. Only after verifying your profile, answers and the form behavior, explicitly enable submission where the employer permits automation:

```powershell
py main.py --auto-apply --submit-approved --skip-incomplete --cover-letters --retry-queued --auto-limit 10
```

This attempts up to ten jobs, not necessarily ten successful applications. Only recognized, complete Greenhouse, Lever and Ashby forms passing the submission checks are eligible. Unfamiliar questions, verification, legal attestations and unsupported forms are not guessed or bypassed. A submission with no confirmed receipt is never automatically retried.

Autonomous mode currently does not search LinkedIn or automatically complete Workday/iCIMS forms. Use assisted mode for those sites.

## 5. Career filters

| Preference | Default |
| --- | --- |
| Minimum annual base salary | $110,000 |
| Preferred annual base salary | $140,000 |
| Target annual total compensation or OTE | $200,000 |
| Location | North Carolina plus optional US remote |
| Preferred experience | 2–5 years |
| Maximum stated travel | 75% |
| Employment | Full-time search/filter where available |
| Undisclosed salary | Retained for consideration |

Experience and degree requirements are ranking signals rather than guaranteed eligibility checks. Missing or ambiguous salary data is retained. Review remote eligibility and actual qualifications before applying.

The default title filter includes roles containing **Solution Engineer** or **Solutions Engineer**, such as Senior Solutions Engineer, Field Solution Engineer and Solutions Engineer II. It excludes standalone Sales Engineer, Mission Engineer, Systems Engineer, Solutions Architect and management roles. A match in the job description alone is insufficient. Unrecognized titles are skipped before applying. Use `--keywords` only to override the default titles.

## 6. Application workflow

1. Discover jobs through the selected source.
2. Apply career filters and rank matching opportunities.
3. Check application history for recognized duplicates.
4. Find the Apply or Easy Apply control, including alternate labels and delayed controls.
5. Open the application and fill recognized fields where supported.
6. Generate a tailored cover letter in autonomous mode if a recognized field requests it.
7. Review or submit only as allowed by the selected mode.
8. Record the outcome and continue. Incomplete jobs can be skipped or queued.

## 7. Terminal controls

When prompted in assisted mode:

| Input | Action |
| --- | --- |
| `f` | Autofill the current external employer form (where offered) |
| `a` | Report that submission was confirmed |
| `s` | Skip without submitting |
| Enter | Mark the outcome uncertain |
| Ctrl+C | Stop the runner |

Read the actual prompt; available options differ by step. Do not mark a job submitted unless you have seen an employer receipt. Advance complex forms manually in Chrome, then request autofill again where available.

## 8. Application history and review queue

```powershell
py main.py --history
py main.py --review-queue
```

Previously skipped autonomous jobs can be reconsidered using:

```powershell
py main.py --auto-apply --retry-skipped --cover-letters
```

Use `--retry-queued` to revisit queued jobs after adding answers or testing preparation. Unconfirmed submissions remain protected from automatic retries. Recognized duplicates are blocked, but differently formatted URLs for the same vacancy may evade matching.

### Application fit reports

At the end of every application run, the runner prints a summary and saves a local HTML report. Open the most recent report:

```powershell
py main.py --report
explorer "$env:USERPROFILE\.job-applying\reports\latest.html"
```

The report separates confirmed submissions from already-applied, skipped, prepared, interrupted and uncertain outcomes. It includes job title, employer, location, source, advertised salary when parsed, posting link, skill overlap and requirements to verify. Separate run-specific HTML files are retained in the reports folder.

The fit percentage measures recognized skill groups mentioned in both the job description and your configured resume, not hiring probability. Ratings: 80–100% strong overlap, 55–79% moderate, 30–54% stretch, under 30% low. With too little evidence it shows Not assessed. Missing resume evidence does not establish that you lack a skill. Degree, experience duration and legal eligibility are flagged separately. Earlier jobs recorded before this feature remain in --history; their job descriptions and fit scores cannot be reconstructed automatically.

## 9. Customized cover letters and approved answers

Use `--cover-letters` with autonomous mode. The local, template-based generator extracts real resume experience and ranks it against the job description. It supports DOCX, PDF and TXT resumes, fills recognized cover letter text fields, and generates DOCX or PDF attachments when compatible. It does not need an AI API key. Review generated drafts before enabling submission.

Open the local output folder:

```powershell
explorer "$env:USERPROFILE\.job-applying\cover_letters"
```

The optional local answer bank is `%USERPROFILE%\.job-applying\answers.json`. Create a JSON object mapping exact question labels to your own truthful text answers. Example structure (replace the placeholder before use):

```json
{
  "What is your preferred work location?": "REPLACE WITH YOUR ACTUAL ANSWER"
}
```

Unknown questions and sensitive attestations still need review. Never commit the answer bank to GitHub.

## 10. Command reference

| Argument | Purpose |
| --- | --- |
| --setup | Update local applicant profile |
| --profile PATH | Use another applicant JSON file |
| --career-fit | Search for solution engineering roles and apply career filters |
| --list-only | Browse matching jobs and save a report without starting applications |
| --keywords TEXT | Override default job titles |
| --location TEXT | Specify job search location |
| --min-base 110000 | Minimum stated annual base salary |
| --preferred-base 140000 | Preferred annual base salary |
| --target-comp 200000 | Target annual total compensation |
| --max-travel 75 | Maximum stated travel percentage |
| --company-sites | Include configured employer boards |
| --company-only | Exclude LinkedIn |
| --board greenhouse:axon | Set a public employer board; repeat to add more |
| --company-limit 30 | Limit assisted company-board jobs |
| --easy-apply-only | Optional LinkedIn-only Easy Apply restriction |
| --apply-url URL | Open a specific external posting |
| --urls-file PATH | Read employer posting URLs from a text file |
| --auto-apply | Autonomous employer-board preparation |
| --submit-approved | Explicitly allow final submission in autonomous mode |
| --skip-incomplete | Skip incomplete jobs instead of pausing or queuing; disables assisted handoffs |
| --cover-letters | Generate tailored cover letters in autonomous mode |
| --answers PATH | Use an alternative local approved-answer JSON |
| --no-remote | Omit additional remote search |
| --pages 3 | Search three pages per LinkedIn query |
| --auto-limit 10 | Attempt up to ten autonomous jobs (1–25) |
| --auto-delay 5 | Seconds between autonomous attempts (3–300) |
| --retry-skipped | Reconsider explicit skips or skipped incomplete autonomous jobs |
| --retry-queued | Reconsider queued autonomous jobs |
| --retries 2 | Transient preparation retries (0–3) |
| --review | Require manual final review |
| --unattended | Legacy non-career mode; not compatible with career-fit or employer-board modes |
| --history | Show recorded application history |
| --report | Regenerate latest application fit report without launching Chrome |
| --review-queue | Show unresolved employer applications |

For the latest supported flags:

```powershell
py main.py --help
```

## 11. Troubleshooting

| Problem | What to do |
| --- | --- |
| Git says it is not a repository | Change into the repository directory from Step 1 |
| Missing Python packages | Run py -m pip install -r requirements.txt |
| Chrome cannot launch | Check that Chrome is installed and close any conflicting runner session |
| LinkedIn login required | Sign in through Chrome; do not bypass verification |
| Resume not found | Run py main.py --setup and supply its correct full path |
| Apply button not found | Update the branch; the locator checks alternate controls and retries |
| Incomplete form | Finish manually in assisted mode, or use autonomous skip/queue settings |
| No matching jobs | Check keywords, location, salary thresholds and board selection |
| Browser session crashes | Restart the command; recorded history is preserved |
| Want to stop | Press Ctrl+C |

## 12. Testing and limitations

```powershell
py -m unittest discover -v
```

The GitHub Actions verification workflow runs regression tests, read-only public employer connectivity checks and controlled browser form tests. These do not submit real applications. Live authenticated LinkedIn behavior, actual employer-specific form completion, Windows browser compatibility and final real-world submissions require separate validation. Respect each site's restrictions on automated use.

See also [Stable runner](STABLE_RUNNER.md), [Autonomous mode](AUTONOMOUS.md) and [Company sites](COMPANY_SITES.md).

### Review mode with skip-incomplete

When combining `--review --skip-incomplete`, recognized Greenhouse, Lever and Ashby external application forms are inspected before being skipped. The runner does not enter data during this inspection. If the visible required fields appear fillable from your profile, it opens the normal review prompt; select `f` to autofill. If required manual answers, a verification challenge or an unsupported form prevent inspection, the runner records a skip reason in history and the application report. This check covers only the visible step; later requirements may still need your input. Omit `--skip-incomplete` if you want to manually review unsupported employer forms or answer screening questions yourself.

### Faster LinkedIn startup

The runner opens the first LinkedIn job search directly, reuses the saved Chrome session, and prints progress for browser startup, sign-in, result pages and employer boards. By default it scores and filters each LinkedIn posting as it is opened for review rather than pre-opening every posting. Add `--rank-first` if you prefer to pre-rank all listings on a page at the cost of extra loading. If you need to complete verification, the runner still waits for your manual sign-in; it never bypasses verification. Combined LinkedIn and employer-board runs now start with LinkedIn.

### Assisted prefill (recommended when strict skipping produces zero applications)

```powershell
py main.py --career-fit --company-sites --location "North Carolina" --no-remote --pages 3 --review --prefill-review --cover-letters
```

This fills recognized contact fields, résumé uploads and compatible saved exact-label answers on verified employer forms before pausing. It also prefills recognized LinkedIn Easy Apply fields and keeps unsupported external applications open for manual completion. Optional cover letters are generated for recognized external forms when job-description and résumé evidence are available. It does not click final Submit. Complete remaining fields and any legal attestations yourself, submit in Chrome, then enter `a` after confirming the receipt. Enter `s` only to skip without submitting, or Enter for an uncertain outcome. Do not combine this mode with strict `--skip-incomplete`. Automatically skipped applications can be encountered again in assisted mode; explicitly skipped applications stay excluded unless you use --retry-skipped. Submitted or unconfirmed applications stay protected.

### When autofill stops or reports no new fields

Use `--review --prefill-review --learn-answers` to fill contact details and receive prompts for supported required questions. Leave out `--skip-incomplete`. The runner checks the current step and preserves existing entries.

| What you see | What to do |
| --- | --- |
| No new fields filled | Check existing entries and the list of remaining required questions. A second pass can find nothing new. |
| No identifiable application form | Open the employer's application in Chrome. Once the fields appear, return to PowerShell, type `f` and press Enter. |
| A form changed or a new step appeared | Check which answers the site retained. Type `f` on the current step when it is ready. |
| Several buttons say Attach | Verify the filename beside each upload. The runner uses the enclosing field's label to distinguish the résumé from the cover letter. Attach ambiguous files yourself. |
| Cover letter preparation failed | The runner continues with questions. Review or attach a letter yourself if needed. |
| Verification or a sensitive question | Complete it in Chrome. When the next step appears, type `f` in PowerShell. |

Use `--navigation-debug` to record autofill counts and events such as a form being replaced. These events omit answers and filenames. Always review the employer's confirmation before marking a job submitted.

### Diagnose a blank Chrome window before LinkedIn opens

Stop the current runner with Ctrl+C and close only its Chrome windows. Run `py main.py --browser-check`. This opens a local test page and exits without searching or applying. Startup prints separate stages for driver discovery, local ChromeDriver service and Chrome session creation. The runner sets a 15-second Selenium Manager network-request timeout unless overridden, not a total Chrome startup deadline. If the normal profile is slow, compare with `py main.py --browser-check --browser-profile "$env:USERPROFILE\.job-applying\chrome-diagnostic"` (PowerShell). The diagnostic profile is separate and does not delete the saved login, applicant data or history. The local ChromeDriver log is at `%USERPROFILE%\.job-applying\chromedriver-startup.log`; review it for personal details before sharing. For a matching, locally installed ChromeDriver, `--chrome-driver PATH` bypasses automatic driver discovery. Do not delete your original Chrome profile or disable browser security to troubleshoot.

### Workday résumé upload

On recognized Workday `Autofill with Resume` pages, assisted mode and the `f` command can select your configured résumé in a uniquely identified file input, including a hidden input behind the drag-and-drop control. Review the attachment and any Workday parsing results yourself, then click Continue. If the upload control cannot be identified or the site needs manual interaction, select the file in Chrome. This does not automate all Workday steps or submit applications.

### Greenhouse reCAPTCHA badge and assisted review

A standard invisible reCAPTCHA informational badge can coexist with an ordinary application form. In assisted review only, the runner distinguishes that specific badge from an active or ambiguous verification control, so recognized fields can be entered normally. It does not interact with CAPTCHA controls, hide them, solve them, or automate submission through them. Complete any actual challenge yourself. The stricter autonomous verification and submission checks remain in effect.

### Explicitly skipping a job

At a PowerShell review prompt, type `s` (or `skip`) and press Enter. This records a manual skip locally, closes the runner-created application tabs on return to the search loop, and excludes recognized copies of the vacancy from later searches and future runs. `--retry-skipped` deliberately permits reconsidering these jobs. Automatic form failures are recorded separately. Skips recorded before this feature did not distinguish user choice from automatic failure, so those older entries remain eligible for review. No employer-side application is withdrawn or deleted.

### Preventing repeated application reloads

In assisted review, initial prefill and the `f` command inspect the current document only. They do not re-open Apply, refresh, navigate to another URL or advance the form. If an employer landing page has no application fields, click its Apply control yourself, then type `f` again. You can advance to subsequent steps in Chrome and request autofill there. The employer website may still update its own page after a field changes or a résumé is selected. Explicit skip closes the current runner-created application tabs and advances to a new job; it is not a refresh of the skipped job. Strict autonomous form discovery is separate.

### Learn reusable answers and keep incomplete applications open

```powershell
py main.py --career-fit --company-sites --location "North Carolina" --no-remote --pages 3 --review --prefill-review --learn-answers --cover-letters
```

For recognized reusable required fields (city, state, portfolio and similar), the runner can ask you for a truthful answer and ask whether it should remember it. Answers are stored locally in answers.json only when approved. Matching uses normalized exact labels; no guessed eligibility or legal answers. In autonomous mode `--auto-apply --learn-answers --cover-letters` opens blocked applications for manual completion rather than closing the tab. Do not combine with --skip-incomplete. Submission remains manual unless the existing explicit autonomous submission flag is used on a recognized complete form. Public live tests inspect forms without personal data or submission. Workday, custom controls and legal attestations may still require manual steps.

### Employer account registration (Windows, assisted)

Add `--accounts` to the assisted review command. On a recognized Workday tenant, navigate to Create Account or Sign In and enter `c` in the terminal. The runner asks before generating a unique password or filling a saved sign-in, stores credentials in Windows Credential Manager (not JSON or Git), and refuses to create a duplicate when a stored credential exists. Review terms and submit registration when requested; required checkboxes, verification codes, passwordless profiles and CAPTCHA are manual. A saved credential does not prove that registration succeeded. Existing accounts not created by the runner require manual sign-in or recovery. No other employer platforms are supported by this adapter yet. The runner does not navigate away from the current account page. Install requirements after pulling the update.

### Diagnose search pages that report only one job

Use `py main.py --search-check --keywords "Solutions Engineer" --location "North Carolina" --pages 1` to collect job IDs without opening applications or filtering them against history. Search discovery waits for the result cards to stabilize, scans multiple result containers, and stops repeated pages within each search. Normal searches show eligible counts and the exact history status that excluded a job. Do not delete history to fix result discovery: submitted and unconfirmed jobs remain protected. `--retry-skipped` only reconsiders explicit skips, not unconfirmed or submitted jobs.

### Complete the questions after initial prefill

With --learn-answers, recognized ordinary required text and native select questions are prompted even if they are not reusable. Associated ARIA dropdown lists can display numbered choices. Only explicitly approved reusable answers are stored. Employer-specific answers are used once. Legal eligibility, consent, sensitive disclosures, searchable/ambiguous controls and unsupported widgets remain manual. A list of outstanding required fields is printed after prefill, rather than silently repeating a zero-field result. If the application is already submitted or under interview, do not submit a duplicate.

### Avoid returning to the search tab after each job

The runner collects job IDs from a LinkedIn search page, then processes the batch in one separate reusable application tab. When you skip or complete a job, only employer tabs opened by that job are closed; the runner continues with the next job in its worker tab. The original search tab is revisited once the batch ends. A new search page or keyword query still requires navigation. LinkedIn can independently refresh its own interface; this does not change its behavior or bypass site controls.

### Navigation / refresh diagnostics

Add `--navigation-debug` to your normal command. The runner writes a fresh `%USERPROFILE%\.job-applying\navigation-debug.log` on each run, with timestamped navigation actions, browser-reported top-level document loads, observed navigation-timing reloads, same-URL new documents, tab switches, and exception types. Use Ctrl+C to end the run and write a summary; the log is flushed as events arrive. To open it from PowerShell: `notepad "$env:USERPROFILE\.job-applying\navigation-debug.log"`. Only share this diagnostic log, not ChromeDriver logs, the applicant profile or answers. The diagnostic log omits URL queries (except numeric LinkedIn search offsets), employer URL paths, form values, passwords and exception messages. Confirmed reloads are navigation-timing observations and may miss short-lived/background pages; same-URL loads are separate, potentially overlapping indicators rather than proof of reload. SPA visual re-renders without a navigation event cannot be counted. Diagnostics do not alter site navigation or retry submission, and page-event collection may be unavailable on some driver versions.
