"""Bounded, profile-driven employer automation. No guessed answers or CAPTCHA bypass."""
import json
import os
import tempfile
import re
import time
from pathlib import Path
from urllib.parse import urlsplit

from selenium.common.exceptions import TimeoutException, WebDriverException
from selenium.webdriver.common.by import By

from company_sites import identity, platform, https_url, FILL_SCRIPT
from cover_letters import is_letter_field, make_letter, save_letter, resume_lines
from apply_discovery import search_apply, click_apply

SUPPORTED = {"Greenhouse", "Lever", "Ashby"}
NEXT_LABELS = {"next", "continue", "save and continue", "review application", "review your application"}
SUBMIT_LABELS = {"submit application", "submit your application", "submit", "send application"}

def normalize(text):
    return " ".join(re.sub(r"[^a-z0-9]+", " ", text.lower()).split())

def load_answers(path):
    if not path.exists():
        return {}
    raw = json.loads(path.read_text(encoding="utf-8"))
    if not isinstance(raw, dict) or any(not isinstance(k, str) or not isinstance(v, str) or not normalize(k) or not v.strip() for k, v in raw.items()):
        raise ValueError("Saved answers must be a JSON object of exact question labels and text answers")
    result = {}
    for k, v in raw.items():
        key = normalize(k)
        if key in result and result[key] != v:
            raise ValueError("Conflicting saved answers for " + key)
        result[key] = v.strip()
    return result

def question_label(field):
    return field.parent.execute_script("""
        const e=arguments[0];
        return (Array.from(e.labels || []).map(x=>x.innerText).join(' ') ||
            e.getAttribute('aria-label') ||
            (e.getAttribute('aria-labelledby')||'').split(/\\s+/).map(id=>document.getElementById(id)?.innerText||'').join(' ') ||
            '').trim();
    """, field)

def eligible_url(url, expected):
    return bool(expected and expected.startswith(("greenhouse:", "lever:", "ashby:")) and https_url(url) and platform(url) in SUPPORTED and identity(url) == expected)

# The browser returns structural metadata only. Page text is never executed as instructions.
SCAN = """
const root = arguments[0];
const label = e => (Array.from(e.labels||[]).map(x=>x.innerText).join(' ') ||
    e.getAttribute('aria-label') ||
    (e.getAttribute('aria-labelledby')||'').split(/\\s+/).map(id=>document.getElementById(id)?.innerText||'').join(' ') ||
    '').trim();
const visible = e => e.getClientRects().length && getComputedStyle(e).visibility !== 'hidden';
return Array.from(root.querySelectorAll('input,textarea,select,[role=combobox],[role=checkbox],[role=radio]')).filter(e=>
  !e.disabled && (visible(e)||e.type==='file') && !['hidden','submit','button','reset','image'].includes(e.type)
).map(e=>({element:e,label:label(e),kind:(e.tagName==='SELECT'?'select':e.tagName==='TEXTAREA'?'textarea':e.getAttribute('role')||e.type||'unknown'),
  required:!!e.required || e.getAttribute('aria-required')==='true', value:e.value||'', checked:!!e.checked,
  readonly:!!e.readOnly, name:e.name||'', invalid:e.getAttribute('aria-invalid')==='true'||(e.willValidate&&!e.validity.valid)}));
"""

def form_candidates(driver):
    # Restrict autonomous mode to an identifiable actual application form.
    forms = driver.find_elements(By.CSS_SELECTOR, "form")
    return [f for f in forms if f.is_displayed() and f.find_elements(By.CSS_SELECTOR, "input[type=file]") and
            f.find_elements(By.CSS_SELECTOR, "input[type=email], input[autocomplete=email], input[name=email], input#email")]

