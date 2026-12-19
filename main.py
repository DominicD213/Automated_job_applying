"""Find LinkedIn and direct career-board jobs; review employer applications.

Run python main.py --setup once to configure autofill, or --help for options.
Requires Python 3.10+, Chrome, and Selenium 4.
"""

import argparse
import json
import os
import re
import threading
import sqlite3
import sys
import time
from autonomous import load_answers, prepare, ensure_queue, enqueue, clear_queue, button as autonomous_button, SUBMIT_LABELS, eligible_url, challenge, fields as autonomous_fields, unresolved, locate_application, preview_required, fill_answers, fill_cover_letter, form_candidates, learn_current_answers, remaining_required
from employer_accounts import account_scope, account_form, assist_account
from navigation_debug import NavigationDebug, enable_performance_logging, mark_navigation
from collections import Counter
from application_report import RunReport, render_report
from apply_discovery import search_apply, click_apply, discover
from cover_letters import resume_lines, make_letter, save_letter
from company_sites import Job
from career_filters import QUERIES, assess, posting_details, title_matches
from company_sites import DEFAULT_BOARDS, https_url, identity, platform, parse_board, ranked_jobs, fill_current_step, workday_resume_step, attach_resume_on_step
from contextlib import closing, contextmanager, nullcontext
from pathlib import Path
from urllib.parse import parse_qs, urlencode, urlsplit

from selenium import webdriver
from selenium.webdriver.chrome.service import Service
from selenium.common.exceptions import (
    NoSuchWindowException, StaleElementReferenceException, TimeoutException, WebDriverException, InvalidSessionIdException, ElementClickInterceptedException,
)
from selenium.webdriver.common.by import By
from selenium.webdriver.remote.webelement import WebElement
from selenium.webdriver.support.ui import WebDriverWait


HOME = Path.home() / ".job-applying"
LINKEDIN = "https://www.linkedin.com"
PROFILE_FIELDS = ("first_name", "last_name", "email", "phone", "resume")
ATS_HOSTS = {
    "jobs.lever.co": "Lever", "jobs.eu.lever.co": "Lever",
    "boards.greenhouse.io": "Greenhouse", "job-boards.greenhouse.io": "Greenhouse",
    "job-boards.eu.greenhouse.io": "Greenhouse", "boards.eu.greenhouse.io": "Greenhouse",
}
FORMS = {
    "Easy Apply": ".jobs-easy-apply-modal, [role=dialog]:has(form), [role=dialog]:has(footer button)",
    "Lever": "form#application-form, form:has(input[name=resume]):has(input[name=name])",
    "Greenhouse": "form#application_form, form#application-form, form:has(input#first_name):has(input#last_name)",
}
FIELDS = {
    "Lever": {"full_name": "input[name=name]",
              "email": "input[name=email]", "phone": "input[name=phone]", "resume": "input[type=file][name=resume]"},
    "Greenhouse": {"first_name": "input#first_name", "last_name": "input#last_name",
                   "email": "input#email", "phone": "input#phone", "resume": "input[type=file]#resume"},
}
NEXT = {"next", "continue", "review", "review application", "continue to next step", "review your application"}
SUBMIT = {"submit application", "submit your application"}
APPLY = {"apply", "apply now", "apply for this job", "apply to this job"}
SEARCH_EMPTY = ".jobs-search-no-results-banner, .jobs-search-no-results, [data-test-no-results]"
CTA = ".jobs-apply-button, [data-live-test-job-apply-button], [data-view-name=job-apply-button], a[href*='/jobs/view/externalApply/']"
APPLIED = ".jobs-s-apply__application-link, [data-view-name=job-application-tracker], .jobs-details-top-card__apply-error"
LOCKED = {"submitted", "reported submitted", "already applied", "unconfirmed"}


def wait(driver, condition, seconds=8):
    return WebDriverWait(driver, seconds, poll_frequency=0.25,
                         ignored_exceptions=(StaleElementReferenceException,)).until(condition)


def visible(root, selector):
    return next((el for el in root.find_elements(By.CSS_SELECTOR, selector) if el.is_displayed()), None)


def action(root, labels, selector="button, input[type=submit], a[href]"):
    # Resolve the whole group in one browser round trip, including during polling.
    driver = root.parent if isinstance(root, WebElement) else root
    scope = None if root is driver else root
    return driver.execute_script("""
        const [scope, selector, labels] = arguments;
        for (const el of (scope || document).querySelectorAll(selector)) {
            if (!el.getClientRects().length || getComputedStyle(el).visibility !== 'visible') continue;
            const names = [el.innerText, el.getAttribute('value'), el.getAttribute('aria-label')];
            if (names.some(n => n && labels.includes(n.toLowerCase().trim().replace(/\\s+/g, ' ')))) return el;
        }
        return null;
    """, scope, selector, sorted(labels))


def provider(url):
    address = urlsplit(url)
    return ATS_HOSTS.get(address.hostname) if address.scheme == "https" else None


def linkedin_url(url):
    host = urlsplit(url).hostname or ""
    return host == "linkedin.com" or host.endswith(".linkedin.com")


def search_url(keywords, location, page, career_fit=False, remote=False, easy_only=False):
    params = {"keywords": keywords, "f_TPR": "r2592000", "start": page * 25}
    if career_fit:
        params["f_JT"] = "F"
        if remote:
            params["f_WT"] = "2"
    else:
        params["f_E"] = "1,2,3"
    if easy_only:
        params["f_AL"] = "true"
    if location:
        params["location"] = location
    return f"{LINKEDIN}/jobs/search/?{urlencode(params)}"


def read_profile(path):
    raw = profile_values(path)
    profile = {key: raw.get(key, "").strip() for key in PROFILE_FIELDS}
    if profile["resume"]:
        resume = (path.parent / Path(profile["resume"]).expanduser()).resolve()
        if not resume.is_file():
            raise ValueError(f"Resume file does not exist: {resume}")
        profile["resume"] = str(resume)
    if profile["first_name"] and profile["last_name"]:
        profile["full_name"] = f"{profile['first_name']} {profile['last_name']}"
    return profile


def profile_values(path):
    raw = json.loads(path.read_text(encoding="utf-8"))
    if not isinstance(raw, dict) or any(not isinstance(raw.get(k, ""), str) for k in PROFILE_FIELDS):
        raise ValueError("Profile must contain text values for name, email, phone, and resume.")
    return raw


def setup(path):
    existing = profile_values(path) if path.exists() else {}
    print("Enter the details to use for employer applications. Enter keeps the current value.")
    profile = {}
    for key in PROFILE_FIELDS:
        old = existing.get(key, "")
        value = input(f"{key.replace('_', ' ').title()} [{old}]: ").strip()
        profile[key] = value.strip('"') if value else old
    if profile["resume"] and not (path.parent / Path(profile["resume"]).expanduser()).is_file():
        raise ValueError("Resume file does not exist. Enter a full path to your resume.")
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(profile, indent=2) + "\n", encoding="utf-8")
    print(f"Saved profile to {path}")


def history(db):
    db.execute("""CREATE TABLE IF NOT EXISTS jobs (
        job_id TEXT PRIMARY KEY, status TEXT NOT NULL, url TEXT NOT NULL,
        updated TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP)""")
    db.execute("""CREATE TABLE IF NOT EXISTS manual_skips (
        job_id TEXT PRIMARY KEY, url TEXT NOT NULL,
        updated TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP)""")
    db.commit()


def manually_skipped(db, job_id, url=None):
    keys = {job_id}
    if url:
        keys.add(identity(url))
    return any(key and db.execute("SELECT 1 FROM manual_skips WHERE job_id=?", (key,)).fetchone()
               for key in keys)


def remember_manual_skip(db, job_id, url, employer_key=None):
    # Record both the discovery ID and the canonical employer posting ID.
    # Call only after an explicit user skip; automatic failures remain retryable.
    keys = {job_id, employer_key, identity(url)} - {None}
    ensure_queue(db)
    with db:
        for key in keys:
            db.execute("""INSERT INTO manual_skips(job_id,url) VALUES(?,?)
                ON CONFLICT(job_id) DO UPDATE SET url=excluded.url,updated=CURRENT_TIMESTAMP""", (key, url))
            db.execute("DELETE FROM employer_review WHERE job_id=?", (key,))
    print("  Skipped by you; moving to the next job. Use --retry-skipped to reconsider.", flush=True)


def record(db, job_id, status, url):
    with db:
        db.execute("""INSERT INTO jobs(job_id, status, url) VALUES (?, ?, ?)
                      ON CONFLICT(job_id) DO UPDATE SET status=excluded.status, url=excluded.url,
                      updated=CURRENT_TIMESTAMP""", (job_id, status, url))


