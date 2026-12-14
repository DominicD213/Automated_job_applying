# Job Runner for iPhone (native preview)

This is an independent SwiftUI / WebKit app for iOS 17 or newer. It runs on the
phone, without Python, Selenium, a server, or a Windows PC. The existing desktop
runner is unchanged. The mobile version is an assisted application workflow,
not an unattended bulk-submission engine.

## Install on your iPhone

On a Mac with Xcode and Homebrew installed:

    git clone --branch feature/ios-native https://github.com/DominicD213/Automated_job_applying.git
    cd Automated_job_applying/ios
    brew install xcodegen
    xcodegen generate
    open JobRunner.xcodeproj

In Xcode select the JobRunner target, Signing & Capabilities, and your personal
Apple development team. Change the bundle identifier if necessary. Connect and
trust your iPhone, enable Developer Mode if prompted, select it as the run
destination and press Run. The Mac is needed for building and signing; the app
then runs independently on the iPhone. Free personal signing expires periodically
(typically seven days). A signed distribution build is not included.

## Using it

1. Profile: enter your applicant details, save them, then import a PDF or Word
   resume from Files. No Windows paths are needed.
2. Jobs: search for Solutions Engineer in North Carolina (editable defaults).
   Sign in directly on LinkedIn if requested, and open individual job listings.
3. On a supported Greenhouse or Lever application form, tap Fill to populate
   empty basic contact fields. Other forms including LinkedIn Easy Apply are
   completed manually. Attach your resume with the site's upload control using
   Files > On My iPhone > Job Runner, or use your original resume.
4. Review every field, answer employer questions and submit yourself.
5. Tap Record to report submission, save, or skip the current page. This is a
   user-reported history, not verified application receipts. A repeated page URL
   updates the previous entry. Query parameters are omitted from history.

The embedded browser uses persistent WebKit website storage. Applicant information
and history use protected local app storage; the resume is copied into the app's
Documents folder so Files can access it. No external app backend or credentials
are required. Do not enter sensitive information on untrusted websites.

## Build and testing

The GitHub Actions workflow builds an unsigned iOS Simulator application on a
macOS runner. A successful compile does not prove compatibility with live job
sites or device signing.

Manual smoke test on iPhone: import a resume, relaunch and confirm persistence;
search LinkedIn; open a supported employer form and confirm Fill only populates
empty fields; verify file picker access; submit only after reviewing; record an
outcome and relaunch to verify history. Test sign-in, redirects, unsupported
forms, and navigation back/forward. Site layouts, restrictions, login challenges,
and embedded browser policies can change. No CAPTCHA bypass or automated
submission is implemented. Use each site in accordance with its terms.

Known limitations: no unattended batch applications, no automatic resume upload,
no LinkedIn Easy Apply autofill, no cloud sync, no cross-platform history sync.
No live iPhone test has been performed yet.
