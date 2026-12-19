"""Local application summaries. Fit = documented skill overlap, not hiring odds."""
import html
import json
import re
import uuid
from collections import Counter
from datetime import datetime, timezone
from pathlib import Path

from cover_letters import resume_lines
from career_filters import pay_ranges

# Explicit, reviewable skill groups. A mention is not proof of proficiency.
SKILLS = {
    "Customer discovery": r"technical discovery|requirements gathering|customer requirements|customer needs",
    "Customer training": r"customer training|technical training|customer enablement|technical walkthrough",
    "Demonstrations": r"\bdemos?\b|demonstrat\w*|product walkthrough",
    "Pre-sales / sales engineering": r"pre[- ]sales|sales engineering|sales engineer|sales cycle",
    "Proof of concept": r"proofs? of concept|\bpoc\b",
    "Deployment / implementation": r"deploy\w*|implement\w*|installation",
    "Troubleshooting": r"troubleshoot\w*|root.cause|diagnos\w*",
    "Systems integration": r"systems? integration|hardware.software integration|integrat\w*",
    "Networking": r"networking|network infrastructure|network protocols|\bTCP/IP\b",
    "IP / DNS / VLAN": r"\b(?:dns|vlan|tcp/ip|poe|ethernet)\b",
    "Cybersecurity": r"cybersecurity|cyber security|network security|zero trust",
    "Physical security": r"physical security|security systems|video surveillance|screening systems",
    "Cloud architecture": r"cloud architecture|cloud infrastructure|cloud platform",
    "AWS": r"\baws\b|amazon web services",
    "Azure": r"\bazure\b",
    "Google Cloud": r"google cloud|\bgcp\b",
    "Python": r"\bpython\b",
    "JavaScript / TypeScript": r"\b(?:javascript|typescript)\b",
    "React": r"\breact\b",
    "SQL": r"\bsql\b|postgresql|mysql",
    "API integration": r"\bapis?\b|restful|web services",
    "Linux": r"\blinux\b",
    "Git": r"\bgit\b",
    "Containers / Kubernetes": r"\bdocker\b|kubernetes|containerization",
    "AI / LLMs": r"\b(?:ai|llms?|openai|generative ai)\b|artificial intelligence",
    "Machine learning": r"machine learning|model training|mlops",
    "Robotics / embedded systems": r"robotics|embedded|firmware|\b(?:ros 2|ros2|esp32)\b",
    "Technical leadership": r"technical lead|team lead|project lead|leadership",
    "Technical documentation": r"technical documentation|technical writing|document\w* technical",
    "Project coordination": r"project management|project coordination|deployment coordination|project planning",
}
CONFIRMED = {"submitted", "reported submitted"}

def now():
    return datetime.now(timezone.utc).isoformat(timespec="seconds")

def qualification_text(description):
    # Prefer the qualification section when identifiable; otherwise use whole posting.
    heading = re.search(r"(?im)^\s*(?:what you(?:'|’)?ll need|what you bring|minimum qualifications|required qualifications|qualifications|requirements|what we're looking for|about you|skills and experience)\s*:?\s*$", description)
    if not heading:
        return description
    section = description[heading.end():]
    end = re.search(r"(?im)^\s*(?:benefits|compensation|salary|about us|equal opportunity|perks|why join us)\s*:?\s*$", section)
    return section[:end.start()] if end else section

def fit_assessment(resume, description):
    empty = {"score":None,"rating":"Not assessed","matches":[],"gaps":[],"checks":[],"coverage":0}
    if not resume.strip() or not description.strip():
        return {**empty,"checks":["Resume or job description unavailable."]}
    relevant = qualification_text(description)
    required = [name for name, pattern in SKILLS.items() if re.search(pattern, relevant, re.I)]
    matches = [name for name in required if re.search(SKILLS[name], resume, re.I)]
    gaps = [name for name in required if name not in matches]
    checks = []
    if re.search(r"\b(?:bachelor|master|ph\.?d)\w*\b", relevant, re.I):
        checks.append("Verify degree level and whether equivalent experience is accepted.")
    years = sorted(set(re.findall(r"\b(\d{1,2}\s*\+?(?:\s*[-–]\s*\d{1,2})?)\s+years?\b", relevant, re.I)))
    if years:
        checks.append("Verify relevant experience duration: " + ", ".join(years) + " years mentioned.")
    if re.search(r"\b(?:clearance|citizenship|work authori[sz]ation|sponsorship|license|certification)\b", relevant, re.I):
        checks.append("Verify eligibility, clearance or credential requirements where applicable.")
    if len(required) < 3:
        checks.append("Too few recognizable skill groups to rate reliably.")
        return {**empty,"matches":matches,"gaps":gaps,"checks":checks,"coverage":len(required)}
    score = round(100 * len(matches)/len(required))
    rating = "Strong overlap" if score >= 80 else "Moderate overlap" if score >= 55 else "Stretch" if score >= 30 else "Low overlap"
    return {"score":score,"rating":rating,"matches":matches,"gaps":gaps,"checks":checks,"coverage":len(required)}

