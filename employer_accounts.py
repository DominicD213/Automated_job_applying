"""Opt-in, user-approved Workday account assistance. Never bypass verification."""
import re
import secrets
import string
import sys
from urllib.parse import urlsplit

from company_sites import https_url, platform
from autonomous import challenge


def account_scope(url):
    if not https_url(url) or platform(url) != "Workday":
        return None
    p = urlsplit(url)
    parts = [x for x in p.path.split("/") if x]
    if parts and re.fullmatch(r"[a-z]{2}-[a-z]{2}", parts[0], re.I):
        parts.pop(0)
    if not parts or not re.fullmatch(r"[A-Za-z0-9_-]+", parts[0]):
        return None
    if parts[0].lower() in {"login", "signin", "register", "apply", "job", "candidatehome"}:
        return None
    return "job-applying:workday:" + p.hostname.lower() + ":" + parts[0].lower()


def new_password():
    alphabet = string.ascii_letters + string.digits + "!@#%_-"
    while True:
        value = "".join(secrets.choice(alphabet) for _ in range(24))
        if all(any(c in group for c in value) for group in
               (string.ascii_lowercase, string.ascii_uppercase, string.digits, "!@#%_-")):
            return value


def windows_vault():
    if sys.platform != "win32":
        raise RuntimeError("Account credential storage currently requires Windows Credential Manager.")
    from keyring.backends.Windows import WinVaultKeyring
    return WinVaultKeyring()


# A current-document scan. No navigation, clicking links, hidden values, or
# reading password contents. Do not confuse a job application with registration.
ACCOUNT_SCAN = """
const shown = e => !!e.getClientRects().length &&
    getComputedStyle(e).visibility === 'visible' && !e.closest('[hidden],[aria-hidden=true],[inert]');
const norm = s => (s || '').trim().toLowerCase().replace(/\\s+/g,' ');
const names = e => [e.innerText,e.getAttribute('aria-label'),e.value].map(norm);
const heads = [...document.querySelectorAll('h1,h2,h3,[role=heading]')].filter(shown);
const create = heads.some(e => norm(e.innerText)==='create account');
const signin = heads.some(e => ['sign in','log in'].includes(norm(e.innerText)));
if (create === signin) return null;
const controls = [...document.querySelectorAll('button,input[type=submit],[role=button]')]
    .filter(shown);
const buttons = controls.filter(e => names(e).includes(create?'create account':'sign in'));
if(buttons.length !== 1) return null;
const root = buttons[0].closest('form,[role=dialog]') || document;
const inputs = [...root.querySelectorAll('input')].filter(e => shown(e) && !e.disabled && !e.readOnly);
const emails = inputs.filter(e => e.type==='email' || e.autocomplete==='email' ||
    /^(email|emailaddress|email address)$/i.test(e.getAttribute('data-automation-id')||''));
const passwords = inputs.filter(e => e.type==='password');
if(emails.length !== 1 || passwords.length !== (create?2:1)) return null;
const other = inputs.filter(e => !emails.includes(e) && !passwords.includes(e) &&
    !['checkbox','radio','hidden','submit','button','reset'].includes(e.type));
if(other.length) return null;
return {mode:create?'create':'signin', email:emails[0], passwords,
    button:buttons[0], enabled:!buttons[0].disabled && buttons[0].getAttribute('aria-disabled')!=='true',
    occupied:passwords.some(e=>!!e.value),
    email_value:emails[0].value||'',
    unchecked:inputs.some(e=>['checkbox','radio'].includes(e.type)&&!e.checked)};
"""


def account_form(driver):
    if not account_scope(driver.current_url):
        return None
    return driver.execute_script(ACCOUNT_SCAN)


def assist_account(driver, expected_scope, email, vault_factory=windows_vault, ask=input):
    """Prepare or submit one explicitly authorized registration; preserve the tab."""
    url = driver.current_url
    if not expected_scope or account_scope(url) != expected_scope:
        return "Account site changed or is not a recognized Workday tenant; continue manually."
    if challenge(driver, allow_password=True):
        return "Complete verification in Chrome before account assistance."
    form = account_form(driver)
    if not form:
        return "Open the site's Create Account or Sign In form yourself, or complete passwordless email verification."
    if not email or (form["email_value"] and form["email_value"].strip().lower()!=email.strip().lower()):
        return "Account email differs from your configured applicant email; continue manually."
    if form["occupied"]:
        return "A password is already entered; review the form in Chrome."
    # No access to the vault until the applicant chooses this operation.
    verb = "prepare a new account" if form["mode"]=="create" else "fill a saved sign-in"
    if ask(f"  {verb.capitalize()} for {urlsplit(url).hostname} using your profile email? [y/N]: ").strip().lower() not in {"y","yes"}:
        return "Account action canceled."
    try:
        vault = vault_factory()
        saved = vault.get_password(expected_scope, email)
        if form["mode"] == "create":
            if saved:
                return "A credential already exists for this tenant. Use Sign In or account recovery; no duplicate created."
            password = new_password()
            # Retain the password even if the site rejects registration or asks
            # for email verification. Never automatically overwrite a credential.
            vault.set_password(expected_scope, email, password)
            if vault.get_password(expected_scope, email) != password:
                return "Credential could not be verified in Windows Credential Manager; no form filled."
        elif saved:
            password = saved
        else:
            return "No runner-saved credential. Sign in manually or use account recovery."
    except Exception:
        return "Secure credential storage unavailable; complete the account manually."
    if driver.current_url != url or challenge(driver, allow_password=True):
        return "Page changed or verification is required; no credentials entered."
    latest = account_form(driver)
    if not latest or latest["mode"] != form["mode"] or latest["occupied"] or (
            latest["email_value"] and latest["email_value"].strip().lower()!=email.strip().lower()):
        return "Account form changed; review it manually."
    if not latest["email_value"]:
        latest["email"].send_keys(email)
    for control in latest["passwords"]:
        if driver.current_url != url:
            return "Page changed during entry; review manually."
        control.send_keys(password)
    if form["mode"]=="signin":
        return "Saved sign-in filled. Click Sign In yourself and complete any verification."
    # Account registration is not a job submission. Consent/checkboxes are
    # never filled by the runner. The user must read and accept terms.
    if latest["unchecked"]:
        return "Registration filled. Review any required terms and click Create Account yourself."
    if ask("  Review the registration and terms in Chrome. Type CREATE to submit this account only: ").strip() != "CREATE":
        return "Registration prepared; not submitted. You can finish it in Chrome."
    if driver.current_url != url or challenge(driver, allow_password=True):
        return "Verification or navigation detected. Finish registration manually."
    final = account_form(driver)
    if (not final or final["mode"]!="create" or not final["occupied"] or final["unchecked"]
            or not final["enabled"] or final["email_value"].strip().lower()!=email.strip().lower()):
        return "Registration form changed; finish manually."
    final["button"].click()
    return "Registration requested. Check Chrome for confirmation or an email verification step; creation is not yet confirmed."