def reserve(db, job_id, url):
    # Commit before any final click or manual handoff. A crash must not trigger a retry.
    with db:
        cursor = db.execute("""INSERT INTO jobs(job_id,status,url) VALUES (?, 'unconfirmed', ?)
            ON CONFLICT(job_id) DO UPDATE SET status='unconfirmed', url=excluded.url,
            updated=CURRENT_TIMESTAMP WHERE jobs.status IN ('skipped', 'skipped incomplete')""", (job_id, url))
        return cursor.rowcount == 1


class StartupService(Service):
    def start(self):
        print("ChromeDriver located; starting its local service...", flush=True)
        super().start()
        print("ChromeDriver service ready; opening Chrome session...", flush=True)


def chrome_options(profile, navigation_debug=False):
    chrome = webdriver.ChromeOptions()
    chrome.page_load_strategy = "eager"
    chrome.add_argument(f"--user-data-dir={profile}")
    chrome.add_argument("--no-first-run")
    chrome.add_argument("--no-default-browser-check")
    # This is the runner's dedicated profile, not the user's regular Chrome.
    # Avoid reopening old job tabs after an interrupted application run.
    chrome.add_experimental_option("prefs", {"session.restore_on_startup": 5})
    if navigation_debug:
        enable_performance_logging(chrome)
    return chrome


@contextmanager
def start_browser(profile, executable=None, navigation_debug=False):
    profile = Path(profile).expanduser().resolve()
    if executable is not None:
        executable = Path(executable).expanduser().resolve()
        if not executable.is_file():
            raise ValueError(f"ChromeDriver executable not found: {executable}")
    HOME.mkdir(mode=0o700, parents=True, exist_ok=True)
    log_path = HOME / "chromedriver-startup.log"
    # Selenium Manager network requests have their own timeout, independent
    # of the WebDriver page load timeout. Respect explicit environment overrides.
    os.environ.setdefault("SE_TIMEOUT", "15")
    os.environ.setdefault("SE_AVOID_STATS", "true")
    print(f"Starting Chrome with profile: {profile}", flush=True)
    print("Checking ChromeDriver (cached driver or compatible download)...", flush=True)
    service = StartupService(executable_path=str(executable) if executable else None,
                             log_output=str(log_path))
    done = threading.Event()
    started = time.monotonic()

    def progress():
        while not done.wait(10):
            print(f"  Still initializing Chrome ({time.monotonic() - started:.0f}s). "
                  "If Chrome is visible, the driver may still be connecting.", flush=True)

    worker = threading.Thread(target=progress, daemon=True)
    worker.start()
    try:
        try:
            driver = webdriver.Chrome(options=chrome_options(profile, navigation_debug), service=service)
        except WebDriverException as exc:
            raise RuntimeError(f"Chrome startup failed: {exc.msg.splitlines()[0] if exc.msg else type(exc).__name__}. "
                               f"Close any previous runner Chrome window and inspect {log_path}. "
                               "Use --browser-check to diagnose without applying.") from exc
    finally:
        done.set()
        worker.join()
    print(f"Chrome ready ({time.monotonic() - started:.1f}s).", flush=True)
    diagnostic = None
    try:
        if navigation_debug:
            path = HOME / "navigation-debug.log"
            try:
                diagnostic = NavigationDebug(driver, path)
                print(f"Navigation diagnostic log: {path}", flush=True)
            except OSError:
                print("Could not open navigation diagnostic log; continuing without it.", flush=True)
        driver.set_page_load_timeout(45)
        yield driver
    finally:
        try:
            if diagnostic:
                diagnostic.finish()
        finally:
            driver.quit()


def open_linkedin_search(driver, url):
    """Bound search navigation separately from slower employer form loads."""
    driver.set_page_load_timeout(25)
    try:
        driver.get(url)
    except TimeoutException:
        print("  LinkedIn navigation timed out; checking whether the page is usable.", flush=True)
        driver.execute_script("window.stop()")
        if not linkedin_url(driver.current_url):
            raise RuntimeError("LinkedIn could not load. Check your network and try again.")
    finally:
        driver.set_page_load_timeout(45)


def same_search(current, target):
    a, b = urlsplit(current), urlsplit(target)
    actual, expected = parse_qs(a.query), parse_qs(b.query)
    return (linkedin_url(current) and a.path.rstrip("/") == b.path.rstrip("/")
            and all(actual.get(k) == v for k, v in expected.items()))


def sign_in(driver, target):
    started = time.monotonic()
    print("Opening LinkedIn Jobs directly (reusing your saved Chrome session)...", flush=True)
    open_linkedin_search(driver, target)

    def authenticated(browser):
        address = urlsplit(browser.current_url)
        return (linkedin_url(browser.current_url) and address.path.startswith(("/feed", "/jobs"))
                and browser.get_cookie("li_at"))

    if not authenticated(driver):
        print("Sign in or complete verification in Chrome. Waiting up to 5 minutes for you.", flush=True)
        try:
            WebDriverWait(driver, 300, poll_frequency=1).until(authenticated)
        except TimeoutException as exc:
            raise RuntimeError("LinkedIn sign-in was not confirmed within 5 minutes. Sign in and restart.") from exc
    print(f"LinkedIn session ready ({time.monotonic() - started:.1f}s).", flush=True)
    return same_search(driver.current_url, target)


# Collect IDs, not WebElements. LinkedIn can replace cards as the results pane scrolls.
SCAN_CARDS = """
const listSelector = '.jobs-search-results-list, .scaffold-layout__list, .jobs-search__results-list, .jobs-search-results-list__list, [data-view-name="job-search-results"]';
const cardSelector = '[data-occludable-job-id], [data-job-id], [data-job-posting-id], [data-entity-urn], [data-view-tracking-scope], a[href*="/jobs/view/"]';
const excluded = '.jobs-similar-jobs, .jobs-recommended-jobs, .jobs-search__job-details, .scaffold-layout__detail, nav, footer, [hidden], [aria-hidden=true]';
function scan(root) {
    const ids = new Set();
    for (const card of root.querySelectorAll(cardSelector)) {
        if (card.closest(excluded)) continue;
        const href = card.getAttribute('href') || '';
        const match = href.match(/\\/jobs\\/view\\/(?:[^/?#]*-)?(\\d+)(?:[/?#]|$)/);
        const values = [card.getAttribute('data-occludable-job-id'), card.getAttribute('data-job-id'),
            card.getAttribute('data-job-posting-id'), card.getAttribute('data-entity-urn'), match && match[1]];
        for (const raw of values) {
            const id = (raw || '').match(/^(?:urn:li:(?:fsd_jobPosting|jobPosting):)?(\\d+)$/);
            if (id) { ids.add(id[1]); break; }
        }
    }
    return ids;
}
const ids = new Set();
// Scan all relevant result containers, not just the first matching element.
for (const root of document.querySelectorAll(listSelector)) {
    for (const id of scan(root)) ids.add(id);
}
// Some layouts do not use a known list container. Only consider job IDs
// outside the recognized detail, recommendation and navigation regions.
if (!ids.size) for (const id of scan(document)) ids.add(id);
return [...ids];
"""
SCROLL_RESULTS = """
const roots = [...document.querySelectorAll('.jobs-search-results-list, .scaffold-layout__list, .jobs-search__results-list, .jobs-search-results-list__list, [data-view-name="job-search-results"]')];
const candidates = new Set();
for (const root of roots) {
    candidates.add(root);
    for (const el of root.querySelectorAll('*')) {
        if (el.scrollHeight > el.clientHeight + 2) candidates.add(el);
    }
    for (let el = root.parentElement; el && el !== document.body; el = el.parentElement) candidates.add(el);
}
for (const anchor of document.querySelectorAll('[data-occludable-job-id], [data-job-id], [data-job-posting-id], a[href*="/jobs/view/"]')) {
    if (anchor.closest('.jobs-search__job-details, .scaffold-layout__detail, .jobs-similar-jobs, .jobs-recommended-jobs')) continue;
    for (let el = anchor.parentElement; el && el !== document.body; el = el.parentElement) candidates.add(el);
}
for (const el of candidates) {
    if (!el.getClientRects().length || el.scrollHeight <= el.clientHeight + 2 || !/(auto|scroll)/.test(getComputedStyle(el).overflowY)) continue;
    if (!el.querySelector('[data-occludable-job-id], [data-job-id], [data-job-posting-id], [data-entity-urn], a[href*="/jobs/view/"]')) continue;
    const old = el.scrollTop;
    el.scrollTop += Math.max(1, el.clientHeight * 0.85);
    if (Math.abs(el.scrollTop - old) > 1) return true;
}
return false;
"""


