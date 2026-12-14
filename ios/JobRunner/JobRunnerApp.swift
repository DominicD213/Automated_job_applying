import SwiftUI
import WebKit
import UniformTypeIdentifiers
import UIKit

struct Applicant: Codable {
    var first = ""
    var last = ""
    var email = ""
    var phone = ""
}
struct Entry: Codable, Identifiable {
    var id = UUID()
    var title: String
    var url: URL
    var status: String
    var date = Date()
}
struct LocalData: Codable {
    var applicant = Applicant()
    var history: [Entry] = []
    var resumeName: String?
}

final class Store: ObservableObject {
    @Published var data = LocalData()
    @Published var message = ""
    private let fm = FileManager.default
    private var folder: URL { fm.urls(for: .applicationSupportDirectory, in: .userDomainMask)[0].appendingPathComponent("JobRunner", isDirectory: true) }
    private var documents: URL { fm.urls(for: .documentDirectory, in: .userDomainMask)[0] }
    var resumeURL: URL? {
        guard let name = data.resumeName else { return nil }
        let url = documents.appendingPathComponent(name)
        return fm.fileExists(atPath: url.path) ? url : nil
    }
    init() {
        let file = folder.appendingPathComponent("profile.json")
        if fm.fileExists(atPath: file.path) {
            do { data = try JSONDecoder().decode(LocalData.self, from: Data(contentsOf: file)) }
            catch { message = "Could not read saved profile: \(error.localizedDescription)" }
        }
    }
    func save() {
        do {
            try fm.createDirectory(at: folder, withIntermediateDirectories: true)
            var privateFolder = folder
            var values = URLResourceValues()
            values.isExcludedFromBackup = true
            try privateFolder.setResourceValues(values)
            try JSONEncoder().encode(data).write(to: folder.appendingPathComponent("profile.json"), options: [.atomic, .completeFileProtection])
            message = "Saved on this iPhone."
        } catch { message = error.localizedDescription }
    }
    func importResume(_ url: URL) {
        let access = url.startAccessingSecurityScopedResource()
        defer { if access { url.stopAccessingSecurityScopedResource() } }
        let ext = url.pathExtension.lowercased()
        guard ["pdf", "docx", "doc"].contains(ext) else {
            message = "Choose a PDF or Word document."; return
        }
        do {
            let name = "Resume-\(UUID().uuidString).\(ext)"
            var destination = documents.appendingPathComponent(name)
            try fm.createDirectory(at: documents, withIntermediateDirectories: true)
            try fm.copyItem(at: url, to: destination)
            do {
                try fm.setAttributes([.protectionKey: FileProtectionType.complete], ofItemAtPath: destination.path)
                var values = URLResourceValues()
                values.isExcludedFromBackup = true
                try destination.setResourceValues(values)
            } catch {
                try? fm.removeItem(at: destination)
                throw error
            }
            let previous = resumeURL
            data.resumeName = name
            save()
            if let previous { try? fm.removeItem(at: previous) }
        } catch { message = error.localizedDescription }
    }
    func record(title: String, url: URL, status: String) {
        guard var parts = URLComponents(url: url, resolvingAgainstBaseURL: false), parts.scheme == "https" else { return }
        // Never persist search queries, tracking parameters or sign-in tokens.
        parts.query = nil
        parts.fragment = nil
        guard let clean = parts.url else { return }
        if let i = data.history.firstIndex(where: { $0.url == clean }) {
            data.history[i].status = status
            data.history[i].date = Date()
        } else {
            data.history.insert(Entry(title: title, url: clean, status: status), at: 0)
        }
        save()
    }
}

final class Browser: NSObject, ObservableObject, WKNavigationDelegate, WKUIDelegate {
    let view: WKWebView
    @Published var url: URL?
    @Published var title = ""
    @Published var message = ""
    @Published var loading = false
    @Published var canBack = false
    @Published var canForward = false

