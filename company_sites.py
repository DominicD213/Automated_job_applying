"""Public career-board discovery and review-first employer application helpers."""
import html
import json
import re
import time
from urllib.error import HTTPError, URLError
from dataclasses import dataclass
from html.parser import HTMLParser
from pathlib import Path
from urllib.parse import parse_qsl, urlencode, urlsplit, urlunsplit
from urllib.request import Request, urlopen

from selenium.common.exceptions import ElementNotInteractableException, StaleElementReferenceException

from career_filters import Posting, QUERIES, assess

# Verified public boards; additional boards can be supplied on the command line.
DEFAULT_BOARDS = ("greenhouse:axon", "greenhouse:verkada", "lever:palantir", "greenhouse:bandwidth", "greenhouse:pagerduty")
GH = {"boards.greenhouse.io", "job-boards.greenhouse.io", "boards.eu.greenhouse.io", "job-boards.eu.greenhouse.io"}
LEVER = {"jobs.lever.co", "jobs.eu.lever.co"}
ATS = {"jobs.ashbyhq.com": "Ashby", "jobs.smartrecruiters.com": "SmartRecruiters"}

def https_url(url):
    try:
        p = urlsplit(url)
        return p.scheme == "https" and bool(p.hostname) and not p.username and not p.password and p.port in (None, 443)
    except ValueError:
        return False

def platform(url):
    host = urlsplit(url).hostname or ""
    if host in GH:
        return "Greenhouse"
    if host in LEVER:
        return "Lever"
    if host.endswith(".myworkdayjobs.com") or host.endswith(".myworkdaysite.com"):
        return "Workday"
    if host.endswith(".icims.com"):
        return "iCIMS"
    return ATS.get(host, "Employer website")

def identity(url):
    """Canonical posting identity, not a session or applicant identifier."""
    if not https_url(url):
        return None
    p = urlsplit(url)
    host = p.hostname
    path = p.path.rstrip("/")
    if host in GH:
        match = re.search(r"/jobs/(\d+)$", path)
        if match:
            return "greenhouse:" + match[1]
        token = dict(parse_qsl(p.query)).get("token") or dict(parse_qsl(p.query)).get("gh_jid")
        if token and token.isdigit():
            return "greenhouse:" + token
    if host in LEVER or host == "jobs.ashbyhq.com":
        match = re.fullmatch(r"/([^/]+)/([0-9a-fA-F-]{36})(?:/application|/apply)?", path)
        if match:
            return ("lever:" if host in LEVER else "ashby:") + match[1].lower() + ":" + match[2].lower()
    if host.endswith(".myworkdayjobs.com") or host.endswith(".myworkdaysite.com"):
        # The job path is more reliable than an apply/session URL.
        path = re.sub(r"/apply(?:/.*)?$", "", path, flags=re.I)
        path = re.sub(r"^/[a-z]{2}-[a-z]{2}/", "/", path, flags=re.I)
    # Preserve meaningful requisition query parameters, remove only common tracking keys.
    query = sorted((k, v) for k, v in parse_qsl(p.query, keep_blank_values=True)
                   if not k.lower().startswith("utm_") and k.lower() not in {"source", "ref", "referrer", "gh_src", "lever-source", "fbclid", "gclid"})
    return "external:" + urlunsplit(("https", host, path or "/", urlencode(query), ""))

class PlainText(HTMLParser):
    def __init__(self):
        super().__init__()
        self.parts = []
    def handle_starttag(self, tag, attrs):
        if tag in ("p", "br", "li", "div", "h1", "h2", "h3"):
            self.parts.append("\n")
    def handle_data(self, data):
        self.parts.append(data)

def plain(value):
    parser = PlainText()
    parser.feed(html.unescape(value or ""))
    return "".join(parser.parts)

@dataclass
class Job:
    title: str
    company: str
    location: str
    url: str
    description: str = ""
    employment: str = ""
    remote: bool = False

def parse_board(spec):
    vendor, sep, slug = spec.partition(":")
    if not sep or vendor not in {"greenhouse", "lever", "ashby"} or not re.fullmatch(r"[a-zA-Z0-9_-]+", slug):
        raise ValueError("Board must be greenhouse:slug, lever:slug or ashby:slug")
    return vendor, slug