def collect_page(driver):
    ids = {}
    started = time.monotonic()
    last_change = started
    def loaded(browser):
        nonlocal last_change
        address = urlsplit(browser.current_url)
        if not linkedin_url(browser.current_url) or "/jobs/search" not in address.path:
            raise RuntimeError("LinkedIn left the search page. Check your sign-in and run again.")
        now = time.monotonic()
        for job_id in browser.execute_script(SCAN_CARDS):
            if job_id not in ids:
                ids[job_id] = None
                last_change = now
        # A single early card is common while the results list hydrates.
        # Wait at least 4s for a singleton, and until results stabilize.
        if ids and (len(ids) >= 25 or
                    (now - last_change >= 1.25 and (len(ids) > 1 or now - started >= 4))):
            return True
        if not ids and now - started >= 2 and visible(browser, SEARCH_EMPTY):
            return True
        return False
    try:
        wait(driver, loaded, 15)
    except TimeoutException as exc:
        if not ids:
            raise RuntimeError("LinkedIn returned no recognizable job cards or empty-results notice. Inspect the browser; not refreshing this page.") from exc
    idle_scrolls = 0
    for _ in range(32):
        if not ids or len(ids) >= 25 or not driver.execute_script(SCROLL_RESULTS):
            break
        try:
            new = wait(driver, lambda b: [i for i in b.execute_script(SCAN_CARDS) if i not in ids], 1.2)
            ids.update(dict.fromkeys(new))
            idle_scrolls = 0
        except TimeoutException:
            idle_scrolls += 1
            if idle_scrolls >= 4:
                break
    return list(ids)


@contextmanager
def job_tab(driver):
    original, existing = driver.current_window_handle, set(driver.window_handles)
    driver.switch_to.new_window("tab")
    try:
        yield
    finally:
        # Cleanup must not mask the original form error or destroy the search tab.
        try:
            for handle in set(driver.window_handles) - existing:
                try:
                    driver.switch_to.window(handle)
                    driver.close()
                except WebDriverException:
                    print("  Could not close an application tab; close it manually if still visible.", flush=True)
            remaining = driver.window_handles
            if original in remaining:
                driver.switch_to.window(original)
            elif remaining:
                driver.switch_to.window(remaining[0])
        except WebDriverException:
            pass


def applied(driver):
    for el in driver.find_elements(By.CSS_SELECTOR, APPLIED + ", .jobs-apply-button, .post-apply-timeline"):
        if el.is_displayed() and re.search(r"\b(applied|application submitted)\b", el.text, re.I):
            return True
    return False


@contextmanager
def application_batch(driver):
    """Keep one working tab active for all jobs on a collected results page."""
    with job_tab(driver):
        yield


@contextmanager
def next_application(driver):
    """Clean up only tabs opened by this job, keeping its reusable worker."""
    worker = driver.current_window_handle
    existing = set(driver.window_handles)
    try:
        yield
    finally:
        try:
            for handle in set(driver.window_handles) - existing:
                try:
                    driver.switch_to.window(handle)
                    driver.close()
                except WebDriverException:
                    print("  Could not close an employer tab; inspect Chrome.", flush=True)
            remaining = driver.window_handles
            if worker in remaining:
                # Do not activate the LinkedIn results tab between jobs.
                driver.switch_to.window(worker)
            elif remaining:
                # Never reuse the search tab as the application worker.
                driver.switch_to.new_window("tab")
        except WebDriverException:
            pass


def job_action(driver):
    if applied(driver):
        return "applied", None
    return discover(driver, linkedin=True) or False


def external_destination(driver, before, old_url, clicked=None):
    new = [handle for handle in driver.window_handles if handle not in before]
    if new and driver.current_window_handle != new[-1]:
        driver.switch_to.window(new[-1])
    url = driver.current_url
    if url.startswith(("https://", "http://")) and not linkedin_url(url):
        return url
    # LinkedIn sometimes puts its external link in a confirmation dialog.
    dialog = visible(driver, "[role=dialog]")
    if dialog and url == old_url and (clicked is None or not clicked):
        link = action(dialog, {"continue", "continue to application", "apply on company website", "apply on employer website", "go to company website"}, "a[href], button, [role=button]")
        if link:
            if clicked is not None:
                clicked.append(True)
            link.click()
    return False


def posting_id(url, site):
    address = urlsplit(url)
    if site == "Greenhouse":
        match = re.search(r"/jobs/(\d+)/?$", address.path)
        if match:
            return match[1]
        if address.path.rstrip("/") == "/embed/job_app":
            token = parse_qs(address.query).get("token", [""])[0]
            return token if token.isdigit() else None
    if site == "Lever":
        match = re.fullmatch(r"/[^/]+/([a-fA-F0-9]{8}(?:-[a-fA-F0-9]{4}){3}-[a-fA-F0-9]{12})(?:/apply)?/?", address.path)
        if match:
            return match[1]
    return None


def employer_form(driver):
    site = provider(driver.current_url)
    if not site:
        # Some employers embed their Greenhouse board in a careers page.
        for frame in driver.find_elements(By.CSS_SELECTOR, "iframe[src]"):
            src = frame.get_attribute("src")
            if provider(src) == "Greenhouse" and posting_id(src, "Greenhouse") and frame.is_displayed():
                driver.switch_to.frame(frame)
                return "Greenhouse", wait(driver, lambda b: visible(b, FORMS["Greenhouse"]))
        return None, None

    job = posting_id(driver.current_url, site)
    if not job:
        return None, None

    def form_or_link(browser):
        form = visible(browser, FORMS[site])
        if form:
            return "form", form
        result = discover(browser)
        link = result[1] if result else None
        if link:
            url = link.get_attribute("href")
            if not url or (provider(url) == site and posting_id(url, site) == job):
                return "open", link
        return False
    kind, element = wait(driver, form_or_link)
    if kind == "open":
        click_apply(driver, element)
        element = wait(driver, lambda b: visible(b, FORMS[site]))
    if posting_id(driver.current_url, site) != job:
        return None, None
    return site, element


def fill_form(form, site, profile):
    for key, selector in FIELDS[site].items():
        if not profile.get(key):
            continue
        for field in form.find_elements(By.CSS_SELECTOR, selector):
            if not field.is_enabled() or field.get_property("value") or field.get_dom_attribute("readonly") is not None:
                continue
            if field.is_displayed() or key == "resume":
                field.send_keys(profile[key])
                break


def missing(driver, form):
    return driver.execute_script("""
        const form = arguments[0];
        const label = f => f.labels?.[0]?.innerText || f.getAttribute('aria-label') ||
            document.getElementById(f.getAttribute('aria-labelledby'))?.innerText || f.name || 'required field';
        const answered = f => {
            if (['radio', 'checkbox'].includes(f.type)) return f.checked;
            if (f.type === 'file') return f.files.length > 0;
            if (f.getAttribute('role') === 'combobox' && f.closest('.select__control')
                ?.querySelector('.select__single-value, .select__multi-value')) return true;
            return Boolean(f.value?.trim());
        };
        for (const f of form.querySelectorAll('input, select, textarea')) {
            if (f.disabled || f.type === 'hidden') continue;
            if ((f.willValidate && !f.validity.valid) || f.getAttribute('aria-invalid') === 'true' ||
                (f.getAttribute('aria-required') === 'true' && !answered(f))) return label(f);
        }
        // Both providers also mark some required questions on a group, not an input.
        const groups = form.querySelectorAll('[role=group][aria-required=true], .application-question:has(.application-label .required)');
        for (const group of groups) {
            const fields = group.querySelectorAll('input:not([type=hidden]):not(:disabled), select, textarea');
            if (fields.length && ![...fields].some(answered) &&
                !group.querySelector('button[aria-label*="remove" i], .file-upload__filename')) {
                return group.querySelector('.application-label')?.innerText || label(group);
            }
        }
        return '';
    """, form)


def receipt(driver):
    # Limit free-text checks to visible acknowledgements, not the description or page source.
    selector = "h1, h2, h3, [role=alert], [role=status], .artdeco-toast-item__message, " \
               ".application-confirmation, #application_confirmation, .postings-application-confirmation"
    for element in driver.find_elements(By.CSS_SELECTOR, selector):
        if element.is_displayed() and re.search(
                r"application (was |has been )?(sent|submitted|received)|"
                r"(received|submitted) your application|thank(s| you) for applying",
                element.text, re.I):
            return True
    return False


def handoff(driver, db, job_id, reason, interactive):
    url = driver.current_url
    print(f"  {reason} — {url}")
    if not interactive:
        with db:
            db.execute("INSERT OR IGNORE INTO jobs(job_id,status,url) VALUES (?, 'skipped', ?)", (job_id, url))
        return "skipped"
    if not reserve(db, job_id, url):
        return "already recorded"
    print("  Finish in the browser. Once done, choose the result in this terminal.")
    while True:
        answer = input("  [a] Submitted and confirmed, [s] Skip without submitting, [Enter] Unsure: ").strip().lower()
        if answer in {"a", "s", "skip", ""}:
            break
        print("  Enter a, s (skip), or press Enter if unsure.", flush=True)
    status = {"a": "reported submitted", "s": "skipped", "skip": "skipped"}.get(answer, "unconfirmed")
    if status == "skipped":
        remember_manual_skip(db, job_id, url)
    record(db, job_id, status, url)
    return status


def processing_error(driver):
    return visible(driver, "[role=dialog] [aria-invalid=true], .artdeco-inline-feedback--error, "
                           "form [aria-invalid=true], form .field-error, form .error-message")