    override init() {
        let configuration = WKWebViewConfiguration()
        configuration.websiteDataStore = .default()
        view = WKWebView(frame: .zero, configuration: configuration)
        super.init()
        view.navigationDelegate = self
        view.uiDelegate = self
        view.allowsBackForwardNavigationGestures = true
    }
    func open(_ url: URL) {
        guard url.scheme == "https" else { message = "Only HTTPS websites are supported."; return }
        view.load(URLRequest(url: url))
    }
    func search(keywords: String, location: String) {
        var parts = URLComponents()
        parts.scheme = "https"
        parts.host = "www.linkedin.com"
        parts.path = "/jobs/search/"
        parts.queryItems = [URLQueryItem(name: "keywords", value: keywords),
                            URLQueryItem(name: "location", value: location)]
        if let url = parts.url { open(url) }
    }
    private func refresh() {
        url = view.url
        title = view.title ?? ""
        canBack = view.canGoBack
        canForward = view.canGoForward
    }
    func webView(_ webView: WKWebView, didStartProvisionalNavigation navigation: WKNavigation!) {
        loading = true
        message = ""
        refresh()
    }
    func webView(_ webView: WKWebView, didFinish navigation: WKNavigation!) {
        loading = false
        refresh()
    }
    func webView(_ webView: WKWebView, didFail navigation: WKNavigation!, withError error: Error) {
        loading = false
        message = error.localizedDescription
        refresh()
    }
    func webView(_ webView: WKWebView, didFailProvisionalNavigation navigation: WKNavigation!, withError error: Error) {
        loading = false
        message = error.localizedDescription
        refresh()
    }
    func webView(_ webView: WKWebView, decidePolicyFor action: WKNavigationAction,
                 decisionHandler: @escaping (WKNavigationActionPolicy) -> Void) {
        decisionHandler(action.request.url?.scheme == "https" ? .allow : .cancel)
    }
    func webView(_ webView: WKWebView, createWebViewWith configuration: WKWebViewConfiguration,
                 for navigationAction: WKNavigationAction, windowFeatures: WKWindowFeatures) -> WKWebView? {
        if navigationAction.targetFrame == nil, let url = navigationAction.request.url, url.scheme == "https" {
            webView.load(navigationAction.request)
        }
        return nil
    }
    // Only user-triggered, on the top-level supported employer form; never submits.
    func fill(_ profile: Applicant) {
        let allowed = ["jobs.lever.co", "jobs.eu.lever.co", "boards.greenhouse.io",
                       "job-boards.greenhouse.io", "boards.eu.greenhouse.io", "job-boards.eu.greenhouse.io"]
        guard let url = view.url, url.scheme == "https", let host = url.host, allowed.contains(host) else {
            message = "Autofill is only available on supported Greenhouse and Lever employer forms. Fill other sites manually."
            return
        }
        let fields = ["first": profile.first, "last": profile.last, "email": profile.email,
                      "phone": profile.phone, "full": "\(profile.first) \(profile.last)".trimmingCharacters(in: .whitespaces)]
        let payload: [String: Any] = ["expectedURL": url.absoluteString, "host": host, "fields": fields]
        guard let data = try? JSONSerialization.data(withJSONObject: payload),
              let json = String(data: data, encoding: .utf8) else { return }
        let script = """
        (() => {
          const p = \(json);
          if (location.protocol !== 'https:' || location.hostname !== p.host || location.href !== p.expectedURL) return -1;
          const lever = p.host.endsWith('lever.co');
          const form = document.querySelector(lever ? 'form#application-form, form:has(input[name=resume]):has(input[name=name])' :
            'form#application_form, form#application-form, form:has(input#first_name):has(input#last_name)');
          if (!form) return -2;
          const mapping = lever ? {full:'input[name=name]',email:'input[name=email]',phone:'input[name=phone]'} :
            {first:'input#first_name',last:'input#last_name',email:'input#email',phone:'input#phone'};
          let count = 0;
          for (const [key, selector] of Object.entries(mapping)) {
            const el = form.querySelector(selector);
            if (!el || !el.getClientRects().length || el.disabled || el.readOnly || el.value || !p.fields[key]) continue;
            if (!['text','email','tel'].includes(el.type)) continue;
            Object.getOwnPropertyDescriptor(HTMLInputElement.prototype, 'value').set.call(el,p.fields[key]);
            el.dispatchEvent(new Event('input',{bubbles:true}));
            el.dispatchEvent(new Event('change',{bubbles:true}));
            count++;
          }
          return count;
        })()
        """
        view.evaluateJavaScript(script) { [weak self] result, error in
            if let error { self?.message = error.localizedDescription; return }
            let count = (result as? NSNumber)?.intValue ?? -2
            self?.message = count < 0 ? "No matching form or page changed. Open the employer form and try again." :
                "Filled \(count) empty fields. Attach your resume, answer remaining questions, and review before submitting."
        }
    }
}

struct WebPane: UIViewRepresentable {
    let browser: Browser
    func makeUIView(context: Context) -> WKWebView { browser.view }
    func updateUIView(_ uiView: WKWebView, context: Context) {}
}

struct ContentView: View {
    @StateObject private var store = Store()
    @StateObject private var browser = Browser()
    @AppStorage("keywords") private var keywords = "Solutions Engineer"
    @AppStorage("location") private var location = "North Carolina"
    @State private var tab = 0
    @State private var importing = false
    @State private var recordDialog = false
    @State private var pendingRecord: URL?
    @State private var pendingTitle = ""