def pay_summary(header, description):
    ranges = list(dict.fromkeys(pay_ranges(header, True) + pay_ranges(description)))
    def format_range(kind, lo, hi):
        label = "Base" if kind == "base" else "Total/OTE"
        if lo is None: value = f"up to ${hi:,}"
        elif hi is None: value = f"from ${lo:,}"
        elif lo == hi: value = f"${lo:,}"
        else: value = f"${lo:,}–${hi:,}"
        return f"{label}: {value}"
    return "; ".join(format_range(*row) for row in ranges[:6]) or "Not disclosed / not parsed"

def schema(db):
    db.execute("""CREATE TABLE IF NOT EXISTS report_runs (
        run_id TEXT PRIMARY KEY, started TEXT NOT NULL, finished TEXT)""")
    db.execute("""CREATE TABLE IF NOT EXISTS report_entries (
        run_id TEXT NOT NULL, job_id TEXT NOT NULL, url TEXT NOT NULL,
        title TEXT NOT NULL DEFAULT '', company TEXT NOT NULL DEFAULT '',
        location TEXT NOT NULL DEFAULT '', source TEXT NOT NULL DEFAULT '',
        pay TEXT NOT NULL DEFAULT '', fit TEXT NOT NULL DEFAULT '{}',
        outcome TEXT NOT NULL DEFAULT 'interrupted', reason TEXT NOT NULL DEFAULT '',
        updated TEXT NOT NULL, PRIMARY KEY(run_id,job_id))""")
    db.commit()

def capture_resume(profile):
    try:
        return "\n".join(resume_lines(profile["resume"])) if profile.get("resume") else ""
    except Exception as exc:
        print("Fit report: resume could not be read (" + type(exc).__name__ + "); ratings unavailable.")
        return ""

class RunReport:
    def __init__(self, db, profile):
        self.db = db
        self.resume = capture_resume(profile)
        self.id = uuid.uuid4().hex
        schema(db)
        with db:
            db.execute("INSERT INTO report_runs(run_id,started) VALUES(?,?)",(self.id,now()))

    def start(self, key, url, source, title="", company="", location="", description="", header=""):
        fit = fit_assessment(self.resume, description)
        with self.db:
            self.db.execute("""INSERT INTO report_entries(run_id,job_id,url,title,company,location,source,pay,fit,updated)
              VALUES(?,?,?,?,?,?,?,?,?,?) ON CONFLICT(run_id,job_id) DO NOTHING""",
              (self.id,key,url,title,company,location,source,pay_summary(header,description),json.dumps(fit),now()))

    def details(self, key, title="", company="", location="", description="", header="", source=""):
        with self.db:
            self.db.execute("""UPDATE report_entries SET
                title=COALESCE(NULLIF(?,''),title),company=COALESCE(NULLIF(?,''),company),
                location=COALESCE(NULLIF(?,''),location),source=COALESCE(NULLIF(?,''),source),
                pay=CASE WHEN ?<>'' OR ?<>'' THEN ? ELSE pay END,
                fit=CASE WHEN ?<>'' THEN ? ELSE fit END,updated=?
                WHERE run_id=? AND job_id=?""",
                (title,company,location,source,description,header,pay_summary(header,description),
                 description,json.dumps(fit_assessment(self.resume,description)),now(),self.id,key))

    def finish(self, key, outcome, reason=""):
        with self.db:
            self.db.execute("UPDATE report_entries SET outcome=?,reason=?,updated=? WHERE run_id=? AND job_id=?",
                            (outcome,reason,now(),self.id,key))

    def close(self):
        # Reconcile abrupt interruption with a durable submission reservation.
        for key, in self.db.execute("SELECT job_id FROM report_entries WHERE run_id=? AND outcome='interrupted'",(self.id,)).fetchall():
            row = self.db.execute("SELECT status FROM jobs WHERE job_id=?",(key,)).fetchone()
            if row and row[0] in CONFIRMED | {"unconfirmed","already applied"}:
                self.finish(key,row[0],"Recovered recorded outcome after interruption")
        with self.db:
            self.db.execute("UPDATE report_runs SET finished=? WHERE run_id=?",(now(),self.id))

