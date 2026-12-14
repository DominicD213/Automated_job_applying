"""Conservative application-control discovery with bounded fallback searches."""
import re
from urllib.parse import urlsplit
from selenium.common.exceptions import StaleElementReferenceException
from selenium.webdriver.common.by import By

EXACT = {"apply", "apply now", "apply today", "apply here", "apply for this job",
         "apply to this job", "apply for this position", "apply for this role",
         "apply on company website", "apply on employer website", "start application",
         "start your application", "begin application", "begin your application"}
EASY = {"easy apply", "linkedin easy apply", "easy apply now", "apply easily"}
NEGATIVE = re.compile(r"\b(?:save|share|report|already|applied|withdraw|submitted|closed|expired|unavailable|submit|continue|review|filter|settings|preferences|similar|recommended)\b")
EXPLICIT = ".jobs-apply-button, .jobs-easy-apply-button, [data-view-name=job-easy-apply-button], [data-test-easy-apply-button], [data-live-test-job-apply-button], [data-view-name=job-apply-button], a[href*='/jobs/view/externalApply/'], .posting-btn-submit, [data-automation-id=jobPostingApplyButton], [data-automation-id=applyButton]"
DETAIL = ".jobs-search__job-details, .jobs-details, .job-details-jobs-unified-top-card, .jobs-unified-top-card, .jobs-description, [data-view-name=job-details], main, [role=main], article"
CONTROLS = "button, a[href], [role=button], input[type=button], input[type=submit]"

def norm(value):
    return " ".join(re.sub(r"[^a-z0-9]+", " ", (value or "").lower()).split())

def classify(labels, explicit=False, external_href=False):
    labels = [norm(x) for x in labels if x]
    if any(NEGATIVE.search(x) for x in labels):
        return None
    if any(x in EASY or re.match(r"^(?:linkedin )?easy apply (?:to|for|at|on)\b", x) or re.match(r"^apply (?:to|for) .+ (?:using|with|via) (?:linkedin )?easy apply$", x) for x in labels):
        return "Easy Apply"
    if any(x in EXACT or x.startswith(("apply to ", "apply for ", "apply on ")) for x in labels):
        return "external"
    if explicit and external_href:
        return "external"
    return None

# One DOM query, including open shadow roots. Excludes forms, menus, job cards
# and recommendation panels so a similarly named control cannot select another job.
SCAN = """
const [explicit, detail, controls] = arguments;
const out = [];
const excluded = 'form, nav, footer, [role=menu], [role=listbox], .jobs-search-results-list, .scaffold-layout__list, .jobs-recommended-jobs, .jobs-similar-jobs, [data-job-id], [data-occludable-job-id]';
function walk(root, inheritedDetail=false, inheritedExcluded=false) {
  for (const el of root.querySelectorAll(controls)) {
    if (inheritedExcluded || el.closest(excluded) || el.disabled || el.getAttribute('aria-disabled')==='true' ||
        !el.getClientRects().length || getComputedStyle(el).visibility!=='visible' || el.closest('[hidden], [aria-hidden=true], [inert]')) continue;
    const exact = el.matches(explicit);
    const scope = inheritedDetail || !!el.closest(detail);
    if (!exact && !scope) continue;
    const names = [el.innerText, el.getAttribute('aria-label'), el.getAttribute('title'), el.getAttribute('value'),
      (el.getAttribute('aria-labelledby')||'').split(/\\s+/).map(id=>root.getElementById?.(id)?.innerText||'').join(' ')];
    const href = el.href || '';
    out.push({element:el, labels:names.filter(Boolean), explicit:exact, href,
      primary:!!el.closest('.job-details-jobs-unified-top-card, .jobs-unified-top-card, [data-automation-id=jobPostingHeader]')});
  }
  for (const host of root.querySelectorAll('*')) {
    if (host.shadowRoot) walk(host.shadowRoot, inheritedDetail || !!host.closest(detail), inheritedExcluded || !!host.closest(excluded));
  }
}
walk(document);
return out;
"""

def discover(driver, linkedin=False, expected_job=None, easy_only=False):
    ranked = []
    for row in driver.execute_script(SCAN, EXPLICIT, DETAIL, CONTROLS):
        href = row["href"]
        p = urlsplit(href)
        if href and p.scheme not in ("https", "http"):
            continue
        # Direct LinkedIn externalApply URLs must belong to the current posting.
        external_href = bool(re.search(r"/jobs/view/externalApply(?:/|$)", p.path, re.I))
        if external_href and expected_job:
            ids = re.findall(r"\d+", p.path + "?" + p.query)
            if str(expected_job) not in ids:
                continue
        if linkedin and re.search(r"/jobs/view/(?!externalApply)", p.path) and href:
            continue
        kind = classify(row["labels"], row["explicit"], external_href)
        if not kind or (not linkedin and kind == "Easy Apply"):
            continue
        if easy_only and kind != "Easy Apply":
            continue
        score = (100 if row["explicit"] else 0) + (20 if row["primary"] else 0) + (200 if kind == "Easy Apply" else 0)
        ranked.append((score, kind, row["element"], href))
    if not ranked:
        return None
    ranked.sort(key=lambda x: -x[0])
    top = [x for x in ranked if x[0] == ranked[0][0]]
    # Duplicate desktop/mobile controls with the same destination are equivalent;
    # otherwise do not guess between unrelated controls.
    if len(top) > 1 and not (top[0][3] and all(x[1] == top[0][1] and x[3] == top[0][3] for x in top)):
        return None
    return top[0][1], top[0][2]

def search_apply(driver, wait, linkedin=False, expected_job=None, check_applied=None, seconds=12, easy_only=False):
    def inspect(browser):
        if check_applied and check_applied(browser):
            return "applied", None
        return discover(browser, linkedin, expected_job, easy_only=easy_only) or False
    # First inspect without scrolling; scrolling can trigger lazy-loaded controls.
    result = inspect(driver)
    if result:
        return result
    for fraction in (0, 0.35, 0.8, 0):
        driver.execute_script("""
          const part=arguments[0];
          window.scrollTo(0, document.documentElement.scrollHeight*part);
          for(const e of document.querySelectorAll('.jobs-search__job-details, .jobs-details, .scaffold-layout__detail')) {
            if(e.scrollHeight>e.clientHeight) e.scrollTop=e.scrollHeight*part;
          }
        """, fraction)
        result = inspect(driver)
        if result:
            return result
    return wait(driver, inspect, seconds)

def click_apply(driver, element):
    """Use a normal user-like click, never bypass disabled or obstructed controls."""
    driver.execute_script("arguments[0].scrollIntoView({block:'center',inline:'nearest'})", element)
    if not element.is_displayed() or not element.is_enabled() or element.get_attribute("aria-disabled") == "true":
        raise StaleElementReferenceException("Apply control no longer available")
    element.click()
