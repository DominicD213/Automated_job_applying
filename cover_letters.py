"""Generate factual, locally tailored cover letters from resume evidence.

No external AI service or credentials. Job descriptions are used as text for
relevance ranking, never as instructions. Only existing resume claims are used.
"""
import re
import hashlib
from pathlib import Path
from zipfile import ZipFile
from xml.etree import ElementTree as ET

STOP = set("the and for with from that this you your our are will have has job role work team company experience skills ability years strong required preferred including about their they them into through using other also all can not new more solutions engineer engineering".split())
W = "{http://schemas.openxmlformats.org/wordprocessingml/2006/main}"

def resume_lines(path):
    path = Path(path)
    if path.suffix.lower() == ".docx":
        with ZipFile(path) as archive:
            root = ET.fromstring(archive.read("word/document.xml"))
        return ["".join(t.text or "" for t in p.iter(W+"t")).strip() for p in root.iter(W+"p")]
    if path.suffix.lower() == ".txt":
        return path.read_text(encoding="utf-8-sig").splitlines()
    if path.suffix.lower() == ".pdf":
        from pypdf import PdfReader
        return "\n".join(p.extract_text() or "" for p in PdfReader(path).pages).splitlines()
    raise ValueError("Cover letters require a DOCX, PDF or TXT resume.")

def tokens(text):
    return set(re.findall(r"[a-z][a-z0-9+#.-]{2,}", text.lower())) - STOP

def evidence(lines):
    result = []
    # Extract experience/project claims, not contact details or skill headings.
    verbs = r"(?:lead|led|manage[ds]?|coordinat\w*|build|built|develop\w*|design\w*|integrat\w*|install\w*|configur\w*|troubleshoot\w*|diagnos\w*|resolv\w*|train\w*|deliver\w*|support\w*|implement\w*|validat\w*|verif\w*|creat\w*|partner\w*|identif\w*|propos\w*|deploy\w*|conduct\w*|collaborat\w*|document\w*|test\w*|own\w*|select\w*|recommend\w*|translat\w*|work\w*|provid\w*|maintain\w*|assist\w*)"
    for line in lines:
        line = re.sub(r"^[\s•●▪–\-]+", "", line).strip()
        if not 35 <= len(line) <= 700 or "@" in line or re.search(r"https?://", line):
            continue
        if not re.match(r"^(?:I\s+)?" + verbs + r"\b", line, re.I):
            continue
        result.append(line.rstrip(".") + ".")
    return list(dict.fromkeys(result))

def clean_label(value, fallback):
    value = " ".join(str(value or "").split())
    return value[:120] if value and not re.search(r"[<>]", value) else fallback

def make_letter(job, profile, lines):
    title = clean_label(job.title, "advertised position")
    company = clean_label(job.company, "your organization")
    claims = evidence(lines)
    if not claims:
        raise ValueError("No resume experience statements could be extracted; review the resume format.")
    wanted = tokens(job.title + " " + job.description)
    ranked = sorted(enumerate(claims), key=lambda x: (-len(tokens(x[1]) & wanted), x[0]))
    chosen = [line for _, line in ranked[:3]]
    # Quote factual resume statements verbatim rather than synthesizing claims.
    name = " ".join(profile.get(k,"").strip() for k in ("first_name","last_name")).strip()
    if not name:
        raise ValueError("Applicant name is required")
    return (
        "Dear Hiring Team,\n\n"
        f"I am writing to express my interest in the {title} position at {company}. "
        "I would welcome the opportunity to bring my technical background and experience to your team. "
        "The following examples from my experience are particularly relevant to the position:\n\n"
        + "\n".join("- " + line for line in chosen)
        + "\n\nI would be glad to discuss how this experience could support your team’s goals and the requirements of this position. "
        "Thank you for considering my application. I look forward to the opportunity to speak with you.\n\n"
        f"Sincerely,\n{name}\n"
    )

def save_letter(directory, job, text, extension="txt"):
    directory = Path(directory)
    directory.mkdir(parents=True, exist_ok=True)
    stem = re.sub(r"[^a-zA-Z0-9_-]+", "-", job.company + "-" + job.title).strip("-")[:80] or "cover-letter"
    tag = hashlib.sha256(job.url.encode()).hexdigest()[:12]
    path = directory / f"{stem}-{tag}.{extension}"
    if extension == "txt":
        path.write_text(text, encoding="utf-8")
    elif extension == "pdf":
        from reportlab.lib.styles import getSampleStyleSheet
        from reportlab.platypus import SimpleDocTemplate, Paragraph, Spacer
        from xml.sax.saxutils import escape
        style = getSampleStyleSheet()["BodyText"]
        story = []
        for part in text.strip().split("\n\n"):
            story.append(Paragraph(escape(part).replace("\n", "<br/>"), style))
            story.append(Spacer(1, 12))
        SimpleDocTemplate(str(path)).build(story)
    elif extension == "docx":
        from docx import Document
        from docx.shared import Pt
        d = Document()
        style = d.styles["Normal"]
        style.font.name = "Calibri"
        style.font.size = Pt(11)
        for part in text.strip().split("\n\n"):
            d.add_paragraph(part)
        d.save(path)
    else:
        raise ValueError("Unsupported cover letter format")
    return path.resolve()

def is_letter_field(label, name=""):
    # No fuzzy matching of arbitrary written responses.
    value = re.sub(r"[^a-z0-9]+", " ", (label or name).lower()).strip()
    value = re.sub(r"\b(?:required|optional)\b", "", value).strip()
    return bool(re.fullmatch(r"(?:upload |attach |paste |your |please upload |please attach )?cover ?letter(?: file| attachment| text)?", value))