def verification(driver):
    return visible(driver, "iframe[src*='hcaptcha.com'][title*='challenge' i], "
                           "iframe[src*='recaptcha'][title*='challenge' i], "
                           "iframe[title*='checkbox for hCaptcha' i], iframe[title='reCAPTCHA']")


def finish_unconfirmed(db, job_id, url, interactive):
    if interactive:
        print("  The final button was clicked. Check the browser for a receipt or a verification step.")
        result = input("  [a] Receipt confirmed, [Enter] keep unconfirmed: ").strip().lower()
        if result == "a":
            record(db, job_id, "reported submitted", url)
            return "reported submitted"
    return "unconfirmed"


def complete_form(driver, db, job_id, site, form, options):
    if site != "Easy Apply":
        origin = driver.execute_script("return location.href")
        if provider(origin) != site or not posting_id(origin, site):
            return handoff(driver, db, job_id, "The employer redirected the form", options.assist)
        fill_form(form, site, options.profile_data)
    for _ in range(12):
        if (site == "Easy Apply" and getattr(options, "prefill_review", False)
                and linkedin_url(driver.current_url) and not verification(driver)):
            try:
                assisted_prefill(driver, form, options)
            except (WebDriverException, OSError, ValueError) as exc:
                print(f"  Prefill stopped ({type(exc).__name__}); review the form manually.")
        field = missing(driver, form)
        final = action(form, SUBMIT)
        if site == "Lever" and not final:
            final = action(form, {"submit"}, "button[type=submit], input[type=submit]")
        if field or (final and not final.is_enabled()):
            return handoff(driver, db, job_id, f"Check {field or 'the disabled submit button'}", options.assist)
        if final:
            if verification(driver):
                return handoff(driver, db, job_id, "Complete the employer verification", options.assist)
            if options.review:
                return handoff(driver, db, job_id, "Application ready to review and submit", True)
            url = driver.current_url
            if not reserve(db, job_id, url):
                return "already recorded"
            final.click()
            try:
                def result(browser):
                    if receipt(browser):
                        return "submitted"
                    if processing_error(browser):
                        return "rejected"
                    return "verification" if verification(browser) else False
                outcome = wait(driver, result, 12)
            except TimeoutException:
                outcome = "unconfirmed"
            if outcome in {"unconfirmed", "verification"}:
                return finish_unconfirmed(db, job_id, url, options.assist)
            if outcome == "rejected":
                record(db, job_id, "skipped", url)
                return handoff(driver, db, job_id, "The form flagged a field for correction", options.assist)
            record(db, job_id, outcome, url)
            return outcome
        advance = action(form, NEXT) if site == "Easy Apply" else None
        if not advance or not advance.is_enabled():
            return handoff(driver, db, job_id, "This form needs a manual step", options.assist)
        # A modal may be reused across steps or replaced completely.
        old_text = form.text
        advance.click()
        def changed(browser):
            current = visible(browser, FORMS[site])
            return current if current and (current.text != old_text or processing_error(browser)) else False
        try:
            form = wait(driver, changed)
        except TimeoutException:
            return handoff(driver, db, job_id, "The application did not advance", options.assist)
        if processing_error(driver):
            return handoff(driver, db, job_id, "The form needs an answer", options.assist)
    return handoff(driver, db, job_id, "Review the remaining application steps", options.assist)


def external_recorded(db, url):
    key = identity(url)
    if not key:
        return False
    for stored_id, stored_url, status in db.execute(
            "SELECT job_id, url, status FROM jobs WHERE status IN ('submitted', 'reported submitted', 'already applied', 'unconfirmed')"):
        if stored_id == key or identity(stored_url) == key:
            return status
    return False


def assisted_prefill(driver, form, options, job=None):
    """Fill only a verified current form; leave submission and attestations manual."""
    count = fill_current_step(driver, options.profile_data, root=form)
    count += fill_answers(driver, form, getattr(options, "approved_answers", {}))
    letter_prepared = False
    if getattr(options, "cover_letters", False) and job and job.description and options.profile_data.get("resume"):
        try:
            letter_prepared = bool(fill_cover_letter(driver, form, job, options.profile_data, HOME / "cover_letters"))
        except (NoSuchWindowException, InvalidSessionIdException):
            raise
        except Exception as exc:
            # Optional document parsers have different error types. A broken
            # letter must not suppress screening questions on a usable form.
            print(f"  Check the cover letter manually ({type(exc).__name__}). Continuing with questions.", flush=True)
            mark_navigation(driver, "COVER_LETTER_FAILED")
        if letter_prepared:
            print("  Cover letter prepared. Check the text or attachment in Chrome.", flush=True)
    if getattr(options, "learn_answers", False):
        count += learn_current_answers(driver, form, options.approved_answers, options.answers or HOME / "answers.json")
    if count:
        print(f"  Entered {count} new contact, resume or answer field(s). Verify uploads in Chrome.", flush=True)
    elif not letter_prepared:
        print("  No new fields filled. Existing entries were left in place.", flush=True)
    pending = remaining_required(driver, form)
    mark_navigation(driver, f"PREFILL fields={count} letter={int(letter_prepared)} review={len(pending)}")
    if pending:
        print(f"  {len(pending)} required field(s) still need manual review:", flush=True)
        for label in pending:
            print("    - " + label, flush=True)
        if not getattr(options, "learn_answers", False):
            print("  To be prompted for ordinary questions on future runs, use --prefill-review --learn-answers.", flush=True)
        print("  Check these in Chrome. Complete sensitive questions and unsupported controls yourself.", flush=True)
    else:
        print("  No outstanding required fields recognized. Review the whole form in Chrome before submitting.", flush=True)
    return count


def review_forms(driver):
    """Later application steps can omit both the resume and email controls."""
    forms = form_candidates(driver)
    # Accept explicitly identified application steps for assisted review only.
    # Keep the stricter form_candidates() requirement for automatic submission.
    selector = ("form#application-form, form#application_form, form[data-testid=application-form], "
                "form[data-automation-id=jobApplicationForm], form[aria-label='Job application' i]")
    for form in driver.find_elements(By.CSS_SELECTOR, selector):
        if (form not in forms and form.is_displayed() and
                form.find_elements(By.CSS_SELECTOR, "input:not([type=hidden]), select, textarea, [role=combobox]")):
            forms.append(form)
    return forms


def wait_for_review_forms(driver, seconds=4):
    """Wait for the same form to survive two polls before entering anything."""
    previous = None
    saw_form = False

    def stable(browser):
        nonlocal previous, saw_form
        try:
            current = review_forms(browser)
        except StaleElementReferenceException:
            saw_form = True
            previous = None
            return False
        saw_form |= bool(current)
        if current and current == previous:
            return current
        previous = current
        return False

    try:
        return wait(driver, stable, seconds)
    except TimeoutException:
        # Never fall back to page-wide filling if a form is being replaced.
        return None if saw_form else []


def fill_open_employer_step(driver, options, job=None):
    """Autofill the current document only. Never discover/click Apply or navigate."""
    current = driver.current_url
    if not https_url(current) or linkedin_url(current):
        print("  Cannot autofill this page. Check the open employer tab in Chrome.", flush=True)
        return 0
    if not any(options.profile_data.values()):
        print("  Applicant profile is empty. Run py main.py --setup before autofill.", flush=True)
        return 0
    if challenge(driver, allow_passive_badge=True):
        mark_navigation(driver, "PREFILL_VERIFICATION")
        print("  Complete any active verification yourself before autofill.", flush=True)
        return 0
    if workday_resume_step(current):
        count, message = attach_resume_on_step(driver, options.profile_data)
        print("  " + message, flush=True)
        return count
    # Eager Chrome navigation can return before client-rendered fields exist.
    # Wait on this document only, then recheck the URL and verification state.
    forms = wait_for_review_forms(driver)
    if forms is None:
        mark_navigation(driver, "PREFILL_FORM_CHANGING")
        print("  The application is still changing. Wait for it to settle, then type f.", flush=True)
        return 0
    if driver.current_url != current:
        mark_navigation(driver, "PREFILL_PAGE_CHANGED")
        print("  The page changed; inspect the current step before autofill.", flush=True)
        return 0
    if challenge(driver, allow_passive_badge=True):
        mark_navigation(driver, "PREFILL_VERIFICATION")
        print("  Complete any active verification yourself before autofill.", flush=True)
        return 0
    if len(forms) == 1:
        try:
            return assisted_prefill(driver, forms[0], options, job)
        except StaleElementReferenceException:
            mark_navigation(driver, "PREFILL_FORM_REPLACED")
            print("  The site replaced the form. Check what was saved, then type f on the current step.", flush=True)
            return 0
    if len(forms) > 1:
        mark_navigation(driver, "PREFILL_MULTIPLE_FORMS")
        print("  Multiple forms found; complete the intended form manually.", flush=True)
        return 0
    count = fill_current_step(driver, options.profile_data)
    mark_navigation(driver, f"PREFILL_CONTACT_ONLY fields={count}")
    print("  No identifiable application form found. Only contact and resume fields were checked.", flush=True)
    if not count:
        print("  No new fields found. Open the application or advance in Chrome, then type f for the new step.", flush=True)
    else:
        print(f"  Entered {count} field(s). Check the remaining questions in Chrome.", flush=True)
    return count


