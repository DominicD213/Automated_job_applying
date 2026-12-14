# Stable application runner

Based on feature/autonomous-applications. Existing applicant profile, answers, career filters and SQLite history are preserved.

Install/update dependencies with `py -m pip install -r requirements.txt`.

## Batch applications

```powershell
py main.py --auto-apply --skip-incomplete --cover-letters --auto-limit 5
py main.py --auto-apply --submit-approved --skip-incomplete --cover-letters --auto-limit 10
```

The first command does not submit applications; prepared jobs enter the review queue. The second explicitly enables submission on recognized and complete supported forms. To process jobs from the first run again, add `--retry-queued`.

- `--skip-incomplete`: records incomplete autonomous applications and their reason, continues without asking for input.
- `--retry-skipped`: allows previously skipped jobs to be evaluated again.
- `--retries 2`: retries transient pre-submission errors and slow forms; allowed values 0–3. Submission itself is never retried.
- `--cover-letters`: creates a tailored draft only when a recognized cover-letter input is found. It extracts actual resume evidence from DOCX, PDF or TXT and ranks it against the job description. Outputs are local TXT plus DOCX or PDF if supported by the attachment field. It is a deterministic template-based generator, not an LLM. No unsupported experience is added.
- `--history`: shows skipped reasons and submission history.
- `--review-queue`: shows applications that need review, including uncertain submission outcomes.

Generated drafts are stored in `%USERPROFILE%\.job-applying\cover_letters`. Review the drafts before enabling submission. Unknown questions, account creation, verification, and legal attestations are not automatically completed. A full browser-session failure stops the run; restart the command to resume, with history intact. Site restrictions must be respected.

In assisted mode you may still type `s` at the existing prompt to skip the current job. The skip flag suppresses manual handoffs; for unsupported company websites this means skipping rather than guessing.

## Regression tests

```powershell
py -m unittest test_stable_runner test_autonomous test_company_sites test_career_filters -v
```

Tests use synthetic job data, a temporary resume/letter directory and in-memory SQLite. No real applications are submitted.