def passive_recaptcha_badge(driver, element):
    # Recognize only the standard invisible reCAPTCHA informational badge.
    # Never inspect a challenge's contents, interact with it, or change its DOM.
    return bool(driver.execute_script("""
        const el = arguments[0];
        if (el.tagName !== 'IFRAME' || !el.closest('.grecaptcha-badge')) return false;
        try {
            const u = new URL(el.getAttribute('src'), document.baseURI);
            return u.protocol === 'https:' &&
                ['www.google.com','google.com','www.recaptcha.net','recaptcha.net'].includes(u.hostname) &&
                ['/recaptcha/api2/anchor','/recaptcha/enterprise/anchor'].includes(u.pathname) &&
                u.searchParams.get('size') === 'invisible' &&
                !/challenge|checkbox/i.test(el.getAttribute('title') || '');
        } catch { return false; }
    """, element))


def challenge(driver, allow_passive_badge=False, *, allow_password=False):
    # The relaxed check is used ONLY for assisted field entry, never submission.
    # Active challenges, password fields and ambiguous widgets still stop autofill.
    for element in driver.find_elements(By.CSS_SELECTOR,
        "iframe[title*='captcha' i], iframe[title*='challenge' i], "
        "iframe[src*='/recaptcha/api2/bframe'], iframe[src*='/recaptcha/enterprise/bframe'], "
        "input[type=password], [data-sitekey]"):
        if not element.is_displayed():
            continue
        if allow_password and element.tag_name.lower() == "input" and element.get_attribute("type") == "password":
            continue
        if allow_passive_badge and passive_recaptcha_badge(driver, element):
            continue
        return True
    return False

def fields(driver, form):
    return driver.execute_script(SCAN, form)

def sensitive(label):
    # Never automate consent, legal attestations, signatures or demographic disclosures.
    return bool(re.search(r"\b(?:consent|certify|certification|attest|attestation|agree|agreement|signature|privacy|terms|acknowledge|acknowledgment|gender|race|ethnicity|disability|veteran|sex|sexual|religion|birth|social security|ssn|passport)\b", normalize(label)))

# Exact labels and a narrow reusable-question list avoid guessing or saving attestations.
REUSABLE_LABELS = {
    "current city", "current location", "location city", "where are you currently located",
    "what city do you currently live in", "what is your current city of residence",
    "city", "state", "postal code", "zip code", "linkedin profile", "linkedin url",
    "website", "personal website", "portfolio", "portfolio url", "preferred first name",
}

def reusable_question(label):
    return normalize(label) in REUSABLE_LABELS and not sensitive(label)


def save_approved_answer(path, answers, label, value):
    key = normalize(label)
    if not reusable_question(label) or not value.strip():
        return False
    updated = dict(answers)
    updated[key] = value.strip()
    path = Path(path)
    path.parent.mkdir(parents=True, exist_ok=True)
    with tempfile.NamedTemporaryFile(mode="w", encoding="utf-8", dir=path.parent,
                                     delete=False, prefix="answers-", suffix=".tmp") as handle:
        temp = Path(handle.name)
        json.dump(updated, handle, indent=2, ensure_ascii=False)
        handle.write("\n")
    try:
        os.replace(temp, path)
    finally:
        temp.unlink(missing_ok=True)
    answers.update(updated)
    return True


def learn_current_answers(driver, form, answers, path):
    """Ask for a reusable answer; persist only with the applicant's consent."""
    from selenium.webdriver.support.ui import Select
    count = 0
    seen = set()
    for row in fields(driver, form):
        label = row["label"]
        key = normalize(label)
        if (key in seen or not reusable_question(label) or not row["required"] or
                row["readonly"] or row["value"] or key in answers):
            continue
        if row["kind"] not in {"text", "textarea", "url", "select"}:
            continue
        seen.add(key)
        print("  Question: " + label, flush=True)
        if row["kind"] == "select":
            choices = [o.text for o in Select(row["element"]).options
                       if o.is_enabled() and o.get_attribute("value")]
            print("  Choices: " + " | ".join(choices[:25]), flush=True)
        value = input("  Answer (Enter to leave manual): ").strip()
        if not value:
            continue
        if not fill_answers(driver, form, {key: value}):
            print("  Could not enter that answer; complete it in Chrome.", flush=True)
            continue
        count += 1
        if input("  Remember this answer locally for future applications? [y/N]: ").strip().lower() in {"y", "yes"}:
            save_approved_answer(path, answers, label, value)
    return count