def review_employer(driver, db, job_id, options, job=None):
    """Keep an employer application in the browser until the user reports its outcome."""
    url = driver.current_url
    if not https_url(url) or linkedin_url(url):
        return handoff(driver, db, job_id, "Employer destination could not be verified", options.assist)
    previous_status = external_recorded(db, url)
    if previous_status:
        print("  Employer posting already recorded; not opening a second application.")
        if job_id != identity(url):
            record(db, job_id, previous_status, url)
        return "already recorded"
    if not getattr(options, "retry_skipped", False) and manually_skipped(db, job_id, url):
        print("  Previously skipped by you; moving on.", flush=True)
        return "skipped"
    if options.skip_incomplete:
        # Inspect the actual verified form before skipping. Do not type or upload
        # anything until the applicant chooses autofill in review mode.
        ensure_queue(db)
        if not options.profile_data:
            return incomplete(db, job_id, url, "Applicant profile missing; run --setup", options)
        try:
            form, reason = locate_application(driver, url, wait)
            if form is None:
                return incomplete(db, job_id, url, reason or "Application form not recognized", options)
            issues = preview_required(driver, form, options.profile_data)
        except WebDriverException as exc:
            return incomplete(db, job_id, url, "Could not inspect employer form: " + type(exc).__name__, options)
        if issues:
            return incomplete(db, job_id, url, "Required manual answers: " + "; ".join(issues[:12]), options)
        if not options.review:
            return incomplete(db, job_id, url, "Recognized form requires review; rerun with --review", options)
        print("  Current required fields look fillable. Review before entering data.", flush=True)
        url = driver.current_url
    elif not options.assist:
        print("  External applications require review; skipped.")
        return "skipped"
    key = identity(url)
    scope = account_scope(url) if getattr(options, "accounts", False) else None
    print(f"  {platform(url)}: {url}", flush=True)
    print("  Verify the employer and job. Only select autofill on a genuine application page.")
    # Reserve the canonical employer key before any possible manual submission.
    if not reserve(db, key, url):
        return "already recorded"
    if job_id != key and not reserve(db, job_id, url):
        record(db, key, "skipped", url)
        return "already recorded"
    status = "unconfirmed"
    if getattr(options, "prefill_review", False) and options.profile_data:
        try:
            fill_open_employer_step(driver, options, job)
        except (WebDriverException, OSError, ValueError) as exc:
            print(f"  Prefill stopped ({type(exc).__name__}); continue manually in Chrome.", flush=True)
    while True:
        driver.switch_to.default_content()
        current = driver.current_url
        print(f"  Current page: {current}")
        account_hint = ", [c] Account assistance" if scope else ""
        if scope and account_scope(current) == scope:
            try:
                if account_form(driver):
                    print("  Workday account form detected. Use c for registration or saved sign-in.", flush=True)
            except WebDriverException:
                print("  Account page is still loading; inspect it in Chrome.", flush=True)
        answer = input("  [f] Autofill this step" + account_hint + ", [a] Submitted and confirmed, [s] Skip without submitting, [Enter] Unsure: ").strip().lower()
        mark_navigation(driver, {"f":"AUTOFILL", "c":"ACCOUNT", "a":"REPORTED_SUBMITTED", "s":"SKIP", "skip":"SKIP", "":"UNSURE"}.get(answer, "OTHER_REVIEW_ACTION"))
        if answer == "c" and scope:
            try:
                print("  " + assist_account(driver, scope, options.profile_data.get("email", "")), flush=True)
            except (WebDriverException, OSError, ValueError) as exc:
                print(f"  Account assistance stopped ({type(exc).__name__}); continue manually.", flush=True)
            continue
        if answer == "f":
            # The applicant may have advanced in Chrome while the terminal was
            # waiting. Re-read the current page instead of using the old URL.
            current = driver.current_url
            if not https_url(current) or linkedin_url(current) or not options.profile_data:
                print("  Cannot autofill this page; finish manually.")
                continue
            if driver.current_url != current:
                print("  The page changed; verify the new page before autofill.")
                continue
            try:
                fill_open_employer_step(driver, options, job)
            except (WebDriverException, OSError, ValueError) as exc:
                print(f"  Autofill stopped ({type(exc).__name__}); complete this step manually.")
            print("  Staying on this application. Advance manually in Chrome when ready.", flush=True)
            continue
        if answer not in {"a", "s", "skip", ""}:
            print("  Enter f, a, s (skip), or press Enter if unsure.", flush=True)
            continue
        status = {"a": "reported submitted", "s": "skipped", "skip": "skipped"}.get(answer, "unconfirmed")
        break
    if status == "skipped":
        remember_manual_skip(db, job_id, url, key)
    record(db, key, status, url)
    ensure_queue(db)
    if status == "reported submitted":
        clear_queue(db, key)
    elif status == "unconfirmed":
        enqueue(db, key, url, "Manual outcome unconfirmed; verify employer receipt")
    if job_id != key:
        record(db, job_id, status, url)
    return status


def incomplete(db, key, url, reason, options):
    # Preserve a possible submission. Skipping must never overwrite it.
    row = db.execute("SELECT status FROM jobs WHERE job_id=?", (key,)).fetchone()
    if row and row[0] in LOCKED:
        enqueue(db, key, url, "Check recorded application: " + reason)
        return row[0]
    if options.skip_incomplete:
        record(db, key, "skipped incomplete", url)
        db.execute("CREATE TABLE IF NOT EXISTS application_skips (job_id TEXT PRIMARY KEY, reason TEXT NOT NULL)")
        with db:
            db.execute("INSERT OR REPLACE INTO application_skips(job_id,reason) VALUES(?,?)", (key, reason))
        clear_queue(db, key)
        print("  Skipped: " + reason, flush=True)
        return "skipped incomplete"
    enqueue(db, key, url, reason)
    print("  Queued: " + reason, flush=True)
    return "needs review"


def skip_reason(db, key, status):
    if status == "skipped" and manually_skipped(db, key):
        return "Explicitly skipped by applicant"
    if status != "skipped incomplete":
        return ""
    row = db.execute("SELECT reason FROM application_skips WHERE job_id=?", (key,)).fetchone()
    return row[0] if row else ""


def browser_alive(driver):
    try:
        return bool(driver.window_handles)
    except WebDriverException:
        return False