    var body: some View {
        TabView(selection: $tab) {
            NavigationStack {
                VStack(spacing: 8) {
                    HStack {
                        TextField("Job title", text: $keywords).textFieldStyle(.roundedBorder)
                        Button("Search") {
                            browser.search(keywords: keywords, location: location)
                        }.buttonStyle(.borderedProminent)
                    }
                    TextField("Location", text: $location).textFieldStyle(.roundedBorder)
                    HStack {
                        Button { browser.view.goBack() } label: { Image(systemName: "chevron.left") }.disabled(!browser.canBack)
                        Button { browser.view.goForward() } label: { Image(systemName: "chevron.right") }.disabled(!browser.canForward)
                        Button { browser.view.reload() } label: { Image(systemName: "arrow.clockwise") }.disabled(browser.url == nil)
                        Spacer()
                        Button("Fill") { browser.fill(store.data.applicant) }.disabled(browser.loading)
                        Button("Record") {
                            pendingRecord = browser.view.url
                            pendingTitle = browser.view.title ?? "Job"
                            recordDialog = true
                        }.disabled(browser.url == nil || browser.loading)
                    }.buttonStyle(.bordered)
                    if let url = browser.url { Text(url.host ?? "").font(.caption).foregroundStyle(.secondary) }
                    if browser.loading { ProgressView() }
                    if !browser.message.isEmpty { Text(browser.message).font(.caption) }
                    WebPane(browser: browser)
                }
                .padding(.horizontal)
                .navigationTitle("Job Runner")
                .navigationBarTitleDisplayMode(.inline)
                .confirmationDialog("Record outcome for this page", isPresented: $recordDialog, titleVisibility: .visible) {
                    Button("Submitted — I confirmed") { record("Reported submitted") }
                    Button("Saved for later") { record("Saved") }
                    Button("Skipped") { record("Skipped") }
                    Button("Cancel", role: .cancel) {}
                }
            }.tabItem { Label("Jobs", systemImage: "briefcase") }.tag(0)
            NavigationStack {
                Form {
                    Section("Applicant") {
                        TextField("First name", text: $store.data.applicant.first)
                        TextField("Last name", text: $store.data.applicant.last)
                        TextField("Email", text: $store.data.applicant.email).keyboardType(.emailAddress).textInputAutocapitalization(.never)
                        TextField("Phone", text: $store.data.applicant.phone).keyboardType(.phonePad)
                        Button("Save profile") { store.save() }
                    }
                    Section("Resume") {
                        Button("Import PDF or Word resume") { importing = true }
                        if let resume = store.resumeURL {
                            Text("Resume stored on this iPhone")
                            ShareLink(item: resume) { Label("Export resume", systemImage: "square.and.arrow.up") }
                            Text("When applying, choose the resume in Files → On My iPhone → Job Runner, or the original document.").font(.caption)
                        }
                    }
                    Section("Privacy") {
                        Text("Your profile and history stay in app storage. Your resume is copied to the app's Files folder. Sign in directly on the job website. Review and submit applications yourself.")
                    }
                    if !store.message.isEmpty { Text(store.message).font(.caption) }
                }
                .navigationTitle("Profile")
                .fileImporter(isPresented: $importing, allowedContentTypes: [.pdf, UTType(filenameExtension: "docx") ?? .data, UTType(filenameExtension: "doc") ?? .data]) { result in
                    switch result {
                    case .success(let url): store.importResume(url)
                    case .failure(let error): store.message = error.localizedDescription
                    }
                }
            }.tabItem { Label("Profile", systemImage: "person.crop.circle") }.tag(1)
            NavigationStack {
                List {
                    if store.data.history.isEmpty { Text("No recorded applications yet.") }
                    ForEach(store.data.history.sorted(by: { $0.date > $1.date })) { entry in
                        Button {
                            browser.open(entry.url)
                            tab = 0
                        } label: {
                            VStack(alignment: .leading) {
                                Text(entry.title).font(.headline)
                                Text(entry.status).font(.subheadline)
                                Text(entry.date.formatted()).font(.caption).foregroundStyle(.secondary)
                            }
                        }
                    }
                }.navigationTitle("History")
            }.tabItem { Label("History", systemImage: "clock") }.tag(2)
        }
    }
    private func record(_ status: String) {
        if let url = pendingRecord { store.record(title: pendingTitle, url: url, status: status) }
        pendingRecord = nil
    }
}

@main
struct JobRunnerApp: App {
    var body: some Scene { WindowGroup { ContentView() } }
}
