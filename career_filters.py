"""Career-fit screening; uncertain criteria stay eligible for review."""
import re
from dataclasses import dataclass, field

QUERIES = [
    '"Solutions Engineer" OR "Field Solutions Engineer" OR "Enterprise Solutions Engineer" OR "Pre-Sales Engineer" OR "Sales Engineer"',
    '"Mission Engineer" OR "Forward Deployed Engineer" OR "Customer Engineer" OR "Technical Solutions Engineer" OR "Systems Engineer"',
    '"Solutions Architect" OR "Channel Sales Engineer" OR "AI Solutions Engineer" OR "Technical Solutions Consultant" OR "IoT Solutions Engineer"',
]
COMPANIES = ("Axon", "Verkada", "Cato Networks", "Cisco", "Motorola Solutions", "Lenovo", "Palantir", "Cloudflare", "CrowdStrike", "Palo Alto Networks", "Datadog", "Fortinet", "Samsara", "Microsoft", "Amazon", "AWS", "NVIDIA")

@dataclass
class Posting:
    company: str = ""
    header: str = ""
    description: str = ""

@dataclass
class Decision:
    score: int = 0
    notes: list[str] = field(default_factory=list)
    rejected: list[str] = field(default_factory=list)

NUMBER = r"(\d[\d,]*(?:\.\d+)?)\s*([kK]?)"
PAY = re.compile(r"\$\s*" + NUMBER + r"(?:\s*/\s*(?:yr|year))?(?:\s*(?:–|—|-|\bto\b)\s*\$?\s*" + NUMBER + r")?", re.I)
BASE = re.compile(r"\b(?:base (?:salary|pay|compensation)|annual salary|salary range|annual base)\b", re.I)
TOTAL = re.compile(r"\b(?:OTE|on[- ]target earnings|total (?:annual )?compensation)\b", re.I)
OTHER = re.compile(r"\b(?:bonus|commission|equity|stock|hourly|monthly|per hour|per month|per week|sign.on)\b|/\s*(?:hr|hour|mo|month|wk|week)\b", re.I)

def amount(number, suffix):
    return int(float(number.replace(",", "")) * (1000 if suffix.lower() == "k" else 1))

def pay_ranges(text, header=False):
    result = []
    for line in text.splitlines():
        for m in PAY.finditer(line):
            lo = amount(m[1], m[2] or (m[4] if m[3] else ""))
            hi = amount(m[3], m[4]) if m[3] else lo
            if not 20000 <= lo <= hi <= 1000000:
                continue
            before = line[max(0, m.start()-100):m.start()]
            after = line[m.end():m.end()+30]
            if re.match(r"\s*(?:/|per\s+)(?:hr|hour|mo|month|wk|week)\b", after, re.I):
                continue
            # A partially parsed range must not become a false low salary.
            if not m[3] and re.match(r"\s*(?:–|—|-|to\b)", after, re.I):
                continue
            labels = [(x.end(), kind) for pattern, kind in ((BASE,"base"), (TOTAL,"total"), (OTHER,"other")) for x in pattern.finditer(before)]
            kind = max(labels)[1] if labels else None
            if kind == "other":
                continue
            if not kind:
                if header and re.search(r"/\s*(?:yr|year)\b|\b(?:a|per) year\b|\bannually\b", m[0]+after, re.I) and not TOTAL.search(line) and not OTHER.search(line):
                    kind = "base"
                else:
                    continue
            if not m[3] and re.search(r"\b(?:starting at|from|at least|minimum)\s*[: ]*$", before, re.I):
                hi = None
            if not m[3] and re.search(r"\b(?:up to|maximum)\s*[: ]*$", before, re.I):
                lo = None
            result.append((kind, lo, hi))
    return result