def board_jobs(spec, fetch=None):
    vendor, slug = parse_board(spec)
    endpoints = {
        "greenhouse": f"https://boards-api.greenhouse.io/v1/boards/{slug}/jobs?content=true",
        "lever": f"https://api.lever.co/v0/postings/{slug}?mode=json",
        "ashby": f"https://api.ashbyhq.com/posting-api/job-board/{slug}?includeCompensation=true",
    }
    if fetch is None:
        def fetch(url):
            for attempt in range(3):
                try:
                    with urlopen(Request(url, headers={"User-Agent": "CareerReview/1.0", "Accept": "application/json"}), timeout=20) as response:
                        return json.load(response)
                except HTTPError as exc:
                    if exc.code not in {500, 502, 503, 504} or attempt == 2:
                        raise
                except (URLError, TimeoutError):
                    if attempt == 2:
                        raise
                time.sleep(2 ** attempt)
    raw = fetch(endpoints[vendor])
    rows = raw if vendor == "lever" else raw["jobs"]
    if not isinstance(rows, list):
        raise ValueError("Unexpected public board response")
    for row in rows:
        try:
            if vendor == "greenhouse":
                job = Job(row["title"], slug, row.get("location", {}).get("name", ""), row["absolute_url"], plain(row.get("content")))
            elif vendor == "lever":
                cat = row.get("categories") or {}
                locations = cat.get("allLocations") or [cat.get("location", "")]
                job = Job(row["text"], slug, "; ".join(locations), row.get("hostedUrl") or row["applyUrl"],
                          row.get("descriptionPlain") or plain(row.get("description")), cat.get("commitment", ""),
                          row.get("workplaceType") == "remote")
            else:
                if row.get("isListed") is False:
                    continue
                locations = [row.get("location", "")] + [x.get("location", "") for x in row.get("secondaryLocations", [])]
                job = Job(row["title"], slug, "; ".join(locations), row.get("jobUrl") or row["applyUrl"],
                          row.get("descriptionPlain") or plain(row.get("descriptionHtml")), row.get("employmentType", ""),
                          row.get("isRemote") is True)
            if https_url(job.url) and isinstance(job.title, str) and isinstance(job.location, str):
                job.company = {"axon":"Axon", "verkada":"Verkada", "palantir":"Palantir", "bandwidth":"Bandwidth", "pagerduty":"PagerDuty"}.get(slug.lower(), slug)
                yield job
        except (ValueError, KeyError, TypeError, AttributeError):
            print(f"  Ignoring malformed listing on {spec}", flush=True)


def location_matches(job, location, include_remote):
    loc = job.location.lower()
    if not loc.strip(" ;"):
        return False  # use a direct URL to review jobs whose location is missing
    if location.lower() in {"north carolina", "nc"}:
        local = bool(re.search(r"\bnorth carolina\b|\bNC\b|\b(?:raleigh|durham|charlotte|cary|morrisville|research triangle park|chapel hill|greensboro|winston.salem)\b", job.location, re.I))
    else:
        local = location.lower() in loc
    if local:
        return True
    remote = job.remote or bool(re.search(r"\bremote\b", loc))
    # Remote jobs restricted to another state/country are not automatically included.
    us = bool(re.search(r"\b(?:united states|usa|u\.s\.|us|north america)\b", loc))
    unrestricted = loc.strip(" ;") in {"remote", "remote - usa", "remote, usa"}
    return include_remote and remote and (us or unrestricted)

def title_matches(title, keywords=None):
    if keywords:
        phrases = re.findall(r'"([^"]+)"', keywords) or re.split(r"\s+OR\s+", keywords, flags=re.I)
    else:
        phrases = [p for query in QUERIES for p in re.findall(r'"([^"]+)"', query)]
    norm = lambda s: re.sub(r"[^a-z0-9]+", " ", s.lower()).strip()
    title = norm(title)
    return any(norm(p) and re.search(r"\b" + re.escape(norm(p)) + r"\b", title) for p in phrases)