def run_autonomous(driver, db, options):
    """Batch discovery, preparation and optional submission on supported employer sites."""
    ensure_queue(db)
    answers = load_answers(options.answers or HOME / "answers.json")
    options.approved_answers = answers
    required = ("first_name", "last_name", "email", "phone", "resume")
    if any(not options.profile_data.get(k) for k in required):
        raise ValueError("Run --setup and complete your applicant profile before --auto-apply.")
    jobs = ranked_jobs(options.board or DEFAULT_BOARDS, options)
    counts = Counter()
    attempted = 0
    driver.get("about:blank")
    for score, job, notes in jobs:
        key = identity(job.url)
        if not key or external_recorded(db, job.url):
            counts["previously recorded"] += 1
            continue
        if not options.retry_skipped and (manually_skipped(db, key, job.url) or db.execute("SELECT 1 FROM jobs WHERE job_id=? AND status='skipped incomplete'", (key,)).fetchone()):
            counts["previously skipped"] += 1
            continue
        if not options.retry_queued and db.execute("SELECT 1 FROM employer_review WHERE job_id=?", (key,)).fetchone():
            counts["already queued"] += 1
            continue
        if attempted >= options.auto_limit:
            break
        attempted += 1
        options.reporter.start(key, job.url, platform(job.url), job.title, job.company, job.location, job.description)
        print(f"Employer job {attempted}: {job.title} | {job.company} | {job.location} | fit {score}", flush=True)
        try:
            with job_tab(driver):
                form = None
                reason = ""
                for attempt in range(options.retries + 1):
                    try:
                        driver.get(job.url)
                        form, reason = prepare(driver, job.url, options.profile_data, answers, wait,
                                               job=job, letter_directory=HOME / "cover_letters" if options.cover_letters else None,
                                               learn_path=(options.answers or HOME / "answers.json") if options.learn_answers else None)
                        if not form and reason.startswith("Application form not recognized") and attempt < options.retries:
                            print(f"  Retrying slow application form ({attempt + 1}/{options.retries})", flush=True)
                            time.sleep(min(2 ** attempt, 5))
                            continue
                        break
                    except (TimeoutException, StaleElementReferenceException, NoSuchWindowException) as exc:
                        reason = "Pre-submission browser error: " + type(exc).__name__
                        if not browser_alive(driver) or attempt == options.retries:
                            break
                        print(f"  Retrying preparation ({attempt + 1}/{options.retries})", flush=True)
                        time.sleep(min(2 ** attempt, 5))
                    except (OSError, ValueError, ImportError) as exc:
                        reason = "Could not prepare application: " + type(exc).__name__
                        break
                if not form:
                    if options.learn_answers:
                        print("  " + (reason or "Form not recognized") + "; keeping application open for review.", flush=True)
                        outcome = review_employer(driver, db, key, options, job)
                        options.reporter.finish(key, outcome, reason or "Manual completion required")
                        counts[outcome] += 1
                        continue
                    outcome = incomplete(db, key, job.url, reason or "Form not recognized", options)
                    options.reporter.finish(key, outcome, reason or "Form not recognized")
                    counts[outcome] += 1
                    continue
                if not options.submit_approved:
                    enqueue(db, key, job.url, "Prepared successfully; submission not enabled")
                    options.reporter.finish(key, "prepared", "Submission not enabled")
                    counts["prepared"] += 1
                    continue
                # Recheck the identity and form immediately before the final click.
                if not eligible_url(driver.current_url, key) or challenge(driver) or unresolved(autonomous_fields(driver, form)):
                    outcome = incomplete(db, key, job.url, "Final safety check failed", options)
                    options.reporter.finish(key, outcome, "Final safety check failed")
                    counts[outcome] += 1
                    continue
                final = autonomous_button(driver, form, SUBMIT_LABELS)
                if not final:
                    outcome = incomplete(db, key, job.url, "Final submit control changed", options)
                    options.reporter.finish(key, outcome, "Final submit control changed")
                    counts[outcome] += 1
                    continue
                if external_recorded(db, job.url) or not reserve(db, key, job.url):
                    options.reporter.finish(key, "previously recorded")
                    counts["previously recorded"] += 1
                    continue
                # Reserve before clicking; a crash or missing receipt must never cause a retry.
                try:
                    final.click()
                    wait(driver, receipt, 15)
                except (TimeoutException, WebDriverException):
                    enqueue(db, key, job.url, "Submission unconfirmed; verify with employer before retrying")
                    options.reporter.finish(key, "unconfirmed", "No confirmed employer receipt")
                    counts["unconfirmed"] += 1
                    continue
                record(db, key, "submitted", job.url)
                clear_queue(db, key)
                options.reporter.finish(key, "submitted")
                counts["submitted"] += 1
                print("  Submission receipt detected.", flush=True)
        except WebDriverException as exc:
            reason = "Browser error: " + type(exc).__name__
            outcome = incomplete(db, key, job.url, reason, options)
            options.reporter.finish(key, outcome, reason)
            counts[outcome] += 1
            if not browser_alive(driver):
                print("  Browser session ended. History is saved; restart the command to resume.", flush=True)
                break
        finally:
            time.sleep(options.auto_delay)
        if not browser_alive(driver):
            print("  Browser session ended. History is saved; restart the command to resume.", flush=True)
            break
    print("Autonomous results:", ", ".join(f"{n} {status}" for status, n in counts.items()) or "no matching jobs")


def run_company_sites(driver, db, options):
    counts = Counter()
    direct = list(options.apply_url)
    if options.urls_file:
        direct += [line.strip() for line in options.urls_file.read_text(encoding="utf-8-sig").splitlines()
                   if line.strip() and not line.lstrip().startswith("#")]
    jobs = ranked_jobs(options.board or DEFAULT_BOARDS, options) if options.company_sites or options.company_only else []
    metadata = {identity(job.url): job for score, job, notes in jobs[:options.company_limit]}
    for score, job, notes in jobs[:options.company_limit]:
        print(f"  Fit {score}: {job.title} | {job.company} | {job.location} | " + "; ".join(notes))
        direct.append(job.url)
    seen = set()
    # A stable blank tab stays open while per-job tabs are closed.
    if driver is not None:
        driver.get("about:blank")
    for url in direct:
        key = identity(url)
        if not key or linkedin_url(url):
            print(f"  Skipping invalid employer URL: {url}")
            counts["invalid URL"] += 1
            continue
        if key in seen or external_recorded(db, url):
            counts["previously recorded"] += 1
            continue
        if not getattr(options, "retry_skipped", False) and manually_skipped(db, key, url):
            print(f"  Previously skipped by you: {url}", flush=True)
            counts["previously skipped"] += 1
            continue
        seen.add(key)
        job = metadata.get(key)
        if job:
            options.reporter.start(key, url, platform(url), job.title, job.company, job.location, job.description)
            if options.list_only:
                print(f"  {job.title} | {job.company} | {url}", flush=True)
                options.reporter.finish(key, "listed")
                counts["listed"] += 1
                continue
        with job_tab(driver):
            try:
                driver.get(url)
                if job is None:
                    details = public_posting_details(driver)
                    if options.career_fit and not title_matches(details["title"], options.keywords):
                        counts["filtered by title"] += 1
                        continue
                    options.reporter.start(key, url, platform(url), **details)
                    print(f"  {details['title']} | {details['company']}", flush=True)
                print(f"Employer job: {url}", flush=True)
                status = "listed" if options.list_only else review_employer(driver, db, key, options, job)
            except WebDriverException as exc:
                print(f"  Browser error ({type(exc).__name__}); job not confirmed.")
                row = db.execute("SELECT status FROM jobs WHERE job_id=?", (key,)).fetchone()
                status = row[0] if row else "skipped"
        options.reporter.finish(key, status, skip_reason(db, key, status))
        counts[status] += 1
        print(f"  Outcome: {status}", flush=True)
    print("Employer results:", ", ".join(f"{n} {status}" for status, n in counts.items()) or "no matching jobs")


def public_posting_details(driver):
    # Use specific page headings and structured job metadata; never scrape form answers.
    return driver.execute_script("""
    const first = selectors => {
      for (const s of selectors) {
        const e=document.querySelector(s);
        if(e && e.innerText.trim()) return e.innerText.trim();
      }
      return '';
    };
    let data={};
    for(const el of document.querySelectorAll('script[type="application/ld+json"]')){
      try{
        const raw=JSON.parse(el.textContent);
        const list=Array.isArray(raw)?raw:(raw['@graph']||[raw]);
        const job=list.find(x=>x['@type']==='JobPosting');
        if(job){data=job;break;}
      }catch{}
    }
    const title=(typeof data.title==='string' && data.title.trim()) ||
        first(['.job-details-jobs-unified-top-card__job-title', '.jobs-unified-top-card__job-title',
               '[data-view-name=job-title]', '[data-automation-id=jobPostingHeader] h2',
               'main h1', 'h1', '.posting-headline h2']);
    const company=data.hiringOrganization?.name || first(['.job-details-jobs-unified-top-card__company-name','.jobs-unified-top-card__company-name','.company-name']);
    const description=first(['#job-details','.jobs-description__content','.jobs-description-content__text','#content','.posting-page .section-wrapper','.job-description','[data-automation-id=jobPostingDescription]']);
    const location=first(['.job-details-jobs-unified-top-card__tertiary-description-container','.jobs-unified-top-card__bullet','.location','[data-automation-id=locations]']);
    return {title, company:typeof company==='string'?company:'',description,location};
    """)


def linkedin_details(driver):
    details = public_posting_details(driver)
    if not details["title"] and linkedin_url(driver.current_url):
        # The tab title often loads before a dynamic job heading. Use only its
        # job segment, never matches in the company name or description.
        title, sep, _ = driver.title.partition(" | ")
        if sep:
            details["title"] = re.sub(r"^\(\d+\)\s*", "", title).strip()
    return details


