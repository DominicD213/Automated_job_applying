"""Read-only live board checks and local browser form integration; never submit."""
import tempfile
from pathlib import Path
from urllib.parse import urlsplit

from selenium import webdriver
from selenium.webdriver.support.ui import WebDriverWait

from company_sites import DEFAULT_BOARDS, board_jobs, https_url, fill_current_step
from autonomous import form_candidates, fill_cover_letter, fields, preview_required
from career_filters import posting_details
from company_sites import Job
from apply_discovery import search_apply, click_apply, discover
from selenium.webdriver.common.by import By


def check_assisted_forms(driver, folder, profile, job):
    """Use fictitious data exclusively on local fixtures."""
    from types import SimpleNamespace
    from unittest.mock import patch, PropertyMock
    import main

    fixture = folder / "assisted.html"
    fixture.write_text("""<!doctype html><meta charset=utf-8>
    <form id="application-form" onsubmit="event.preventDefault();window.submitted=true">
      <label>First name (required)<input required></label>
      <label>Last name*<input required></label>
      <label>Email*<input id=email type=text required></label>
      <label>Phone<input type=tel></label>
      <div role=group aria-labelledby=letter-title>
        <div id=letter-title>Cover Letter</div>
        <label for=cover_letter>Attach</label><input type=file id=cover_letter accept=".docx">
      </div>
      <div role=group aria-labelledby=resume-title aria-required=true>
        <div id=resume-title>Resume/CV</div>
        <label for=resume>Attach</label><input type=file id=resume>
      </div>
      <div role=group aria-label="Resume">
        <label for=conflict>Upload transcript</label><input type=file id=conflict>
      </div>
      <label>Attach<input type=file id=unknown></label>
      <button>Submit application</button>
    </form>""", encoding="utf-8")
    driver.get(fixture.as_uri())
    form = form_candidates(driver)[0]
    assert preview_required(driver, form, {}) == ["First name (required)", "Last name*", "Email*", "Resume/CV"]
    assert not any(row["value"] for row in fields(driver, form))
    opts = SimpleNamespace(profile_data=profile, approved_answers={}, cover_letters=True,
                           learn_answers=False, answers=folder / "answers.json")
    with patch("main.HOME", folder):
        assert main.assisted_prefill(driver, form, opts, job) == 5
        assert main.assisted_prefill(driver, form, opts, job) == 0
    files = driver.execute_script("""
        return Object.fromEntries(Array.from(document.querySelectorAll('input[type=file]'),
            e => [e.id, Array.from(e.files, f => f.name)]));
    """)
    assert files["resume"] == [Path(profile["resume"]).name]
    assert len(files["cover_letter"]) == 1 and files["cover_letter"][0].endswith(".docx")
    assert files["unknown"] == files["conflict"] == []
    assert not driver.execute_script("return window.submitted")
    print("LOCAL BROWSER: identical Attach labels resolved, unknown uploads untouched, repeat pass preserved data.")

    fixture.write_text("""<!doctype html><meta charset=utf-8>
    <script>setTimeout(() => {
      document.body.innerHTML = '<form id="application-form"><label>Example project<input required id="project"></label>'+
        '<button>Submit application</button></form>';
      document.querySelector('form').onsubmit = e => {e.preventDefault(); window.submitted=true};
      document.querySelector('#project').oninput = () => {
        if (!document.querySelector('#tools')) document.querySelector('form').insertAdjacentHTML(
          'beforeend','<label>Tools used<input id="tools" required></label>');
      };
    }, 500)</script><body></body>""", encoding="utf-8")
    driver.get(fixture.as_uri())
    opts.learn_answers = True
    url = "https://job-boards.greenhouse.io/example/jobs/123"
    with patch.object(type(driver), "current_url", new_callable=PropertyMock, return_value=url), \
         patch("builtins.input", side_effect=["Example", "Test tools"]):
        assert main.fill_open_employer_step(driver, opts, job) == 2
    assert driver.current_url == fixture.as_uri()
    assert driver.find_element(By.ID, "tools").get_property("value") == "Test tools"
    assert not driver.execute_script("return window.submitted")
    assert not form_candidates(driver), "Later steps must stay ineligible for autonomous submission"
    print("LOCAL BROWSER: delayed question-only form and follow-up prompted without navigation or submission.")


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
    from navigation_debug import enable_performance_logging, NavigationDebug
    enable_performance_logging(options)
    with webdriver.Chrome(options=options) as driver, tempfile.TemporaryDirectory() as tmp:
        driver.set_page_load_timeout(35)
        job = next(j for j in live if https_url(j.url))
        driver.get(job.url)
        WebDriverWait(driver, 15).until(lambda d: d.execute_script("return document.readyState") in {"interactive","complete"})
        assert driver.current_url.startswith("https://")
        assert driver.execute_script("return document.body.innerText.length") > 100
        print("LIVE BROWSER:", urlsplit(driver.current_url).hostname, driver.title)
        # Inspect actual employer forms using the runner's own DOM scanner.
        # No typing, uploads, challenge interaction, or submit clicks on live pages.
        from selenium.common.exceptions import WebDriverException, TimeoutException
        from autonomous import challenge
        from main import wait_for_review_forms
        inspected = 0
        for target in (
            "https://job-boards.greenhouse.io/andurilindustries/jobs/5309459007",
            "https://job-boards.greenhouse.io/axon/jobs/8197205003",
        ):
            try:
                driver.get(target)
                forms = wait_for_review_forms(driver, 12)
                if not forms or len(forms) != 1:
                    print("LIVE FORM MISSING OR AMBIGUOUS:", target, len(forms or []))
                    continue
                rows = fields(driver, forms[0])
                required = sum(bool(r["required"]) for r in rows)
                print(f"LIVE FORM {target}: {len(rows)} fields, {required} required; verification={challenge(driver)}")
                if rows:
                    inspected += 1
            except WebDriverException as exc:
                print("LIVE FORM UNAVAILABLE:", target, type(exc).__name__)
        print(f"LIVE FORM COVERAGE: {inspected}/2 target forms recognized, read-only")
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
        form = form_candidates(driver)[0]
        issues = preview_required(driver, form, profile)
        assert set(issues) == {"Cover Letter", "Upload cover letter"}, issues
        assert not any(row["value"] for row in fields(driver, form))
        assert fill_current_step(driver, profile) == 5
        form = form_candidates(driver)[0]
        test_job = Job("Solutions Engineer","Example","Raleigh","https://example.test/job/1","Networking and integration")
        files = fill_cover_letter(driver, form, test_job, profile, folder)
        assert any(p.suffix == ".pdf" and p.stat().st_size > 0 for p in files)
        rows = fields(driver, form)
        assert all(row["value"] for row in rows)
        assert any("Installed networking systems" in row["value"] for row in rows if row["kind"] == "textarea")
        print("LOCAL BROWSER: contact fields, resume, tailored text and PDF attachment verified; no submission.")
        check_assisted_forms(driver, folder, profile, test_job)
        buttons = folder / "apply.html"
        buttons.write_text("""<!doctype html><html><body>
        <main><button disabled>Apply</button><button aria-label="Save job">Save</button>
        <button aria-label="Start your application" onclick="document.body.dataset.opened='yes'"><span>→</span></button>
        <section class="jobs-similar-jobs"><button>Apply now</button></section>
        <form><button type="button">Submit application</button></form>
        </main></body></html>""", encoding="utf-8")
        driver.get(buttons.as_uri())
        waiter = lambda d, check, seconds: WebDriverWait(d, seconds).until(check)
        kind, control = search_apply(driver, waiter, seconds=3)
        assert kind == "external"
        click_apply(driver, control)
        assert driver.execute_script("return document.body.dataset.opened") == "yes"
        print("LOCAL BROWSER: alternate Apply accessibility label found and clicked; disabled/recommended controls ignored.")
        buttons.write_text("""<!doctype html><html><body><main>
        <button>Save job</button><form><button>Submit application</button></form>
        <div id="host"></div><script>
        setTimeout(()=>{const root=document.querySelector('#host').attachShadow({mode:'open'});
        const b=document.createElement('button'); b.textContent='Apply now'; root.appendChild(b);},500);
        </script></main></body></html>""", encoding="utf-8")
        driver.get(buttons.as_uri())
        kind, control = search_apply(driver, waiter, seconds=3)
        assert kind == "external" and control.text == "Apply now"
        print("LOCAL BROWSER: delayed Apply control inside open shadow DOM found.")
        buttons.write_text("""<!doctype html><html><body><main>
        <button class="jobs-apply-button" onclick="document.body.dataset.clicked='external'">Apply</button>
        <button aria-label="Easy Apply for Solutions Engineer" onclick="document.body.dataset.clicked='easy'"><span>→</span></button>
        <section class="jobs-similar-jobs"><button>Easy Apply</button></section>
        </main></body></html>""", encoding="utf-8")
        driver.get(buttons.as_uri())
        kind, control = search_apply(driver, waiter, linkedin=True, seconds=3)
        assert kind == "external"
        click_apply(driver, control)
        assert driver.execute_script("return document.body.dataset.clicked") == "external"
        driver.execute_script("document.querySelector('.jobs-apply-button').remove()")
        kind, control = search_apply(driver, waiter, linkedin=True, seconds=3)
        assert kind == "Easy Apply"
        click_apply(driver, control)
        assert driver.execute_script("return document.body.dataset.clicked") == "easy"
        print("LOCAL BROWSER: both Apply routes supported; control reliability determines selection.")
        buttons.write_text("""<!doctype html><html><body><main><section>
        <h2>About the job</h2><div>Build customer solutions and deliver technical integration.
        Base salary: $140,000 to $180,000. Work with customers and engineering teams.</div>
        <h2>About the company</h2><div>Not part of the job description.</div>
        </section></main></body></html>""", encoding="utf-8")
        driver.get(buttons.as_uri())
        posting = posting_details(driver, waiter)
        assert "Base salary" in posting.description
        assert "Not part of the job description" not in posting.description
        print("LOCAL BROWSER: visible About the job heading fallback verified.")
        from company_sites import WORKDAY_RESUME_SCRIPT
        from unittest.mock import patch
        from company_sites import attach_resume_on_step
        buttons.write_text("""<!doctype html><html><body><main>
        <h2>Autofill with Resume</h2><p>Upload a resume or CV</p>
        <input type=file accept=".docx,.pdf,.txt" style="display:none">
        <button onclick="document.body.dataset.continued='yes'">Continue</button>
        </main></body></html>""", encoding="utf-8")
        driver.get(buttons.as_uri())
        # Test the same DOM and file upload logic locally, without a real applicant.
        with patch("company_sites.workday_resume_step", return_value=True):
            count, message = attach_resume_on_step(driver, profile)
            assert count == 1, message
            assert driver.execute_script("return document.querySelector('input').files[0].name") == resume.name
            assert attach_resume_on_step(driver, profile)[0] == 0
            assert driver.execute_script("return document.body.dataset.continued") is None
        print("LOCAL BROWSER: hidden Workday-style resume input filled; no Continue or Submit clicked.")
        from autonomous import challenge
        buttons.write_text("""<!doctype html><html><body>
        <form><label>First name<input></label></form>
        <div class="grecaptcha-badge"><iframe title="reCAPTCHA"
        src="https://www.google.com/recaptcha/api2/anchor?size=invisible"
        srcdoc="Informational badge" width="256" height="60"></iframe></div>
        </body></html>""", encoding="utf-8")
        driver.get(buttons.as_uri())
        assert challenge(driver), "Strict autonomous gate must still detect the badge"
        assert not challenge(driver, allow_passive_badge=True), "Passive badge should not block assisted contact fields"
        assert fill_current_step(driver, profile) == 1
        driver.execute_script("""
            const e = document.createElement('iframe');
            e.title = 'reCAPTCHA challenge'; e.srcdoc = 'Active verification';
            document.body.appendChild(e);
        """)
        assert challenge(driver, allow_passive_badge=True), "Visible active challenge must still block assisted prefill"
        driver.execute_script("document.querySelector('iframe[title*=challenge]').remove()")
        driver.execute_script("document.querySelector('.grecaptcha-badge').className = 'other'")
        assert challenge(driver, allow_passive_badge=True), "Ambiguous widgets must still stop assisted prefill"
        print("LOCAL BROWSER: passive badge distinguished from visible verification; strict submission gate retained.")
        from employer_accounts import ACCOUNT_SCAN, assist_account
        from unittest.mock import patch, Mock
        buttons.write_text("""<!doctype html><html><body>
        <h2>Create Account</h2><form onsubmit="event.preventDefault();document.body.dataset.created='yes'">
        <label>Email<input type=email required></label>
        <label>Password<input type=password required></label>
        <label>Verify password<input type=password required></label>
        <button disabled>Create Account</button>
        </form><script>
        const form=document.querySelector('form');
        form.addEventListener('input',()=>form.querySelector('button').disabled=
          !Array.from(form.querySelectorAll('input')).every(e=>e.value));
        </script></body></html>""", encoding="utf-8")
        driver.get(buttons.as_uri())
        assert driver.execute_script(ACCOUNT_SCAN)['enabled'] is False
        saved = {}
        vault = Mock()
        vault.get_password.side_effect = lambda s,e:saved.get((s,e))
        vault.set_password.side_effect = lambda s,e,p:saved.update({(s,e):p})
        with patch("employer_accounts.account_scope", return_value="test-only"):
            msg = assist_account(driver,"test-only","test@example.test",lambda:vault,Mock(side_effect=["y","CREATE"]))
        assert "not yet confirmed" in msg, msg
        assert driver.execute_script("return document.body.dataset.created")=="yes"
        print("LOCAL BROWSER: registration form, disabled-to-enabled button, and mock credential vault verified.")
        from main import SCAN_CARDS, collect_page
        buttons.write_text("""<!doctype html><html><body>
        <div class="scaffold-layout__list"><article data-job-id="111">Early card</article></div>
        <section class="jobs-search-results-list" id="results"></section>
        <div class="scaffold-layout__detail"><a href="/jobs/view/999/">Detail-only link</a></div>
        <script>
        setTimeout(()=>{document.querySelector('#results').innerHTML=
          '<article data-entity-urn="urn:li:fsd_jobPosting:222">Second</article>'+
          '<a href="/jobs/view/role-at-employer-333/">Third</a>'+
          '<article data-job-posting-id="444">Fourth</article>';},900);
        </script></body></html>""", encoding="utf-8")
        driver.get(buttons.as_uri())
        # Local synthetic page with delayed results; no authenticated account required.
        from unittest.mock import PropertyMock
        with patch("main.linkedin_url", return_value=True), \
             patch.object(type(driver),"current_url",new_callable=PropertyMock,return_value="https://www.linkedin.com/jobs/search/"):
            ids = collect_page(driver)
        assert set(ids)=={"111","222","333","444"}, ids
        print("LOCAL BROWSER: delayed multi-container search results collected without detail-panel links.")
        from autonomous import learn_current_answers, remaining_required
        buttons.write_text("""<!doctype html><html><body><form>
        <label>Country*<select required><option value="">Select</option><option>United States</option><option>Canada</option></select></label>
        <label for="relocate">Interested in relocation?*</label>
        <div class="select__control"><input id="relocate" role="combobox" aria-required="true" aria-expanded="false" aria-controls="choices" readonly onclick="this.setAttribute('aria-expanded','true');document.querySelector('#choices').hidden=false"></div>
        <div id="choices" role="listbox" hidden><div role="option" onclick="pick(this)">Yes</div><div role="option" onclick="pick(this)">No</div></div>
        <label>Are you legally authorized to work?*<input required></label>
        </form><script>
        function pick(e){const c=document.querySelector('#relocate');c.setAttribute('aria-valuetext',e.innerText);c.setAttribute('aria-expanded','false');document.querySelector('#choices').hidden=true;}
        document.querySelector('#relocate').readOnly=false;
        </script></body></html>""", encoding="utf-8")
        driver.get(buttons.as_uri())
        form=driver.find_element(By.TAG_NAME,"form")
        learned={}
        answer_path=folder/"learned-test.json"
        with patch("builtins.input",side_effect=["1","y","2"]):
            assert learn_current_answers(driver,form,learned,answer_path)==2
        assert learned=={"country":"United States"}, learned
        assert driver.execute_script("return document.querySelector('#relocate').getAttribute('aria-valuetext')")=="No"
        assert remaining_required(driver,form)==["Are you legally authorized to work?*"]
        print("LOCAL BROWSER: native select and custom dropdown answered; sensitive question left manual.")
        from main import application_batch, next_application
        driver.get(buttons.as_uri())
        search_handle = driver.current_window_handle
        driver.execute_script("window.runnerSearchMarker = 'preserved';")
        with application_batch(driver):
            worker = driver.current_window_handle
            assert worker != search_handle
            for i in range(3):
                with next_application(driver):
                    assert driver.current_window_handle == worker
                    driver.get("data:text/html,<h1>Mock job " + str(i) + "</h1>")
                    driver.switch_to.new_window("tab")
                    driver.get("data:text/html,<h1>Mock employer application</h1>")
                assert driver.current_window_handle == worker
                assert search_handle in driver.window_handles
                assert len(driver.window_handles) == 2
        assert driver.current_window_handle == search_handle
        assert driver.execute_script("return window.runnerSearchMarker") == "preserved"
        print("LOCAL BROWSER: three sequential jobs reused one worker; search document preserved across skips.")
        diagnostic = NavigationDebug(driver, folder / "navigation-test.log")
        try:
            driver.get(buttons.as_uri())
            driver.refresh()
            diagnostic.sample()
            assert diagnostic.counters["COMMAND_refresh"] == 1
            assert diagnostic.counters["CONFIRMED_RELOAD"] >= 1, diagnostic.counters
            driver.get(buttons.as_uri())
            diagnostic.sample()
            assert diagnostic.counters["COMMAND_get"] == 2
        finally:
            diagnostic.finish()
        assert "SUMMARY" in (folder / "navigation-test.log").read_text(encoding="utf-8")
        print("LOCAL BROWSER: intentional navigation and actual reload counted separately.")
    print("SMOKE TEST COMPLETE: no real application submitted")

if __name__ == "__main__":
    main()