def rows_for(db, run_id):
    cursor = db.execute("""SELECT job_id,url,title,company,location,source,pay,fit,outcome,reason,updated
        FROM report_entries WHERE run_id=? ORDER BY updated,job_id""",(run_id,))
    result = []
    for row in cursor:
        d = dict(zip(("job_id","url","title","company","location","source","pay","fit","outcome","reason","updated"),row))
        d["fit"] = json.loads(d["fit"])
        result.append(d)
    return result

def render_report(db, directory, run_id=None, *, list_only=False):
    schema(db)
    if run_id is None:
        row = db.execute("SELECT run_id FROM report_runs ORDER BY started DESC,rowid DESC LIMIT 1").fetchone()
        if not row:
            print("No detailed runs recorded yet. Earlier applications remain available in --history.")
            return None
        run_id = row[0]
    rows = rows_for(db,run_id)
    counts = Counter(r["outcome"] for r in rows)
    list_only = list_only or set(counts) == {"listed"}
    heading = "Matching jobs" if list_only else "Application summary"
    confirmed = [r for r in rows if r["outcome"] in CONFIRMED]
    summary = ", ".join(f"{n} {s}" for s,n in counts.items()) or ("No matches" if list_only else "No jobs attempted")
    print(f"\n{heading}: {summary}")
    for r in confirmed:
        fit = r["fit"]
        score = fit.get("score")
        print(f"  {r['company'] or 'Unknown employer'} | {r['title'] or 'Unknown role'} | {fit.get('rating','Not assessed')}" +
              (f" ({score}%)" if score is not None else "") + f" | {r['outcome']}")
    esc = lambda value: html.escape(str(value or ""),quote=True)
    def card(r):
        f = r["fit"]
        score = f.get("score")
        fit_label = f.get("rating","Not assessed") + (f" — {score}% skill coverage" if score is not None else "")
        url = r["url"]
        from urllib.parse import urlsplit
        link = f'<a href="{esc(url)}">View posting</a>' if urlsplit(url).scheme in {"http","https"} else esc(url)
        lines = []
        for label,key in (("Resume matches","matches"),("Not evidenced in resume","gaps"),("Verify manually","checks")):
            lines.append(f"<p><b>{label}:</b> {esc('; '.join(f.get(key,[])) or 'None identified')}</p>")
        return (f'<article><h3>{esc(r["title"] or "Unknown role")} · {esc(r["company"] or "Unknown employer")}</h3>'
                f'<p class="status">{esc(r["outcome"])} | {esc(fit_label)}</p>'
                f'<p>{esc(r["location"] or "Location unknown")} · {esc(r["source"])} · {esc(r["pay"])}</p>'
                + "".join(lines) + f'<p>{esc(r["reason"])} {link}</p></article>')
    if list_only:
        body = "".join(card(r) for r in rows) or "<p>No eligible jobs matched this search.</p>"
    else:
        body = "<h2>Confirmed this run</h2>" + ("".join(card(r) for r in confirmed) or "<p>No confirmed submissions in this run.</p>")
        body += "<h2>Other outcomes</h2>" + ("".join(card(r) for r in rows if r["outcome"] not in CONFIRMED) or "<p>None.</p>")
    text = """<!doctype html><html lang="en"><meta charset="utf-8"><meta name="viewport" content="width=device-width,initial-scale=1">
<title>""" + heading + """</title><style>body{font:16px system-ui,sans-serif;max-width:900px;margin:32px auto;padding:0 18px;color:#182333;background:#f6f8fa}article{background:white;border:1px solid #dbe0e7;border-radius:10px;padding:18px;margin:12px 0}h3{margin-top:0}.status{font-weight:bold}p{line-height:1.5}a{color:#1455a0}</style>
""" + f"<h1>{heading}</h1><p>{esc(summary)}</p><p>Fit measures how many skill groups in the posting also appear on your resume. Check salary and qualifications separately.</p>" + body + "</html>"
    directory = Path(directory)
    directory.mkdir(parents=True,exist_ok=True)
    path = directory / f"application-{run_id}.html"
    path.write_text(text,encoding="utf-8")
    latest = directory / "latest.html"
    latest.write_text(text,encoding="utf-8")
    print(f"Full report: {latest}")
    return path