def apply_job(driver, db, job_id, options):
    url = f"{LINKEDIN}/jobs/view/{job_id}/"
    driver.get(url)
    posting = posting_details(driver, wait)
    details = linkedin_details(driver)
    if (options.career_fit or not options.keywords) and not title_matches(details["title"], options.keywords):
        return "filtered by title" if details["title"] else "title unavailable"
    posting.description = details["description"] = posting.description or details["description"]
    posting.company = details["company"] = posting.company or details["company"]
    if options.career_fit:
        decision = assess(posting, options)
        if decision.rejected:
            print("  Filtered: " + "; ".join(decision.rejected))
            return "filtered"
        rating = str(decision.score) if posting.description else "not assessed (description unavailable)"
        print(f"  Fit score {rating}: " + "; ".join(decision.notes))
    options.reporter.start(job_id, url, "LinkedIn", header=posting.header, **details)
    if options.list_only:
        print(f"  {details['title']} | {details['company']} | {url}", flush=True)
        return "listed"
    try:
        site, button = search_apply(driver, wait, linkedin=True, expected_job=job_id, check_applied=applied, seconds=20, easy_only=options.easy_apply_only)
    except TimeoutException:
        if options.easy_apply_only:
            print(f"  No eligible Easy Apply button at {url}")
            return "not easy apply"
        print(f"  No available Apply button at {url}")
        print(f"  Browser URL: {driver.current_url}")
        print(f"  Page title: {driver.title}")
        if options.review and not options.skip_incomplete:
            return handoff(driver, db, job_id,
                           "Inspect this job in Chrome; the Apply control was not recognized", True)
        return "skipped"
    if site == "applied":
        if reserve(db, job_id, url):
            record(db, job_id, "already applied", url)
        return "already applied"
    print(f"  {driver.title or url} | {site}")
    before, old_url = set(driver.window_handles), driver.current_url
    try:
        click_apply(driver, button)
    except (StaleElementReferenceException, ElementClickInterceptedException):
        try:
            site, button = search_apply(driver, wait, linkedin=True, expected_job=job_id, check_applied=applied, seconds=8, easy_only=options.easy_apply_only)
            if site == "applied":
                record(db, job_id, "already applied", url)
                return "already applied"
            click_apply(driver, button)
        except (TimeoutException, StaleElementReferenceException, ElementClickInterceptedException):
            return handoff(driver, db, job_id, "Apply control disappeared or was obstructed", options.assist)
    if site == "Easy Apply":
        try:
            form = wait(driver, lambda b: visible(b, FORMS[site]))
        except TimeoutException:
            return handoff(driver, db, job_id, "LinkedIn needs an extra application step", options.assist)
    else:
        try:
            confirmation_clicked = []
            wait(driver, lambda b: external_destination(b, before, old_url, confirmation_clicked), 12)
        except TimeoutException:
            return handoff(driver, db, job_id, "Open the employer application manually", options.assist)
        options.reporter.details(job_id, source="External / " + platform(driver.current_url))
        job = Job(details["title"], details["company"], details["location"], url, details["description"])
        return review_employer(driver, db, job_id, options, job)
    options.reporter.details(job_id, source=site)
    print(f"  {site}")
    return complete_form(driver, db, job_id, site, form, options)


def run(driver, db, options):
    seen, counts = set(), Counter()
    try:
        queries = [options.keywords] if options.keywords else QUERIES
        searches = [(q, options.location, False) for q in queries]
        if options.career_fit and not options.no_remote:
            searches += [(q, "United States", True) for q in queries]
        first = search_url(*searches[0][:2], 0, options.career_fit, searches[0][2], options.easy_apply_only)
        reuse_first = sign_in(driver, first)
        for keywords, location, remote in searches:
            print(f"Search: {keywords} | {location or 'any location'}" + (" | remote" if remote else ""), flush=True)
            page_signatures = set()
            for page in range(options.pages):
                target = search_url(keywords, location, page, options.career_fit, remote, options.easy_apply_only)
                print(f"  Loading results page {page + 1}/{options.pages}...", flush=True)
                if not (reuse_first and same_search(driver.current_url, target)):
                    print("  Navigating to a new search page (not a job refresh).", flush=True)
                    open_linkedin_search(driver, target)
                reuse_first = False
                page_ids = collect_page(driver)
                print(f"  Found {len(page_ids)} listings.", flush=True)
                if not page_ids:
                    print("  No results; ending this search.", flush=True)
                    break
                signature = frozenset(page_ids)
                if signature in page_signatures:
                    print("  LinkedIn returned the same job IDs again; stopping pagination for this search.", flush=True)
                    break
                page_signatures.add(signature)
                if getattr(options, "search_check", False):
                    print("  Search check: " + ", ".join(page_ids), flush=True)
                    counts["discovered"] += len(signature - seen)
                    seen.update(signature)
                    continue
                candidates = []
                duplicate_count = recorded_count = skipped_count = 0
                for job_id in page_ids:
                    if job_id in seen:
                        duplicate_count += 1
                        continue
                    seen.add(job_id)
                    existing = db.execute("SELECT status FROM jobs WHERE job_id=?", (job_id,)).fetchone()
                    if existing and existing[0] in LOCKED:
                        recorded_count += 1
                        counts["previously recorded"] += 1
                        print(f"  History excluded {job_id}: {existing[0]}", flush=True)
                        continue
                    if not getattr(options, "retry_skipped", False) and manually_skipped(db, job_id):
                        print(f"  Previously skipped by you: LinkedIn job {job_id}", flush=True)
                        counts["previously skipped"] += 1
                        skipped_count += 1
                        continue
                    score = 0
                    if options.career_fit and getattr(options, "rank_first", False):
                        print(f"  Pre-ranking listing {job_id}...", flush=True)
                        try:
                            with job_tab(driver):
                                driver.get(f"{LINKEDIN}/jobs/view/{job_id}/")
                                posting = posting_details(driver, wait)
                                if not title_matches(linkedin_details(driver)["title"], options.keywords):
                                    counts["filtered by title"] += 1
                                    continue
                                decision = assess(posting, options)
                            if decision.rejected:
                                print(f"  Filtered {job_id}: " + "; ".join(decision.rejected), flush=True)
                                counts["filtered"] += 1
                                continue
                            score = decision.score
                        except WebDriverException:
                            print(f"  Could not inspect {job_id}; retaining for review.", flush=True)
                    candidates.append((score, job_id))
                print(f"  Eligible to open: {len(candidates)} | history: {recorded_count} | skipped: {skipped_count} | duplicate: {duplicate_count}", flush=True)
                if not candidates:
                    continue
                print("  Keeping one application tab open for this batch.", flush=True)
                with application_batch(driver):
                    for _, job_id in sorted(candidates, key=lambda item: -item[0]):
                        print(f"LinkedIn job {job_id}", flush=True)
                        mark_navigation(driver, "LINKEDIN_JOB_START")
                        with next_application(driver):
                            try:
                                status = apply_job(driver, db, job_id, options)
                            except WebDriverException as exc:
                                print(f"  Browser error ({type(exc).__name__}): {exc.msg.splitlines()[0]}")
                                stored = db.execute("SELECT status FROM jobs WHERE job_id=?", (job_id,)).fetchone()
                                status = stored[0] if stored else "skipped"
                        options.reporter.finish(job_id, status, skip_reason(db, job_id, status))
                        mark_navigation(driver, "LINKEDIN_JOB_END_" + ("SKIP" if status.startswith("skipped") else "OTHER"))
                        print(f"  {status}", flush=True)
                        counts[status] += 1
    finally:
        print("Results:", ", ".join(f"{n} {s}" for s, n in counts.items()) or "no jobs processed")