def fill_answers(driver, form, answers):
    from selenium.webdriver.support.ui import Select
    used = 0
    for row in fields(driver, form):
        key = normalize(row["label"])
        if not key or sensitive(key) or key not in answers or row["readonly"] or row["value"]:
            continue
        answer = answers[key]
        el, kind = row["element"], row["kind"]
        if kind in {"text", "textarea", "email", "tel", "url", "number"}:
            el.send_keys(answer)
            used += 1
        elif kind == "select":
            select = Select(el)
            matches = [o for o in select.options if normalize(o.text) == normalize(answer) and o.is_enabled()]
            if len(matches) == 1:
                select.select_by_visible_text(matches[0].text)
                used += 1
    return used

def fill_cover_letter(driver, form, job, profile, directory):
    matches = [row for row in fields(driver, form) if not row["value"] and not row["readonly"]
               and row["kind"] in {"textarea", "text", "file"}
               and is_letter_field(row["label"], row["name"])]
    if not matches:
        return []
    text = make_letter(job, profile, resume_lines(profile["resume"]))
    saved = [save_letter(directory, job, text)]
    for row in matches:
        if row["kind"] == "file":
            # Upload DOCX only when accepted or no accept restriction is declared.
            accept = (row["element"].get_attribute("accept") or "").lower()
            if not accept or any(x in accept for x in (".docx", "wordprocessingml", "*/*")):
                extension = "docx"
            elif ".pdf" in accept or "application/pdf" in accept:
                extension = "pdf"
            else:
                continue
            path = save_letter(directory, job, text, extension)
            row["element"].send_keys(str(path))
            saved.append(path)
        else:
            row["element"].send_keys(text)
    return saved

def unresolved(rows):
    """Conservative gate: unresolved visible fields, even optional, need review unless clearly optional."""
    issues = []
    for row in rows:
        label = row["label"] or row["name"] or "unlabeled field"
        kind = row["kind"]
        if sensitive(label):
            issues.append(label)
            continue
        if row["readonly"]:
            continue
        if kind in {"checkbox", "radio", "combobox"}:
            # Native groups and custom widgets are not assumed to be complete.
            issues.append(label)
            continue
        if row["invalid"] or (not row["value"] and (row["required"] or not row["label"] or not re.search(r"\boptional\b", row["label"], re.I))):
            issues.append(label)
    return list(dict.fromkeys(issues))

def button(driver, form, labels):
    found = []
    for e in form.find_elements(By.CSS_SELECTOR, "button, input[type=submit], [role=button]"):
        if not e.is_displayed() or not e.is_enabled() or e.get_attribute("aria-disabled") == "true":
            continue
        names = [e.text, e.get_attribute("value"), e.get_attribute("aria-label")]
        if any(" ".join((n or "").lower().split()) in labels for n in names):
            found.append(e)
    return found[0] if len(found) == 1 else None

def locate_application(driver, url, wait, *, assisted=False):
    """Find a verified employer application without entering applicant data."""

    key = identity(url)
    if not eligible_url(url, key) or not eligible_url(driver.current_url, key):
        return None, "Unsupported or redirected employer; manual review"
    if challenge(driver, allow_passive_badge=assisted):
        return None, "Login or verification required"
    # Known provider paths are navigated only on the same posting identity.
    current = driver.current_url
    p = urlsplit(current)
    if platform(current) == "Lever" and not p.path.rstrip("/").endswith("/apply"):
        target = current.split("?",1)[0].split("#",1)[0].rstrip("/") + "/apply"
        if eligible_url(target, key):
            driver.get(target)
    elif platform(current) == "Ashby" and not p.path.rstrip("/").endswith("/application"):
        target = current.split("?",1)[0].split("#",1)[0].rstrip("/") + "/application"
        if eligible_url(target, key):
            driver.get(target)
    try:
        forms = wait(driver, lambda d: form_candidates(d) or False, 10)
    except TimeoutException:
        # A posting can hide its application behind an alternate Apply control.
        # Follow only a unique control on the same recognized employer posting.
        if not eligible_url(driver.current_url, key) or challenge(driver, allow_passive_badge=assisted):
            return None, "Posting changed or verification required"
        try:
            _, control = search_apply(driver, wait, seconds=8)
            href = control.get_attribute("href")
            if href and not eligible_url(href, key):
                return None, "Apply link leads outside the verified posting"
            click_apply(driver, control)
            forms = wait(driver, lambda d: form_candidates(d) or False, 10)
        except TimeoutException:
            return None, "Application form not recognized after Apply search"
    if len(forms) != 1 or not eligible_url(driver.current_url, key) or challenge(driver, allow_passive_badge=assisted):
        return None, "Ambiguous form, redirect, or verification"
    return forms[0], ""


