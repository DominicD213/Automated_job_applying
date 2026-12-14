"""Read-only live board checks and local browser form integration; never submit."""
import tempfile
from pathlib import Path
from urllib.parse import urlsplit

from selenium import webdriver
from selenium.webdriver.support.ui import WebDriverWait

from company_sites import DEFAULT_BOARDS, board_jobs, https_url, fill_current_step
from autonomous import form_candidates, fill_cover_letter, fields
from company_sites import Job


def main():
    live = []
    for board in DEFAULT_BOARDS:
        try:
            jobs = list(board_jobs(board))
            print(f"LIVE FEED {board}: {len(jobs)} postings")
            live.extend(jobs)
        except (OSError, ValueError, KeyError, TypeError) as exc:
            print(f"FEED UNAVAILABLE {board}: {type(exc).__name__}: {exc}")
    if not live:
        raise RuntimeError("No live public employer feeds could be read")
    options = webdriver.ChromeOptions()
    options.add_argument("--headless=new")
    options.add_argument("--no-sandbox")
    options.add_argument("--disable-dev-shm-usage")
    with webdriver.Chrome(options=options) as driver, tempfile.TemporaryDirectory() as tmp:
        driver.set_page_load_timeout(35)
        job = next(j for j in live if https_url(j.url))
        driver.get(job.url)
        WebDriverWait(driver, 15).until(lambda d: d.execute_script("return document.readyState") in {"interactive","complete"})
        assert driver.current_url.startswith("https://")
        assert driver.execute_script("return document.body.innerText.length") > 100
        print("LIVE BROWSER:", urlsplit(driver.current_url).hostname, driver.title)
        # Only use fictitious personal data on a local test form.
        folder = Path(tmp)
        resume = folder / "resume.txt"
        resume.write_text("Installed networking systems for customer deployments.\nDeveloped Python software for robotics integration.", encoding="utf-8")
        fixture = folder / "form.html"
        fixture.write_text("""<!doctype html><html><body><form>
        <label>First name<input name="first_name" required></label>
        <label>Last name<input name="last_name" required></label>
        <label>Email address<input type="email" name="email" required></label>
        <label>Phone number<input type="tel" name="phone" required></label>
        <label>Resume<input type="file" name="resume" required></label>
        <label>Cover Letter<textarea name="cover_letter" required></textarea></label>
        <label>Upload cover letter<input type="file" accept=".pdf" name="letter_file" required></label>
        <button type="button">Submit application</button>
        </form></body></html>""", encoding="utf-8")
        driver.get(fixture.as_uri())
        profile = {"first_name":"Test","last_name":"Applicant","full_name":"Test Applicant","email":"test@example.test","phone":"5550100","resume":str(resume)}
        assert fill_current_step(driver, profile) == 5
        form = form_candidates(driver)[0]
        test_job = Job("Solutions Engineer","Example","Raleigh","https://example.test/job/1","Networking and integration")
        files = fill_cover_letter(driver, form, test_job, profile, folder)
        assert any(p.suffix == ".pdf" and p.stat().st_size > 0 for p in files)
        rows = fields(driver, form)
        assert all(row["value"] for row in rows)
        assert any("Installed networking systems" in row["value"] for row in rows if row["kind"] == "textarea")
        print("LOCAL BROWSER: contact fields, resume, tailored text and PDF attachment verified; no submission.")
    print("SMOKE TEST COMPLETE: no real application submitted")

if __name__ == "__main__":
    main()