def ranked_jobs(boards, options, fetch=None):
    seen = set()
    found = []
    for index, board in enumerate(boards, 1):
        print(f"  Checking employer board {index}/{len(boards)}: {board}...", flush=True)
        try:
            for job in board_jobs(board, fetch):
                if not title_matches(job.title, options.keywords):
                    continue
                if not location_matches(job, options.location or "North Carolina", not options.no_remote):
                    continue
                if job.employment and re.search(r"part.time|intern|contract|temporary", job.employment, re.I):
                    continue
                decision = assess(Posting(company=job.company, description=job.description), options)
                key = identity(job.url)
                if not decision.rejected and key not in seen:
                    seen.add(key)
                    found.append((decision.score, job, decision.notes))
        except (OSError, ValueError, KeyError, TypeError) as exc:
            print(f"  Board {board} unavailable: {exc}")
    return sorted(found, key=lambda item: -item[0])

# Greenhouse gives both file controls the label "Attach". Use the accessible
# name of a single-upload group, never the position of a button on the page.
# Share the result between contact filling, letter filling and required checks.
UPLOAD_SCRIPT = r"""
function uploadInfo(el) {
  const group = el.closest('[role=group],fieldset');
  const namedBy = node => (node.getAttribute('aria-labelledby') || '').split(/\s+/)
    .map(id => document.getElementById(id)?.textContent || '').join(' ').trim();
  const direct = [el.getAttribute('aria-label'), namedBy(el),
    ...Array.from(el.labels || [], l => l.innerText)].filter(Boolean);
  const specific = direct.map(s => s.trim()).filter(s =>
    s && !/^(?:attach|upload|choose file|select file|browse)\s*\*?$/i.test(s));
  const groupName = group && (namedBy(group) || group.getAttribute('aria-label') ||
    group.querySelector(':scope > legend')?.innerText || '').trim();
  const single = group && group.querySelectorAll('input[type=file]').length === 1;
  const label = specific[0] || (single && groupName) || direct[0] || '';
  const required = single && group.getAttribute('aria-required') === 'true';
  const norm = s => (s || '').normalize('NFD').replace(/[\u0300-\u036f]/g,'')
    .toLowerCase().replace(/[^a-z0-9]+/g,' ').trim().replace(/ (required|optional)$/, '');
  const kind = s => /^(resume|cv|resume cv|upload resume|resume upload|upload cv)$/.test(norm(s))
    ? 'resume' : /^(upload |attach )?cover ?letter$/.test(norm(s)) ? 'letter' : '';
  const role = kind(label);
  const conflict = role && (specific.some(t => kind(t) !== role) ||
    (single && groupName && kind(groupName) !== role) ||
    [el.id, el.name].some(t => kind(t) && kind(t) !== role));
  const attached = single && !!group.querySelector('.file-upload__filename, button[aria-label*="remove" i]');
  return {label: conflict ? 'Ambiguous file upload' : label, required, attached};
}
"""

# Only explicitly identified contact fields, never demographic, legal, pay,
# password, eligibility, signature, cover letter or screening questions.
FILL_SCRIPT = UPLOAD_SCRIPT + """
const allowed = {
  'given-name':'first_name', 'family-name':'last_name', 'name':'full_name',
  'email':'email', 'tel':'phone', 'tel-national':'phone',
  'first name':'first_name', 'legal first name':'first_name', 'firstname':'first_name',
  'last name':'last_name', 'legal last name':'last_name', 'lastname':'last_name',
  'full name':'full_name', 'full legal name':'full_name',
  'email':'email', 'email address':'email', 'emailaddress':'email',
  'phone':'phone', 'phone number':'phone', 'phonenumber':'phone',
  'mobile phone':'phone', 'mobile phone number':'phone',
  'resume':'resume', 'cv':'resume', 'resume cv':'resume', 'upload resume':'resume',
  'resume upload':'resume', 'upload cv':'resume'
};
const norm = s => (s || '').toLowerCase().replace(/é/g, 'e').replace(/[^a-z0-9]+/g, ' ').trim().replace(/ (required|optional)$/, '');
const found = [];
for (const el of (arguments[0] || document).querySelectorAll('input')) {
  const type = (el.type || '').toLowerCase();
  if (!['text','email','tel','file'].includes(type) || el.disabled || el.readOnly || el.value) continue;
  if (el.matches('[role=combobox]') || el.closest('[inert], [hidden]')) continue;
  if (type !== 'file' && (!el.getClientRects().length || getComputedStyle(el).visibility !== 'visible')) continue;
  const upload = type === 'file' && uploadInfo(el);
  if (upload && upload.attached) continue;
  const label = upload ? [upload.label] : [Array.from(el.labels || []).map(x => x.innerText).join(' '),
    el.getAttribute('aria-label'), (el.getAttribute('aria-labelledby') || '').split(/\\s+/).map(id => document.getElementById(id)?.innerText || '').join(' ')];
  const context = norm(label.join(' '));
  if (/\\b(password|confirm|reference|referral|employer|manager|recruiter|emergency|alternate|secondary|signature|supervisor|guardian)\\b/.test(context)) continue;
  const explicit = label.map(norm).filter(Boolean);
  let key = explicit.map(x => allowed[x]).find(Boolean);
  // Do not override an explicit unrecognized question using a generic field ID.
  if (!key && !explicit.length) {
    key = allowed[el.getAttribute('autocomplete')] || allowed[norm(el.name)] || allowed[norm(el.id)] || allowed[norm(el.getAttribute('data-automation-id'))];
  }
  if (!key) continue;
  if ((type === 'file') !== (key === 'resume')) continue;
  found.push([key, el]);
}
return found;
"""