def main():
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("--keywords", help="LinkedIn job search terms; overrides career preset titles")
    parser.add_argument("--location", default="", help="City, state, or region")
    parser.add_argument("--pages", type=int, default=3, help="Maximum search pages per run (default: 3)")
    parser.add_argument("--profile", type=Path, help="Applicant JSON (default: ~/.job-applying/profile.json)")
    parser.add_argument("--setup", action="store_true", help="Create or update your local applicant profile")
    parser.add_argument("--browser-check", action="store_true", help="Test Chrome startup on a local page without opening job sites")
    parser.add_argument("--navigation-debug", action="store_true", help="Log browser reloads, document loads, tab switches and errors without form data")
    parser.add_argument("--search-check", action="store_true", help="Read LinkedIn search result IDs only, ignoring history; no applications opened")
    parser.add_argument("--browser-profile", type=Path, help="Alternative dedicated Chrome user-data directory for diagnostics")
    parser.add_argument("--chrome-driver", type=Path, help="Optional matching local ChromeDriver executable; bypasses Selenium Manager")
    parser.add_argument("--history", action="store_true", help="List previously recorded applications and links")
    parser.add_argument("--report", action="store_true", help="Regenerate the latest local application summary without opening Chrome")
    parser.add_argument("--easy-apply-only", action="store_true", help="Request LinkedIn Easy Apply listings and skip jobs without a confirmed Easy Apply button")
    parser.add_argument("--career-fit", action="store_true", help="Find Solution Engineer and Solutions Engineer roles with career filters and manual review")
    parser.add_argument("--list-only", action="store_true", help="List matching jobs and links in the report without starting applications")
    parser.add_argument("--rank-first", action="store_true", help="Pre-score all LinkedIn listings on each page before review; slower startup")
    parser.add_argument("--min-base", type=int, default=110000, help="Minimum annual base salary for career-fit (default: 110000)")
    parser.add_argument("--preferred-base", type=int, default=140000, help="Preferred annual base salary (default: 140000)")
    parser.add_argument("--target-comp", type=int, default=200000, help="Target annual total compensation or OTE (default: 200000)")
    parser.add_argument("--max-travel", type=int, default=75, help="Maximum stated travel percentage (default: 75)")
    parser.add_argument("--no-remote", action="store_true", help="Omit the extra US remote search in career-fit mode")
    parser.add_argument("--company-sites", action="store_true", help="Also discover jobs directly on configured company boards")
    parser.add_argument("--company-only", action="store_true", help="Search company boards without LinkedIn")
    parser.add_argument("--board", action="append", default=[], help="Override default boards with greenhouse:slug, lever:slug, or ashby:slug (repeatable)")
    parser.add_argument("--apply-url", action="append", default=[], help="Open an exact employer job/application URL (repeatable)")
    parser.add_argument("--urls-file", type=Path, help="Text file of employer job URLs, one per line")
    parser.add_argument("--company-limit", type=int, default=30, help="Maximum ranked board jobs to review per run (default 30)")
    parser.add_argument("--auto-apply", action="store_true", help="Batch discover and prepare employer applications; no submission unless explicitly enabled")
    parser.add_argument("--submit-approved", action="store_true", help="Opt in to final submission only on recognized complete employer forms")
    parser.add_argument("--answers", type=Path, help="Local JSON of exact question labels and user-approved answers")
    parser.add_argument("--accounts", action="store_true", help="Enable approved Workday registration and saved sign-in assistance")
    parser.add_argument("--learn-answers", action="store_true", help="Ask for reusable answers and retain them locally with explicit approval; keep blocked applications open")
    parser.add_argument("--auto-limit", type=int, default=10, help="Maximum applications attempted in one autonomous run (1-25)")
    parser.add_argument("--auto-delay", type=float, default=5, help="Seconds between employer applications (minimum 3)")
    parser.add_argument("--review-queue", action="store_true", help="List unresolved employer applications and their URLs")
    parser.add_argument("--skip-incomplete", action="store_true", help="Skip and record applications that cannot be completed rather than pausing or queuing them")
    parser.add_argument("--retry-skipped", action="store_true", help="Reconsider manually skipped jobs and automatically skipped incomplete employer jobs")
    parser.add_argument("--retries", type=int, default=2, help="Retries for transient errors before submission (0-3)")
    parser.add_argument("--cover-letters", action="store_true", help="Generate and fill job-specific cover letters on recognized employer forms")
    parser.add_argument("--prefill-review", action="store_true", help="Prefill recognized fields on verified forms, then leave the application open for manual review")
    parser.add_argument("--retry-queued", action="store_true", help="Reprocess unresolved forms after adding answers; never retries unconfirmed submissions")
    mode = parser.add_mutually_exclusive_group()
    mode.add_argument("--review", action="store_true", help="Review and submit every application yourself")
    mode.add_argument("--unattended", action="store_true", help="Skip forms that need manual input")
    options = parser.parse_args()
    if options.list_only:
        if (options.auto_apply or options.submit_approved or options.prefill_review or options.unattended
                or options.accounts or options.search_check):
            parser.error("--list-only is for browsing jobs. Omit application, account and search-check flags.")
        options.career_fit = True
    if not 0 <= options.retries <= 3:
        parser.error("--retries must be 0-3")
    if options.search_check and (options.auto_apply or options.company_only or options.company_sites or options.board or options.apply_url or options.urls_file):
        parser.error("--search-check is a LinkedIn-only, read-only diagnostic")
    if options.accounts and (options.auto_apply or options.skip_incomplete or options.unattended):
        parser.error("--accounts currently requires assisted employer review; omit --auto-apply, --skip-incomplete and --unattended")
    if options.learn_answers and (not (options.auto_apply or options.prefill_review) or options.skip_incomplete or options.unattended):
        parser.error("--learn-answers requires --auto-apply or --prefill-review and cannot be combined with strict skipping")
    if options.cover_letters and not (options.auto_apply or options.prefill_review):
        parser.error("--cover-letters requires --auto-apply or --prefill-review")
    if options.prefill_review and (options.auto_apply or options.unattended or options.skip_incomplete):
        parser.error("--prefill-review is assisted review; omit --auto-apply, --unattended and --skip-incomplete")
    if options.retry_queued and not options.auto_apply:
        parser.error("--retry-queued requires --auto-apply")
    if options.submit_approved and (not options.auto_apply or options.review):
        parser.error("--submit-approved requires --auto-apply without --review")
    if options.easy_apply_only and (options.auto_apply or options.company_only or options.company_sites or options.board or options.apply_url or options.urls_file):
        parser.error("--easy-apply-only is for LinkedIn searches, not employer-board mode")
    if options.auto_apply:
        if options.company_sites or options.apply_url or options.urls_file or options.unattended:
            parser.error("--auto-apply searches configured employer boards only; use --board to select boards")
        if not 1 <= options.auto_limit <= 25 or not 3 <= options.auto_delay <= 300:
            parser.error("--auto-limit must be 1-25 and --auto-delay must be 3-300 seconds")
        options.company_only = True
        options.career_fit = True
    if options.pages < 1:
        parser.error("--pages must be at least 1")
    if options.board:
        if not options.company_only:
            options.company_sites = True
        try:
            for board in options.board:
                parse_board(board)
        except ValueError as exc:
            parser.error(str(exc))
    employer_mode = options.company_sites or options.company_only or options.apply_url or options.urls_file
    if employer_mode and options.unattended:
        parser.error("Company-site applications require manual review")
    if options.company_limit < 1:
        parser.error("--company-limit must be at least 1")
    if options.career_fit or employer_mode:
        if options.unattended:
            parser.error("--career-fit requires manual review; do not combine with --unattended")
        if not (0 < options.min_base <= options.preferred_base and options.target_comp > 0 and 0 <= options.max_travel <= 100):
            parser.error("Invalid career-fit salary or travel thresholds")
        options.review = True
        options.location = options.location or "North Carolina"
    if options.prefill_review:
        options.review = True
    profile_path = options.profile.expanduser().resolve() if options.profile else HOME / "profile.json"
    try:
        if options.setup:
            setup(profile_path)
            return
        HOME.mkdir(mode=0o700, parents=True, exist_ok=True)
        browser_profile = options.browser_profile or HOME / "chrome"
        if options.browser_check:
            with start_browser(browser_profile, options.chrome_driver, options.navigation_debug) as driver:
                started = time.monotonic()
                driver.get("data:text/html,<title>Runner browser check</title><h1>Chrome is ready</h1>")
                if driver.title != "Runner browser check":
                    raise RuntimeError("Chrome opened but the local test page did not load.")
                print(f"Local browser check passed ({time.monotonic() - started:.1f}s). No job sites opened.", flush=True)
            return
        with closing(sqlite3.connect(HOME / "history.sqlite3")) as db:
            history(db)
            if options.report:
                render_report(db, HOME / "reports")
                return
            if options.review_queue:
                ensure_queue(db)
                for job_id, url, reason in db.execute("SELECT job_id,url,reason FROM employer_review ORDER BY updated DESC"):
                    print(f"{job_id} | {reason} | {url}")
                return
            if options.history:
                db.execute("CREATE TABLE IF NOT EXISTS application_skips (job_id TEXT PRIMARY KEY, reason TEXT NOT NULL)")
                for job_id, status, url, reason in db.execute("SELECT jobs.job_id, jobs.status, jobs.url, CASE WHEN jobs.status=\'skipped incomplete\' THEN application_skips.reason WHEN jobs.status=\'skipped\' AND EXISTS (SELECT 1 FROM manual_skips WHERE manual_skips.job_id=jobs.job_id) THEN \'Explicitly skipped by applicant\' ELSE NULL END FROM jobs LEFT JOIN application_skips ON jobs.job_id=application_skips.job_id ORDER BY jobs.updated DESC"):
                    print(f"{job_id}  {status}  {url}" + (f"  | {reason}" if reason else ""))
                return
            try:
                options.profile_data = read_profile(profile_path) if options.profile or profile_path.exists() else {}
            except (OSError, ValueError):
                if not options.list_only:
                    raise
                print("Profile or resume unavailable. Listing jobs without resume scores.", flush=True)
                options.profile_data = {}
            options.assist = not (options.unattended or options.skip_incomplete)
            if options.prefill_review:
                options.approved_answers = load_answers(options.answers or HOME / "answers.json")
                if not any(options.profile_data.values()):
                    raise ValueError("Run --setup before using --prefill-review.")
            options.reporter = RunReport(db, options.profile_data)
            try:
                boards_only = options.list_only and options.company_only and not (options.apply_url or options.urls_file)
                with (nullcontext() if boards_only else start_browser(browser_profile, options.chrome_driver, options.navigation_debug)) as driver:
                    if options.auto_apply:
                        run_autonomous(driver, db, options)
                        return
                    if not options.company_only and (options.company_sites or not (options.apply_url or options.urls_file)):
                        run(driver, db, options)
                    if employer_mode:
                        print("Starting direct employer-board discovery...", flush=True)
                        run_company_sites(driver, db, options)
            finally:
                options.reporter.close()
                render_report(db, HOME / "reports", options.reporter.id, list_only=options.list_only)
    except KeyboardInterrupt:
        print("\nStopped.")
    except (OSError, ValueError, sqlite3.Error, WebDriverException, EOFError, RuntimeError) as exc:
        sys.exit(f"Could not finish: {exc}")


if __name__ == "__main__":
    main()