def assess(posting, options):
    d = Decision()
    text = posting.description
    pay = pay_ranges(posting.header, True) + pay_ranges(text)
    base = [(lo, hi) for kind, lo, hi in pay if kind == "base"]
    total = [(lo, hi) for kind, lo, hi in pay if kind == "total"]
    if base and all(hi is not None and hi < options.min_base for lo, hi in base):
        d.rejected.append("advertised base pay below $" + format(options.min_base, ","))
    elif any(lo is not None and lo >= options.preferred_base for lo, hi in base):
        d.score += 4
        d.notes.append("preferred base met")
    elif any(hi is not None and hi >= options.preferred_base for lo, hi in base):
        d.score += 2
        d.notes.append("base range reaches preferred pay")
    else:
        d.notes.append("base salary: verify offer" if base else "base salary unknown: review")
    if any(lo is not None and lo >= options.target_comp for lo, hi in total):
        d.score += 5
        d.notes.append("advertised total compensation meets target")
    elif any(hi is not None and hi >= options.target_comp for lo, hi in total):
        d.score += 3
        d.notes.append("total compensation range reaches target")
    else:
        d.notes.append("target total compensation not confirmed")
    if any(re.search(r"\b" + re.escape(c) + r"\b", posting.company, re.I) for c in COMPANIES):
        d.score += 2
        d.notes.append("priority employer")
    travel = re.compile(r"\b(?:travel(?: required| requirement| expectations?)?|required travel)\s*(?:is|of|:)?\s*(?:up to|approximately|about)?\s*(\d{1,3})\s*%?(?:\s*(?:–|—|-|to)\s*(\d{1,3}))?\s*%|\b(?:up to\s+)?(\d{1,3})\s*%?(?:\s*(?:–|—|-|to)\s*(\d{1,3}))?\s*%\s*(?:of (?:the )?time\s+)?(?:domestic |international )?travel\b", re.I)
    for line in text.splitlines():
        if re.search(r"\b(?:optional|preferred|no travel|not required)\b", line, re.I):
            continue
        for m in travel.finditer(line):
            cap = int(m[2] or m[1] or m[4] or m[3])
            if options.max_travel < cap <= 100:
                d.rejected.append(f"stated travel {cap}% exceeds {options.max_travel}%")
    for line in text.splitlines():
        m = re.search(r"\b(\d{1,2})(?:\s*[-–]\s*(\d{1,2}))?\s*\+?\s*years? (?:of )?(?:relevant |professional |technical |related |prior |work |hands-on |industry |sales |engineering )*experience\b", line, re.I)
        if m:
            years = int(m[1])
            if 2 <= years <= 5:
                d.score += 2
                d.notes.append(f"{years}+ years experience: preferred")
            elif years > 5:
                d.score -= 2
                d.notes.append(f"{years}+ years experience: stretch")
            break
    for line in text.splitlines():
        if re.search(r"\b(?:bachelor|master|doctoral|phd)\b", line, re.I) and re.search(r"\b(?:required|must have|minimum)\b", line, re.I):
            if not re.search(r"\b(?:equivalent|in lieu|substitut|associate|preferred)\w*\b", text, re.I):
                d.score -= 3
                d.notes.append("higher degree explicitly required: verify eligibility")
                break
    if not text:
        d.notes.append("description unavailable: manual review required")
    return d

def posting_details(driver, wait):
    script = """
    const first = (selectors) => {
        for (const s of selectors) {
            const el = document.querySelector(s);
            if (el && el.innerText.trim()) return el.innerText.trim();
        }
        return '';
    };
    const company = first(['.job-details-jobs-unified-top-card__company-name', '.jobs-unified-top-card__company-name']);
    const header = first(['.job-details-jobs-unified-top-card', '.jobs-unified-top-card']);
    const description = first(['#job-details', '.jobs-description__content', '.jobs-description-content__text']);
    return {company, header, description};
    """
    try:
        data = wait(driver, lambda browser: (lambda p: p if p.get("description") else False)(browser.execute_script(script)), 6)
    except Exception as exc:
        if type(exc).__name__ != "TimeoutException":
            raise
        data = driver.execute_script(script)
    return Posting(**data)