def fill_current_step(driver, profile, root=None):
    count = 0
    used = set()
    # A controlled input may replace all its siblings on change. Resolve the
    # next element from the same root and never send a field twice in one pass.
    while True:
        candidates = driver.execute_script(FILL_SCRIPT, root)
        match = next(((k, e) for k, e in candidates if k not in used and profile.get(k)), None)
        if match is None:
            break
        key, element = match
        used.add(key)
        try:
            if not element.is_enabled() or element.get_property("value"):
                continue
            element.send_keys(profile[key])
        except (ElementNotInteractableException, StaleElementReferenceException):
            print(f"  Check the {key.replace('_', ' ')} field in Chrome. The control changed or was unavailable.", flush=True)
            continue
        count += 1
    return count


# Workday can render an unlabeled, visually hidden file input behind its drop zone.
WORKDAY_RESUME_SCRIPT = """
const headings = [...document.querySelectorAll('h1,h2,h3,[role=heading]')];
const heading = headings.find(e => e.getClientRects().length &&
    /^autofill with (?:resume|résumé|cv)$/i.test((e.innerText || '').trim()));
if (!heading) return {state:'missing'};
const files = [...document.querySelectorAll('input[type=file]')].filter(e => !e.disabled);
if (files.length !== 1) return {state:'ambiguous'};
const e = files[0];
const context = [e.getAttribute('aria-label'), e.name, e.id,
    ...Array.from(e.labels || []).map(x => x.innerText)].join(' ');
if (/cover.?letter|transcript|certificate|photo/i.test(context)) return {state:'ambiguous'};
if (e.files && e.files.length) return {state:'attached'};
return {state:'ready', element:e};
"""


def workday_resume_step(url):
    return (https_url(url) and platform(url) == "Workday"
            and bool(re.search(r"/apply/autofillWithResume/?$", urlsplit(url).path, re.I)))


def attach_resume_on_step(driver, profile):
    """Only attach to a unique input on a confirmed résumé-specific Workday step."""
    if not workday_resume_step(driver.current_url):
        return 0, "Not a recognized Workday résumé upload step"
    path = Path(profile.get("resume") or "").expanduser()
    if not path.is_file():
        return 0, "Résumé file not found; check --setup"
    if path.suffix.lower() not in {".doc", ".docx", ".html", ".pdf", ".txt"}:
        return 0, "Résumé format not recognized for Workday"
    if path.stat().st_size > 5_000_000:
        return 0, "Résumé exceeds the 5 MB upload limit"
    result = driver.execute_script(WORKDAY_RESUME_SCRIPT)
    if result["state"] == "attached":
        return 0, "A file is already selected; review it in Chrome"
    if result["state"] != "ready":
        return 0, "Could not uniquely identify the résumé input; use Select file manually"
    element = result["element"]
    accept = (element.get_attribute("accept") or "").lower()
    # The visible upload page lists supported types; honor explicit extension restrictions too.
    extensions = {x.strip() for x in accept.split(",") if x.strip().startswith(".")}
    if extensions and path.suffix.lower() not in extensions:
        return 0, "The upload input does not accept your résumé extension"
    element.send_keys(str(path.resolve()))
    return 1, "Résumé selected; verify upload completion in Chrome before continuing"