def preview_required(driver, form, profile):
    """Read-only check of visible required fields against the contact mapper.

    Unknown required answers stay manual. This is a current-step check, not a
    promise that later steps, upload validation or final submission will work.
    """
    candidates = driver.execute_script(
        FILL_SCRIPT.replace("document.querySelectorAll('input')", "arguments[0].querySelectorAll('input')"), form)
    fillable = set()
    used = set()
    for key, element in candidates:
        if key not in used and profile.get(key) and element.is_enabled():
            fillable.add(element)
            used.add(key)
    issues = []
    for row in fields(driver, form):
        if not row["required"] or row["readonly"]:
            continue
        label = row["label"] or row["name"] or "unlabeled required field"
        if sensitive(label):
            issues.append(label)
        elif row["element"] in fillable:
            continue
        elif row["kind"] in {"checkbox", "radio", "combobox"}:
            issues.append(label)
        elif not row["value"] or row["invalid"]:
            issues.append(label)
    return list(dict.fromkeys(issues))


def prepare(driver, url, profile, answers, wait, job=None, letter_directory=None, learn_path=None):
    """Returns (form, reason). No submission, no account creation, no guessed questions."""
    key = identity(url)
    form, reason = locate_application(driver, url, wait)
    if form is None:
        return None, reason
    # Reuse the existing conservative contact field mapper, only after recognizing a form.
    # Scope the contact mapper to the verified application form, not the entire site.
    used = set()
    for field_key, el in driver.execute_script(
            FILL_SCRIPT.replace("document.querySelectorAll('input')", "arguments[0].querySelectorAll('input')"), form):
        if field_key not in used and profile.get(field_key) and el.is_enabled() and not el.get_property("value"):
            el.send_keys(profile[field_key])
            used.add(field_key)
    fill_answers(driver, form, answers)
    if learn_path is not None:
        learn_current_answers(driver, form, answers, learn_path)
    if job is not None and letter_directory is not None:
        fill_cover_letter(driver, form, job, profile, letter_directory)
    if not eligible_url(driver.current_url, key) or challenge(driver):
        return None, "Page changed or verification required"
    current_fields = fields(driver, form)
    if not any(row["kind"] == "file" and row["value"] and re.search(r"resume|cv", row["label"] + " " + row["name"], re.I) for row in current_fields):
        return None, "Résumé attachment could not be verified"
    if not any(row["kind"] == "email" and row["value"].strip().lower() == profile["email"].strip().lower() for row in current_fields):
        return None, "Applicant email could not be verified"
    issues = unresolved(current_fields)
    if issues:
        return None, "Needs review: " + "; ".join(issues[:12])
    if not button(driver, form, SUBMIT_LABELS):
        return None, "No unique recognized final submit button"
    return form, ""

def ensure_queue(db):
    db.execute("""CREATE TABLE IF NOT EXISTS employer_review (
        job_id TEXT PRIMARY KEY, url TEXT NOT NULL, reason TEXT NOT NULL,
        updated TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP)""")
    db.commit()

def enqueue(db, key, url, reason):
    with db:
        db.execute("""INSERT INTO employer_review(job_id,url,reason) VALUES(?,?,?)
            ON CONFLICT(job_id) DO UPDATE SET url=excluded.url,reason=excluded.reason,updated=CURRENT_TIMESTAMP""",
            (key,url,reason))

def clear_queue(db, key):
    with db:
        db.execute("DELETE FROM employer_review WHERE job_id=?", (key,))
